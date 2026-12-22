"""Fonctions gratuites sans IA : comparer le CV à une offre, adapter le CV sans rien
inventer, rédiger une lettre à partir d'un modèle, et vérifier ce qu'une IA a écrit.

Tout se calcule sur l'ordinateur ; rien n'est envoyé nulle part.
"""

import difflib
import re

from . import local_profile
from .matching import _norm
from .models import JobOffer, Profile

DIPLOMAS = {
    "DEP": r"\bdep\b|diplome d'etudes professionnelles",
    "DEC": r"\bdec\b|diplome d'etudes collegiales",
    "AEC": r"\baec\b|attestation d'etudes collegiales",
    "Baccalauréat": r"baccalaureat|bachelor",
    "Maîtrise": r"maitrise|master|\bmba\b",
    "Doctorat": r"doctorat|\bphd\b|ph\.d",
    "Certificat universitaire": r"certificat universitaire|certificat de premier cycle",
}
_YEARS_REQUIRED = re.compile(r"(\d{1,2})\s*(?:\+|ou plus)?\s*(?:ans|années|an|years?)\s+(?:d'|de |of )?(?:expérience|experience)", re.I)


def _contains(norm_text: str, term: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(_norm(term))}(?![a-z0-9])", norm_text) is not None


def _evidence(cv_text: str, pattern: str) -> str | None:
    for line in cv_text.splitlines():
        if re.search(pattern, _norm(line)):
            return line.strip()[:160]
    return None


def offer_text(offer: JobOffer) -> str:
    return f"{offer.title}\n{offer.description}"


def compare(cv_text: str, offer: JobOffer) -> dict:
    """Exigences de l'offre couvertes ou absentes du CV, avec la ligne du CV qui le prouve."""
    wanted = offer_text(offer)
    norm_cv, norm_offer = _norm(cv_text), _norm(wanted)
    covered: list[dict] = []
    missing: list[str] = []
    for skill in local_profile.find_skills(wanted):
        if _contains(norm_cv, skill):
            pattern = rf"(?<![a-z0-9]){re.escape(_norm(skill))}(?![a-z0-9])"
            covered.append({"exigence": skill, "preuve": _evidence(cv_text, pattern)})
        else:
            missing.append(skill)
    cv_languages = set(local_profile.find_languages(cv_text))
    for lang in local_profile.find_languages(wanted):
        (covered.append({"exigence": f"Langue : {lang}", "preuve": None}) if lang in cv_languages
         else missing.append(f"Langue : {lang}"))
    for name, pattern in DIPLOMAS.items():
        if re.search(pattern, norm_offer):
            if re.search(pattern, norm_cv):
                covered.append({"exigence": name, "preuve": _evidence(cv_text, pattern)})
            else:
                missing.append(name)
    years = local_profile._years(cv_text)
    if m := _YEARS_REQUIRED.search(wanted):
        need = int(m.group(1))
        label = f"{need} ans d'expérience"
        if years >= need:
            covered.append({"exigence": label, "preuve": f"Environ {years:g} ans selon les dates de votre CV"})
        elif years:
            missing.append(f"{label} (environ {years:g} ans selon les dates de votre CV)")
        else:
            missing.append(label)
    return {"exigences_couvertes": covered, "exigences_absentes": missing, "annees_cv": years}


def advice(comparison: dict, offer: JobOffer, cv_text: str) -> list[str]:
    tips = []
    covered = [c["exigence"] for c in comparison["exigences_couvertes"]
               if not c["exigence"].startswith("Langue") and not c["exigence"][0].isdigit()
               and c["exigence"] not in DIPLOMAS]
    if covered:
        tips.append("Placez en tête de votre section Compétences : " + ", ".join(covered[:8]) + ".")
    title_words = [w for w in _norm(offer.title).split() if len(w) > 3]
    if title_words and not all(w in _norm(cv_text) for w in title_words):
        tips.append(f"Si votre expérience correspond vraiment au poste « {offer.title} », reprenez ce titre "
                    "dans votre résumé (par exemple « Profil recherché : … »), sans changer vos titres passés.")
    if comparison["exigences_absentes"]:
        tips.append("Pour chaque exigence absente : si vous l'avez réellement, ajoutez-la avec un exemple "
                    "concret ; sinon, ne l'ajoutez pas et préparez une réponse pour l'entrevue "
                    "(formation en cours, compétence voisine, capacité d'apprendre).")
    tips.append("Ajoutez des résultats chiffrés seulement s'ils sont exacts et que vous pouvez les expliquer.")
    return tips


