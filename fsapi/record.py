"""Every prediction, kept and scored.

A tool that prints a probability and forgets it can never be shown to work.
This writes each one down with the fixture and the kickoff, and grades them
once the results exist — which is the only way to say whether any of it is
worth trusting, and the only honest basis for selling it.

One line per prediction, appended. A file that is only ever added to cannot
lose earlier records to a bad write.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

LOG = Path(__file__).resolve().parent.parent / "data" / "predictions.jsonl"


def remember(m: Dict[str, Any], p: Dict[str, Any], s: Dict[str, Any],
             call: str = "") -> None:
    """Write one down, before the match is played."""
    LOG.parent.mkdir(parents=True, exist_ok=True)

    row = {
        "saved_utc": int(time.time()),
        "match_id": m.get("match_id"),
        "kickoff_utc": m.get("kickoff_utc"),
        "competition": m.get("league_name"),
        "home_team_name": m.get("home_team_name"),
        "away_team_name": m.get("away_team_name"),
        "home": round(p["home"], 4),
        "draw": round(p["draw"], 4),
        "away": round(p["away"], 4),
        "expected_goals": round(p["expected_home_goals"] + p["expected_away_goals"], 2),
        "fitted_on": s.get("matches", 0),
        "ai_call": call,
    }

    # Not written twice. Re-pricing a fixture to look at it again should not
    # count as a second prediction, or the record flatters whatever gets
    # looked at most.
    for existing in load():
        if existing.get("match_id") == row["match_id"]:
            return

    with LOG.open("a") as f:
        f.write(json.dumps(row) + "\n")


def load() -> List[Dict[str, Any]]:
    if not LOG.exists():
        return []

    out = []
    for line in LOG.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def score(api) -> Dict[str, Any]:
    """Grade everything that has since been played.

    Two measures, because one is not enough. Hit rate is what people ask for
    and is easy to game by only predicting favourites. Brier score measures
    whether the probabilities themselves were right, which is the harder and
    more useful question — lower is better, and 0.25 is what you get by saying
    "one in three" to everything.
    """
    rows = load()

    if not rows:
        return {"predictions": 0}

    graded, hits, brier = 0, 0, 0.0
    pending = 0
    recent = []

    for r in rows:
        mid = r.get("match_id")
        if not mid:
            continue

        try:
            res = api.get(f"/v1/matches/{mid}")
        except Exception:
            continue

        m = res.get("data") or {}
        result = m.get("full_time_result")

        if result not in ("home", "draw", "away"):
            pending += 1
            continue

        graded += 1

        picked = max(("home", "draw", "away"), key=lambda k: r.get(k, 0))
        right = picked == result

        if right:
            hits += 1

        # Brier over all three outcomes, not just the one that happened.
        for k in ("home", "draw", "away"):
            actual = 1.0 if k == result else 0.0
            brier += (r.get(k, 0) - actual) ** 2

        recent.append({
            "match": f"{r.get('home_team_name')} v {r.get('away_team_name')}",
            "competition": r.get("competition"),
            "said": picked,
            "said_pct": r.get(picked, 0) * 100,
            "happened": result,
            "right": right,
            "score": f"{m.get('home_goals')}-{m.get('away_goals')}",
            "ai_call": r.get("ai_call", ""),
        })

    return {
        "predictions": len(rows),
        "graded": graded,
        "pending": pending,
        "hits": hits,
        "hit_rate": (hits / graded * 100) if graded else None,
        "brier": (brier / graded) if graded else None,
        "recent": recent[-12:],
    }
