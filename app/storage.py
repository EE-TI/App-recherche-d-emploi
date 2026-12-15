"""Sauvegarde locale (SQLite) du profil, des critères et des offres suivies."""

import json
import sqlite3
from datetime import datetime, timezone
from enum import Enum

from . import settings
from .models import Criteria, JobOffer, Profile


class Status(str, Enum):
    TO_APPLY = "a_postuler"
    APPLIED = "postule"
    INTERVIEW = "entrevue"
    REJECTED = "refus"
    OFFER = "offre_recue"


SCHEMA = """
CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS favorites (
    source TEXT NOT NULL,
    offer_id TEXT NOT NULL,
    offer TEXT NOT NULL,
    score INTEGER,
    status TEXT NOT NULL DEFAULT 'a_postuler',
    note TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (source, offer_id)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.data_dir() / "donnees.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _put(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute("INSERT OR REPLACE INTO state (key, value) VALUES (?, ?)", (key, value))


def _get(key: str) -> str | None:
    with connect() as conn:
        row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def save_profile(profile: Profile) -> None:
    _put("profile", profile.model_dump_json())


def load_profile() -> Profile | None:
    raw = _get("profile")
    return Profile.model_validate_json(raw) if raw else None


def save_criteria(criteria: Criteria) -> None:
    _put("criteria", criteria.model_dump_json())


def load_criteria() -> Criteria | None:
    raw = _get("criteria")
    return Criteria.model_validate_json(raw) if raw else None


def forget_profile() -> None:
    with connect() as conn:
        conn.execute("DELETE FROM state WHERE key IN ('profile', 'criteria')")


def _favorite(row: sqlite3.Row) -> dict:
    return {
        "offer": json.loads(row["offer"]),
        "score": row["score"],
        "status": row["status"],
        "note": row["note"],
        "added_at": row["added_at"],
        "updated_at": row["updated_at"],
    }


def add_favorite(offer: JobOffer, score: int | None = None) -> dict:
    now = _now()
    with connect() as conn:
        conn.execute(
            """INSERT INTO favorites (source, offer_id, offer, score, added_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT (source, offer_id) DO UPDATE SET offer = excluded.offer""",
            (offer.source, offer.id, offer.model_dump_json(), score, now, now),
        )
    return get_favorite(offer.source, offer.id)


def get_favorite(source: str, offer_id: str) -> dict | None:
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM favorites WHERE source = ? AND offer_id = ?", (source, offer_id)
        ).fetchone()
    return _favorite(row) if row else None


def list_favorites() -> list[dict]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM favorites ORDER BY updated_at DESC").fetchall()
    return [_favorite(r) for r in rows]


def update_favorite(source: str, offer_id: str, status: Status | None, note: str | None) -> dict | None:
    with connect() as conn:
        if status is not None:
            conn.execute(
                "UPDATE favorites SET status = ?, updated_at = ? WHERE source = ? AND offer_id = ?",
                (status.value, _now(), source, offer_id),
            )
        if note is not None:
            conn.execute(
                "UPDATE favorites SET note = ?, updated_at = ? WHERE source = ? AND offer_id = ?",
                (note, _now(), source, offer_id),
            )
    return get_favorite(source, offer_id)


def remove_favorite(source: str, offer_id: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM favorites WHERE source = ? AND offer_id = ?", (source, offer_id))
    return cur.rowcount > 0
