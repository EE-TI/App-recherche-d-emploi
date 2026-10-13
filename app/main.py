"""Point d'entrée de l'application web."""

import os
from pathlib import Path

import anthropic
import httpx
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import ai, matching
from .cv_parser import UnsupportedFormat, read_cv
from .models import Criteria, Match, Profile
from .sources import adzuna

MAX_CV_BYTES = 10 * 1024 * 1024
STATIC = Path(__file__).parent / "static"
ENV_FILE = Path(__file__).parent.parent / ".env"


def load_env(path: Path = ENV_FILE) -> None:
    """Charge les clés du fichier .env sans écraser les variables déjà définies."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


load_env()

app = FastAPI(title="App de recherche d'emploi")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


@app.get("/api/status")
def status() -> dict:
    return {"claude": bool(os.environ.get("ANTHROPIC_API_KEY")), "adzuna": adzuna.is_configured()}


@app.post("/api/cv", response_model=dict)
async def upload_cv(file: UploadFile) -> dict:
    """Lit le CV en mémoire (il n'est pas enregistré) et renvoie le profil et les critères proposés."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(503, "La clé Claude (ANTHROPIC_API_KEY) est manquante dans le fichier .env.")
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
        raise HTTPException(502, "La clé Claude est refusée. Vérifiez ANTHROPIC_API_KEY.") from exc
    except anthropic.APIError as exc:
        raise HTTPException(502, f"Erreur de l'API Claude : {exc}") from exc
    return {"profile": profile, "criteria": Criteria.from_profile(profile)}


@app.post("/api/search", response_model=list[Match])
async def search(criteria: Criteria) -> list[Match]:
    if not adzuna.is_configured():
        raise HTTPException(503, "Aucune source d'offres n'est configurée (clés Adzuna manquantes).")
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
