"""Point d'entrée de l'application web."""

import os
from pathlib import Path

import anthropic
import httpx
from keyring.errors import KeyringError
import uuid

from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import ai, auth, matching, settings, storage
from .cv_parser import UnsupportedFormat, read_cv
from .models import Criteria, JobOffer, Match, Profile
from .sources import adzuna

MAX_CV_BYTES = 10 * 1024 * 1024
STATIC = Path(__file__).parent / "static"
ENV_FILE = Path(__file__).parent.parent / ".env"


def load_env(path: Path = ENV_FILE) -> None:
    """Charge les clés d'un fichier .env (développement) sans écraser l'environnement."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            if value.strip():
                os.environ.setdefault(key.strip(), value.strip().strip('"'))


load_env()

app = FastAPI(title="App de recherche d'emploi")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


# --- Paramètres -------------------------------------------------------------

class SettingsUpdate(BaseModel):
    ANTHROPIC_API_KEY: str | None = None
    ADZUNA_APP_ID: str | None = None
    ADZUNA_APP_KEY: str | None = None


@app.get("/api/status")
def status(request: Request) -> dict:
    s = settings.status()
    hosted = settings.hosted()
    user = auth.optional_user(request)
    return {
        "claude": s["ANTHROPIC_API_KEY"],
        "adzuna": s["ADZUNA_APP_ID"] and s["ADZUNA_APP_KEY"],
        "en_ligne": hosted,
        "connecte": user is not None,
        "courriel": storage.get_user(user)["email"] if hosted and user else None,
        "code_invitation": hosted and bool(settings.invitation_code()),
    }


def _desktop_only() -> None:
    if settings.hosted():
        raise HTTPException(403, "Les clés sont gérées par l'administrateur du service en ligne.")


@app.get("/api/settings", dependencies=[Depends(_desktop_only)])
def get_settings() -> dict:
    """Indique quelles clés sont enregistrées, sans jamais renvoyer leur valeur."""
    return settings.status()


@app.put("/api/settings", dependencies=[Depends(_desktop_only)])
def put_settings(update: SettingsUpdate) -> dict:
    try:
        for name, value in update.model_dump(exclude_none=True).items():
            settings.set(name, value)
    except KeyringError:
        raise HTTPException(503, "Impossible d'enregistrer les clés : aucun coffre-fort de mots de passe "
                                 "n'est disponible sur cet ordinateur. Utilisez plutôt le fichier .env.")
    return settings.status()


# --- Comptes (mode en ligne) -------------------------------------------------

class SignUp(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    consent: bool = False
    invitation: str = ""


class LogIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


def _hosted_only() -> None:
    if not settings.hosted():
        raise HTTPException(404, "Les comptes n'existent qu'en ligne.")


@app.post("/api/compte/inscription", dependencies=[Depends(_hosted_only)])
def sign_up(body: SignUp, response: Response) -> dict:
    email = auth.normalize_email(body.email)
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(422, "Adresse courriel invalide.")
    if len(body.password) < auth.MIN_PASSWORD:
        raise HTTPException(422, f"Le mot de passe doit compter au moins {auth.MIN_PASSWORD} caractères.")
    if not body.consent:
        raise HTTPException(422, "Votre consentement est nécessaire pour créer un compte.")
    code = settings.invitation_code()
    if code and body.invitation.strip() != code:
        raise HTTPException(403, "Code d'invitation incorrect.")
    user_id = uuid.uuid4().hex
    if not storage.create_user(user_id, email, auth.hash_password(body.password)):
        raise HTTPException(409, "Un compte existe déjà avec ce courriel. Connectez-vous.")
    auth.open_session(response, user_id)
    return {"ok": True}


@app.post("/api/compte/connexion", dependencies=[Depends(_hosted_only)])
def log_in(body: LogIn, response: Response) -> dict:
    email = auth.normalize_email(body.email)
    if auth.too_many_failures(email):
        raise HTTPException(429, "Trop d'essais. Réessayez dans 15 minutes.")
    user = storage.find_user(email)
    if user is None or not auth.check_password(body.password, user["password_hash"]):
        auth.record_failure(email)
        raise HTTPException(401, "Courriel ou mot de passe incorrect.")
    auth.open_session(response, user["id"])
    return {"ok": True}


@app.post("/api/compte/deconnexion", dependencies=[Depends(_hosted_only)])
def log_out(request: Request, response: Response) -> dict:
    auth.close_session(request, response)
    return {"ok": True}


@app.delete("/api/compte", dependencies=[Depends(_hosted_only)])
def delete_account(request: Request, response: Response, user: str = Depends(auth.current_user)) -> dict:
    """Supprime le compte et toutes ses données."""
    auth.close_session(request, response)
    storage.delete_user(user)
    return {"ok": True}


def _missing(message: str) -> str:
    if settings.hosted():
        return message + " Prévenez l'administrateur du service."
    return message + " Vérifiez l'onglet Paramètres."


# --- Profil -----------------------------------------------------------------

@app.get("/api/profile")
def get_profile(user: str = Depends(auth.current_user)) -> dict:
    return {"profile": storage.load_profile(user), "criteria": storage.load_criteria(user)}


@app.delete("/api/profile")
def delete_profile(user: str = Depends(auth.current_user)) -> dict:
    storage.forget_profile(user)
    return {"ok": True}


@app.post("/api/cv", response_model=dict)
async def upload_cv(file: UploadFile, user: str = Depends(auth.current_user)) -> dict:
    """Lit le CV en mémoire (le fichier n'est pas gardé) et mémorise le profil extrait."""
    if not settings.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, _missing("La clé Claude est manquante."))
    if settings.hosted() and storage.count_cv_today(user) >= settings.daily_cv_limit():
        raise HTTPException(429, "Limite quotidienne d'analyses de CV atteinte. Réessayez demain.")
    data = await file.read()
    if len(data) > MAX_CV_BYTES:
        raise HTTPException(413, "Le fichier dépasse 10 Mo.")
    try:
        cv = read_cv(file.filename or "", data)
    except UnsupportedFormat as exc:
        raise HTTPException(415, str(exc)) from exc
    try:
        profile: Profile = ai.extract_profile(cv)
    except ai.ExtractionRefused as exc:
        raise HTTPException(422, str(exc)) from exc
    except anthropic.AuthenticationError as exc:
        raise HTTPException(502, _missing("La clé Claude est refusée.")) from exc
    except anthropic.APIError as exc:
        raise HTTPException(502, f"Erreur de l'API Claude : {exc}") from exc
    if settings.hosted():
        storage.record_cv(user)
    criteria = Criteria.from_profile(profile)
    storage.save_profile(profile, user)
    storage.save_criteria(criteria, user)
    return {"profile": profile, "criteria": criteria}


