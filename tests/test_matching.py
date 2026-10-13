from app.matching import detect_work_mode, rank
from app.models import Criteria, JobOffer, Schedule, WorkMode


def offer(**kw):
    base = dict(source="test", id="1", title="Chargé de projet TI", url="https://ex.com/1")
    base.update(kw)
    return JobOffer(**base)


def test_rank_puts_best_match_first():
    criteria = Criteria(titles=["Chargé de projet TI"], skills=["Agile", "Jira", "Budget"])
    good = offer(id="a", description="Gestion agile avec Jira et suivi du budget")
    weak = offer(id="b", title="Analyste", description="Excel")
    assert [m.offer.id for m in rank([weak, good], criteria)] == ["a", "b"]
    assert rank([good], criteria)[0].missing_skills == []


def test_filters_out_salary_schedule_and_mode():
    criteria = Criteria(
        titles=["x"], min_salary=80000,
        schedules=[Schedule.FULL_TIME], work_modes=[WorkMode.REMOTE],
    )
    assert rank([offer(salary_max=60000)], criteria) == []
    assert rank([offer(schedule=Schedule.PART_TIME)], criteria) == []
    assert rank([offer(description="Poste en mode hybride")], criteria) == []
    assert len(rank([offer(description="100 % télétravail")], criteria)) == 1


def test_detect_work_mode():
    assert detect_work_mode(offer(description="Travail hybride")) == WorkMode.HYBRID
    assert detect_work_mode(offer(description="Remote position")) == WorkMode.REMOTE
    assert detect_work_mode(offer()) is None
