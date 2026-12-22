"""Source d'offres Adzuna (API officielle, couverture canadienne).

Documentation : https://developer.adzuna.com/
"""

import asyncio

import httpx

from .. import settings

from ..models import Criteria, JobOffer, Schedule

API_URL = "https://api.adzuna.com/v1/api/jobs/ca/search/{page}"

_SCHEDULES = {"full_time": Schedule.FULL_TIME, "part_time": Schedule.PART_TIME}


def is_configured() -> bool:
    return bool(settings.get("ADZUNA_APP_ID") and settings.get("ADZUNA_APP_KEY"))


def build_params(criteria: Criteria, title: str) -> dict:
    params = {
        "app_id": settings.get("ADZUNA_APP_ID"),
        "app_key": settings.get("ADZUNA_APP_KEY"),
        "what": title,
        "results_per_page": 50,
        "content-type": "application/json",
    }
    if criteria.region:
        params["where"] = criteria.region
        params["distance"] = criteria.radius_km
    if criteria.min_salary:
        params["salary_min"] = criteria.min_salary
    if criteria.schedules == [Schedule.FULL_TIME]:
        params["full_time"] = 1
    elif criteria.schedules == [Schedule.PART_TIME]:
        params["part_time"] = 1
    return params


def to_offer(item: dict) -> JobOffer:
    return JobOffer(
        source="adzuna",
        id=str(item["id"]),
        title=item.get("title", ""),
        company=(item.get("company") or {}).get("display_name"),
        location=(item.get("location") or {}).get("display_name"),
        description=item.get("description", ""),
        url=item["redirect_url"],
        salary_min=int(item["salary_min"]) if item.get("salary_min") else None,
        salary_max=int(item["salary_max"]) if item.get("salary_max") else None,
        schedule=_SCHEDULES.get(item.get("contract_time")),
        posted_at=item.get("created"),
    )


async def _one(criteria: Criteria, title: str, client: httpx.AsyncClient) -> list[dict]:
    resp = await client.get(API_URL.format(page=1), params=build_params(criteria, title))
    resp.raise_for_status()
    return resp.json().get("results", [])


async def search(criteria: Criteria, client: httpx.AsyncClient) -> list[JobOffer]:
    """Une requête par titre visé (4 au plus), lancées en même temps."""
    batches = await asyncio.gather(*(_one(criteria, t, client) for t in criteria.titles[:4]))
    offers: dict[str, JobOffer] = {}
    for items in batches:
        for item in items:
            try:
                offer = to_offer(item)
            except (KeyError, ValueError):
                continue  # offre incomplète ou lien invalide : ignorée
            offers.setdefault(offer.id, offer)
    return list(offers.values())
