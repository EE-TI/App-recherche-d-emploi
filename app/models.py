"""Modèles de données partagés : profil tiré du CV, critères, offres et correspondances."""

from enum import Enum

from pydantic import BaseModel, Field, field_validator


class WorkMode(str, Enum):
    ONSITE = "presentiel"
    HYBRID = "hybride"
    REMOTE = "teletravail"


class Schedule(str, Enum):
    FULL_TIME = "temps_plein"
    PART_TIME = "temps_partiel"
    CONTRACT = "contractuel"


class Experience(BaseModel):
    title: str
    employer: str | None = None
    start: str | None = Field(None, description="AAAA-MM")
    end: str | None = Field(None, description="AAAA-MM, vide si poste actuel")


class Profile(BaseModel):
    """Profil structuré extrait du CV. Aucune coordonnée personnelle n'y est conservée."""

    target_titles: list[str] = Field(description="Titres de poste visés ou équivalents")
    years_experience: float
    region: str | None = Field(None, description="Ville ou région, par exemple Montréal")
    skills: list[str]
    languages: list[str]
    experiences: list[Experience]


class Criteria(BaseModel):
    titles: list[str]
    region: str | None = None
    radius_km: int = 50
    skills: list[str] = []
    min_years_experience: float | None = None
    min_salary: int | None = Field(None, description="Salaire annuel minimum en $ CA")
    schedules: list[Schedule] = []
    work_modes: list[WorkMode] = []

    @classmethod
    def from_profile(cls, profile: Profile) -> "Criteria":
        return cls(
            titles=profile.target_titles,
            region=profile.region,
            skills=profile.skills,
            min_years_experience=profile.years_experience,
        )


class JobOffer(BaseModel):
    source: str = Field(max_length=40)
    id: str = Field(max_length=200)
    title: str = Field(max_length=300)
    company: str | None = Field(None, max_length=300)
    location: str | None = Field(None, max_length=300)
    description: str = Field("", max_length=20000)
    url: str = Field(max_length=2000)
    salary_min: int | None = None
    salary_max: int | None = None
    schedule: Schedule | None = None
    work_mode: WorkMode | None = None
    posted_at: str | None = None


    @field_validator("url")
    @classmethod
    def _web_link_only(cls, url: str) -> str:
        """Refuse javascript:, data:, file: et autres liens dangereux dans la page."""
        if not url.lower().startswith(("https://", "http://")):
            raise ValueError("Le lien de l'offre doit commencer par http:// ou https://")
        return url


class Match(BaseModel):
    offer: JobOffer
    score: int = Field(ge=0, le=100)
    matched_skills: list[str]
    missing_skills: list[str]
    reasons: list[str]
