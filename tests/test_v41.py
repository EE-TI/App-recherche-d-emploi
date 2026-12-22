"""v4.1 : offre lue depuis son adresse ou son texte, CV adapté sans rien inventer,
IA locale gratuite, accord avant tout envoi à Claude, journal sans donnée personnelle."""

import asyncio
import io
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from docx import Document
from fastapi.testclient import TestClient

from app import ai, assistant, journal, local_ai, main, offer_import, rules, storage
from app.models import JobOffer, Profile

CV = """Camille Tremblay
camille.tremblay@example.com · 514 555-1234 · Montréal
EXPÉRIENCE
Chargée de projet TI | Banque Exemple | 2016 - présent
- Gestion de projet Agile avec Jira, budget de 2 M$
- Animation d'ateliers avec les utilisateurs
Analyste d'affaires | Assurance Exemple | 2012 - 2016
- Analyse des besoins, SQL, Excel
FORMATION
Baccalauréat en administration
LANGUES
Français, anglais
"""

OFFER = JobOffer(
    source="manuel", id="x1", title="Chargé de projet TI", company="Ville Exemple", location="Laval",
    url="https://emplois.example.com/1",
    description="Nous cherchons une personne en gestion de projet, Agile, Power BI et SQL. "
                "5 ans d'expérience. Bilingue : français et anglais. Baccalauréat requis.",
)

JOBPOSTING_PAGE = """<html><head><title>Offre</title>
<script type="application/ld+json">{"@context":"https://schema.org","@type":"JobPosting",
"title":"Analyste d'affaires","hiringOrganization":{"@type":"Organization","name":"ACME"},
"jobLocation":{"@type":"Place","address":{"addressLocality":"Montréal","addressRegion":"QC"}},
"description":"&lt;p&gt;Analyse des besoins&lt;/p&gt;&lt;ul&gt;&lt;li&gt;SQL&lt;/li&gt;&lt;/ul&gt;",
"employmentType":"FULL_TIME","jobLocationType":"TELECOMMUTE",
"baseSalary":{"@type":"MonetaryAmount","currency":"CAD","value":{"@type":"QuantitativeValue","minValue":30,"maxValue":40,"unitText":"HOUR"}}}
</script></head><body><h1>Analyste</h1></body></html>"""


@pytest.fixture
def client():
    return TestClient(main.app)


def keep_offer(client) -> str:
    client.post("/api/favorites", json={"offer": OFFER.model_dump()})
    return "/api/favorites/manuel/x1"


# --- Lire une offre ------------------------------------------------------------------------

def test_structured_page_is_read():
    fields, structured = offer_import.parse_page(JOBPOSTING_PAGE)
    assert structured
    assert (fields["title"], fields["company"], fields["location"]) == ("Analyste d'affaires", "ACME", "Montréal, QC")
    assert fields["description"] == "Analyse des besoins\n\n- SQL"
    assert (fields["salary_min"], fields["salary_max"]) == (58500, 78000)
    assert fields["schedule"] == "temps_plein" and fields["work_mode"] == "teletravail"


def test_pasted_text_is_read_without_ai():
    fields = offer_import.from_text(
        "Technicienne comptable\nEmployeur : Ville de Laval\nLieu : Laval\n"
        "Salaire : 55 000 $ à 62 000 $ par année. Temps plein, mode hybride."
    )
    assert fields["title"] == "Technicienne comptable" and fields["company"] == "Ville de Laval"
    assert (fields["salary_min"], fields["salary_max"]) == (55000, 62000)
    assert fields["schedule"] == "temps_plein" and fields["work_mode"] == "hybride"
    assert offer_import.salary_from_text("28,50 $ de l'heure") == (55575, 55575)
    assert offer_import.salary_from_text("85k$ - 95k$") == (85000, 95000)


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://localhost/", "http://169.254.169.254/latest/meta-data", "http://[::1]/",
    "http://10.1.2.3/", "http://192.168.0.1/", "http://0.0.0.0/", "http://[::ffff:127.0.0.1]/",
])
def test_private_addresses_are_refused(url):
    with pytest.raises(offer_import.OfferImportError, match="réseau privé"):
        asyncio.run(offer_import.fetch_page(url))


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x.com/a", "https://ca.indeed.com/viewjob?jk=1",
                                 "https://www.linkedin.com/jobs/view/1", "http://user:pw@example.com/"])
def test_bad_or_forbidden_urls(url):
    with pytest.raises(offer_import.OfferImportError):
        asyncio.run(offer_import.fetch_page(url))


