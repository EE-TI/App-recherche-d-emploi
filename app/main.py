"""Point d'entrée de l'application web."""

import csv
import io
import json
import os
import re
import unicodedata
import uuid
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
import webbrowser
from urllib.parse import quote, urlsplit

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from keyring.errors import KeyringError
from pydantic import BaseModel, Field

import logging
import secrets
import time

from fastapi import Form

from . import assistant, auth, docx_export, job_links, journal, local_ai, matching, offer_import, settings, storage
from .cv_parser import UnsupportedFormat, read_cv
from .models import Criteria, JobOffer, Match, Schedule, WorkMode
from .sources import adzuna

log = logging.getLogger("recherche_emploi")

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

@asynccontextmanager
async def lifespan(_app: FastAPI):
    journal.setup()
    yield


app = FastAPI(title="App de recherche d'emploi", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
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
    started = time.monotonic()
    action = f"{request.method} {request.url.path}"  # jamais les paramètres ni le contenu
    try:
        response = await call_next(request)
    except Exception as exc:  # erreur imprévue : référence dans le journal, message clair à l'écran
        ref = journal.error_reference(exc, action)
        response = JSONResponse(
            {"detail": f"Erreur inattendue (référence {ref}). Utilisez « Transmettre Log » dans l'onglet "
                       "Paramètres pour la signaler.", "reference": ref},
            status_code=500,
        )
    if request.url.path.startswith("/api/"):
        level = logging.WARNING if response.status_code >= 500 else logging.INFO
        log.log(level, "%s %s %d ms", action, response.status_code, round((time.monotonic() - started) * 1000))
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
    } | (_engine_status(user) if (user or not hosted) else {})


def _engine_status(user: str) -> dict:
    engine = assistant.current(user)
    return {
        "ia": engine.name,
        "ia_libelle": engine.label,
        "ia_note": engine.note,
        "cv_garde": not settings.hosted() and storage.load_cv_text(user) is not None,
    }


def _desktop_only() -> None:
    if settings.hosted():
        raise HTTPException(403, "Les clés sont gérées par l'administrateur du service en ligne.")


# --- Moteur d'IA (ordinateur seulement) ----------------------------------------------

class EngineChoice(BaseModel):
    moteur: str
    modele: str | None = Field(None, max_length=100)
    consentement: bool = False


@app.get("/api/ia", dependencies=[Depends(_desktop_only)])
def get_engine(user: str = Depends(auth.current_user)) -> dict:
    prefs = assistant.preferences(user)
    return {
        **prefs,
        "consentement_claude": bool(prefs["consentement_claude"]),
        "ollama_modeles": local_ai.models(),
        "cle_claude": bool(settings.get("ANTHROPIC_API_KEY")),
        "actuel": _engine_status(user),
    }


@app.put("/api/ia", dependencies=[Depends(_desktop_only)])
def put_engine(choice: EngineChoice, user: str = Depends(auth.current_user)) -> dict:
    try:
        assistant.set_preferences(user, choice.moteur, choice.modele, choice.consentement)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    log.info("Moteur d'IA choisi : %s", choice.moteur)
    return get_engine(user)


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


# --- Profil -----------------------------------------------------------------

@app.get("/api/profile")
def get_profile(user: str = Depends(auth.current_user)) -> dict:
    return {"profile": storage.load_profile(user), "criteria": storage.load_criteria(user)}


@app.delete("/api/profile")
def delete_profile(user: str = Depends(auth.current_user)) -> dict:
    storage.forget_profile(user)
    return {"ok": True}


async def _read_upload(file: UploadFile):
    data = await file.read(MAX_CV_BYTES + 1)
    if len(data) > MAX_CV_BYTES:
        raise HTTPException(413, "Le fichier dépasse 10 Mo.")
    try:
        return await run_in_threadpool(read_cv, file.filename or "", data)
    except UnsupportedFormat as exc:
        raise HTTPException(415, str(exc)) from exc
    except Exception as exc:  # fichier corrompu ou protégé
        log.warning("CV illisible : %s", journal.safe_trace(exc))
        raise HTTPException(422, "Impossible de lire ce fichier. Essayez un PDF ou un document Word.") from exc


def _keep_cv(text: str | None, keep: bool, user: str) -> bool:
    """Le texte du CV n'est gardé que sur l'ordinateur, et seulement si la personne le demande."""
    if keep and text and not settings.hosted():
        storage.save_cv_text(text[: assistant.MAX_CV_CHARS], user)
        return True
    return False


@app.post("/api/cv", response_model=dict)
async def upload_cv(
    file: UploadFile, garder: bool = Form(False), user: str = Depends(auth.current_user)
) -> dict:
    """Lit le CV en mémoire et mémorise le profil extrait (sans coordonnées).

    Le fichier n'est jamais gardé. Le texte du CV l'est seulement sur l'ordinateur et si la
    personne coche « garder mon CV », pour pouvoir l'adapter aux offres plus tard.
    """
    cv = await _read_upload(file)
    try:
        profile, engine, warning = await run_in_threadpool(assistant.profile_from_cv, cv, user)
    except assistant.UnreadableCV as exc:
        raise HTTPException(422, str(exc)) from exc
    criteria = Criteria.from_profile(profile)
    storage.save_profile(profile, user)
    storage.save_criteria(criteria, user)
    kept = _keep_cv(cv.text, garder, user)
    log.info("CV analysé : moteur %s, %d titres, %d compétences, CV gardé : %s",
             engine.name, len(profile.target_titles), len(profile.skills), "oui" if kept else "non")
    return {"profile": profile, "criteria": criteria, "methode": engine.name, "avertissement": warning,
            "cv_garde": kept or storage.load_cv_text(user) is not None}


