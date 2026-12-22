"""Sauvegarde (SQLite) des comptes, du profil, des critères et des offres suivies.

Sur l'ordinateur (application de bureau), tout appartient à l'utilisateur « local ».
En ligne, chaque compte a ses propres données, séparées par user_id.
"""

import json
import sqlite3
import threading
from datetime import date, datetime, timezone
from enum import Enum

from . import settings
from .models import Criteria, JobOffer, Profile

LOCAL = "local"


class Status(str, Enum):
    TO_APPLY = "a_postuler"
    APPLIED = "postule"
    INTERVIEW = "entrevue"
    REJECTED = "refus"
    OFFER = "offre_recue"


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    consent_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_state (
    user_id TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (user_id, key)
);
CREATE TABLE IF NOT EXISTS user_favorites (
    user_id TEXT NOT NULL,
    source TEXT NOT NULL,
    offer_id TEXT NOT NULL,
    offer TEXT NOT NULL,
    score INTEGER,
    status TEXT NOT NULL DEFAULT 'a_postuler',
    note TEXT NOT NULL DEFAULT '',
    letter TEXT NOT NULL DEFAULT '',
    adaptation TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, source, offer_id)
);
"""

_ready: set[str] = set()
_lock = threading.Lock()


def _prepare(conn: sqlite3.Connection, path: str) -> None:
    """Crée ou met à niveau la base une seule fois par processus."""
    with _lock:
        if path in _ready:
            return
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(user_favorites)")}
        if "letter" not in columns:
            conn.execute("ALTER TABLE user_favorites ADD COLUMN letter TEXT NOT NULL DEFAULT ''")
        if "adaptation" not in columns:
            conn.execute("ALTER TABLE user_favorites ADD COLUMN adaptation TEXT NOT NULL DEFAULT ''")
        _ready.add(path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    path = str(settings.data_dir() / "donnees.db")
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    _prepare(conn, path)
    return conn


# --- Comptes (mode en ligne) ------------------------------------------------

def create_user(user_id: str, email: str, password_hash: str) -> bool:
    now = _now()
    try:
        with connect() as conn:
            conn.execute(
                "INSERT INTO users (id, email, password_hash, consent_at, created_at) VALUES (?, ?, ?, ?, ?)",
                (user_id, email, password_hash, now, now),
            )
    except sqlite3.IntegrityError:
        return False
    return True


def find_user(email: str) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def get_user(user_id: str) -> sqlite3.Row | None:
    with connect() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def add_session(token_hash: str, user_id: str, expires_at: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (_now(),))
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            (token_hash, user_id, expires_at),
        )


def session_user(token_hash: str) -> str | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT user_id FROM sessions WHERE token_hash = ? AND expires_at > ?", (token_hash, _now())
        ).fetchone()
    return row["user_id"] if row else None


def remove_session(token_hash: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def delete_user(user_id: str) -> None:
    """Supprime le compte et toutes ses données (droit à l'effacement, Loi 25)."""
    with connect() as conn:
        conn.execute("DELETE FROM user_state WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM user_favorites WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def count_cv_today(user: str) -> int:
    return int(_get(user, f"cv:{date.today().isoformat()}") or 0)


def record_cv(user: str) -> None:
    key = f"cv:{date.today().isoformat()}"
    with connect() as conn:
        conn.execute("DELETE FROM user_state WHERE user_id = ? AND key LIKE 'cv:%' AND key != ?", (user, key))
    _put(user, key, str(count_cv_today(user) + 1))


# --- Profil et critères -----------------------------------------------------

def _put(user: str, key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO user_state (user_id, key, value) VALUES (?, ?, ?)", (user, key, value)
        )


def _get(user: str, key: str) -> str | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT value FROM user_state WHERE user_id = ? AND key = ?", (user, key)
        ).fetchone()
    return row["value"] if row else None


def save_profile(profile: Profile, user: str = LOCAL) -> None:
    _put(user, "profile", profile.model_dump_json())


def load_profile(user: str = LOCAL) -> Profile | None:
    raw = _get(user, "profile")
    return Profile.model_validate_json(raw) if raw else None


def save_criteria(criteria: Criteria, user: str = LOCAL) -> None:
    _put(user, "criteria", criteria.model_dump_json())


def load_criteria(user: str = LOCAL) -> Criteria | None:
    raw = _get(user, "criteria")
    return Criteria.model_validate_json(raw) if raw else None


def forget_profile(user: str = LOCAL) -> None:
    """Efface le profil, les critères et le CV de base gardé."""
    with connect() as conn:
        conn.execute("DELETE FROM user_state WHERE user_id = ? AND key IN ('profile', 'criteria', 'cv_base')", (user,))


def save_cv_text(text: str, user: str = LOCAL) -> None:
    """Texte du CV de base, gardé seulement si la personne le demande (pour l'adapter aux offres)."""
    _put(user, "cv_base", text)


def load_cv_text(user: str = LOCAL) -> str | None:
    return _get(user, "cv_base")


def forget_cv_text(user: str = LOCAL) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM user_state WHERE user_id = ? AND key = 'cv_base'", (user,))


def load_prefs(user: str = LOCAL) -> dict:
    raw = _get(user, "preferences")
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def save_prefs(prefs: dict, user: str = LOCAL) -> None:
    _put(user, "preferences", json.dumps(prefs))


# --- Offres suivies ---------------------------------------------------------

def _favorite(row: sqlite3.Row) -> dict:
    return {
        "offer": json.loads(row["offer"]),
        "score": row["score"],
        "status": row["status"],
        "note": row["note"],
        "letter": row["letter"],
        "adaptation": json.loads(row["adaptation"]) if row["adaptation"] else None,
        "added_at": row["added_at"],
        "updated_at": row["updated_at"],
    }


def add_favorite(offer: JobOffer, score: int | None = None, user: str = LOCAL) -> dict:
    now = _now()
    with connect() as conn:
        conn.execute(
            """INSERT INTO user_favorites (user_id, source, offer_id, offer, score, added_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (user_id, source, offer_id) DO UPDATE SET offer = excluded.offer""",
            (user, offer.source, offer.id, offer.model_dump_json(), score, now, now),
        )
    return get_favorite(offer.source, offer.id, user)


def get_favorite(source: str, offer_id: str, user: str = LOCAL) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM user_favorites WHERE user_id = ? AND source = ? AND offer_id = ?",
            (user, source, offer_id),
        ).fetchone()
    return _favorite(row) if row else None


