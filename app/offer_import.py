"""Remplir une offre à partir de son adresse web ou du texte de l'annonce.

Sécurité : l'application va chercher une adresse fournie par la personne. Pour qu'on ne
puisse pas s'en servir pour atteindre le réseau interne (routeur, imprimante, service
infonuagique…), chaque connexion est vérifiée au moment même où elle s'ouvre : seules
les adresses publiques d'Internet, sur les ports web 80 et 443, sont acceptées, y compris
après une redirection. Les mandataires (proxy) du système ne sont pas utilisés, sinon
cette vérification serait contournée. Seule l'adresse de l'offre est contactée : aucune
donnée de la personne n'est envoyée.

Indeed, LinkedIn et Glassdoor interdisent la lecture automatique : on ne les lit pas, la
personne colle plutôt le texte de l'annonce.
"""

import ipaddress
import json
import re
import socket
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import anyio
import httpcore
import httpx

from . import local_profile
from .models import Schedule, WorkMode

MAX_PAGE_BYTES = 3 * 1024 * 1024
MAX_REDIRECTS = 5
ALLOWED_PORTS = {80, 443}
BLOCKED_SITES = ("indeed.", "linkedin.com", "glassdoor.")
USER_AGENT = "Mozilla/5.0 (compatible; RechercheEmploi/4.1)"
PASTE_HINT = ("Copiez le texte de l'annonce dans la case Description, "
              "puis cliquez sur « Remplir à partir du texte ».")


class OfferImportError(ValueError):
    """Message destiné à la personne, en français."""


# --- Connexions sûres -----------------------------------------------------------

class BlockedAddress(httpcore.ConnectError):
    pass


def is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip.split("%")[0])
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


class PublicOnlyBackend(httpcore.AnyIOBackend):
    """Résout le nom, refuse toute adresse non publique, puis se connecte à l'adresse vérifiée
    (empêche aussi le « DNS rebinding » : le nom n'est pas résolu une deuxième fois)."""

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        if port not in ALLOWED_PORTS:
            raise BlockedAddress(f"port {port} refusé")
        with anyio.fail_after(timeout or 10):
            infos = await anyio.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = [info[4][0] for info in infos]
        if not addresses or not all(is_public(a) for a in addresses):
            raise BlockedAddress(f"{host} n'est pas une adresse publique")
        return await super().connect_tcp(addresses[0], port, timeout, local_address, socket_options)


def _client() -> httpx.AsyncClient:
    transport = httpx.AsyncHTTPTransport(trust_env=False)
    # Remplace la couche réseau par la version vérifiée ci-dessus (testé dans test_offres_import).
    transport._pool = httpcore.AsyncConnectionPool(
        ssl_context=httpx.create_ssl_context(), network_backend=PublicOnlyBackend(), max_connections=4,
    )
    return httpx.AsyncClient(
        transport=transport, trust_env=False, follow_redirects=False, timeout=httpx.Timeout(10, connect=5),
        headers={"User-Agent": USER_AGENT, "Accept-Language": "fr-CA,fr;q=0.9,en;q=0.5"},
    )


def _blocked(exc: BaseException | None) -> bool:
    while exc is not None:
        if isinstance(exc, BlockedAddress):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def check_url(url: str) -> str:
    url = url.strip()
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise OfferImportError("L'adresse doit commencer par http:// ou https://")
    if parts.username or parts.password:
        raise OfferImportError("Cette adresse n'est pas acceptée.")
    host = parts.hostname.lower()
    if any(site in host for site in BLOCKED_SITES):
        raise OfferImportError(f"Ce site interdit la lecture automatique de ses offres. {PASTE_HINT}")
    return url


async def fetch_page(url: str) -> tuple[str, str]:
    """Renvoie (adresse finale, HTML). Suit au plus 5 redirections, chacune revérifiée."""
    url = check_url(url)
    try:
        async with _client() as client:
            for _ in range(MAX_REDIRECTS + 1):
                async with client.stream("GET", url) as resp:
                    if resp.is_redirect:
                        url = check_url(urljoin(url, resp.headers.get("location", "")))
                        continue
                    if resp.status_code in (401, 403, 429):
                        raise OfferImportError(f"Ce site refuse la lecture automatique. {PASTE_HINT}")
                    if resp.status_code >= 400:
                        raise OfferImportError(f"La page de l'offre est introuvable (erreur {resp.status_code}). "
                                               "L'offre est peut-être expirée.")
                    kind = resp.headers.get("content-type", "")
                    if "html" not in kind and "text" not in kind:
                        raise OfferImportError(f"Cette adresse ne mène pas à une page web. {PASTE_HINT}")
                    body = bytearray()
                    async for chunk in resp.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_PAGE_BYTES:
                            break
                    return url, bytes(body[:MAX_PAGE_BYTES]).decode(resp.encoding or "utf-8", errors="replace")
    except (httpx.HTTPError, httpcore.ConnectError, OSError, TimeoutError) as exc:
        if _blocked(exc):
            raise OfferImportError("Cette adresse mène vers un réseau privé : elle est refusée par sécurité.") from exc
        raise OfferImportError(f"Impossible d'ouvrir cette page. {PASTE_HINT}") from exc
    raise OfferImportError("Trop de redirections.")


