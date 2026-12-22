"""Analyse du CV sans IA (aucune clé requise).

Moins fine que Claude, mais gratuite et entièrement locale : rien ne quitte
l'ordinateur. Repère les titres de poste, les années d'expérience, la région,
les compétences et les langues à partir de listes connues. La personne ajuste
ensuite ses critères.
"""

import re
from datetime import date

from .matching import _norm
from .models import Profile

# Mots qui signalent un titre de poste (français et anglais).
TITLE_WORDS = (
    "adjoint", "adjointe", "administrateur", "administratrice", "agent", "agente", "analyste",
    "architecte", "assistant", "assistante", "attaché", "attachée", "avocat", "avocate", "caissier",
    "caissière", "chargé", "chargée", "chef", "commis", "comptable", "concepteur", "conceptrice",
    "conseiller", "conseillère", "consultant", "consultante", "contrôleur", "contrôleuse",
    "coordonnateur", "coordonnatrice", "coordinateur", "coordinatrice", "designer", "développeur",
    "développeuse", "directeur", "directrice", "éducateur", "éducatrice", "électricien",
    "enseignant", "enseignante", "gérant", "gérante", "gestionnaire", "infirmier", "infirmière",
    "ingénieur", "ingénieure", "journalier", "journalière", "mécanicien", "opérateur",
    "opératrice", "préposé", "préposée", "professeur", "programmeur", "programmeuse",
    "réceptionniste", "rédacteur", "rédactrice", "représentant", "représentante", "responsable",
    "secrétaire", "soudeur", "spécialiste", "superviseur", "superviseure", "technicien",
    "technicienne", "traducteur", "traductrice", "vendeur", "vendeuse", "vice-président",
    "analyst", "assistant", "consultant", "coordinator", "developer", "director", "engineer",
    "manager", "officer", "representative", "specialist", "supervisor", "technician", "lead",
)

SKILLS = (
    "Gestion de projet", "Agile", "Scrum", "Kanban", "PMP", "Gestion du changement", "Gestion budgétaire",
    "Gestion d'équipe", "Leadership", "Service à la clientèle", "Vente", "Négociation", "Développement des affaires",
    "Marketing numérique", "Médias sociaux", "SEO", "Communication", "Rédaction", "Relations publiques",
    "Comptabilité", "Paie", "Fiscalité", "Analyse financière", "Budget", "Vérification", "Facturation",
    "Ressources humaines", "Recrutement", "Logistique", "Approvisionnement", "Inventaire",
    "Chaîne d'approvisionnement", "Santé et sécurité", "Cariste", "Entretien", "Soudure", "Électricité",
    "AutoCAD", "SolidWorks", "Excel", "Word", "PowerPoint", "Outlook", "Microsoft 365", "SharePoint",
    "Power BI", "Tableau", "SAP", "Salesforce", "Dynamics", "QuickBooks", "Sage", "Acomba",
    "Python", "Java", "JavaScript", "TypeScript", "C#", ".NET", "PHP", "SQL", "HTML", "CSS", "React",
    "Angular", "Node.js", "Git", "Linux", "Windows Server", "Azure", "AWS", "Docker", "Kubernetes",
    "Réseautique", "Cybersécurité", "Soutien technique", "ITIL", "Active Directory", "Intelligence artificielle",
    "Analyse de données", "Statistiques", "Photoshop", "Illustrator", "InDesign", "Figma", "UX",
    "Soins infirmiers", "Premiers soins", "RCR", "Petite enfance", "Enseignement", "Traduction",
    "Bilinguisme", "Permis de conduire", "Classe 1", "Classe 3", "Résolution de problèmes", "Travail d'équipe",
    "Autonomie", "Organisation", "Planification", "Lean", "Six Sigma", "Amélioration continue",
)

