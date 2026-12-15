"""Point d'entrée de l'application web."""

import os
from pathlib import Path

import anthropic
import httpx
from keyring.errors import KeyringError
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai, matching, settings, storage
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
def status() -> dict:
    s = settings.status()
    return {"claude": s["ANTHROPIC_API_KEY"], "adzuna": s["ADZUNA_APP_ID"] and s["ADZUNA_APP_KEY"]}


@app.get("/api/settings")
def get_settings() -> dict:
    """Indique quelles clés sont enregistrées, sans jamais renvoyer leur valeur."""
    return settings.status()


@app.put("/api/settings")
def put_settings(update: SettingsUpdate) -> dict:
    try:
        for name, value in update.model_dump(exclude_none=True).items():
            settings.set(name, value)
    except KeyringError:
        raise HTTPException(503, "Impossible d'enregistrer les clés : aucun coffre-fort de mots de passe "
                                 "n'est disponible sur cet ordinateur. Utilisez plutôt le fichier .env.")
    return settings.status()


# --- Profil -----------------------------------------------------------------

@app.get("/api/profile")
def get_profile() -> dict:
    return {"profile": storage.load_profile(), "criteria": storage.load_criteria()}


@app.delete("/api/profile")
def delete_profile() -> dict:
    storage.forget_profile()
    return {"ok": True}


@app.post("/api/cv", response_model=dict)
async def upload_cv(file: UploadFile) -> dict:
    """Lit le CV en mémoire (le fichier n'est pas gardé) et mémorise le profil extrait."""
    if not settings.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "La clé Claude est manquante. Ajoutez-la dans l'onglet Paramètres.")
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
        raise HTTPException(502, "La clé Claude est refusée. Vérifiez-la dans l'onglet Paramètres.") from exc
    except anthropic.APIError as exc:
        raise HTTPException(502, f"Erreur de l'API Claude : {exc}") from exc
    criteria = Criteria.from_profile(profile)
    storage.save_profile(profile)
    storage.save_criteria(criteria)
    return {"profile": profile, "criteria": criteria}


# --- Recherche --------------------------------------------------------------

@app.post("/api/search", response_model=list[Match])
async def search(criteria: Criteria) -> list[Match]:
    if not adzuna.is_configured():
        raise HTTPException(503, "Les clés Adzuna sont manquantes. Ajoutez-les dans l'onglet Paramètres.")
    storage.save_criteria(criteria)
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
def list_favorites() -> list[dict]:
    return storage.list_favorites()


@app.post("/api/favorites")
def add_favorite(fav: FavoriteIn) -> dict:
    return storage.add_favorite(fav.offer, fav.score)


@app.patch("/api/favorites/{source}/{offer_id}")
def update_favorite(source: str, offer_id: str, update: FavoriteUpdate) -> dict:
    fav = storage.update_favorite(source, offer_id, update.status, update.note)
    if fav is None:
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    return fav


@app.delete("/api/favorites/{source}/{offer_id}")
def remove_favorite(source: str, offer_id: str) -> dict:
    if not storage.remove_favorite(source, offer_id):
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    return {"ok": True}