@app.get("/api/cv-base")
def cv_base(user: str = Depends(auth.current_user)) -> dict:
    text = storage.load_cv_text(user)
    return {"garde": text is not None, "caracteres": len(text or "")}


@app.delete("/api/cv-base")
def forget_cv_base(user: str = Depends(auth.current_user)) -> dict:
    storage.forget_cv_text(user)
    log.info("CV de base effacé")
    return {"ok": True}


# --- Lire une offre à partir de son adresse ou de son texte ------------------------------

class OfferSource(BaseModel):
    url: str | None = Field(None, max_length=2000)
    texte: str | None = Field(None, max_length=50000)


@app.post("/api/offre/analyser")
async def analyse_offer(body: OfferSource, user: str = Depends(auth.current_user)) -> dict:
    """Remplit la fiche d'une offre trouvée ailleurs. Rien n'est enregistré : la personne vérifie,
    puis ajoute l'offre. Avec l'adresse, seule la page de l'offre est contactée."""
    url = (body.url or "").strip() or None
    structured = False
    if body.texte and body.texte.strip():
        fields = offer_import.from_text(body.texte)
        origin = "texte"
    elif url:
        try:
            url, html = await offer_import.fetch_page(url)
        except offer_import.OfferImportError as exc:
            log.info("Lecture d'offre impossible : %s", type(exc.__cause__).__name__ if exc.__cause__ else "refus")
            raise HTTPException(422, str(exc)) from exc
        fields, structured = offer_import.parse_page(html)
        origin = "page"
    else:
        raise HTTPException(422, "Indiquez l'adresse de l'offre ou collez son texte.")
    engine, warning = assistant.Engine("aucune"), None
    if not structured:
        fields, engine, warning = await run_in_threadpool(assistant.improve_offer, fields, user)
    found = [k for k in ("title", "company", "location", "salary_min", "schedule", "work_mode") if fields.get(k)]
    log.info("Offre lue (%s) : données structurées %s, moteur %s, champs trouvés %s",
             origin, "oui" if structured else "non", engine.name, ",".join(found) or "aucun")
    return {**fields, "url": url, "structuree": structured, "methode": engine.name, "avertissement": warning}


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
        log.warning("Adzuna a répondu %d", code)
        msg = "Clés Adzuna refusées." if code in (401, 403) else f"Adzuna a répondu {code}."
        raise HTTPException(502, msg) from exc
    except httpx.HTTPError as exc:
        log.warning("Adzuna injoignable : %s", type(exc).__name__)
        raise HTTPException(502, "Impossible de joindre Adzuna.") from exc
    ranked = matching.rank(offers, criteria)[:50]
    log.info("Recherche Adzuna : %d offres reçues, %d gardées après filtres", len(offers), len(ranked))
    return SearchResult(offres=ranked, liens=links, adzuna=True)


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
    salary_min: int | None = Field(None, ge=0, le=10_000_000)
    salary_max: int | None = Field(None, ge=0, le=10_000_000)
    schedule: Schedule | None = None
    work_mode: WorkMode | None = None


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


def _favorite_or_404(source: str, offer_id: str, user: str) -> dict:
    fav = storage.get_favorite(source, offer_id, user)
    if fav is None:
        raise HTTPException(404, "Offre introuvable dans vos offres suivies.")
    return fav


@app.post("/api/favorites/{source}/{offer_id}/lettre")
async def cover_letter(source: str, offer_id: str, user: str = Depends(auth.current_user)) -> dict:
    """Rédige une lettre de présentation. Gratuit : modèle à compléter, ou IA locale ;
    Claude seulement si la personne l'a choisi."""
    fav = _favorite_or_404(source, offer_id, user)
    profile = storage.load_profile(user)
    letter, engine, warning = await run_in_threadpool(
        assistant.cover_letter, profile, JobOffer.model_validate(fav["offer"]), user
    )
    log.info("Lettre rédigée : moteur %s, profil %s", engine.name, "oui" if profile else "non")
    updated = storage.update_favorite(source, offer_id, None, None, user, letter=letter)
    return {**updated, "methode": engine.name, "avertissement": warning}


