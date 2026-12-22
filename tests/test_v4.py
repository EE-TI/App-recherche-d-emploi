"""Sécurité, offres ajoutées à la main, lettre, export et sauvegarde."""

import csv
import io
import json

import pytest
from fastapi.testclient import TestClient

from app import ai, main, storage
from app.local_profile import extract
from app.models import JobOffer, Profile

OFFER = {"source": "adzuna", "id": "42", "title": "Chargé de projet TI", "url": "https://ex.com/42"}
PROFILE = Profile(target_titles=["Analyste"], years_experience=3, skills=["SQL"], languages=[], experiences=[])


@pytest.fixture
def client():
    return TestClient(main.app)


def test_security_headers(client):
    r = client.get("/")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    assert client.get("/api/favorites").headers["cache-control"] == "no-store"
    assert client.get("/docs").status_code == 404


def test_foreign_host_rejected_on_desktop(monkeypatch):
    monkeypatch.delenv("RECHERCHE_EMPLOI_HOTES")
    c = TestClient(main.app, base_url="http://evil.example")
    assert c.get("/api/status").status_code == 400
    ok = TestClient(main.app, base_url="http://127.0.0.1:8123")
    assert ok.get("/api/status").status_code == 200


def test_cross_site_writes_rejected(client):
    r = client.post("/api/favorites", json={"offer": OFFER}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    r = client.post("/api/favorites", json={"offer": OFFER}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = client.post("/api/favorites", json={"offer": OFFER}, headers={"Sec-Fetch-Site": "same-origin"})
    assert r.status_code == 200


def test_dangerous_links_refused(client):
    bad = OFFER | {"url": "javascript:alert(1)"}
    assert client.post("/api/favorites", json={"offer": bad}).status_code == 422
    manual = {"title": "Commis", "url": "javascript:alert(1)"}
    assert client.post("/api/favorites/manuel", json=manual).status_code == 422


def test_manual_offer(client):
    r = client.post("/api/favorites/manuel", json={"title": "Commis", "company": "Ville", "url": "https://ex.com/c"})
    assert r.status_code == 200 and r.json()["offer"]["source"] == "manuel"
    assert len(client.get("/api/favorites").json()) == 1


def test_cover_letter(client, monkeypatch):
    client.post("/api/favorites", json={"offer": OFFER})
    free = client.post("/api/favorites/adzuna/42/lettre").json()  # gratuite, sans profil : modèle à compléter
    assert free["methode"] == "aucune" and "Chargé de projet TI" in free["letter"] and "[Votre nom]" in free["letter"]
    storage.save_profile(PROFILE)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    assert client.put("/api/ia", json={"moteur": "claude", "consentement": True}).status_code == 200
    seen = {}
    monkeypatch.setattr(ai, "text", lambda system, user: seen.update(user=user) or "Madame, Monsieur,")
    r = client.post("/api/favorites/adzuna/42/lettre")
    assert r.status_code == 200 and r.json()["letter"] == "Madame, Monsieur," and r.json()["methode"] == "claude"
    assert "Chargé de projet TI" in seen["user"]
    assert client.patch("/api/favorites/adzuna/42", json={"letter": "modifiée"}).json()["letter"] == "modifiée"


def test_csv_export_for_excel(client):
    client.post("/api/favorites", json={"offer": OFFER | {"title": "=HYPERLINK(\"x\")"}})
    r = client.get("/api/export.csv")
    assert r.headers["content-disposition"].startswith("attachment")
    text = r.content.decode("utf-8")
    assert text.startswith("\ufeff")
    rows = list(csv.reader(io.StringIO(text[1:]), delimiter=";"))
    assert rows[0][0] == "Poste" and rows[1][0].startswith("'=")
    assert rows[1][3] == "À postuler"


def test_backup_and_restore(client, tmp_path, monkeypatch):
    storage.save_profile(PROFILE)
    client.post("/api/favorites", json={"offer": OFFER})
    client.patch("/api/favorites/adzuna/42", json={"status": "entrevue", "note": "mardi"})
    backup = client.get("/api/sauvegarde").content

    monkeypatch.setenv("RECHERCHE_EMPLOI_DATA", str(tmp_path / "autre-ordinateur"))
    (tmp_path / "autre-ordinateur").mkdir()
    assert client.get("/api/favorites").json() == []
    r = client.post("/api/sauvegarde", files={"file": ("s.json", backup, "application/json")})
    assert r.json() == {"offres": 1}
    fav = client.get("/api/favorites").json()[0]
    assert (fav["status"], fav["note"]) == ("entrevue", "mardi")
    assert client.get("/api/profile").json()["profile"]["target_titles"] == ["Analyste"]
    bad = client.post("/api/sauvegarde", files={"file": ("s.json", json.dumps({"x": 1}).encode())})
    assert bad.status_code == 422


def test_local_profile_extraction():
    cv = """Marie Tremblay
514-555-1234 · marie@exemple.com
Chargée de projet TI | Banque XYZ | 2019 - aujourd'hui
Gestion de projet Agile, Scrum, Power BI, SQL
Analyste d'affaires, Assurances ABC, 2015 – 2019
Habite à Laval. Langues : français, anglais"""
    p = extract(cv)
    assert p.target_titles[:2] == ["Chargée de projet TI", "Analyste d'affaires"]
    assert p.region == "Laval"
    assert {"Gestion de projet", "Agile", "Scrum", "Power BI", "SQL"} <= set(p.skills)
    assert p.languages == ["Anglais", "Français"]
    assert p.years_experience >= 10
    dumped = p.model_dump_json()
    assert "514" not in dumped and "marie@" not in dumped and "Tremblay" not in dumped


def test_old_database_gets_letter_column(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setenv("RECHERCHE_EMPLOI_DATA", str(tmp_path))
    old = sqlite3.connect(tmp_path / "donnees.db")
    old.executescript("""CREATE TABLE user_favorites (user_id TEXT, source TEXT, offer_id TEXT, offer TEXT,
        score INTEGER, status TEXT DEFAULT 'a_postuler', note TEXT DEFAULT '', added_at TEXT, updated_at TEXT,
        PRIMARY KEY (user_id, source, offer_id));""")
    old.close()
    storage.add_favorite(JobOffer.model_validate(OFFER))
    assert storage.list_favorites()[0]["letter"] == ""
