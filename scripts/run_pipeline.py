from datetime import datetime
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
DBT = str(Path(sys.executable).parent / "dbt")  # dbt from the same venv
DBT_ARGS = ["--project-dir", "dbt_project", "--profiles-dir", "dbt_project"]
STEPS = [
    ("Ingest 311", [sys.executable, "scripts/ingest_311.py"]),
    ("Ingest Crashes", [sys.executable, "scripts/ingest_crashes.py"]),
    ("Ingest Weather", [sys.executable, "scripts/ingest_weather.py"]),
    ("dbt Build", [DBT, "--no-use-colors", "build", *DBT_ARGS]),
    ("Build Gold Vibe", [sys.executable, "scripts/build_gold.py"]),
    ("Log Vibe Snapshot", [sys.executable, "scripts/log_vibe_snapshot.py"]),
    ("Check Vibe Drift", [sys.executable, "scripts/check_drift.py"]),
    # Warns past 48h of 311 lag; fails past 96h (see _sources.yml / DECISIONS.md).
    ("dbt Source Freshness", [DBT, "--no-use-colors", "source", "freshness", *DBT_ARGS]),
    ("Run Pytest Suite", [sys.executable, "-m", "pytest", "-m", "not live"]),
]


def stamp() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def main() -> int:
    # flush=True keeps our headers ordered with child output when stdout is a file (launchd log)
    print(f"\n##### Pipeline run started {stamp()} #####", flush=True)
    for label, cmd in STEPS:
        print(f"\n=== {label} ===", flush=True)
        res = subprocess.run(cmd, cwd=ROOT, check=False)
        if res.returncode != 0:
            print(f"FAILED step '{label}' with exit code {res.returncode} at {stamp()}", file=sys.stderr, flush=True)
            return res.returncode
    print(f"\nPipeline and test suite succeeded at {stamp()}.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