# --- Recherche --------------------------------------------------------------

@app.post("/api/search", response_model=list[Match])
async def search(criteria: Criteria, user: str = Depends(auth.current_user)) -> list[Match]:
    if not adzuna.is_configured():
        raise HTTPException(503, _missing("Les clés Adzuna sont manquantes."))
    storage.save_criteria(criteria, user)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            offers = await adzuna.search(criteria, client)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        msg = "Clés Adzuna refusées." if code in (401, 403) else f"Adzuna a répondu {code}."
        raise HTTPException(502, msg) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Impossible de joindre Adzuna.") from exc
    return matching.rank(offers, criteria)[:50]


# --- Mes offres (favoris et suivi) -------------------------------------------

class FavoriteIn(BaseModel):
    offer: JobOffer
    score: int | None = None


class FavoriteUpdate(BaseModel):
    status: storage.Status | None = None
    note: str | None = None


@app.get("/api/favorites")
def list_favorites(user: str = Depends(auth.current_user)) -> list[dict]:
    return storage.list_favorites(user)


@app.post("/api/favorites")
def add_favorite(fav: FavoriteIn, user: str = Depends(auth.current_user)) -> dict:
    return storage.add_favorite(fav.offer, fav.score, user)


@app.patch("/api/favorites/{source}/{offer_id}")
def update_favorite(
    source: str, offer_id: str, update: FavoriteUpdate, user: str = Depends(auth.current_user)
) -> dict:
    fav = storage.update_favorite(source, offer_id, update.status, update.note, user)
    if fav is None:
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    return fav


@app.delete("/api/favorites/{source}/{offer_id}")
def remove_favorite(source: str, offer_id: str, user: str = Depends(auth.current_user)) -> dict:
    if not storage.remove_favorite(source, offer_id, user):
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    return {"ok": True}
