"""Point d'entrée de l'application web."""

import csv
import io
import json
import os
import uuid
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import anthropic
import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from keyring.errors import KeyringError
from pydantic import BaseModel, Field

from . import ai, auth, job_links, local_profile, matching, settings, storage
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

app = FastAPI(title="App de recherche d'emploi", docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSP = (
    "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'"
)


def _allowed_hosts() -> set[str] | None:
    """Noms d'hôte acceptés. Sur l'ordinateur : seulement la machine elle-même (bloque le
    « DNS rebinding » qui permettrait à un site web de parler au serveur local)."""
    configured = os.environ.get("RECHERCHE_EMPLOI_HOTES", "")
    if configured.strip():
        return {h.strip().lower() for h in configured.split(",") if h.strip()}
    return None if settings.hosted() else {"127.0.0.1", "localhost"}


def _host_only(value: str) -> str:
    return (urlsplit(f"//{value}").hostname or "").lower()


@app.middleware("http")
async def security(request: Request, call_next):
    hosts = _allowed_hosts()
    if hosts is not None and _host_only(request.headers.get("host", "")) not in hosts:
        return JSONResponse({"detail": "Hôte non autorisé."}, status_code=400)
    if request.method not in SAFE_METHODS and request.url.path.startswith("/api/"):
        # Refuse les requêtes envoyées par un autre site (CSRF).
        site = request.headers.get("sec-fetch-site")
        origin = request.headers.get("origin")
        if site not in (None, "same-origin", "none") or (
            origin and _host_only(urlsplit(origin).netloc) != _host_only(request.headers.get("host", ""))
        ):
            return JSONResponse({"detail": "Requête refusée."}, status_code=403)
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    if settings.hosted():
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    return response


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


def _check_ai_quota(user: str) -> None:
    if settings.hosted() and storage.count_cv_today(user) >= settings.daily_cv_limit():
        raise HTTPException(429, "Limite quotidienne d'utilisation de l'IA atteinte. Réessayez demain.")


@app.post("/api/cv", response_model=dict)
async def upload_cv(file: UploadFile, user: str = Depends(auth.current_user)) -> dict:
    """Lit le CV en mémoire (le fichier n'est pas gardé) et mémorise le profil extrait.

    Avec une clé Claude, l'IA lit le CV (y compris photos et PDF numérisés). Sans clé,
    ou si Claude ne répond pas, une analyse locale prend le relais pour les CV texte.
    """
    data = await file.read(MAX_CV_BYTES + 1)
    if len(data) > MAX_CV_BYTES:
        raise HTTPException(413, "Le fichier dépasse 10 Mo.")
    try:
        cv = await run_in_threadpool(read_cv, file.filename or "", data)
    except UnsupportedFormat as exc:
        raise HTTPException(415, str(exc)) from exc
    except Exception as exc:  # fichier corrompu ou protégé
        raise HTTPException(422, "Impossible de lire ce fichier. Essayez un PDF ou un document Word.") from exc

    method, warning = "locale", None
    profile: Profile | None = None
    if settings.get("ANTHROPIC_API_KEY"):
        _check_ai_quota(user)
        try:
            profile = await run_in_threadpool(ai.extract_profile, cv)
            method = "claude"
            if settings.hosted():
                storage.record_cv(user)
        except ai.ExtractionRefused as exc:
            warning = str(exc)
        except anthropic.AuthenticationError:
            warning = _missing("La clé Claude est refusée.")
        except anthropic.APIError:
            warning = "Claude ne répond pas pour le moment."
    if profile is None:
        if cv.text is None:
            raise HTTPException(
                422,
                (warning + " " if warning else "")
                + "Ce CV est une image ou un PDF numérisé : sans clé Claude, utilisez un CV PDF texte "
                "ou Word, ou remplissez vos critères à la main.",
            )
        profile = local_profile.extract(cv.text)
        if warning:
            warning += " Analyse locale utilisée à la place."
    criteria = Criteria.from_profile(profile)
    storage.save_profile(profile, user)
    storage.save_criteria(criteria, user)
    return {"profile": profile, "criteria": criteria, "methode": method, "avertissement": warning}


# --- Recherche --------------------------------------------------------------

class SearchResult(BaseModel):
    offres: list[Match]
    liens: list[dict]
    adzuna: bool


@app.post("/api/search", response_model=SearchResult)
async def search(criteria: Criteria, user: str = Depends(auth.current_user)) -> SearchResult:
    """Liens vers les sites d'emploi (toujours) et offres classées d'Adzuna (si les clés sont là)."""
    storage.save_criteria(criteria, user)
    links = job_links.build(criteria)
    if not adzuna.is_configured():
        return SearchResult(offres=[], liens=links, adzuna=False)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            offers = await adzuna.search(criteria, client)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        msg = "Clés Adzuna refusées." if code in (401, 403) else f"Adzuna a répondu {code}."
        raise HTTPException(502, msg) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Impossible de joindre Adzuna.") from exc
    return SearchResult(offres=matching.rank(offers, criteria)[:50], liens=links, adzuna=True)


# --- Mes offres (favoris et suivi) -------------------------------------------

class FavoriteIn(BaseModel):
    offer: JobOffer
    score: int | None = None


class FavoriteUpdate(BaseModel):
    status: storage.Status | None = None
    note: str | None = Field(None, max_length=5000)
    letter: str | None = Field(None, max_length=20000)


class ManualOffer(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    company: str | None = Field(None, max_length=300)
    location: str | None = Field(None, max_length=300)
    url: str = Field(max_length=2000)
    description: str = Field("", max_length=20000)


@app.get("/api/favorites")
def list_favorites(user: str = Depends(auth.current_user)) -> list[dict]:
    return storage.list_favorites(user)


@app.post("/api/favorites")
def add_favorite(fav: FavoriteIn, user: str = Depends(auth.current_user)) -> dict:
    return storage.add_favorite(fav.offer, fav.score, user)


@app.post("/api/favorites/manuel")
def add_manual_offer(body: ManualOffer, user: str = Depends(auth.current_user)) -> dict:
    """Ajoute une offre trouvée ailleurs (Guichet-Emplois, Indeed, LinkedIn, journal…)."""
    try:
        offer = JobOffer(source="manuel", id=uuid.uuid4().hex, **body.model_dump())
    except ValueError as exc:
        raise HTTPException(422, "Le lien de l'offre doit commencer par http:// ou https://") from exc
    return storage.add_favorite(offer, None, user)


@app.patch("/api/favorites/{source}/{offer_id}")
def update_favorite(
    source: str, offer_id: str, update: FavoriteUpdate, user: str = Depends(auth.current_user)
) -> dict:
    fav = storage.update_favorite(source, offer_id, update.status, update.note, user, letter=update.letter)
    if fav is None:
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    return fav


@app.delete("/api/favorites/{source}/{offer_id}")
def remove_favorite(source: str, offer_id: str, user: str = Depends(auth.current_user)) -> dict:
    if not storage.remove_favorite(source, offer_id, user):
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    return {"ok": True}


@app.post("/api/favorites/{source}/{offer_id}/lettre")
async def cover_letter(source: str, offer_id: str, user: str = Depends(auth.current_user)) -> dict:
    """Rédige une lettre de présentation pour une offre gardée (clé Claude requise)."""
    fav = storage.get_favorite(source, offer_id, user)
    if fav is None:
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    if not settings.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, _missing("La lettre de présentation demande une clé Claude."))
    profile = storage.load_profile(user)
    if profile is None:
        raise HTTPException(409, "Déposez d'abord votre CV pour que la lettre s'appuie sur votre profil.")
    _check_ai_quota(user)
    try:
        letter = await run_in_threadpool(ai.write_cover_letter, profile, JobOffer.model_validate(fav["offer"]))
    except ai.ExtractionRefused as exc:
        raise HTTPException(422, str(exc)) from exc
    except anthropic.AuthenticationError as exc:
        raise HTTPException(502, _missing("La clé Claude est refusée.")) from exc
    except anthropic.APIError as exc:
        raise HTTPException(502, "Claude ne répond pas pour le moment. Réessayez plus tard.") from exc
    if settings.hosted():
        storage.record_cv(user)
    return storage.update_favorite(source, offer_id, None, None, user, letter=letter)


# --- Exportation et sauvegarde ------------------------------------------------

STATUS_LABELS = {
    "a_postuler": "À postuler", "postule": "Postulé", "entrevue": "Entrevue",
    "refus": "Refus", "offre_recue": "Offre reçue",
}


def _cell(value) -> str:
    """Neutralise les formules quand le fichier est ouvert dans Excel."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@app.get("/api/export.csv")
def export_csv(user: str = Depends(auth.current_user)) -> Response:
    """Mes offres en tableau, à ouvrir dans Excel."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Poste", "Employeur", "Lieu", "Statut", "Score", "Notes", "Lien", "Ajoutée le", "Mise à jour"])
    for f in storage.list_favorites(user):
        o = f["offer"]
        writer.writerow([_cell(v) for v in (
            o["title"], o.get("company"), o.get("location"), STATUS_LABELS.get(f["status"], f["status"]),
            f["score"], f["note"], o["url"], f["added_at"][:10], f["updated_at"][:10],
        )])
    name = f"mes-offres-{date.today().isoformat()}.csv"
    return Response(
        "\ufeff" + out.getvalue(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.get("/api/sauvegarde")
def backup(user: str = Depends(auth.current_user)) -> Response:
    """Toutes mes données dans un fichier, pour changer d'ordinateur."""
    name = f"recherche-emploi-sauvegarde-{date.today().isoformat()}.json"
    return Response(
        json.dumps(storage.export_all(user), ensure_ascii=False, indent=1),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@app.post("/api/sauvegarde")
async def restore(file: UploadFile, user: str = Depends(auth.current_user)) -> dict:
    data = await file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "La sauvegarde dépasse 5 Mo.")
    try:
        count = storage.import_all(json.loads(data), user)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, "Ce fichier n'est pas une sauvegarde valide de l'application.") from exc
    return {"offres": count}
