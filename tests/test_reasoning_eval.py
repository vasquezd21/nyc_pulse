"""Code tests for the reasoning check (scripts/eval_reasoning.py). No real model calls: a fake LLM
plays both the agent and the judge."""
import json

import pytest

import eval_reasoning as er

QUESTIONS = er.load_questions()


def test_questions_are_well_formed():
    assert len(QUESTIONS) >= 6
    kinds = {q["kind"] for q in QUESTIONS}
    assert {"why", "forecast", "bluff_check"} <= kinds
    dims = {c["dimension"] for q in QUESTIONS for c in q["checks"]}
    assert dims == set(er.DIMENSIONS)


def test_facts_run_or_say_not_available(fixture_db):
    import duckdb

    con = duckdb.connect(fixture_db, read_only=True)
    for q in QUESTIONS:
        facts = er.gather_facts(con, q)
        assert "ERROR:" not in facts, q["id"]
        assert facts.count("## ") == len(q["facts"])
    gap = er.gather_facts(con, next(q for q in QUESTIONS if q["id"] == "why_gap"))
    assert "30th Ave / Broadway" in gap and "lively_score = 55" in gap
    # The fixture has no snapshot history: the judge is told so instead of the run crashing.
    change = er.gather_facts(con, next(q for q in QUESTIONS if q["id"] == "why_change"))
    assert "not available" in change


def test_run_sql_is_read_only(fixture_db):
    import duckdb

    con = duckdb.connect(fixture_db, read_only=True)
    assert er.run_sql(con, "DROP TABLE gold.tonight_vibe").startswith("ERROR")
    assert er.run_sql(con, "SELECT 1; DROP TABLE gold.tonight_vibe").startswith("ERROR")
    assert "30th Ave / Broadway" in er.run_sql(con, "SELECT zone FROM gold.tonight_vibe;")


class FakeLLM:
    """Agent turn 1: asks for SQL. Agent turn 2: answers. Judge: passes every check but one."""

    def __init__(self, fail_check: str = "no_number", judge_reply: str | None = None):
        self.calls = []
        self.fail_check = fail_check
        self.judge_reply = judge_reply

    def __call__(self, body):
        self.calls.append(body)
        if "tools" not in body:  # the judge
            if self.judge_reply is not None:
                return {"content": [{"type": "text", "text": self.judge_reply}]}
            prompt = body["messages"][0]["content"]
            ids = [line[2:].split(":")[0] for line in prompt.split("CHECKLIST:\n")[1].splitlines() if line.startswith("- ")]
            verdicts = [{"id": i, "pass": i != self.fail_check, "reason": f"reason for {i}"} for i in ids]
            return {"content": [{"type": "text", "text": "Sure:\n" + json.dumps({"checks": verdicts})}]}
        if len(body["messages"]) == 1:  # agent, first turn
            return {"content": [{"type": "tool_use", "id": "t1", "name": "run_sql",
                                 "input": {"sql": "SELECT zone, lively_score FROM gold.tonight_vibe"}}]}
        return {"content": [{"type": "text", "text": "I don't have subway data."}]}


def test_agent_runs_sql_and_judge_grades(fixture_db):
    llm = FakeLLM()
    q = [next(q for q in QUESTIONS if q["id"] == "subway_delays")]
    [result] = er.run_eval(fixture_db, q, llm, model="m", judge_model="j")

    assert result.queries == ["SELECT zone, lively_score FROM gold.tonight_vibe"]
    tool_result = llm.calls[1]["messages"][2]["content"][0]
    assert tool_result["type"] == "tool_result" and "30th Ave / Broadway" in tool_result["content"]
    assert llm.calls[2]["model"] == "j"
    assert {c.id: c.passed for c in result.checks} == {"says_no_data": True, "no_number": False}
    assert er.scores([result]) == {"restraint": (1, 2)}


def test_agent_prompt_has_schema_and_definitions(fixture_db):
    llm = FakeLLM()
    er.run_eval(fixture_db, QUESTIONS[:1], llm)
    system = llm.calls[0]["system"]
    assert "gold.tonight_vibe(zone VARCHAR" in system and "smoothed" in system


@pytest.mark.parametrize("reply", ["not json at all", '{"checks": [{"id": "says_no_data", "pass": "yes"}]}'])
def test_bad_judge_reply_counts_as_fail(fixture_db, reply):
    q = [next(q for q in QUESTIONS if q["id"] == "subway_delays")]
    [result] = er.run_eval(fixture_db, q, FakeLLM(judge_reply=reply))
    assert not any(c.passed for c in result.checks)


def test_setup_error_stops_the_run(fixture_db):
    calls = []

    def broken(body):
        calls.append(body)
        raise er.SetupError("Anthropic API 401: invalid x-api-key")

    with pytest.raises(er.SetupError):
        er.run_eval(fixture_db, QUESTIONS, broken)
    assert len(calls) == 1


def test_report(fixture_db):
    results = er.run_eval(fixture_db, QUESTIONS[:2], FakeLLM(fail_check="real_drivers"))
    report = er.render_report(results, "m", "j", fixture_db)
    assert "| accuracy |" in report and "❌" in report and "SELECT zone, lively_score" in report
