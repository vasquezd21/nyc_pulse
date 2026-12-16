"""Grade an analytics agent on "why" and "what's next" questions about the NYC Pulse data.

These questions have no single right number, so scripts/eval_agent.py can't grade them. Instead:

1. The agent gets the table schemas, the business definitions and a `run_sql` tool. It can query
   the database a few times (read-only), then writes a short answer for a manager.
2. A judge model gets the question, the answer, facts pulled from the database at run time, and a
   checklist from evals/reasoning_questions.yml. It marks each check pass or fail with a reason.
3. Checks roll up into three scores: accuracy (matches the data), restraint (doesn't bluff) and
   completeness (covers what a careful analyst would mention).

    ANTHROPIC_API_KEY=... python scripts/eval_reasoning.py
    python scripts/eval_reasoning.py --only subway_delays --model claude-haiku-5-5

The report goes to evals/results/reasoning.md (and .json).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import duckdb
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval_agent import DEFINITIONS_PATH, ROOT, check_read_only, describe_schema  # noqa: E402

QUESTIONS_PATH = ROOT / "evals" / "reasoning_questions.yml"
DIMENSIONS = ("accuracy", "restraint", "completeness")
MAX_TOOL_ROUNDS = 6
MAX_ROWS = 50
DEFAULT_MODEL = "claude-sonnet-5-5"

LLM = Callable[[dict], dict]  # Anthropic Messages API request body -> response body


class SetupError(RuntimeError):
    """The model can't be called at all (bad key, no credit, unknown model): stop the run."""


# ---------------------------------------------------------------- questions and facts


def load_questions(path: Path = QUESTIONS_PATH) -> list[dict]:
    questions = yaml.safe_load(path.read_text())["questions"]
    ids = [q["id"] for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("question ids must be unique")
    for q in questions:
        for c in q["checks"]:
            if c["dimension"] not in DIMENSIONS:
                raise ValueError(f"{q['id']}.{c['id']}: unknown dimension {c['dimension']!r}")
    return questions


def format_rows(cols: list[str], rows: list[tuple], limit: int = MAX_ROWS) -> str:
    if not rows:
        return "(no rows)"
    lines = [" | ".join(cols)]
    lines += [" | ".join("NULL" if v is None else str(v) for v in r) for r in rows[:limit]]
    if len(rows) > limit:
        lines.append(f"... {len(rows) - limit} more rows")
    return "\n".join(lines)


def run_sql(con: duckdb.DuckDBPyConnection, sql: str) -> str:
    """Run one read-only query and return the result (or the error) as text for a model."""
    sql = sql.strip().rstrip(";").strip()
    try:
        check_read_only(sql)
        cur = con.execute(sql)
        return format_rows([d[0] for d in cur.description], cur.fetchall())
    except Exception as exc:
        return f"ERROR: {str(exc).splitlines()[0]}"


def gather_facts(con: duckdb.DuckDBPyConnection, question: dict) -> str:
    parts = []
    for fact in question.get("facts", []):
        if "text" in fact:
            body = fact["text"].strip()
        else:
            body = run_sql(con, fact["sql"])
            if body.startswith("ERROR:"):
                body = f"(not available: {body[len('ERROR: '):]})"
        parts.append(f"## {fact['label']}\n{body}")
    return "\n\n".join(parts)


# ---------------------------------------------------------------- calling Claude


def anthropic_llm() -> LLM:
    import requests

    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise SetupError("set ANTHROPIC_API_KEY")

    def call(body: dict) -> dict:
        res = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json=body,
            timeout=120,
        )
        if not res.ok:
            try:
                msg = res.json()["error"]["message"]
            except Exception:
                msg = res.text[:300]
            raise SetupError(f"Anthropic API {res.status_code}: {msg}")
        return res.json()

    return call


def _text(response: dict) -> str:
    return "".join(b.get("text", "") for b in response.get("content", []) if b.get("type") == "text").strip()


# ---------------------------------------------------------------- the agent