@app.post("/api/favorites/{source}/{offer_id}/cv")
async def adapt_cv(
    source: str, offer_id: str, file: UploadFile | None = None, garder: bool = Form(False),
    user: str = Depends(auth.current_user),
) -> dict:
    """Compare le CV à l'offre et propose une version adaptée, sans rien inventer.
    Le CV vient du fichier envoyé, sinon du CV de base gardé sur l'ordinateur."""
    fav = _favorite_or_404(source, offer_id, user)
    if file is not None and file.filename:
        cv = await _read_upload(file)
        if cv.text is None:
            raise HTTPException(422, "Pour adapter le CV, utilisez un CV PDF texte ou Word (pas une image).")
        text = cv.text
        _keep_cv(text, garder, user)
    else:
        text = storage.load_cv_text(user)
        if not text:
            raise HTTPException(409, "Choisissez le fichier de votre CV pour l'adapter à cette offre.")
    if len(text.strip()) < 100:
        raise HTTPException(422, "Ce CV contient trop peu de texte pour être adapté.")
    result = await run_in_threadpool(
        assistant.adapt_cv, text, JobOffer.model_validate(fav["offer"]), storage.load_profile(user), user
    )
    log.info("CV adapté : moteur %s, %d exigences couvertes, %d absentes, %d points à vérifier",
             result["methode"], len(result["exigences_couvertes"]), len(result["exigences_absentes"]),
             len(result["a_verifier"]))
    return storage.update_favorite(source, offer_id, None, None, user, adaptation=result)


@app.get("/api/favorites/{source}/{offer_id}/cv.docx")
def adapted_cv_docx(source: str, offer_id: str, user: str = Depends(auth.current_user)) -> Response:
    """Le CV adapté en document Word, à relire avant de l'envoyer."""
    fav = _favorite_or_404(source, offer_id, user)
    if not fav["adaptation"]:
        raise HTTPException(404, "Aucun CV adapté pour cette offre.")
    data = docx_export.cv_document(fav["adaptation"]["cv_adapte"])
    plain = unicodedata.normalize("NFKD", fav["offer"]["title"].lower()).encode("ascii", "ignore").decode()
    name = "cv-" + re.sub(r"[^a-z0-9]+", "-", plain)[:40].strip("-") + ".docx"
    return Response(
        data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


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


# --- Journal de diagnostic (ordinateur seulement) ------------------------------------------

@app.get("/api/journal", dependencies=[Depends(_desktop_only)])
def download_journal() -> Response:
    """Le journal complet (sans donnée personnelle), à joindre au courriel."""
    name = f"journal-recherche-emploi-{date.today().isoformat()}.txt"
    return Response(
        journal.read_tail(), media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


def _journal_excerpt(content: str, limit: int = 1200) -> str:
    lines = content.strip().splitlines()
    errors = [l for l in lines if " ERROR " in l or " WARNING " in l][-6:]
    picked = list(dict.fromkeys(errors + lines[-15:]))
    excerpt = "\n".join(picked)
    return excerpt[-limit:]


def _downloads_folder() -> Path:
    for candidate in (Path.home() / "Downloads", Path.home() / "Téléchargements", Path.home() / "Desktop"):
        if candidate.is_dir():
            return candidate
    return settings.data_dir()


@app.get("/api/journal/transmettre", dependencies=[Depends(_desktop_only)])
def journal_message() -> dict:
    """Aperçu de ce qui sera transmis : destinataire prévu, sujet et extrait du journal."""
    content = journal.read_tail()
    return {
        "destinataire": settings.support_email(),
        "sujet": f"Journal Recherche d'emploi {journal.VERSION} - {date.today().isoformat()}",
        "extrait": _journal_excerpt(content),
        "contenu": content[-200_000:],
        "lignes": len(content.strip().splitlines()),
    }


@app.post("/api/journal/transmettre", dependencies=[Depends(_desktop_only)])
def send_journal() -> dict:
    """Bouton « Transmettre Log » : copie le journal dans Téléchargements, puis ouvre un courriel
    déjà rempli dans la messagerie de la personne, qui le relit et l'envoie elle-même.
    Rien n'est envoyé automatiquement ; aucun serveur ni mot de passe n'est en jeu."""
    info = journal_message()
    folder = _downloads_folder()
    name = f"journal-recherche-emploi-{date.today().isoformat()}.txt"
    (folder / name).write_text(info["contenu"], encoding="utf-8")
    body = (
        "Bonjour,\n\nVoici le journal de l'application Recherche d'emploi.\n"
        f"Le journal complet est dans le dossier {folder.name} : {name}. Joignez-le à ce courriel.\n\n"
        "Fin du journal (sans donnée personnelle) :\n\n" + info["extrait"]
    )
    mailto = f"mailto:{quote(info['destinataire'])}?subject={quote(info['sujet'])}&body={quote(body)}"
    try:
        opened = bool(webbrowser.open(mailto))
    except Exception as exc:  # aucune messagerie configurée
        log.warning("Messagerie introuvable : %s", type(exc).__name__)
        opened = False
    log.info("Journal préparé pour envoi, messagerie ouverte : %s", "oui" if opened else "non")
    return {"courriel_ouvert": opened, "fichier": name, "dossier": folder.name,
            "destinataire": info["destinataire"], "sujet": info["sujet"], "message": body,
            "contenu": info["contenu"]}


@app.delete("/api/journal", dependencies=[Depends(_desktop_only)])
def clear_journal() -> dict:
    journal.clear()
    log.info("Journal effacé par la personne")
    return {"ok": True}
