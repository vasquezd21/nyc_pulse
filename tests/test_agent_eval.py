"""Code tests for the analytics-agent accuracy check (scripts/eval_agent.py).

No LLM calls: a "reference" agent proves every golden query runs and scores 100% on the fixture DB,
and a scripted "naive" agent falls for each definition trap so we know the grader catches it.
"""
import pytest

import eval_agent as ev

QUESTIONS = ev.load_questions()

# Plausible SQL from an agent that has the schema but not the business definitions.
NAIVE_SQL = {
    "noise_share_ditmars": "SELECT noise_reports * 1.0 / reports_311 FROM gold.tonight_vibe WHERE zone = 'Ditmars / Waterfront'",
    "crashes_total": "SELECT count(*) FROM silver.crashes_zoned",
    "injured_total": "SELECT sum(persons_injured) FROM silver.crashes_zoned",
    "zone_without_crashes": "SELECT zone FROM gold.zone_weather_crashes WHERE total_crashes = 0",
    "temp_now": "SELECT temp_f FROM silver.weather_hourly ORDER BY hour_ts DESC LIMIT 1",
    "wet_now": "SELECT is_wet FROM silver.weather_hourly ORDER BY hour_ts DESC LIMIT 1",
}


def scripted_agent(overrides: dict[str, str]):
    by_text = {q["question"]: overrides.get(q["id"], q["reference_sql"]) for q in QUESTIONS}
    return lambda question, prompt: f"Sure!\n```sql\n{by_text[question]};\n```"


@pytest.mark.parametrize("wet", [False, True])
def test_reference_sql_scores_100_percent(make_db, wet):
    results = ev.run_eval(make_db(wet=wet), ev.reference_agent(QUESTIONS), QUESTIONS)
    assert [r.id for r in results if r.status != "correct"] == []


def test_golden_set_has_traps_and_unique_ids():
    assert len(QUESTIONS) >= 20
    assert sum("trap" in q.get("tags", []) for q in QUESTIONS) >= 5


def test_naive_agent_falls_for_every_trap(fixture_db):
    results = {r.id: r for r in ev.run_eval(fixture_db, scripted_agent(NAIVE_SQL), QUESTIONS)}
    for qid in NAIVE_SQL:
        assert results[qid].status == "wrong", qid
    assert all(r.status == "correct" for qid, r in results.items() if qid not in NAIVE_SQL)


def test_prompt_includes_definitions_only_when_asked(fixture_db):
    prompts = []

    def spy(question, prompt):
        prompts.append(prompt)
        return "SELECT 1"

    ev.run_eval(fixture_db, spy, QUESTIONS[:1], use_definitions=True)
    ev.run_eval(fixture_db, spy, QUESTIONS[:1], use_definitions=False)
    assert "BUSINESS DEFINITIONS" in prompts[0] and "smoothed" in prompts[0]
    assert "BUSINESS DEFINITIONS" not in prompts[1]
    assert "gold.tonight_vibe(zone VARCHAR" in prompts[1]


def test_writes_and_multiple_statements_are_rejected(fixture_db):
    q = [next(q for q in QUESTIONS if q["id"] == "most_lively")]
    for bad in ["DROP TABLE gold.tonight_vibe", "SELECT 1; DROP TABLE gold.tonight_vibe"]:
        [r] = ev.run_eval(fixture_db, lambda question, prompt, bad=bad: bad, q)
        assert r.status == "sql_error"
    [r] = ev.run_eval(fixture_db, ev.reference_agent(q), q)
    assert r.status == "correct"  # table survived


def test_agent_failure_is_recorded_not_raised(fixture_db):
    def broken(question, prompt):
        raise RuntimeError("rate limited")

    [r] = ev.run_eval(fixture_db, broken, QUESTIONS[:1])
    assert r.status == "agent_error" and "rate limited" in r.detail


@pytest.mark.parametrize(
    "ref, got, ordered, ok",
    [
        ([("A", 1.0)], [(1.0, "A", "extra")], False, True),  # column order, names and extras don't matter
        ([("A", 0.37)], [("A", 0.371)], False, True),  # within tolerance
        ([("A", 0.37)], [("A", 0.8)], False, False),
        ([("A",), ("B",)], [("B",), ("A",)], False, True),
        ([("A",), ("B",)], [("B",), ("A",)], True, False),  # ranking order matters
        ([("A", 1), ("B", 2)], [("A", 2), ("B", 1)], False, False),  # right values, wrong pairing
        ([(7,)], [(7,), (7,)], False, False),
        ([(True,)], [(1,)], False, False),  # a boolean answer isn't a count
        ([(None,)], [(float("nan"),)], False, True),
    ],
)
def test_grade(ref, got, ordered, ok):
    assert ev.grade(ref, got, ordered=ordered)[0] is ok


def test_report_lists_misses(fixture_db):
    results = ev.run_eval(fixture_db, scripted_agent(NAIVE_SQL), QUESTIONS)
    report = ev.render_report([("With definitions", results)], "scripted", fixture_db)
    assert "14/20 correct (70%)" in report
    assert "**crashes_total**" in report and "silver.crashes_zoned" in report