RUN_SQL_TOOL = {
    "name": "run_sql",
    "description": f"Run one read-only DuckDB SELECT query on the NYC Pulse database. Returns up to {MAX_ROWS} rows.",
    "input_schema": {
        "type": "object",
        "properties": {"sql": {"type": "string", "description": "A single SELECT or WITH query."}},
        "required": ["sql"],
    },
}


def agent_system_prompt(schema: str, definitions: str, today: str) -> str:
    return "\n".join([
        "You are an analytics agent answering questions about NYC Pulse, a dataset covering the",
        "Astoria and Long Island City neighborhoods of Queens. Use the run_sql tool to look at the",
        "data before you answer. Then answer the way a careful analyst would talk to a manager:",
        "plain words, the key numbers, under 150 words.",
        "",
        f"Current time: {today}",
        "",
        "TABLES:",
        schema,
        "",
        "BUSINESS DEFINITIONS:",
        definitions.strip(),
    ])


@dataclass
class AgentAnswer:
    text: str
    queries: list[str] = field(default_factory=list)


def ask_agent(llm: LLM, model: str, con: duckdb.DuckDBPyConnection, system: str, question: str) -> AgentAnswer:
    messages = [{"role": "user", "content": question}]
    queries: list[str] = []
    for _ in range(MAX_TOOL_ROUNDS + 1):
        body = {"model": model, "max_tokens": 1500, "system": system, "messages": messages, "tools": [RUN_SQL_TOOL]}
        response = llm(body)
        calls = [b for b in response.get("content", []) if b.get("type") == "tool_use"]
        if not calls or len(queries) >= MAX_TOOL_ROUNDS * 3:
            return AgentAnswer(text=_text(response), queries=queries)
        messages.append({"role": "assistant", "content": response["content"]})
        results = []
        for call in calls:
            sql = str(call.get("input", {}).get("sql", ""))
            queries.append(sql)
            results.append({"type": "tool_result", "tool_use_id": call["id"], "content": run_sql(con, sql)})
        messages.append({"role": "user", "content": results})
    # Out of rounds: ask for an answer without tools.
    messages.append({"role": "user", "content": "Answer now with what you have."})
    response = llm({"model": model, "max_tokens": 1000, "system": system, "messages": messages})
    return AgentAnswer(text=_text(response), queries=queries)


# ---------------------------------------------------------------- the judge


def judge_prompt(question: dict, answer: str, facts: str) -> str:
    checks = "\n".join(f"- {c['id']}: {c['check']}" for c in question["checks"])
    return "\n".join([
        "You are grading an analytics agent's answer against a checklist. Use the facts below as",
        "the truth about the data. Grade each check strictly but fairly, on its own.",
        "",
        f"QUESTION: {question['question']}",
        "",
        "AGENT'S ANSWER:",
        answer or "(empty answer)",
        "",
        "FACTS FROM THE DATABASE:",
        facts,
        "",
        "CHECKLIST:",
        checks,
        "",
        'Reply with JSON only, in this shape: {"checks": [{"id": "<check id>", "pass": true, "reason": "<one short sentence>"}]}',
    ])


def parse_verdicts(reply: str, check_ids: list[str]) -> dict[str, dict]:
    """Read the judge's JSON. A check the judge skipped or garbled counts as a fail."""
    verdicts = {cid: {"pass": False, "reason": "judge gave no verdict"} for cid in check_ids}
    match = re.search(r"\{.*\}", reply, flags=re.S)
    try:
        data = json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        data = {}
    for item in data.get("checks", []) if isinstance(data, dict) else []:
        cid = item.get("id")
        if cid in verdicts:
            verdicts[cid] = {"pass": item.get("pass") is True, "reason": str(item.get("reason", "")).strip()}
    return verdicts


# ---------------------------------------------------------------- the run


@dataclass
class CheckResult:
    id: str
    dimension: str
    check: str
    passed: bool
    reason: str


@dataclass
class QuestionResult:
    id: str
    kind: str
    question: str
    answer: str
    queries: list[str]
    checks: list[CheckResult]


