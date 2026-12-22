"""Lanceur de l'application de bureau.

Démarre le serveur local sur un port libre, puis ouvre l'application dans sa
propre fenêtre (pywebview). Si la fenêtre ne peut pas s'ouvrir, l'application
s'ouvre dans le navigateur par défaut.

C'est le point d'entrée utilisé par l'installateur Windows (PyInstaller).
"""

import logging
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from app import journal
from app.main import app

TITLE = "Recherche d'emploi"


def _redirect_output() -> None:
    """Journal de diagnostic dans le dossier de données (sans donnée personnelle, voir app/journal.py).
    Sans console (application fenêtrée), la sortie brute est jetée : seul le journal filtré est écrit."""
    if sys.stdout is None or sys.stderr is None:
        sink = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = sys.stdout or sink
        sys.stderr = sys.stderr or sink
    journal.setup()

    def log_crash(kind, exc, tb):
        exc.__traceback__ = tb
        journal.error_reference(exc, "démarrage ou fenêtre")

    sys.excepthook = log_crash


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(port: int) -> uvicorn.Server:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_config=None))
    threading.Thread(target=server.run, daemon=True).start()
    url = f"http://127.0.0.1:{port}/api/status"
    for _ in range(100):
        try:
            urllib.request.urlopen(url, timeout=1)
            return server
        except OSError:
            time.sleep(0.1)
    raise RuntimeError("Le serveur local n'a pas démarré.")


def self_check(port: int) -> None:
    """Vérification après construction : les pages principales répondent."""
    for path in ("/", "/static/app.js", "/static/style.css", "/api/status", "/api/settings", "/api/favorites",
                 "/api/ia", "/api/cv-base", "/api/journal/transmettre"):
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
            if r.status != 200:
                raise RuntimeError(f"{path} : {r.status}")
    # Modules chargés à la demande : lecture d'offre (anyio) et document Word (gabarits python-docx).
    import asyncio

    from app import docx_export, offer_import

    try:
        asyncio.run(offer_import.fetch_page("http://127.0.0.1/"))
        raise RuntimeError("Adresse privée acceptée")
    except offer_import.OfferImportError as exc:
        if "réseau privé" not in str(exc):
            raise RuntimeError(f"Protection réseau : {exc}") from exc
    if not docx_export.cv_document("PROFIL\n- essai").startswith(b"PK"):
        raise RuntimeError("Document Word invalide")


def main() -> None:
    _redirect_output()
    port = free_port()
    server = start_server(port)
    if "--verifier" in sys.argv:
        self_check(port)
        logging.info("Vérification réussie.")
        server.should_exit = True
        return
    url = f"http://127.0.0.1:{port}/"
    try:
        import webview

        # Exportation Excel et sauvegardes ; liens des offres dans le navigateur habituel.
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
        webview.create_window(TITLE, url, width=1000, height=800, min_size=(640, 480))
        webview.start()
    except Exception:  # pas de fenêtre possible : navigateur par défaut
        logging.warning("Fenêtre indisponible, ouverture dans le navigateur : %s", journal.safe_trace(sys.exc_info()[1]))
        webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    server.should_exit = True


if __name__ == "__main__":
    main()
