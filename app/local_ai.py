"""IA gratuite qui tourne sur l'ordinateur de la personne, avec Ollama (facultatif).

Ollama (licence MIT) s'installe sans droits d'administrateur et fait tourner des modèles
ouverts. Rien ne quitte l'ordinateur : l'application parle à Ollama sur 127.0.0.1
seulement, sans passer par un mandataire (proxy).
"""

import json
import os

import httpx
from pydantic import BaseModel, ValidationError

# Modèles conseillés, du plus capable au plus léger. Tous ont une licence qui permet cet usage.
RECOMMENDED = ("qwen2.5:7b", "mistral", "llama3.1:8b", "gemma3:4b", "llama3.2:3b", "qwen2.5:3b")
GENERATION_TIMEOUT = 900  # un ordinateur modeste peut prendre plusieurs minutes


class LocalAIError(RuntimeError):
    pass


def base_url() -> str:
    url = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    host = httpx.URL(url).host
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise LocalAIError("L'IA locale doit tourner sur cet ordinateur.")
    return url


def models(timeout: float = 0.6) -> list[str]:
    """Modèles installés dans Ollama, ou liste vide si Ollama n'est pas lancé."""
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            resp = client.get(f"{base_url()}/api/tags")
            resp.raise_for_status()
            names = [m.get("name", "") for m in resp.json().get("models", [])]
    except (httpx.HTTPError, ValueError, LocalAIError):
        return []
    return sorted((n for n in names if n), key=_rank)


def _rank(name: str) -> tuple[int, str]:
    short = name.removesuffix(":latest")
    return (RECOMMENDED.index(short) if short in RECOMMENDED else len(RECOMMENDED), name)


def choose(preferred: str | None) -> str:
    installed = models()
    if not installed:
        raise LocalAIError("L'IA locale (Ollama) n'est pas lancée ou n'a aucun modèle installé.")
    if preferred and preferred in installed:
        return preferred
    return installed[0]


def _chat(model: str, system: str, user: str, schema: dict | None) -> str:
    body = {
        "model": model,
        "stream": False,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "options": {"temperature": 0.2, "num_ctx": 8192},
    }
    if schema is not None:
        body["format"] = schema
    try:
        with httpx.Client(timeout=GENERATION_TIMEOUT, trust_env=False) as client:
            resp = client.post(f"{base_url()}/api/chat", json=body)
            resp.raise_for_status()
            return resp.json()["message"]["content"]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise LocalAIError("L'IA locale n'a pas répondu. Vérifiez qu'Ollama est lancé.") from exc


def structured[T: BaseModel](model: str, system: str, user: str, output: type[T]) -> T:
    raw = _chat(model, system, user, output.model_json_schema())
    try:
        return output.model_validate(json.loads(raw))
    except (ValueError, ValidationError) as exc:
        raise LocalAIError("La réponse de l'IA locale est incomplète. Réessayez ou choisissez un modèle plus grand.") from exc


def text(model: str, system: str, user: str) -> str:
    out = _chat(model, system, user, None).strip()
    if not out:
        raise LocalAIError("L'IA locale n'a rien produit. Réessayez.")
    return out
