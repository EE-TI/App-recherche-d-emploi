"""Appels à Claude (clé payante facultative, utilisée seulement avec l'accord de la personne)."""

import base64
import os

import anthropic
from pydantic import BaseModel

from . import settings
from .cv_parser import CvContent
from .models import Profile

SYSTEM = (
    "Tu analyses des CV pour une application québécoise de recherche d'emploi. "
    "Extrais un profil structuré. N'inclus jamais le nom, le courriel, le téléphone "
    "ni l'adresse exacte de la personne ; garde seulement la ville ou la région. "
    "Les titres visés doivent inclure le poste le plus récent et 2 à 4 titres équivalents, "
    "en français et en anglais si c'est courant au Québec. Calcule les années d'expérience "
    "à partir des dates des postes."
)


class ExtractionRefused(RuntimeError):
    pass


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=settings.get("ANTHROPIC_API_KEY"))


def _model() -> str:
    return os.environ.get("CLAUDE_MODEL", "claude-opus-5-5")


def _content(cv: CvContent) -> list[dict]:
    if cv.text is not None:
        return [{"type": "text", "text": f"Voici le CV :\n\n{cv.text}"}]
    data = base64.standard_b64encode(cv.binary).decode()
    block_type = "document" if cv.media_type == "application/pdf" else "image"
    return [
        {"type": block_type, "source": {"type": "base64", "media_type": cv.media_type, "data": data}},
        {"type": "text", "text": "Voici le CV."},
    ]


def structured[T: BaseModel](system: str, content: str | list[dict], output: type[T]) -> T:
    response = _client().messages.parse(
        model=_model(),
        max_tokens=16000,
        system=system,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": content}],
        output_format=output,
    )
    if response.stop_reason == "refusal":
        raise ExtractionRefused("Le modèle a refusé de traiter ce document.")
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise ExtractionRefused("L'analyse n'a pas abouti. Réessayez.")
    return response.parsed_output


def text(system: str, user: str) -> str:
    response = _client().messages.create(
        model=_model(),
        max_tokens=16000,
        system=system,
        output_config={"effort": "low"},
        messages=[{"role": "user", "content": user}],
    )
    if response.stop_reason == "refusal":
        raise ExtractionRefused("Le modèle a refusé de traiter cette demande.")
    out = "".join(b.text for b in response.content if b.type == "text").strip()
    if not out:
        raise ExtractionRefused("Aucun texte n'a été produit. Réessayez.")
    return out


def extract_profile(cv: CvContent) -> Profile:
    return structured(SYSTEM, _content(cv), Profile)
