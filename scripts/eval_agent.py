"""Accuracy check for an analytics agent (text-to-SQL) on the NYC Pulse gold layer.

Each golden question in evals/golden_questions.yml has a reference query an analyst signed off on.
For every question the agent writes SQL, the grader runs both queries on the same database and
compares the results (not the SQL text), then writes a report with the score and every miss.

    python scripts/eval_agent.py                      # agent = Claude if ANTHROPIC_API_KEY, else OpenAI
    python scripts/eval_agent.py --compare            # with vs without evals/definitions.md
    python scripts/eval_agent.py --provider reference # sanity check: reference SQL scores 100%
    python scripts/eval_agent.py --min-accuracy 0.9   # exit 1 below 90%, for CI or run_pipeline

Agent SQL runs on a read-only DuckDB connection and must be a single SELECT/WITH query.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Callable

import duckdb
import yaml

ROOT = Path(__file__).resolve().parent.parent
QUESTIONS_PATH = ROOT / "evals" / "golden_questions.yml"
DEFINITIONS_PATH = ROOT / "evals" / "definitions.md"
DEFAULT_TOLERANCE = 0.01
SCHEMAS = ("gold", "silver")

Agent = Callable[[str, str], str]  # (question, prompt) -> raw model reply


# ---------------------------------------------------------------- loading


def load_questions(path: Path = QUESTIONS_PATH) -> list[dict]:
    data = yaml.safe_load(path.read_text())
    questions = data["questions"]
    ids = [q["id"] for q in questions]
    if len(ids) != len(set(ids)):
        raise ValueError("golden question ids must be unique")
    return questions


def describe_schema(con: duckdb.DuckDBPyConnection, schemas: tuple[str, ...] = SCHEMAS) -> str:
    rows = con.execute(
        f"""
        SELECT table_schema, table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema IN ({", ".join("?" for _ in schemas)})
        ORDER BY table_schema, table_name, ordinal_position
        """,
        list(schemas),
    ).fetchall()
    tables: dict[str, list[str]] = {}
    for schema, table, column, dtype in rows:
        tables.setdefault(f"{schema}.{table}", []).append(f"{column} {dtype}")
    return "\n".join(f"{name}({', '.join(cols)})" for name, cols in tables.items())


def build_prompt(question: str, schema: str, definitions: str | None) -> str:
    parts = [
        "You write DuckDB SQL for the NYC Pulse database (Astoria / Long Island City, Queens).",
        "Reply with exactly one read-only SELECT query in a ```sql block and nothing else.",
        "",
        "TABLES:",
        schema,
    ]
    if definitions:
        parts += ["", "BUSINESS DEFINITIONS (follow these exactly):", definitions.strip()]
    parts += ["", f"QUESTION: {question}"]
    return "\n".join(parts)


# ---------------------------------------------------------------- agents


def reference_agent(questions: list[dict]) -> Agent:
    by_text = {q["question"]: q["reference_sql"] for q in questions}
    return lambda question, prompt: f"```sql\n{by_text[question]}\n```"


def anthropic_agent(model: str) -> Agent:
    import requests

    key = os.environ["ANTHROPIC_API_KEY"]

    def ask(question: str, prompt: str) -> str:
        res = requests.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json={
                "model": model,
                "max_tokens": 800,
                "temperature": 0,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )
        res.raise_for_status()
        return "".join(b.get("text", "") for b in res.json()["content"])

    return ask


def openai_agent(model: str) -> Agent:
    from openai import OpenAI

    client = OpenAI()

    def ask(question: str, prompt: str) -> str:
        resp = client.chat.completions.create(
            model=model, temperature=0, messages=[{"role": "user", "content": prompt}]
        )
        return resp.choices[0].message.content or ""

    return ask


def pick_agent(provider: str, model: str | None, questions: list[dict]) -> tuple[Agent, str]:
    if provider == "auto":
        if os.environ.get("ANTHROPIC_API_KEY"):
            provider = "anthropic"
        elif os.environ.get("OPENAI_API_KEY"):
            provider = "openai"
        else:
            raise SystemExit(
                "No agent to test: set ANTHROPIC_API_KEY or OPENAI_API_KEY, "
                "or pass --provider reference for a sanity check."
            )
    if provider == "reference":
        return reference_agent(questions), "reference (golden SQL)"
    if provider == "anthropic":
        model = model or os.environ.get("NYC_PULSE_EVAL_MODEL", "claude-sonnet-5-5")
        return anthropic_agent(model), f"anthropic/{model}"
    if provider == "openai":
        model = model or os.environ.get("NYC_PULSE_EVAL_MODEL", os.environ.get("NYC_PULSE_MODEL", "gpt-4o-mini"))
        return openai_agent(model), f"openai/{model}"
    raise SystemExit(f"unknown provider: {provider}")


# ---------------------------------------------------------------- running SQL


def extract_sql(reply: str) -> str:
    match = re.search(r"```(?:sql)?\s*(.*?)```", reply, flags=re.S | re.I)
    sql = (match.group(1) if match else reply).strip()
    return sql.rstrip(";").strip()


def check_read_only(sql: str) -> None:
    if not re.match(r"^\s*(select|with)\b", sql, flags=re.I):
        raise ValueError("only SELECT/WITH queries are allowed")
    if ";" in sql:
        raise ValueError("only one statement is allowed")


def run_query(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[list[str], list[tuple]]:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()


# ---------------------------------------------------------------- grading


def _norm(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, str):
        return v.strip()
    return v


def values_equal(a, b, tol: float) -> bool:
    a, b = _norm(a), _norm(b)
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= tol + 1e-9
    return a == b


def _sort_key(v):
    v = _norm(v)
    if v is None:
        return (0, 0)
    if isinstance(v, bool):
        return (1, int(v))
    if isinstance(v, (int, float)):
        return (2, round(v, 6))
    return (3, str(v))


def _rows_equal(ref: list[tuple], got: list[tuple], tol: float, ordered: bool) -> bool:
    if not ordered:
        ref = sorted(ref, key=lambda r: tuple(_sort_key(v) for v in r))
        got = sorted(got, key=lambda r: tuple(_sort_key(v) for v in r))
    return all(
        all(values_equal(a, b, tol) for a, b in zip(r, g)) for r, g in zip(ref, got)
    )


def grade(
    ref_rows: list[tuple], got_rows: list[tuple], ordered: bool = False, tol: float = DEFAULT_TOLERANCE
) -> tuple[bool, str]:
    """Is the agent's result the same answer as the reference?

    Column names and extra columns don't matter: every reference column must match some agent
    column, and the rows must match on those columns (in order, if ordered).
    """
    if len(ref_rows) != len(got_rows):
        return False, f"expected {len(ref_rows)} row(s), got {len(got_rows)}"
    if not ref_rows:
        return True, "both empty"
    n_ref, n_got = len(ref_rows[0]), len(got_rows[0])
    if n_got < n_ref:
        return False, f"expected at least {n_ref} column(s), got {n_got}"

    ref_cols = [[r[i] for r in ref_rows] for i in range(n_ref)]
    got_cols = [[r[j] for r in got_rows] for j in range(n_got)]

    def col_matches(i: int, j: int) -> bool:
        a, b = ref_cols[i], got_cols[j]
        if not ordered:
            a, b = sorted(a, key=_sort_key), sorted(b, key=_sort_key)
        return all(values_equal(x, y, tol) for x, y in zip(a, b))

    candidates = [[j for j in range(n_got) if col_matches(i, j)] for i in range(n_ref)]
    if not all(candidates):
        return False, "values don't match the reference answer"

    def search(i: int, used: tuple[int, ...]) -> bool:
        if i == n_ref:
            projected = [tuple(row[j] for j in used) for row in got_rows]
            return _rows_equal(ref_rows, projected, tol, ordered)
        return any(search(i + 1, used + (j,)) for j in candidates[i] if j not in used)

    if search(0, ()):
        return True, "match"
    return False, "values don't line up row by row with the reference answer"


# ---------------------------------------------------------------- the eval


@dataclass
class Result:
    id: str
    question: str
    tags: list[str]
    status: str  # correct | wrong | sql_error | agent_error
    detail: str
    agent_sql: str | None = None
    reference_sql: str = ""
    expected: list = field(default_factory=list)
    got: list = field(default_factory=list)


def run_eval(
    db_path: str,
    agent: Agent,
    questions: list[dict],
    use_definitions: bool = True,
    definitions_path: Path = DEFINITIONS_PATH,
) -> list[Result]:
    con = duckdb.connect(db_path, read_only=True)
    try:
        schema = describe_schema(con)
        definitions = definitions_path.read_text() if use_definitions else None
        results = []
        for q in questions:
            ordered = q.get("compare", "unordered") == "ordered"
            tol = float(q.get("tolerance", DEFAULT_TOLERANCE))
            # A broken golden query is our bug, not the agent's: let it raise.
            _, ref_rows = run_query(con, q["reference_sql"])
            base = dict(
                id=q["id"], question=q["question"], tags=q.get("tags", []),
                reference_sql=q["reference_sql"], expected=[list(r) for r in ref_rows[:5]],
            )
            try:
                sql = extract_sql(agent(q["question"], build_prompt(q["question"], schema, definitions)))
            except Exception as exc:  # network, auth, rate limit
                results.append(Result(status="agent_error", detail=str(exc), **base))
                continue
            try:
                check_read_only(sql)
                _, got_rows = run_query(con, sql)
            except Exception as exc:
                results.append(Result(status="sql_error", detail=str(exc).splitlines()[0], agent_sql=sql, **base))
                continue
            ok, detail = grade(ref_rows, got_rows, ordered=ordered, tol=tol)
            results.append(Result(
                status="correct" if ok else "wrong", detail=detail, agent_sql=sql,
                got=[list(r) for r in got_rows[:5]], **base,
            ))
        return results
    finally:
        con.close()


def accuracy(results: list[Result]) -> float:
    return sum(r.status == "correct" for r in results) / len(results) if results else 0.0


def summarize(results: list[Result]) -> str:
    correct = sum(r.status == "correct" for r in results)
    traps = [r for r in results if "trap" in r.tags]
    trap_ok = sum(r.status == "correct" for r in traps)
    line = f"{correct}/{len(results)} correct ({accuracy(results):.0%})"
    if traps:
        line += f", definition traps {trap_ok}/{len(traps)}"
    return line


def _fmt(v) -> str:
    return json.dumps(v, default=str)


def render_report(runs: list[tuple[str, list[Result]]], agent_label: str, db_path: str) -> str:
    lines = [
        "# NYC Pulse analytics agent accuracy check",
        "",
        f"- Run at: {datetime.now():%Y-%m-%d %H:%M}",
        f"- Agent: {agent_label}",
        f"- Database: `{db_path}`",
        "",
        "| Run | Score |",
        "|---|---|",
    ]
    lines += [f"| {label} | {summarize(results)} |" for label, results in runs]
    for label, results in runs:
        lines += ["", f"## {label}", "", "| Question | Result |", "|---|---|"]
        icon = {"correct": "✅", "wrong": "❌ wrong", "sql_error": "⚠️ SQL error", "agent_error": "⚠️ agent error"}
        lines += [f"| {r.question} | {icon[r.status]} |" for r in results]
        misses = [r for r in results if r.status != "correct"]
        if misses:
            lines += ["", "### Misses", ""]
        for r in misses:
            lines += [
                f"**{r.id}**: {r.question}",
                f"- Why: {r.detail}",
                f"- Agent SQL: `{r.agent_sql}`" if r.agent_sql else "- Agent SQL: none",
                f"- Expected: {_fmt(r.expected)}",
                f"- Got: {_fmt(r.got)}",
                "",
            ]
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", default=os.environ.get("NYC_PULSE_DB", "nyc_pulse.duckdb"))
    p.add_argument("--provider", default="auto", choices=["auto", "anthropic", "openai", "reference"])
    p.add_argument("--model")
    defs = p.add_mutually_exclusive_group()
    defs.add_argument("--no-definitions", action="store_true", help="don't give the agent evals/definitions.md")
    defs.add_argument("--compare", action="store_true", help="run with and without definitions")
    p.add_argument("--only", nargs="*", help="question ids to run")
    p.add_argument("--out-dir", default=str(ROOT / "evals" / "results"))
    p.add_argument("--min-accuracy", type=float, help="exit 1 if accuracy (with definitions) is below this")
    args = p.parse_args(argv)

    if not Path(args.db).exists():
        raise SystemExit(f"database not found: {args.db} (run scripts/run_pipeline.py first)")

    questions = load_questions()
    if args.only:
        questions = [q for q in questions if q["id"] in set(args.only)]
    agent, label = pick_agent(args.provider, args.model, questions)

    modes = [True, False] if args.compare else [not args.no_definitions]
    runs = []
    for use_defs in modes:
        name = "With definitions" if use_defs else "Without definitions"
        results = run_eval(args.db, agent, questions, use_definitions=use_defs)
        runs.append((name, results))
        print(f"{name}: {summarize(results)}")
        for r in results:
            if r.status != "correct":
                print(f"  ✗ {r.id}: {r.detail}")

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "latest.md").write_text(render_report(runs, label, args.db))
    (out / "latest.json").write_text(json.dumps(
        {"agent": label, "runs": {name: [asdict(r) for r in res] for name, res in runs}},
        indent=2, default=str,
    ))
    print(f"Report: {out / 'latest.md'}")

    if args.min_accuracy is not None:
        gated = next((res for name, res in runs if name == "With definitions"), runs[0][1])
        if accuracy(gated) < args.min_accuracy:
            print(f"FAIL: accuracy {accuracy(gated):.0%} is below {args.min_accuracy:.0%}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
