import httpx
import pytest
from fastapi.testclient import TestClient

from app import ai, main
from app.models import Profile
from app.sources import adzuna

PROFILE = Profile(
    target_titles=["Chargé de projet TI"], years_experience=8, region="Montréal",
    skills=["Agile", "Jira"], languages=["français"], experiences=[],
)
ADZUNA_RESULTS = {"results": [
    {"id": 1, "title": "Chargé de projet TI", "redirect_url": "https://ex.com/1",
     "description": "Projets agile avec Jira", "salary_min": 90000, "contract_time": "full_time"},
    {"id": 2, "title": "Commis", "redirect_url": "https://ex.com/2", "description": "Classement"},
]}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    return TestClient(main.app)


def use_claude(client):
    r = client.put("/api/ia", json={"moteur": "claude", "consentement": True})
    assert r.status_code == 200 and r.json()["actuel"]["ia"] == "claude"


def test_claude_key_alone_sends_nothing(client, monkeypatch):
    """Une clé enregistrée ne suffit pas : sans accord explicite, rien n'est envoyé à Claude."""
    monkeypatch.setattr(ai, "extract_profile", lambda cv: pytest.fail("Claude ne doit pas être appelé"))
    resp = client.post("/api/cv", files={"file": ("cv.txt", "Analyste de données\nSQL".encode())})
    assert resp.status_code == 200 and resp.json()["methode"] == "aucune"
    assert client.put("/api/ia", json={"moteur": "claude"}).status_code == 409


def test_cv_upload_returns_criteria(client, monkeypatch):
    use_claude(client)
    seen = {}
    monkeypatch.setattr(ai, "extract_profile", lambda cv: seen.setdefault("cv", cv) and PROFILE)
    resp = client.post("/api/cv", files={"file": ("cv.txt", "Chargé de projet TI, Agile".encode())})
    assert resp.status_code == 200
    assert resp.json()["criteria"]["titles"] == ["Chargé de projet TI"]
    assert "Agile" in seen["cv"].text


def test_cv_upload_without_claude_key_uses_local_analysis(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setattr(ai, "extract_profile", lambda cv: pytest.fail("Claude ne doit pas être appelé"))
    cv = "Chargée de projet TI | Banque | 2018 - présent\nAgile, SQL, Power BI\nMontréal\nFrançais, anglais"
    resp = client.post("/api/cv", files={"file": ("cv.txt", cv.encode())})
    assert resp.status_code == 200
    body = resp.json()
    assert body["methode"] == "aucune"
    assert body["criteria"]["titles"] == ["Chargée de projet TI"]
    assert {"Agile", "SQL", "Power BI"} <= set(body["criteria"]["skills"])
    assert body["criteria"]["region"] == "Montréal"


def test_image_cv_without_claude_key_explains(client, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    resp = client.post("/api/cv", files={"file": ("cv.png", b"\x89PNG")})
    assert resp.status_code == 422 and "image" in resp.json()["detail"]


def test_claude_failure_falls_back_to_local(client, monkeypatch):
    import anthropic

    def boom(cv):
        raise anthropic.APIConnectionError(request=httpx.Request("POST", "https://api.anthropic.com"))

    monkeypatch.setattr(ai, "extract_profile", boom)
    use_claude(client)
    resp = client.post("/api/cv", files={"file": ("cv.txt", "Analyste de données\nSQL".encode())})
    assert resp.status_code == 200
    assert resp.json()["methode"] == "aucune" and "sans IA" in resp.json()["avertissement"]


def test_search_without_adzuna_gives_links(client, monkeypatch):
    monkeypatch.delenv("ADZUNA_APP_KEY")
    resp = client.post("/api/search", json={"titles": ["Analyste"], "region": "Laval"})
    body = resp.json()
    assert resp.status_code == 200 and body["adzuna"] is False and body["offres"] == []
    assert any("indeed" in l["url"] and "Analyste" in l["url"] for l in body["liens"])
    assert all(l["url"].startswith("https://") for l in body["liens"])


def test_search_ranks_adzuna_results(client, monkeypatch):
    def handler(request):
        assert request.url.params["what"] == "Chargé de projet TI"
        return httpx.Response(200, json=ADZUNA_RESULTS)

    real = httpx.AsyncClient
    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
    resp = client.post("/api/search", json={"titles": ["Chargé de projet TI"], "skills": ["Agile", "Jira"]})
    assert resp.status_code == 200
    body = resp.json()["offres"]
    assert [m["offer"]["id"] for m in body] == ["1", "2"]
    assert body[0]["score"] > body[1]["score"]
    assert resp.json()["liens"]


def test_search_reports_bad_adzuna_keys(client, monkeypatch):
    real = httpx.AsyncClient
    transport = httpx.MockTransport(lambda r: httpx.Response(401))
    monkeypatch.setattr(main.httpx, "AsyncClient", lambda **kw: real(transport=transport))
    resp = client.post("/api/search", json={"titles": ["x"]})
    assert resp.status_code == 502 and "Adzuna" in resp.json()["detail"]


def test_status(client, monkeypatch):
    monkeypatch.delenv("ADZUNA_APP_KEY")
    st = client.get("/api/status").json()
    assert (st["claude"], st["adzuna"], st["en_ligne"]) == (True, False, False)
    assert adzuna.is_configured() is False
