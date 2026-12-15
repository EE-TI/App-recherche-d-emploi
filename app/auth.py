"""Comptes et sessions pour le mode en ligne.

Mots de passe hachés avec scrypt (bibliothèque standard), sessions par témoin
HttpOnly. Sur l'ordinateur (mode bureau), tout appartient à l'utilisateur local
et aucune connexion n'est demandée.
"""

import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response

from . import settings, storage

COOKIE = "session"
SESSION_DAYS = 30
MIN_PASSWORD = 10
_N, _R, _P = 2**14, 8, 1
_failures: dict[str, list[float]] = {}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$")
    except ValueError:
        return False
    candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=_N, r=_R, p=_P)
    return hmac.compare_digest(candidate.hex(), digest)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def too_many_failures(email: str) -> bool:
    """Freine les essais de mots de passe : 5 échecs en 15 minutes bloquent ce courriel."""
    now = time.monotonic()
    recent = [t for t in _failures.get(email, []) if now - t < 900]
    _failures[email] = recent
    return len(recent) >= 5


def record_failure(email: str) -> None:
    _failures.setdefault(email, []).append(time.monotonic())


def open_session(response: Response, user_id: str) -> None:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    storage.add_session(_token_hash(token), user_id, expires.isoformat(timespec="seconds"))
    response.set_cookie(
        COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, secure=True, samesite="lax"
    )


def close_session(request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        storage.remove_session(_token_hash(token))
    response.delete_cookie(COOKIE)


def optional_user(request: Request) -> str | None:
    if not settings.hosted():
        return storage.LOCAL
    token = request.cookies.get(COOKIE)
    return storage.session_user(_token_hash(token)) if token else None


def current_user(request: Request) -> str:
    """Dépendance FastAPI : l'utilisateur dont on lit et écrit les données."""
    user = optional_user(request)
    if user is None:
        raise HTTPException(401, "Connectez-vous pour continuer.")
    return user
