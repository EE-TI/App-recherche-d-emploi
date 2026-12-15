import pytest
from fastapi.testclient import TestClient

from app import main, settings, storage
from app.models import Criteria, JobOffer, Profile

OFFER = {"source": "adzuna", "id": "42", "title": "Chargé de projet TI", "url": "https://ex.com/42"}


@pytest.fixture
def client():
    return TestClient(main.app)


def test_settings_saved_in_keyring_never_returned(client, isolated):
    assert client.get("/api/settings").json() == {
        "ANTHROPIC_API_KEY": False, "ADZUNA_APP_ID": False, "ADZUNA_APP_KEY": False,
    }
    resp = client.put("/api/settings", json={"ANTHROPIC_API_KEY": " sk-test ", "ADZUNA_APP_ID": "id"})
    assert resp.json() == {"ANTHROPIC_API_KEY": True, "ADZUNA_APP_ID": True, "ADZUNA_APP_KEY": False}
    assert "sk-test" not in resp.text
    assert isolated.store[(settings.SERVICE, "ANTHROPIC_API_KEY")] == "sk-test"
    st = client.get("/api/status").json()
    assert (st["claude"], st["adzuna"], st["en_ligne"]) == (True, False, False)

    client.put("/api/settings", json={"ADZUNA_APP_ID": ""})
    assert settings.get("ADZUNA_APP_ID") == ""


def test_env_var_wins_over_keyring(monkeypatch):
    settings.set("ADZUNA_APP_KEY", "coffre")
    monkeypatch.setenv("ADZUNA_APP_KEY", "env")
    assert settings.get("ADZUNA_APP_KEY") == "env"


def test_unknown_setting_rejected():
    with pytest.raises(ValueError):
        settings.set("AUTRE", "x")


def test_profile_and_criteria_persist(client, tmp_path):
    profile = Profile(target_titles=["Analyste"], years_experience=3, region="Québec",
                      skills=["SQL"], languages=["français"], experiences=[])
    storage.save_profile(profile)
    storage.save_criteria(Criteria(titles=["Analyste"], min_salary=70000))
    assert (tmp_path / "donnees.db").exists()
    body = client.get("/api/profile").json()
    assert body["profile"]["region"] == "Québec"
    assert body["criteria"]["min_salary"] == 70000
    client.delete("/api/profile")
    assert client.get("/api/profile").json() == {"profile": None, "criteria": None}


def test_favorites_lifecycle(client):
    assert client.get("/api/favorites").json() == []
    fav = client.post("/api/favorites", json={"offer": OFFER, "score": 80}).json()
    assert fav["status"] == "a_postuler" and fav["score"] == 80
    client.post("/api/favorites", json={"offer": OFFER})  # pas de doublon
    assert len(client.get("/api/favorites").json()) == 1

    fav = client.patch("/api/favorites/adzuna/42", json={"status": "entrevue", "note": "Mardi 10 h"}).json()
    assert fav["status"] == "entrevue" and fav["note"] == "Mardi 10 h"
    assert client.patch("/api/favorites/adzuna/42", json={"status": "inconnu"}).status_code == 422

    assert client.delete("/api/favorites/adzuna/42").json() == {"ok": True}
    assert client.delete("/api/favorites/adzuna/42").status_code == 404
    assert client.patch("/api/favorites/adzuna/42", json={"note": "x"}).status_code == 404


def test_search_saves_criteria(client, monkeypatch):
    settings.set("ADZUNA_APP_ID", "id")
    settings.set("ADZUNA_APP_KEY", "key")

    async def fake_search(criteria, http):
        return [JobOffer(**OFFER)]

    monkeypatch.setattr(main.adzuna, "search", fake_search)
    resp = client.post("/api/search", json={"titles": ["Chargé de projet TI"], "region": "Laval"})
    assert resp.status_code == 200
    assert storage.load_criteria().region == "Laval"


def test_settings_without_vault_gives_clear_error(client, monkeypatch):
    import keyring
    from keyring.backends.fail import Keyring as FailKeyring

    monkeypatch.setattr(keyring.core, "_keyring_backend", FailKeyring())
    r = client.put("/api/settings", json={"ANTHROPIC_API_KEY": "sk-ant-test"})
    assert r.status_code == 503
    assert "coffre-fort" in r.json()["detail"]
