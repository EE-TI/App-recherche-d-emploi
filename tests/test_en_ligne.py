"""Mode en ligne : comptes, données séparées, clés gérées par le serveur."""

import pytest
from fastapi.testclient import TestClient

from app import main

OFFER = {"source": "adzuna", "id": "42", "title": "Chargé de projet TI", "url": "https://ex.com/42"}
PASSWORD = "un-mot-de-passe-long"


@pytest.fixture(autouse=True)
def en_ligne(monkeypatch):
    monkeypatch.setenv("RECHERCHE_EMPLOI_MODE", "en_ligne")


def new_client() -> TestClient:
    return TestClient(main.app, base_url="https://testserver")


def sign_up(client, email="a@ex.com", **extra):
    body = {"email": email, "password": PASSWORD, "consent": True} | extra
    return client.post("/api/compte/inscription", json=body)


def test_login_required():
    c = new_client()
    assert c.get("/api/favorites").status_code == 401
    assert c.get("/api/status").json()["connecte"] is False


def test_sign_up_rules():
    c = new_client()
    assert sign_up(c, email="pas-un-courriel").status_code == 422
    assert c.post("/api/compte/inscription", json={"email": "a@ex.com", "password": "court", "consent": True}).status_code == 422
    assert sign_up(c, consent=False).status_code == 422
    assert sign_up(c).status_code == 200
    assert sign_up(new_client(), email=" A@EX.com ").status_code == 409


def test_invitation_code(monkeypatch):
    monkeypatch.setenv("RECHERCHE_EMPLOI_CODE_INVITATION", "CCMM2027")
    assert new_client().get("/api/status").json()["code_invitation"] is True
    assert sign_up(new_client(), invitation="mauvais").status_code == 403
    assert sign_up(new_client(), invitation="CCMM2027").status_code == 200


def test_data_is_separated_between_accounts():
    alice, bob = new_client(), new_client()
    sign_up(alice, "alice@ex.com")
    sign_up(bob, "bob@ex.com")
    assert alice.post("/api/favorites", json={"offer": OFFER}).status_code == 200
    assert len(alice.get("/api/favorites").json()) == 1
    assert bob.get("/api/favorites").json() == []
    assert bob.delete("/api/favorites/adzuna/42").status_code == 404
    assert alice.get("/api/status").json()["courriel"] == "alice@ex.com"


def test_login_logout_and_password_check():
    sign_up(new_client(), "c@ex.com")
    c = new_client()
    assert c.post("/api/compte/connexion", json={"email": "c@ex.com", "password": "faux-mot-de-passe"}).status_code == 401
    assert c.post("/api/compte/connexion", json={"email": "C@ex.com", "password": PASSWORD}).status_code == 200
    assert c.get("/api/favorites").status_code == 200
    c.post("/api/compte/deconnexion")
    assert c.get("/api/favorites").status_code == 401


def test_too_many_failures_blocks():
    sign_up(new_client(), "d@ex.com")
    c = new_client()
    for _ in range(5):
        c.post("/api/compte/connexion", json={"email": "d@ex.com", "password": "faux-mot-de-passe"})
    assert c.post("/api/compte/connexion", json={"email": "d@ex.com", "password": PASSWORD}).status_code == 429


def test_delete_account_erases_everything():
    c = new_client()
    sign_up(c, "e@ex.com")
    c.post("/api/favorites", json={"offer": OFFER})
    assert c.delete("/api/compte").status_code == 200
    assert c.get("/api/favorites").status_code == 401
    c2 = new_client()
    assert c2.post("/api/compte/connexion", json={"email": "e@ex.com", "password": PASSWORD}).status_code == 401
    sign_up(c2, "e@ex.com")
    assert c2.get("/api/favorites").json() == []


def test_keys_managed_by_server_only():
    c = new_client()
    sign_up(c)
    assert c.put("/api/settings", json={"ANTHROPIC_API_KEY": "x"}).status_code == 403
    assert c.get("/api/settings").status_code == 403


def test_daily_cv_limit(monkeypatch):
    from app import ai
    from app.models import Profile

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("RECHERCHE_EMPLOI_LIMITE_CV", "1")
    monkeypatch.setattr(ai, "extract_profile", lambda cv: Profile(
        target_titles=["Analyste"], years_experience=3, skills=[], languages=[], experiences=[]))
    c = new_client()
    sign_up(c)
    files = {"file": ("cv.txt", b"CV", "text/plain")}
    assert c.post("/api/cv", files=files).json()["methode"] == "claude"
    second = c.post("/api/cv", files=files).json()  # limite atteinte : version gratuite, sans erreur
    assert second["methode"] == "aucune" and "Limite" in second["avertissement"]


def test_accounts_hidden_on_desktop(monkeypatch):
    monkeypatch.delenv("RECHERCHE_EMPLOI_MODE")
    assert sign_up(new_client()).status_code == 404