# --- Lecture de la page -----------------------------------------------------------

class _PageReader(HTMLParser):
    """Récupère le titre, les balises meta, les blocs JSON-LD et le texte visible."""

    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "button", "template"}
    BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr", "section", "article", "ul", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.meta, self.jsonld, self.h1 = "", {}, [], ""
        self._text: list[str] = []
        self._skip = 0
        self._ld: list[str] | None = None
        self._in_title = self._in_h1 = False

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content"):
                self.meta.setdefault(key, a["content"])
            return
        if tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._ld = []
        if tag in self.SKIP:
            self._skip += 1
        self._in_title |= tag == "title"
        self._in_h1 |= tag == "h1"
        if tag in self.BLOCK:
            self._text.append("\n")
        if tag == "li":
            self._text.append("- ")

    def handle_endtag(self, tag):
        if tag == "script" and self._ld is not None:
            self.jsonld.append("".join(self._ld))
            self._ld = None
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        if tag == "h1":
            self._in_h1 = False
        if tag in self.BLOCK:
            self._text.append("\n")

    def handle_data(self, data):
        if self._ld is not None:
            self._ld.append(data)
        if self._in_title:
            self.title += data
        if self._in_h1 and not self.h1 and data.strip():
            self.h1 = data.strip()
        if not self._skip and not self._in_title:
            self._text.append(data)

    def text(self) -> str:
        return clean_text("".join(self._text))


def clean_text(text: str) -> str:
    lines = (re.sub(r"[ \t\u00a0\u202f]+", " ", l).strip() for l in text.splitlines())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def html_to_text(fragment: str) -> str:
    if "&lt;" in fragment and "<" not in fragment:  # HTML échappé dans le JSON-LD
        fragment = unescape(fragment)
    reader = _PageReader()
    reader.feed(fragment)
    reader.close()
    return reader.text()


def _job_postings(blocks: list[str]):
    for raw in blocks:
        try:
            data = json.loads(raw.strip())
        except ValueError:
            continue
        stack = [data]
        while stack:
            item = stack.pop()
            if isinstance(item, list):
                stack.extend(item)
            elif isinstance(item, dict):
                kind = item.get("@type")
                if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                    yield item
                elif "@graph" in item:
                    stack.append(item["@graph"])


def _first(value):
    return value[0] if isinstance(value, list) and value else value


def _str(value) -> str | None:
    value = _first(value)
    if isinstance(value, dict):
        value = value.get("name")
    return clean_text(str(value))[:300] or None if value else None


def _location(posting: dict) -> str | None:
    place = _first(posting.get("jobLocation"))
    address = place.get("address") if isinstance(place, dict) else None
    if isinstance(address, str):
        return address.strip()[:300] or None
    if isinstance(address, dict):
        parts = [address.get("addressLocality"), address.get("addressRegion")]
        return ", ".join(str(p) for p in parts if p)[:300] or None
    return None


HOURS_PER_YEAR = 1950  # 37,5 h × 52 semaines


def _salary(posting: dict) -> tuple[int | None, int | None]:
    base = posting.get("baseSalary")
    if not isinstance(base, dict):
        return None, None
    value = base.get("value")
    unit = (value.get("unitText") if isinstance(value, dict) else None) or base.get("unitText") or "YEAR"
    factor = {"YEAR": 1, "HOUR": HOURS_PER_YEAR, "MONTH": 12, "WEEK": 52}.get(str(unit).upper())
    if factor is None:
        return None, None

    def amount(v):
        try:
            return round(float(v) * factor) or None
        except (TypeError, ValueError):
            return None

    if isinstance(value, dict):
        low = amount(value.get("minValue") or value.get("value"))
        high = amount(value.get("maxValue") or value.get("value"))
    else:
        low = high = amount(value)
    return low, high


SCHEDULES = {"FULL_TIME": Schedule.FULL_TIME, "PART_TIME": Schedule.PART_TIME,
             "CONTRACTOR": Schedule.CONTRACT, "TEMPORARY": Schedule.CONTRACT}


def from_posting(posting: dict) -> dict:
    kinds = posting.get("employmentType")
    kinds = kinds if isinstance(kinds, list) else [kinds]
    schedule = next((SCHEDULES[k.upper()] for k in kinds if isinstance(k, str) and k.upper() in SCHEDULES), None)
    remote = "TELECOMMUTE" in str(posting.get("jobLocationType", "")).upper()
    low, high = _salary(posting)
    return {
        "title": _str(posting.get("title")),
        "company": _str(posting.get("hiringOrganization")),
        "location": _location(posting),
        "description": html_to_text(str(posting.get("description") or ""))[:20000],
        "salary_min": low,
        "salary_max": high,
        "schedule": schedule,
        "work_mode": WorkMode.REMOTE if remote else None,
    }


