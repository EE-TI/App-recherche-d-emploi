"""Classement des offres selon les critères.

Première version sans IA : filtres stricts, puis score pondéré. Une étape suivante
fera noter et expliquer les meilleures offres par Claude.
"""

import re
import unicodedata

from .models import Criteria, JobOffer, Match, WorkMode

_REMOTE = re.compile(r"t[ée]l[ée]travail|remote|à distance", re.I)
_HYBRID = re.compile(r"hybride|hybrid", re.I)


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def detect_work_mode(offer: JobOffer) -> WorkMode | None:
    if offer.work_mode:
        return offer.work_mode
    blob = f"{offer.title} {offer.description}"
    if _HYBRID.search(blob):
        return WorkMode.HYBRID
    if _REMOTE.search(blob):
        return WorkMode.REMOTE
    return None


def passes_filters(offer: JobOffer, criteria: Criteria) -> bool:
    if criteria.min_salary and offer.salary_max and offer.salary_max < criteria.min_salary:
        return False
    if criteria.schedules and offer.schedule and offer.schedule not in criteria.schedules:
        return False
    mode = detect_work_mode(offer)
    if criteria.work_modes and mode and mode not in criteria.work_modes:
        return False
    return True


def score_offer(offer: JobOffer, criteria: Criteria) -> Match:
    text = _norm(f"{offer.title} {offer.description}")
    title = _norm(offer.title)

    matched = [s for s in criteria.skills if _norm(s) in text]
    missing = [s for s in criteria.skills if s not in matched]
    skill_ratio = len(matched) / len(criteria.skills) if criteria.skills else 0.5

    title_hit = any(
        all(word in title for word in _norm(t).split()) for t in criteria.titles
    )

    score = 60 * skill_ratio + (30 if title_hit else 0)
    if criteria.min_salary and offer.salary_min and offer.salary_min >= criteria.min_salary:
        score += 10

    reasons = []
    if title_hit:
        reasons.append("Le titre correspond à un poste visé")
    if matched:
        reasons.append(f"{len(matched)} compétence(s) sur {len(criteria.skills)} mentionnée(s)")
    if offer.salary_min:
        reasons.append(f"Salaire à partir de {offer.salary_min:,} $".replace(",", " "))

    return Match(
        offer=offer,
        score=min(100, round(score)),
        matched_skills=matched,
        missing_skills=missing,
        reasons=reasons,
    )


def rank(offers: list[JobOffer], criteria: Criteria) -> list[Match]:
    matches = [score_offer(o, criteria) for o in offers if passes_filters(o, criteria)]
    return sorted(matches, key=lambda m: m.score, reverse=True)