LANGUAGES = {
    "francais": "Français", "french": "Français", "anglais": "Anglais", "english": "Anglais",
    "espagnol": "Espagnol", "spanish": "Espagnol", "arabe": "Arabe", "arabic": "Arabe",
    "portugais": "Portugais", "mandarin": "Mandarin", "allemand": "Allemand", "italien": "Italien",
    "creole": "Créole", "vietnamien": "Vietnamien", "russe": "Russe", "punjabi": "Pendjabi",
}

REGIONS = (
    "Montréal", "Laval", "Longueuil", "Québec", "Lévis", "Gatineau", "Sherbrooke", "Trois-Rivières",
    "Saguenay", "Chicoutimi", "Terrebonne", "Repentigny", "Brossard", "Saint-Jean-sur-Richelieu",
    "Saint-Jérôme", "Drummondville", "Granby", "Blainville", "Mirabel", "Saint-Hyacinthe",
    "Shawinigan", "Rimouski", "Victoriaville", "Joliette", "Sorel-Tracy", "Vaudreuil-Dorion",
    "Rouyn-Noranda", "Val-d'Or", "Sept-Îles", "Baie-Comeau", "Alma", "Boucherville", "Châteauguay",
    "Rivière-du-Loup", "Thetford Mines", "Saint-Georges", "Magog", "Mascouche", "Boisbriand",
    "Ottawa", "Toronto", "Montérégie", "Laurentides", "Lanaudière", "Estrie", "Mauricie", "Outaouais",
)

_YEAR_RANGE = re.compile(
    r"((?:19|20)\d{2})\s*(?:-|–|—|à|au|to)\s*((?:19|20)\d{2}|aujourd'hui|aujourd’hui|présent|present|"
    r"maintenant|actuel|ce jour|now|current)",
    re.I,
)


def _years(text: str) -> float:
    """Années d'expérience : union des périodes datées trouvées dans le CV."""
    this_year = date.today().year
    covered: set[int] = set()
    for start, end in _YEAR_RANGE.findall(text):
        a = int(start)
        b = int(end) if end[:2].isdigit() else this_year
        if 1960 <= a <= b <= this_year:
            covered.update(range(a, b))
    return float(len(covered))


def _titles(lines: list[str]) -> list[str]:
    found: list[str] = []
    for line in lines:
        clean = re.sub(r"[\s|•·,;:–—-]+$", "", line.strip(" •·-–—*\t"))
        if not 3 <= len(clean) <= 70:
            continue
        words = _norm(clean).split()
        if words and any(_norm(w) in words[:3] for w in TITLE_WORDS):
            # Retire les dates et l'employeur souvent collés au titre.
            title = re.split(r"\s*[|,–—]\s*|\s-\s|\s\(|\d{4}", clean)[0].strip()
            if title and title.lower() not in (t.lower() for t in found):
                found.append(title)
        if len(found) == 4:
            break
    return found


def find_skills(text: str) -> list[str]:
    """Compétences connues mentionnées dans un texte (CV ou offre)."""
    norm_text = _norm(text)
    return [s for s in SKILLS if re.search(rf"(?<![a-z0-9]){re.escape(_norm(s))}(?![a-z0-9])", norm_text)]


def find_languages(text: str) -> list[str]:
    norm_text = _norm(text)
    return sorted({label for word, label in LANGUAGES.items() if re.search(rf"\b{word}\b", norm_text)})


def find_region(text: str) -> str | None:
    norm_text = _norm(text)
    return next((r for r in REGIONS if re.search(rf"(?<![a-z]){re.escape(_norm(r))}(?![a-z])", norm_text)), None)


def extract(text: str) -> Profile:
    lines = [l for l in text.splitlines() if l.strip()]
    skills = find_skills(text)
    languages = find_languages(text)
    region = find_region(text)
    return Profile(
        target_titles=_titles(lines),
        years_experience=_years(text),
        region=region,
        skills=skills[:20],
        languages=languages,
        experiences=[],
    )
