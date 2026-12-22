"""Liens de recherche prêts à ouvrir sur les principaux sites d'emploi.

Aucune clé ni collecte automatique : l'application construit seulement l'adresse
de recherche, et c'est la personne qui ouvre la page dans son navigateur.
"""

from urllib.parse import urlencode

from .models import Criteria

SITES = (
    ("Guichet-Emplois (gouvernement du Canada)", "https://www.guichetemplois.gc.ca/jobsearch/rechercheemplois",
     lambda what, where: {"searchstring": what, "locationstring": where}),
    ("Indeed Canada", "https://ca.indeed.com/jobs", lambda what, where: {"q": what, "l": where}),
    ("LinkedIn", "https://www.linkedin.com/jobs/search/", lambda what, where: {"keywords": what, "location": where}),
)


def build(criteria: Criteria) -> list[dict]:
    where = criteria.region or "Québec"
    links = []
    for title in criteria.titles[:4]:
        for name, base, params in SITES:
            query = {k: v for k, v in params(title, where).items() if v}
            links.append({"site": name, "title": title, "url": f"{base}?{urlencode(query)}"})
    return links