def parse_page(html: str) -> tuple[dict, bool]:
    """Renvoie (champs, structuré). « structuré » : la page décrit l'offre en données standard
    (schema.org JobPosting), comme Guichet-Emplois et la plupart des sites d'emploi et d'employeurs."""
    reader = _PageReader()
    reader.feed(html)
    reader.close()
    posting = next(_job_postings(reader.jsonld), None)
    if posting:
        fields = from_posting(posting)
        if fields["title"]:
            if not fields["description"]:
                fields["description"] = reader.text()[:20000]
            return fields, True
    fields = from_text(reader.text())
    title = reader.meta.get("og:title") or reader.h1 or reader.title
    fields["title"] = clean_text(title)[:300] or fields["title"]
    if not fields["description"]:
        fields["description"] = reader.meta.get("og:description") or reader.meta.get("description") or ""
    return fields, False


# --- Lecture d'un texte collé (sans IA) --------------------------------------------

_LABEL = r"^[ \t]*(?:{})[ \t]*[:\-–][ \t]*(.+)$"
_COMPANY = re.compile(_LABEL.format("employeur|entreprise|organisation|compagnie|company|employer"), re.I | re.M)
_PLACE = re.compile(_LABEL.format("lieu(?: de travail)?|ville|localisation|emplacement|location"), re.I | re.M)
_TITLE = re.compile(_LABEL.format("titre(?: du poste)?|poste|job title|title"), re.I | re.M)
_AMOUNT = r"\d{1,3}(?:[ \u00a0\u202f,.]\d{3})+|\d+(?:[.,]\d{1,2})?"
_SALARY = re.compile(
    rf"({_AMOUNT})\s*(k)?\s*\$?\s*(?:(?:à|-|–|to)\s*({_AMOUNT})\s*(k)?\s*)?\$"
    r"\s*(?:/|par|de l'|l'|an|per|a)?\s*(heure|h\b|hour|an|année|year)?",
    re.I,
)


def _money(text: str) -> float:
    text = re.sub(r"[ \u00a0\u202f]", "", text)
    if re.fullmatch(r"\d{1,3}([,.]\d{3})+", text):
        text = re.sub(r"[,.]", "", text)
    return float(text.replace(",", "."))


def salary_from_text(text: str) -> tuple[int | None, int | None]:
    for m in _SALARY.finditer(text):
        low = _money(m.group(1)) * (1000 if m.group(2) or m.group(4) else 1)
        high = _money(m.group(3)) * (1000 if m.group(4) else 1) if m.group(3) else low
        if (m.group(5) or "").lower() in ("heure", "h", "hour") or high < 200:
            low, high = low * HOURS_PER_YEAR, high * HOURS_PER_YEAR
        if 15000 <= low <= high <= 1_000_000:
            return round(low), round(high)
    return None, None


def detect_schedule(text: str) -> Schedule | None:
    norm = text.lower()
    if re.search(r"temps partiel|part[- ]time", norm):
        return Schedule.PART_TIME
    if re.search(r"contractuel|temporaire|\bcontrat\b|contract\b", norm):
        return Schedule.CONTRACT
    if re.search(r"temps plein|full[- ]time|permanent", norm):
        return Schedule.FULL_TIME
    return None


def detect_mode(text: str) -> WorkMode | None:
    norm = text.lower()
    if re.search(r"hybride|hybrid", norm):
        return WorkMode.HYBRID
    if re.search(r"t[ée]l[ée]travail|remote|à distance", norm):
        return WorkMode.REMOTE
    if re.search(r"présentiel|sur place|on[- ]site", norm):
        return WorkMode.ONSITE
    return None


def from_text(text: str) -> dict:
    """Champs devinés sans IA. La personne vérifie avant d'ajouter l'offre."""
    text = clean_text(text)
    lines = [l for l in text.splitlines() if l.strip()]
    title = (m := _TITLE.search(text)) and m.group(1)
    if not title:
        title = next((l for l in lines[:5] if 3 <= len(l) <= 120), "")
    company = (m := _COMPANY.search(text)) and m.group(1)
    place = ((m := _PLACE.search(text)) and m.group(1)) or local_profile.find_region(text)
    low, high = salary_from_text(text)
    return {
        "title": (title or "").strip()[:300] or None,
        "company": (company or "").strip()[:300] or None,
        "location": (place or "").strip()[:300] or None,
        "description": text[:20000],
        "salary_min": low,
        "salary_max": high,
        "schedule": detect_schedule(text),
        "work_mode": detect_mode(text),
    }
