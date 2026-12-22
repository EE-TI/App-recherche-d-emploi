"""Clés d'API et dossier de données de l'utilisateur.

Les clés sont rangées dans le coffre d'identifiants du système (Gestionnaire
d'identifiants sous Windows, Trousseau sous macOS). Une variable d'environnement
du même nom, par exemple venant d'un fichier .env, a priorité : c'est pratique
pour le développement.
"""

import os
import re
import sys
from pathlib import Path

import keyring
from keyring.errors import KeyringError

SERVICE = "recherche-emploi"
KEYS = ("ANTHROPIC_API_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY")


def get(name: str) -> str:
    value = os.environ.get(name)
    if value:
        return value
    try:
        return keyring.get_password(SERVICE, name) or ""
    except KeyringError:
        return ""


def set(name: str, value: str) -> None:
    if name not in KEYS:
        raise ValueError(f"Paramètre inconnu : {name}")
    value = value.strip()
    if value:
        keyring.set_password(SERVICE, name, value)
    else:
        try:
            keyring.delete_password(SERVICE, name)
        except KeyringError:
            pass


def hosted() -> bool:
    """Mode « en ligne » : plusieurs personnes, comptes, clés fournies par le serveur."""
    return os.environ.get("RECHERCHE_EMPLOI_MODE", "").strip().lower() == "en_ligne"


def invitation_code() -> str:
    """Code demandé à l'inscription en mode en ligne (vide : inscription libre)."""
    return os.environ.get("RECHERCHE_EMPLOI_CODE_INVITATION", "").strip()


def daily_cv_limit() -> int:
    """Nombre d'analyses de CV par personne et par jour en mode en ligne (coût de l'API Claude)."""
    try:
        return int(os.environ.get("RECHERCHE_EMPLOI_LIMITE_CV", "10"))
    except ValueError:
        return 10


SUPPORT_FILE = Path(__file__).parent / "support.txt"


def support_email() -> str:
    """Adresse qui reçoit les journaux (« Transmettre Log »). Fixée à la construction du programme
    (fichier app/support.txt écrit par GitHub Actions) ou par RECHERCHE_EMPLOI_SUPPORT.
    Jamais dans le dépôt public. Vide : le courriel s'ouvre sans destinataire."""
    value = os.environ.get("RECHERCHE_EMPLOI_SUPPORT", "").strip()
    if not value and SUPPORT_FILE.is_file():
        value = SUPPORT_FILE.read_text(encoding="utf-8").strip()
    return value if re.fullmatch(r"[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[A-Za-z]{2,}", value) else ""


def status() -> dict[str, bool]:
    return {name: bool(get(name)) for name in KEYS}


def portable_dir() -> Path | None:
    """Version portable : un dossier « donnees » à côté du programme garde tout sur place
    (clé USB, dossier partagé). Sinon, les données vont dans le profil de l'utilisateur."""
    if not getattr(sys, "frozen", False):
        return None
    folder = Path(sys.executable).resolve().parent / "donnees"
    return folder if folder.is_dir() else None


def data_dir() -> Path:
    """Dossier où sont gardés le profil et le suivi des offres."""
    override = os.environ.get("RECHERCHE_EMPLOI_DATA")
    portable = portable_dir()
    if override:
        path = Path(override)
    elif portable:
        path = portable
    elif sys.platform == "win32":
        path = Path(os.environ.get("APPDATA", Path.home())) / "RechercheEmploi"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "RechercheEmploi"
    else:
        path = Path.home() / ".local" / "share" / "recherche-emploi"
    path.mkdir(parents=True, exist_ok=True)
    return path