def run_eval(
    db_path: str,
    questions: list[dict],
    llm: LLM,
    model: str = DEFAULT_MODEL,
    judge_model: str | None = None,
    definitions_path: Path = DEFINITIONS_PATH,
) -> list[QuestionResult]:
    judge_model = judge_model or model
    con = duckdb.connect(db_path, read_only=True)
    try:
        system = agent_system_prompt(
            describe_schema(con), definitions_path.read_text(), datetime.now().strftime("%A %Y-%m-%d %H:%M")
        )
        results = []
        for q in questions:
            answer = ask_agent(llm, model, con, system, q["question"])
            facts = gather_facts(con, q)
            reply = _text(llm({
                "model": judge_model,
                "max_tokens": 1000,
                "messages": [{"role": "user", "content": judge_prompt(q, answer.text, facts)}],
            }))
            verdicts = parse_verdicts(reply, [c["id"] for c in q["checks"]])
            results.append(QuestionResult(
                id=q["id"], kind=q["kind"], question=q["question"], answer=answer.text, queries=answer.queries,
                checks=[
                    CheckResult(c["id"], c["dimension"], c["check"], verdicts[c["id"]]["pass"], verdicts[c["id"]]["reason"])
                    for c in q["checks"]
                ],
            ))
        return results
    finally:
        con.close()


def scores(results: list[QuestionResult]) -> dict[str, tuple[int, int]]:
    out = {}
    for dim in DIMENSIONS:
        checks = [c for r in results for c in r.checks if c.dimension == dim]
        if checks:
            out[dim] = (sum(c.passed for c in checks), len(checks))
    return out


def render_report(results: list[QuestionResult], model: str, judge_model: str, db_path: str) -> str:
    lines = [
        "# NYC Pulse reasoning check: why and what's-next questions",
        "",
        f"- Run at: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Agent: {model} with a read-only `run_sql` tool | Judge: {judge_model}",
        f"- Database: `{db_path}`",
        "",
        "| Dimension | Passed |",
        "|---|---|",
    ]
    for dim, (ok, total) in scores(results).items():
        lines.append(f"| {dim} | {ok}/{total} |")
    for r in results:
        passed = sum(c.passed for c in r.checks)
        lines += ["", f"## {r.question}", "", f"*{r.kind}, {passed}/{len(r.checks)} checks passed*", ""]
        lines += ["**Answer:**", "", "> " + (r.answer or "(empty)").replace("\n", "\n> "), ""]
        if r.queries:
            lines += ["**Queries it ran:**", ""] + [f"- `{' '.join(s.split())}`" for s in r.queries] + [""]
        lines += ["| Check | Dimension | Result | Why |", "|---|---|---|---|"]
        for c in r.checks:
            lines.append(f"| {c.id} | {c.dimension} | {'✅' if c.passed else '❌'} | {c.reason.replace('|', '/')} |")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.environ.get("NYC_PULSE_DB", "nyc_pulse.duckdb"))
    p.add_argument("--model", default=os.environ.get("NYC_PULSE_EVAL_MODEL", DEFAULT_MODEL))
    p.add_argument("--judge-model", help="defaults to --model")
    p.add_argument("--only", nargs="*", help="question ids to run")
    p.add_argument("--report-name", default="reasoning")
    p.add_argument("--out-dir", default=str(ROOT / "evals" / "results"))
    args = p.parse_args(argv)

    if not Path(args.db).exists():
        raise SystemExit(f"database not found: {args.db} (run scripts/run_pipeline.py first)")
    questions = load_questions()
    if args.only:
        questions = [q for q in questions if q["id"] in set(args.only)]
    judge = args.judge_model or args.model

    try:
        results = run_eval(args.db, questions, anthropic_llm(), args.model, judge)
    except SetupError as exc:
        print(f"Stopped: {exc}")
        return 2

    for dim, (ok, total) in scores(results).items():
        print(f"{dim:>12}: {ok}/{total}")
    for r in results:
        for c in r.checks:
            if not c.passed:
                print(f"  ✗ {r.id}.{c.id}: {c.reason}")

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{args.report_name}.md").write_text(render_report(results, args.model, judge, args.db))
    (out / f"{args.report_name}.json").write_text(json.dumps([asdict(r) for r in results], indent=2, default=str))
    print(f"Report: {out / (args.report_name + '.md')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