def list_favorites(user: str = LOCAL) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM user_favorites WHERE user_id = ? ORDER BY updated_at DESC", (user,)
        ).fetchall()
    return [_favorite(r) for r in rows]


def update_favorite(
    source: str, offer_id: str, status: Status | None, note: str | None, user: str = LOCAL,
    letter: str | None = None, adaptation: dict | None = None,
) -> dict | None:
    where = "WHERE user_id = ? AND source = ? AND offer_id = ?"
    with connect() as conn:
        if status is not None:
            conn.execute(f"UPDATE user_favorites SET status = ?, updated_at = ? {where}",
                         (status.value, _now(), user, source, offer_id))
        if note is not None:
            conn.execute(f"UPDATE user_favorites SET note = ?, updated_at = ? {where}",
                         (note, _now(), user, source, offer_id))
        if letter is not None:
            conn.execute(f"UPDATE user_favorites SET letter = ?, updated_at = ? {where}",
                         (letter, _now(), user, source, offer_id))
        if adaptation is not None:
            conn.execute(f"UPDATE user_favorites SET adaptation = ?, updated_at = ? {where}",
                         (json.dumps(adaptation, ensure_ascii=False), _now(), user, source, offer_id))
    return get_favorite(source, offer_id, user)


def remove_favorite(source: str, offer_id: str, user: str = LOCAL) -> bool:
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM user_favorites WHERE user_id = ? AND source = ? AND offer_id = ?",
            (user, source, offer_id),
        )
    return cur.rowcount > 0


# --- Sauvegarde et restauration (changer d'ordinateur) -------------------------

def export_all(user: str = LOCAL) -> dict:
    profile, criteria = load_profile(user), load_criteria(user)
    return {
        "format": "recherche-emploi/1",
        "exported_at": _now(),
        "profile": profile.model_dump() if profile else None,
        "criteria": criteria.model_dump() if criteria else None,
        "favorites": list_favorites(user),
        "cv_base": load_cv_text(user),
    }


def import_all(data: dict, user: str = LOCAL) -> int:
    """Restaure une sauvegarde. Les offres déjà présentes sont mises à jour. Renvoie le nombre d'offres."""
    if data.get("format") != "recherche-emploi/1":
        raise ValueError("Ce fichier n'est pas une sauvegarde de l'application.")
    profile = Profile.model_validate(data["profile"]) if data.get("profile") else None
    criteria = Criteria.model_validate(data["criteria"]) if data.get("criteria") else None
    favorites = [
        (JobOffer.model_validate(f["offer"]), f.get("score"), Status(f.get("status", "a_postuler")),
         str(f.get("note", ""))[:5000], str(f.get("letter", ""))[:20000],
         f["adaptation"] if isinstance(f.get("adaptation"), dict) else None)
        for f in data.get("favorites", [])
    ]
    cv_base = data.get("cv_base")
    if isinstance(cv_base, str) and cv_base.strip() and not settings.hosted():
        save_cv_text(cv_base[:100000], user)
    if profile:
        save_profile(profile, user)
    if criteria:
        save_criteria(criteria, user)
    for offer, score, status, note, letter, adaptation in favorites:
        add_favorite(offer, score, user)
        update_favorite(offer.source, offer.id, status, note, user, letter=letter, adaptation=adaptation)
    return len(favorites)
