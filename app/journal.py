"""Journal de diagnostic : comprendre d'où vient une erreur, sans aucune donnée personnelle.

Le journal reste sur l'ordinateur (dossier de données, fichier journal.txt, 3 fichiers
de 1 Mo au plus). Il contient l'heure, l'action (méthode et chemin, sans paramètres), le
résultat, la durée, le moteur utilisé et, en cas d'erreur, un numéro de référence avec le
type d'erreur et les lignes de code en cause. Il ne contient jamais : le contenu du CV ou des
offres, les clés, les courriels, les numéros de téléphone ni les paramètres des adresses.
La personne peut le télécharger dans Paramètres pour l'envoyer à qui l'aide, si elle le veut.
"""

import logging
import re
import secrets
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import settings

LOGGER = logging.getLogger("recherche_emploi")
FILE_NAME = "journal.txt"
VERSION = "4.1.0"

_SECRETS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]+"), "[clé masquée]"),
    (re.compile(r"(?i)(app_key|app_id|api[_-]?key|password|mot_de_passe|token|secret)=([^&\s\"']+)"), r"\1=[masqué]"),
    (re.compile(r"(?i)(x-api-key|authorization)\s*[:=]\s*\S+"), r"\1: [masqué]"),
    (re.compile(r"(https?://[^\s?#\"']+)\?[^\s\"']*"), r"\1?[paramètres masqués]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[courriel masqué]"),
    (re.compile(r"(?<!\d)(?:\+?1[ .-]?)?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}(?!\d)"), "[téléphone masqué]"),
    (re.compile(r"(?i)([A-Z]:\\Users\\|/home/|/Users/)[^\\/\s]+"), r"\1[utilisateur]"),
]


def redact(text: str) -> str:
    for pattern, replacement in _SECRETS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    """Dernier filet : masque ce qui ressemble à une donnée sensible dans chaque ligne."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:  # on ne garde que la trace sûre produite par error_reference
            record.exc_info = None
            record.exc_text = None
        return True


def path() -> Path:
    return settings.data_dir() / FILE_NAME


_handler: RotatingFileHandler | None = None


def setup() -> None:
    """Branche le journal (une seule fois). Les bibliothèques bavardes n'écrivent que leurs avertissements :
    httpx, par exemple, écrirait sinon chaque adresse appelée avec les clés Adzuna dedans."""
    global _handler
    if _handler is not None:
        return
    _handler = RotatingFileHandler(path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s : %(message)s", "%Y-%m-%d %H:%M:%S"))
    _handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.addHandler(_handler)
    root.setLevel(logging.INFO)
    for noisy in ("httpx", "httpcore", "anthropic", "uvicorn.access", "multipart", "python_multipart", "pywebview", "keyring"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    LOGGER.info("Démarrage, version %s, mode %s", VERSION, "en ligne" if settings.hosted() else "ordinateur")


def close() -> None:
    global _handler
    if _handler is not None:
        logging.getLogger().removeHandler(_handler)
        _handler.close()
        _handler = None


def safe_trace(exc: BaseException) -> str:
    """Type d'erreur et lignes de code, sans le message (il peut contenir des données)."""
    frames = traceback.extract_tb(exc.__traceback__)[-6:]
    where = " <- ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in reversed(frames))
    chain = []
    cause = exc
    while cause is not None and len(chain) < 4:
        chain.append(type(cause).__name__)
        cause = cause.__cause__ or cause.__context__
    return f"{' causée par '.join(chain)} à {where or '?'}"


def error_reference(exc: BaseException, action: str) -> str:
    ref = secrets.token_hex(3).upper()
    LOGGER.error("Erreur %s pendant %s : %s", ref, action, safe_trace(exc))
    return ref


def read_tail(max_bytes: int = 2_000_000) -> str:
    """Contenu des journaux, le plus récent à la fin, déjà masqué une seconde fois par précaution."""
    parts = []
    for p in sorted(path().parent.glob(FILE_NAME + "*"), key=lambda x: x.stat().st_mtime):
        parts.append(p.read_text(encoding="utf-8", errors="replace"))
    return redact("".join(parts)[-max_bytes:])


def clear() -> None:
    if _handler is not None:
        _handler.acquire()
        try:
            _handler.stream.seek(0)
            _handler.stream.truncate()
        finally:
            _handler.release()
    for p in path().parent.glob(FILE_NAME + ".*"):
        p.unlink(missing_ok=True)
    if _handler is None and path().exists():
        path().write_text("", encoding="utf-8")
