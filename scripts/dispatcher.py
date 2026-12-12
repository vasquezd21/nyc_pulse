import json
import os
import re
import sys
import duckdb


def fetch_tonight_context(db_path: str = "nyc_pulse.duckdb") -> list[dict]:
    con = duckdb.connect(db_path, read_only=True)
    try:
        df = con.execute("""
            SELECT
                zone,
                reports_311,
                noise_reports,
                smoothed_noise_share,
                crashes,
                injured,
                injury_per_crash,
                now_temp_f,
                now_wet,
                feed_age_hours,
                lively_score,
                chill_score
            FROM gold.tonight_vibe
            ORDER BY lively_score DESC
        """).df()
    finally:
        con.close()
    return df.to_dict(orient="records")


def build_llm_prompt(user_query: str, rows: list[dict]) -> str:
    return (
        "You are the NYC Pulse Dispatcher for Astoria/LIC.\n"
        "Answer ONLY using the verified gold.tonight_vibe records below. "
        "Cite exact zone names, scores, and weather, and include a Caveat if feed_age_hours > 24h. "
        "Do not invent venues, scores, or zones not present in VERIFIED_DATA.\n\n"
        f"VERIFIED_DATA:\n{json.dumps(rows, indent=2)}\n\n"
        f"USER_QUERY: {user_query}"
    )


def recommend_tonight(db_path: str = "nyc_pulse.duckdb", mode: str = "both") -> str:
    rows = fetch_tonight_context(db_path)
    if not rows:
        return "No zone vibe data available in gold.tonight_vibe."

    by_lively = sorted(rows, key=lambda r: r["lively_score"], reverse=True)
    by_chill = sorted(rows, key=lambda r: r["chill_score"], reverse=True)

    max_age = max(float(r["feed_age_hours"]) for r in rows if r["feed_age_hours"] is not None)
    sample_temp = rows[0]["now_temp_f"]
    wet_label = "wet" if rows[0]["now_wet"] else "dry"

    lines = [
        f"Astoria / LIC Tonight Brief — Weather: {sample_temp}°F, {wet_label} | Max 311 feed age: {max_age:.1f}h"
    ]
    if max_age > 24.0:
        lines.append("Caveat: 311 activity data is older than 24h; refresh pipeline for fresher pulse.")

    if mode in ("both", "lively"):
        top_l = by_lively[0]
        lines.append(
            f"Top Lively: {top_l['zone']} (lively={top_l['lively_score']}, chill={top_l['chill_score']}, "
            f"311={top_l['reports_311']}, smoothed_noise={top_l['smoothed_noise_share']})"
        )

    if mode in ("both", "chill"):
        top_c = by_chill[0]
        lines.append(
            f"Top Chill: {top_c['zone']} (chill={top_c['chill_score']}, lively={top_c['lively_score']}, "
            f"311={top_c['reports_311']}, injury/crash={top_c['injury_per_crash']})"
        )

    return "\n".join(lines)


def validate_grounding(response_text: str, rows: list[dict]) -> tuple[bool, list[str]]:
    errors: list[str] = []
    valid_zones = {r["zone"] for r in rows}
    mentioned_zones = [z for z in valid_zones if z in response_text]
    if not mentioned_zones:
        errors.append("Response does not mention any verified zone from gold.tonight_vibe.")

    max_age = max(float(r["feed_age_hours"]) for r in rows if r["feed_age_hours"] is not None)
    if max_age > 24.0 and "caveat" not in response_text.lower() and "older than 24h" not in response_text.lower():
        errors.append("Response omitted stale-feed caveat despite feed_age_hours > 24h.")

    allowed_numbers = set()
    for r in rows:
        for key in ("lively_score", "chill_score", "now_temp_f", "smoothed_noise_share", "injury_per_crash", "reports_311"):
            if r.get(key) is not None:
                allowed_numbers.add(str(r[key]))
    allowed_numbers.update({"24", "24.0", f"{max_age:.1f}"})

    cited_scores = re.findall(r"(?:lively|chill)=([0-9]+(?:\.[0-9]+)?)", response_text)
    for num in cited_scores:
        if num not in allowed_numbers:
            errors.append(f"Cited ungrounded score value: {num}")

    return (len(errors) == 0, errors)


def ask_dispatcher(user_query: str = "Where's fun tonight?", db_path: str = "nyc_pulse.duckdb") -> str:
    rows = fetch_tonight_context(db_path)
    if not rows:
        return "No zone vibe data available in gold.tonight_vibe."

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        return recommend_tonight(db_path=db_path, mode="both")

    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key)
        prompt = build_llm_prompt(user_query, rows)
        completion = client.chat.completions.create(
            model=os.getenv("NYC_PULSE_MODEL", "gpt-4o-mini"),
            temperature=0.0,
            messages=[{"role": "user", "content": prompt}],
        )
        answer = completion.choices[0].message.content or ""
        is_valid, errs = validate_grounding(answer, rows)
        if not is_valid:
            fallback = recommend_tonight(db_path=db_path, mode="both")
            return f"{fallback}\n[Grounding guard triggered: {'; '.join(errs)}]"
        return answer
    except Exception:
        return recommend_tonight(db_path=db_path, mode="both")


if __name__ == "__main__":
    query = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "Where's fun tonight?"
    print(ask_dispatcher(query))
