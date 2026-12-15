"""Print the dbt lineage as a Mermaid flowchart (for the README) from dbt_project/target/manifest.json.

Run `dbt docs generate` (or any dbt command that writes the manifest) first, then:
    python scripts/render_lineage.py
"""
from pathlib import Path
import json
import sys

MANIFEST = Path(__file__).resolve().parent.parent / "dbt_project" / "target" / "manifest.json"
LAYER_ORDER = ["bronze", "silver", "gold", "consumers"]


def main() -> int:
    if not MANIFEST.exists():
        print(f"Missing {MANIFEST}; run dbt docs generate first.", file=sys.stderr)
        return 1
    m = json.loads(MANIFEST.read_text())

    nodes: dict[str, tuple[str, str]] = {}  # unique_id -> (layer, label)
    for uid, s in m["sources"].items():
        nodes[uid] = ("bronze", f"{s['schema']}.{s['name']}")
    for uid, n in m["nodes"].items():
        if n["resource_type"] == "model":
            name = n.get("alias") or n["name"]
            label = f"{n['schema']}.{name}"
            if n["config"].get("materialized") == "incremental":
                label += "<br/><i>incremental</i>"
            nodes[uid] = (n["schema"], label)
    for uid, e in m["exposures"].items():
        nodes[uid] = ("consumers", e.get("label") or e["name"])

    ids = {uid: f"n{i}" for i, uid in enumerate(sorted(nodes))}
    edges = []
    for uid, n in [*m["nodes"].items(), *m["exposures"].items()]:
        if uid not in nodes:
            continue
        for parent in n["depends_on"]["nodes"]:
            if parent in nodes:
                edges.append(f"    {ids[parent]} --> {ids[uid]}")

    out = ["flowchart LR"]
    for layer in LAYER_ORDER:
        members = sorted((label, uid) for uid, (lyr, label) in nodes.items() if lyr == layer)
        if not members:
            continue
        out.append(f'    subgraph {layer}["{layer.title()}"]')
        for label, uid in members:
            shape = f'(["{label}"])' if layer == "consumers" else f'["{label}"]'
            out.append(f"        {ids[uid]}{shape}")
        out.append("    end")
    out.extend(sorted(edges))
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