def targeted_cv(cv_text: str, offer: JobOffer, comparison: dict, profile: Profile | None) -> str:
    """CV adapté sans IA : un résumé ciblé, fait uniquement d'éléments déjà présents dans le CV,
    ajouté en tête. Le reste du CV est inchangé."""
    lines = [f"PROFIL POUR LE POSTE : {offer.title.upper()}"]
    if profile and profile.target_titles:
        lines.append(f"- Expérience comme {profile.target_titles[0]}")
    if comparison["annees_cv"]:
        lines.append(f"- Environ {comparison['annees_cv']:g} ans d'expérience professionnelle")
    skills = [c["exigence"] for c in comparison["exigences_couvertes"]
              if not c["exigence"].startswith("Langue") and not c["exigence"][0].isdigit()
              and c["exigence"] not in DIPLOMAS]
    if skills:
        lines.append("- Compétences recherchées dans l'offre : " + ", ".join(skills))
    languages = [c["exigence"].split(" : ")[1] for c in comparison["exigences_couvertes"] if c["exigence"].startswith("Langue")]
    if languages:
        lines.append("- Langues : " + ", ".join(languages))
    return "\n".join(lines) + "\n\n" + cv_text.strip()


def cover_letter(profile: Profile | None, offer: JobOffer, comparison: dict | None = None) -> str:
    """Lettre à partir d'un modèle. Les crochets indiquent ce que la personne doit compléter."""
    company = f" chez {offer.company}" if offer.company else ""
    parts = ["Madame, Monsieur,",
             f"C'est avec intérêt que je vous propose ma candidature au poste de {offer.title}{company}."]
    if profile:
        bits = []
        if profile.target_titles:
            bits.append(f"mon expérience comme {profile.target_titles[0]}")
        if profile.years_experience:
            bits.append(f"mes {profile.years_experience:g} années de parcours professionnel")
        if bits:
            sentence = " et ".join(bits)
            verb = "me préparent" if len(bits) > 1 else "me prépare"
            parts[-1] += f" {sentence[0].upper()}{sentence[1:]} {verb} à relever les défis de ce poste."
        skills = [s for s in profile.skills if _contains(_norm(offer_text(offer)), s)] if offer.description else []
        if not skills and comparison:
            skills = [c["exigence"] for c in comparison["exigences_couvertes"] if not c["exigence"].startswith("Langue")]
        if skills:
            parts.append(f"Votre offre met l'accent sur {', '.join(skills[:5])}. J'ai mis ces compétences en "
                         "pratique dans mes fonctions précédentes, par exemple lorsque [décrivez une situation "
                         "réelle et son résultat].")
        else:
            parts.append("[Décrivez en deux ou trois phrases une réalisation réelle qui montre que vous "
                         "répondez aux besoins de l'offre.]")
        if len(profile.languages) > 1:
            parts.append(f"Je travaille en {' et en '.join(l.lower() for l in profile.languages[:3])}.")
    else:
        parts.append("[Décrivez votre expérience la plus pertinente pour ce poste et une réalisation réelle.]")
    parts.append(f"[Expliquez en une phrase pourquoi {offer.company or 'cet employeur'} vous intéresse.]")
    parts.append("J'aimerais vous rencontrer pour discuter de ma candidature. Je vous remercie de "
                 "votre attention et vous prie d'agréer, Madame, Monsieur, mes salutations distinguées.")
    parts.append("[Votre nom]")
    return "\n\n".join(parts)


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?\s*%?")


def verify(original: str, adapted: str) -> list[str]:
    """Signale ce qu'une IA aurait ajouté et qui n'est pas dans le CV d'origine."""
    warnings = []
    norm_original = _norm(original)
    for skill in local_profile.find_skills(adapted):
        if not _contains(norm_original, skill):
            warnings.append(f"« {skill} » n'apparaît pas dans votre CV d'origine.")
    original_numbers = {n.replace(" ", "") for n in _NUMBER.findall(original)}
    for number in dict.fromkeys(n.replace(" ", "") for n in _NUMBER.findall(adapted)):
        if number not in original_numbers:
            warnings.append(f"Le chiffre « {number} » n'apparaît pas dans votre CV d'origine.")
    return warnings[:30]


def diff(original: str, adapted: str) -> list[dict]:
    """Différences ligne par ligne, pour montrer ce qui a changé."""
    a = [l.rstrip() for l in original.strip().splitlines()]
    b = [l.rstrip() for l in adapted.strip().splitlines()]
    out: list[dict] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            out.extend({"type": "egal", "texte": l} for l in a[i1:i2])
        else:
            out.extend({"type": "retrait", "texte": l} for l in a[i1:i2] if l.strip())
            out.extend({"type": "ajout", "texte": l} for l in b[j1:j2] if l.strip())
    return out