class _Site(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/offre":
            body = JOBPOSTING_PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:  # redirections vers un réseau privé ou un site interdit
            target = {"/vers-prive": "http://10.0.0.5/", "/vers-indeed": "https://ca.indeed.com/x"}[self.path]
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def site(monkeypatch):
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # On fait passer ce serveur local pour un site public ; tout le reste reste vérifié.
    monkeypatch.setattr(offer_import, "ALLOWED_PORTS", {port})
    monkeypatch.setattr(offer_import, "is_public", lambda ip: ip == "127.0.0.1")
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def test_fetch_checks_every_redirect(site):
    url, html = asyncio.run(offer_import.fetch_page(f"{site}/offre"))
    assert "JobPosting" in html
    with pytest.raises(offer_import.OfferImportError, match="réseau privé"):
        asyncio.run(offer_import.fetch_page(f"{site}/vers-prive"))
    with pytest.raises(offer_import.OfferImportError, match="interdit"):
        asyncio.run(offer_import.fetch_page(f"{site}/vers-indeed"))


def test_analyse_endpoint(client, site):
    r = client.post("/api/offre/analyser", json={"url": f"{site}/offre"})
    assert r.status_code == 200 and r.json()["title"] == "Analyste d'affaires" and r.json()["structuree"]
    r = client.post("/api/offre/analyser", json={"texte": "Commis comptable\nEmployeur : Bob inc."})
    assert r.json()["company"] == "Bob inc." and r.json()["methode"] == "aucune"
    r = client.post("/api/offre/analyser", json={"url": "https://www.linkedin.com/jobs/view/1"})
    assert r.status_code == 422 and "Description" in r.json()["detail"]
    assert client.post("/api/offre/analyser", json={}).status_code == 422


def test_manual_offer_keeps_salary_and_mode(client):
    r = client.post("/api/favorites/manuel", json={
        "title": "Analyste", "url": "https://x.com/1", "salary_min": 60000, "work_mode": "hybride"})
    assert r.json()["offer"]["salary_min"] == 60000 and r.json()["offer"]["work_mode"] == "hybride"


# --- CV adapté ------------------------------------------------------------------------------

def test_free_adaptation_invents_nothing(client):
    path = keep_offer(client)
    assert client.post(f"{path}/cv").status_code == 409  # aucun CV gardé, aucun fichier
    r = client.post(f"{path}/cv", files={"file": ("cv.txt", CV.encode())})
    assert r.status_code == 200
    a = r.json()["adaptation"]
    assert a["methode"] == "aucune"
    covered = {c["exigence"] for c in a["exigences_couvertes"]}
    assert {"Gestion de projet", "Agile", "SQL", "Baccalauréat", "5 ans d'expérience"} <= covered
    assert "Power BI" in a["exigences_absentes"]
    head = a["cv_adapte"].split("\n\n", 1)[0]
    assert "Power BI" not in a["cv_adapte"] and "Agile" in head
    assert a["cv_adapte"].endswith(CV.strip())  # le CV d'origine est intact
    assert any(d["type"] == "ajout" for d in a["differences"])
    assert storage.load_cv_text() is None  # pas gardé sans accord


def test_cv_kept_only_when_asked(client):
    path = keep_offer(client)
    client.post("/api/cv", files={"file": ("cv.txt", CV.encode())}, data={"garder": "true"})
    assert client.get("/api/cv-base").json()["garde"]
    assert client.post(f"{path}/cv").status_code == 200  # utilise le CV gardé
    assert client.get("/api/status").json()["cv_garde"]
    client.delete("/api/cv-base")
    assert storage.load_cv_text() is None


def test_ai_adaptation_is_checked(client, monkeypatch):
    path = keep_offer(client)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    client.put("/api/ia", json={"moteur": "claude", "consentement": True})
    invented = CV.replace("Excel", "Excel, Power BI").replace("2 M$", "5 M$")
    monkeypatch.setattr(ai, "structured", lambda system, content, output: output(
        cv_adapte=invented,
        changements=[{"section": "Expérience", "avant": "Excel", "apres": "Excel, Power BI", "raison": "x"}],
        exigences_absentes=["Permis de conduire"]))
    a = client.post(f"{path}/cv", files={"file": ("cv.txt", CV.encode())}).json()["adaptation"]
    assert a["methode"] == "claude"
    assert any("Power BI" in w for w in a["a_verifier"]) and any("5" in w for w in a["a_verifier"])
    assert "Permis de conduire" in a["exigences_absentes"]
    doc = client.get(f"{path}/cv.docx")
    assert doc.status_code == 200
    text = "\n".join(p.text for p in Document(io.BytesIO(doc.content)).paragraphs)
    assert "Chargée de projet TI" in text


def test_hosted_never_keeps_cv(monkeypatch):
    monkeypatch.setenv("RECHERCHE_EMPLOI_MODE", "en_ligne")
    assert main._keep_cv("texte du CV", True, "u1") is False


# --- Moteurs d'IA ---------------------------------------------------------------------------

def test_local_ai_with_ollama(client, monkeypatch):
    monkeypatch.setattr(local_ai, "models", lambda timeout=0.6: ["qwen2.5:7b"])
    calls = []

    def fake_chat(model, system, user, schema):
        calls.append((model, schema is not None))
        return json.dumps({"title": "Analyste BI", "company": "Exemple", "location": None,
                           "salary_min": None, "salary_max": None, "schedule": None, "work_mode": None})

    monkeypatch.setattr(local_ai, "_chat", fake_chat)
    r = client.put("/api/ia", json={"moteur": "locale"})
    assert r.json()["actuel"]["ia"] == "locale" and r.json()["ollama_modeles"] == ["qwen2.5:7b"]
    r = client.post("/api/offre/analyser", json={"texte": "Nous embauchons un analyste BI chez Exemple."})
    assert r.json()["title"] == "Analyste BI" and r.json()["methode"] == "locale"
    assert calls == [("qwen2.5:7b", True)]


def test_local_ai_missing_falls_back(client, monkeypatch):
    monkeypatch.setattr(local_ai, "models", lambda timeout=0.6: [])
    client.put("/api/ia", json={"moteur": "locale"})
    st = client.get("/api/status").json()
    assert st["ia"] == "aucune" and "Ollama" in st["ia_note"]


def test_local_ai_refuses_remote_url(monkeypatch):
    monkeypatch.setenv("OLLAMA_URL", "http://exemple.com:11434")
    assert local_ai.models() == []


# --- Journal --------------------------------------------------------------------------------

@pytest.fixture
def log_file():
    journal.close()
    journal.setup()
    yield journal.path()
    journal.close()


def test_journal_masks_sensitive_data(log_file):
    logging.getLogger("recherche_emploi").warning(
        "GET https://api.adzuna.com/v1/api/jobs/ca/search/1?app_id=abc&app_key=SECRET1 "
        "clé sk-ant-api03-SECRET2 courriel camille@example.com tél 514 555-1234 C:\\Users\\camille\\x")
    logging.getLogger("httpx").info("HTTP Request: GET https://api.adzuna.com/?app_key=SECRET3")
    text = log_file.read_text(encoding="utf-8")
    for secret in ("SECRET1", "SECRET2", "SECRET3", "camille", "555-1234"):
        assert secret not in text
    assert "[clé masquée]" in text and "[courriel masqué]" in text


def test_unexpected_error_gives_reference_without_data(log_file, monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("contenu du CV : camille.tremblay@example.com")

    monkeypatch.setattr(assistant, "profile_from_cv", broken)
    c = TestClient(main.app, raise_server_exceptions=False)
    r = c.post("/api/cv", files={"file": ("cv.txt", CV.encode())})
    assert r.status_code == 500 and "Transmettre Log" in r.json()["detail"]
    text = log_file.read_text(encoding="utf-8")
    assert r.json()["reference"] in text and "RuntimeError" in text and "POST /api/cv" in text
    assert "camille" not in text and "contenu du CV" not in text


def test_transmit_log(client, log_file, monkeypatch):
    client.get("/api/favorites")
    msg = client.get("/api/journal/transmettre").json()
    assert msg["destinataire"] == "" and "GET /api/favorites 200" in msg["extrait"]
    monkeypatch.setenv("RECHERCHE_EMPLOI_SUPPORT", "aide@example.org")
    assert client.get("/api/journal/transmettre").json()["destinataire"] == "aide@example.org"
    with monkeypatch.context() as m:
        m.setenv("RECHERCHE_EMPLOI_SUPPORT", "pas une adresse?subject=x")
        assert client.get("/api/journal/transmettre").json()["destinataire"] == ""
    assert client.get("/api/journal").headers["content-disposition"].startswith("attachment")
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url) or True)
    monkeypatch.setattr(main.Path, "home", classmethod(lambda cls: log_file.parent))
    sent = client.post("/api/journal/transmettre").json()
    assert sent["courriel_ouvert"] and opened[0].startswith("mailto:aide%40example.org?subject=")
    assert (log_file.parent / sent["fichier"]).read_text(encoding="utf-8").strip()
    monkeypatch.setattr(main.webbrowser, "open", lambda url: (_ for _ in ()).throw(OSError("aucune")))
    assert client.post("/api/journal/transmettre").json()["courriel_ouvert"] is False
    client.delete("/api/journal")
    assert "favorites" not in client.get("/api/journal").text


def test_journal_not_exposed_online(monkeypatch):
    monkeypatch.setenv("RECHERCHE_EMPLOI_MODE", "en_ligne")
    assert TestClient(main.app).get("/api/journal").status_code == 403


def test_backup_carries_adaptation_and_kept_cv(client):
    path = keep_offer(client)
    client.post("/api/cv", files={"file": ("cv.txt", CV.encode())}, data={"garder": "true"})
    client.post(f"{path}/cv")
    data = client.get("/api/sauvegarde").json()
    assert data["cv_base"] and data["favorites"][0]["adaptation"]["cv_adapte"]
    storage.forget_profile()
    client.post("/api/sauvegarde", files={"file": ("s.json", json.dumps(data).encode())})
    assert storage.load_cv_text() and client.get("/api/favorites").json()[0]["adaptation"]


def test_rules_letter_is_neutral_and_honest():
    profile = Profile(target_titles=["Chargée de projet TI"], years_experience=10, region="Montréal",
                      skills=["Agile", "SQL"], languages=["Anglais", "Français"], experiences=[])
    letter = rules.cover_letter(profile, OFFER)
    assert "Chargée de projet TI" in letter and "Agile" in letter and "[Votre nom]" in letter
    assert "Power BI" not in letter
