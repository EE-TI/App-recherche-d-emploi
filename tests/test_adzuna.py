from app.models import Criteria, Schedule
from app.sources.adzuna import build_params, to_offer


def test_build_params_maps_criteria():
    c = Criteria(titles=["x"], region="Montréal", min_salary=70000, schedules=[Schedule.FULL_TIME])
    p = build_params(c, "Chargé de projet")
    assert p["what"] == "Chargé de projet" and p["where"] == "Montréal"
    assert p["salary_min"] == 70000 and p["full_time"] == 1


def test_to_offer():
    o = to_offer({
        "id": 42, "title": "Dev", "redirect_url": "https://ex.com",
        "company": {"display_name": "ACME"}, "location": {"display_name": "Québec"},
        "salary_min": 60000.0, "contract_time": "part_time",
    })
    assert o.company == "ACME" and o.salary_min == 60000 and o.schedule == Schedule.PART_TIME
