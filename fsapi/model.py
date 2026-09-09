"""The numbers.

A Poisson model over recent form: how many goals each side tends to score and
concede, adjusted for who they played and where. Fitted from the archive, so
every input is a row you can look at.

Deliberately simple, and deliberately not hidden. A model nobody can inspect
is a model nobody should trust, and the honest comparison is not against a
better model — it is against the market price, which is on the same rows.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

MAX_GOALS = 8


def _poisson(k: int, lam: float) -> float:
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam) * (lam ** k) / math.factorial(k)


def _weight(m: Dict[str, Any], now: int, half_life_days: int = 180) -> float:
    """How much this match still counts.

    A result from last week says more about a side than one from eighteen
    months ago, and treating them alike is the single easiest thing to get
    wrong here. Weight halves every six months, so a season-old match counts
    about a third of a recent one and nothing is ever discarded outright.
    """
    ko = m.get("kickoff_utc")

    if not ko or not now:
        return 1.0

    days = max(0, (now - ko) / 86400)
    return 0.5 ** (days / half_life_days)


def strengths(matches: List[Dict[str, Any]], half_life: int = 12) -> Dict[str, Any]:
    """Attack and defence per club, weighted towards recent matches.

    A result from forty games ago should not count the same as last week, so
    every match carries a weight that halves each `half_life` matches back.
    Twelve is about a third of a season — recent enough to follow form, long
    enough not to overreact to one bad afternoon.

    Every figure below is a weighted average: the counts are sums of weights
    rather than sums of matches.
    """
    scored: Dict[Any, list] = defaultdict(lambda: [0.0, 0.0])
    conceded: Dict[Any, list] = defaultdict(lambda: [0.0, 0.0])

    # Newest first, so position in this list is age measured in matches.
    ordered = sorted(matches, key=lambda m: m.get("kickoff_utc") or 0, reverse=True)

    home_goals = away_goals = weight_sum = 0.0
    played = 0

    for age, m in enumerate(ordered):
        h, a = m.get("home_team_id"), m.get("away_team_id")
        hg, ag = m.get("home_goals"), m.get("away_goals")

        if h is None or a is None or hg is None or ag is None:
            continue

        w = 0.5 ** (age / half_life)

        played += 1
        weight_sum += w
        home_goals += hg * w
        away_goals += ag * w

        scored[h][0] += hg * w
        scored[h][1] += w
        conceded[h][0] += ag * w
        conceded[h][1] += w
        scored[a][0] += ag * w
        scored[a][1] += w
        conceded[a][0] += hg * w
        conceded[a][1] += w

    if played < 20 or weight_sum <= 0:
        return {}

    avg_home = home_goals / weight_sum
    avg_away = away_goals / weight_sum
    avg_any = (home_goals + away_goals) / (weight_sum * 2)

    out = {"avg_home": avg_home, "avg_away": avg_away, "matches": played,
           "half_life": half_life, "attack": {}, "defence": {}}

    for team, (goals, w) in scored.items():
        # Shrunk towards the average on the weight behind it, so a club with
        # four recent matches does not get a strength off one good week.
        shrink = w / (w + 4)
        out["attack"][team] = 1 + shrink * (((goals / w) / avg_any) - 1) if w else 1.0

    for team, (goals, w) in conceded.items():
        shrink = w / (w + 4)
        out["defence"][team] = 1 + shrink * (((goals / w) / avg_any) - 1) if w else 1.0

    return out


def situation(matches: List[Dict[str, Any]], team_id, km: float,
              rest_days: Optional[int]) -> Dict[str, Any]:
    """How this club has done in this sort of situation lately.

    Not "does travel matter in general" — the travel study answered that and
    found the market already prices it. This is narrower and more useful: how
    has *this* club done on trips of about this length, and on about this much
    rest, weighted so recent evidence counts for more.

    It is reported rather than folded into the probability. A sample of four
    similar trips is worth seeing and not worth adjusting a model by, and the
    difference between those two things is where most tipping services go
    wrong.
    """
    import time as _t

    now = int(_t.time())

    similar_travel = []
    similar_rest = []

    ordered = sorted([m for m in matches if m.get("kickoff_utc")],
                     key=lambda m: m["kickoff_utc"])

    last_seen = {}

    for m in ordered:
        h, a = m.get("home_team_id"), m.get("away_team_id")
        hg, ag = m.get("home_goals"), m.get("away_goals")

        if hg is None or ag is None:
            continue

        for tid, at_home in ((h, True), (a, False)):
            if tid != team_id:
                continue

            mine = hg if at_home else ag
            theirs = ag if at_home else hg
            pts = 3 if mine > theirs else 1 if mine == theirs else 0

            # A trip of a broadly similar length. Within half again either
            # way, because "the same distance" is not a thing that repeats.
            trip = m.get("away_travel_km")
            if not at_home and km and trip and 0.6 * km <= trip <= 1.6 * km:
                similar_travel.append((pts, _weight(m, now), trip))

            gap = None
            if tid in last_seen:
                gap = int((m["kickoff_utc"] - last_seen[tid]) / 86400)

            if rest_days is not None and gap is not None and abs(gap - rest_days) <= 2:
                similar_rest.append((pts, _weight(m, now), gap))

        for tid in (h, a):
            if tid is not None:
                last_seen[tid] = m["kickoff_utc"]

    def summarise(rows):
        if len(rows) < 3:
            return None
        total_w = sum(w for _, w, _ in rows) or 1
        return {
            "matches": len(rows),
            "points_per_game": round(sum(p * w for p, w, _ in rows) / total_w, 2),
            "typical": round(sum(v * w for _, w, v in rows) / total_w),
        }

    return {"on_similar_trips": summarise(similar_travel),
            "on_similar_rest": summarise(similar_rest)}


def predict(home_id: Any, away_id: Any, s: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Probabilities for one fixture."""
    if not s or home_id not in s["attack"] or away_id not in s["attack"]:
        return None

    lam_home = s["avg_home"] * s["attack"][home_id] * s["defence"][away_id]
    lam_away = s["avg_away"] * s["attack"][away_id] * s["defence"][home_id]

    home = draw = away = 0.0
    over25 = 0.0
    btts = 0.0

    for hg in range(MAX_GOALS + 1):
        for ag in range(MAX_GOALS + 1):
            p = _poisson(hg, lam_home) * _poisson(ag, lam_away)

            if hg > ag:
                home += p
            elif hg == ag:
                draw += p
            else:
                away += p

            if hg + ag > 2.5:
                over25 += p
            if hg > 0 and ag > 0:
                btts += p

    total = home + draw + away
    if total <= 0:
        return None

    return {
        "home": home / total,
        "draw": draw / total,
        "away": away / total,
        "over_2_5": over25 / total,
        "btts": btts / total,
        "expected_home_goals": round(lam_home, 2),
        "expected_away_goals": round(lam_away, 2),
    }


def edge(p: float, price: Optional[float], book: float = 1.0) -> Optional[float]:
    """Our probability against the market's, in percentage points.

    Positive means we think it is likelier than the price implies. It does not
    mean it is a bet: the market is right far more often than a model fitted on
    a few hundred matches, and this exists to show where the two disagree
    rather than to recommend anything.
    """
    if not price or price <= 1.0:
        return None

    implied = (1 / price) / (book if book and book > 0 else 1.0)
    return (p - implied) * 100

def from_clubs(api, home_id, away_id, matches: int = 40) -> tuple:
    """Fit on the two clubs' own recent matches — when that is honest.

    Fitting on the competition breaks the moment a cup is involved, because a
    club new to it has no history there. So each club's last N matches are
    pulled across every competition and pooled.

    That works when both clubs play the same standard of opposition, and only
    then. Strength here is measured against the pool average, and the pool has
    no idea that a goal in one league is harder to score than a goal in
    another.

    Manchester United against Sabah FA is the case that proves it. Sabah score
    freely in Malaysia; United score less often against Premier League
    defences. Pool the two and the arithmetic makes Sabah the better side —
    confidently, and completely wrongly.

    So a fixture between clubs with no competition in common is refused. The
    honest answer to "how would these two do" across leagues needs a measure of
    league strength that this does not have, and a confident wrong number is
    worse than no number.

    Returns (pool, strengths, counts, shared) — shared being False when the two
    clubs have not met the same opposition.
    """
    pool = []
    seen = set()
    counts = {}
    comps = {}

    for tid in (home_id, away_id):
        if tid is None:
            continue

        rows = api.get("/v1/matches", team_id=tid, status="finished",
                       limit=matches, sort="-kickoff_utc")["data"] or []

        counts[tid] = len(rows)
        comps[tid] = {m.get("league_id") for m in rows if m.get("league_id")}

        for m in rows:
            mid = m.get("match_id")
            if mid not in seen:
                seen.add(mid)
                pool.append(m)

    # Do they play anyone in common? A shared competition is the cheapest
    # proof that the pool is measuring one standard rather than two.
    shared = bool(len(comps) == 2 and set.intersection(*comps.values()))

    if len(pool) < 12:
        return [], {}, counts, shared

    return pool, strengths(pool), counts, shared


def league_only(api, league_id, season: int, minimum: int = 20) -> tuple:
    """Fit on one competition, which is right when both clubs are in it.

    Everyone in a league plays roughly the same opposition, so a strength
    measured against the league average means something. This is the good case
    and should be preferred wherever it applies.
    """
    for year in (season, season - 1):
        rows = list(api.walk("/v1/matches", league_id=league_id, season=year,
                             status="finished"))
        if len(rows) >= minimum:
            return rows, strengths(rows), year

    return [], {}, season


def context(pool: list, home_id, away_id, home_name: str, away_name: str) -> dict:
    """The evidence behind the numbers.

    A model handed only probabilities can do nothing but restate them, which
    reads as padding. Handed the form underneath — recent results, goals, home
    and away splits, previous meetings — it can say why, and that is the part
    worth reading.
    """
    def side(tid):
        played = [m for m in pool
                  if m.get("home_team_id") == tid or m.get("away_team_id") == tid]
        played.sort(key=lambda m: m.get("kickoff_utc") or 0, reverse=True)

        w = d = l = gf = ga = 0
        form = []
        home_pts = away_pts = home_n = away_n = 0

        for m in played:
            at_home = m.get("home_team_id") == tid
            mine = m.get("home_goals") if at_home else m.get("away_goals")
            theirs = m.get("away_goals") if at_home else m.get("home_goals")

            if mine is None or theirs is None:
                continue

            gf += mine
            ga += theirs

            if mine > theirs:
                w += 1
                pts = 3
                mark = "W"
            elif mine == theirs:
                d += 1
                pts = 1
                mark = "D"
            else:
                l += 1
                pts = 0
                mark = "L"

            if len(form) < 6:
                form.append(mark)

            if at_home:
                home_pts += pts
                home_n += 1
            else:
                away_pts += pts
                away_n += 1

        n = w + d + l

        return {
            "played": n,
            "record": f"{w}W {d}D {l}L",
            "form": "".join(form) or "—",
            "goals_for_per_game": round(gf / n, 2) if n else None,
            "goals_against_per_game": round(ga / n, 2) if n else None,
            "home_points_per_game": round(home_pts / home_n, 2) if home_n else None,
            "away_points_per_game": round(away_pts / away_n, 2) if away_n else None,
            "clean_sheets": sum(
                1 for m in played
                if (m.get("away_goals") if m.get("home_team_id") == tid
                    else m.get("home_goals")) == 0),
        }

    # Previous meetings, which are the one thing an average cannot show.
    h2h = []
    for m in pool:
        ids = {m.get("home_team_id"), m.get("away_team_id")}
        if ids == {home_id, away_id} and m.get("home_goals") is not None:
            h2h.append(f"{m.get('home_team_name')} {m.get('home_goals')}-"
                       f"{m.get('away_goals')} {m.get('away_team_name')}")

    return {
        "home": {"name": home_name, **side(home_id)},
        "away": {"name": away_name, **side(away_id)},
        "meetings": h2h[:4],
    }


def scorelines(home_id, away_id, s: dict, top: int = 5) -> list:
    """The likeliest exact scores.

    The same Poisson grid the win probabilities come from, read a different
    way. Nothing new is fetched and nothing new is assumed — it is the same
    arithmetic answering a different question, which is the honest way to say
    more without claiming more.
    """
    if not s or home_id not in s["attack"] or away_id not in s["attack"]:
        return []

    lam_h = s["avg_home"] * s["attack"][home_id] * s["defence"][away_id]
    lam_a = s["avg_away"] * s["attack"][away_id] * s["defence"][home_id]

    grid = []
    for hg in range(0, 7):
        for ag in range(0, 7):
            grid.append((hg, ag, _poisson(hg, lam_h) * _poisson(ag, lam_a)))

    total = sum(g[2] for g in grid) or 1
    grid.sort(key=lambda g: g[2], reverse=True)

    return [{"score": f"{h}-{a}", "probability": p / total} for h, a, p in grid[:top]]


def match_shape(api, home_id, away_id, season=None) -> dict:
    """Corners, cards and fouls, from what each club has actually produced.

    These come from collected match statistics rather than from results, so
    they exist only where somebody recorded them. Where they do, they are the
    part of a match nobody else can tell you about in advance — and unlike the
    scoreline they are fairly stable, which is what makes a range meaningful.

    Both clubs' averages are added, because a match is played by two.
    """
    out = {}

    for tid, side in ((home_id, "home"), (away_id, "away")):
        if tid is None:
            continue

        try:
            res = api.get(f"/v1/teams/{tid}/match-stats",
                          **({"season": season} if season else {}))
        except Exception:
            continue

        data = res.get("data") or {}
        avgs = data.get("averages") or {}

        if not avgs:
            continue

        out[side] = {
            "matches": data.get("matches_with_statistics", 0),
            "corners": (avgs.get("corners") or {}).get("average"),
            "yellow": (avgs.get("yellow_cards") or {}).get("average"),
            "fouls": (avgs.get("fouls") or {}).get("average"),
            "shots": (avgs.get("shots_total") or {}).get("average"),
            "on_target": (avgs.get("shots_on_target") or {}).get("average"),
            "possession": (avgs.get("possession_pct") or {}).get("average"),
        }

    if not out:
        return {}

    def combined(field):
        vals = [v.get(field) for v in out.values() if v.get(field) is not None]
        return round(sum(vals), 1) if len(vals) == 2 else None

    return {
        "per_club": out,
        "match": {
            "corners": combined("corners"),
            "yellow_cards": combined("yellow"),
            "fouls": combined("fouls"),
            "shots": combined("shots"),
        },
    }


def table_places(api, league_id, season, home_id, away_id) -> dict:
    """Where each club sits, and how far into the season it is.

    A probability with no context reads as a guess. "Second, 4 played" and
    "second, 30 played" are the same position and completely different claims,
    so the games played matters as much as the place does.
    """
    if not league_id or not season:
        return {}

    try:
        res = api.get(f"/v1/standings/{league_id}/{season}")
    except Exception:
        return {}

    rows = res.get("data") or []

    if isinstance(rows, dict):
        rows = rows.get("standings") or rows.get("table") or []

    out = {}

    for r in rows:
        tid = r.get("team_id")
        if tid not in (home_id, away_id):
            continue

        out["home" if tid == home_id else "away"] = {
            "position": r.get("position") or r.get("rank"),
            "played": r.get("played") or r.get("matches_played"),
            "points": r.get("points"),
            "goal_difference": r.get("goal_difference") or r.get("goal_diff"),
            "form": r.get("form"),
        }

    return out


def travel_profile(pool: list, team_id, km: int, band: int = 120) -> dict:
    """How this club has actually done on trips like this one.

    Not "does travel matter" in general — our own study found the market has
    that priced. This is narrower and more useful: how has *this* club fared
    on journeys of roughly this length lately, against how they do at home.

    Recency-weighted like everything else, because a club that travelled badly
    two years ago under a different manager is not evidence about Saturday.
    """
    away = []
    home = []

    ordered = sorted(pool, key=lambda m: m.get("kickoff_utc") or 0, reverse=True)

    for age, m in enumerate(ordered):
        hg, ag = m.get("home_goals"), m.get("away_goals")
        if hg is None or ag is None:
            continue

        w = 0.5 ** (age / 12)

        if m.get("away_team_id") == team_id:
            trip = m.get("away_travel_km")
            pts = 3 if ag > hg else 1 if ag == hg else 0
            away.append((trip, pts, w))
        elif m.get("home_team_id") == team_id:
            pts = 3 if hg > ag else 1 if hg == ag else 0
            home.append((pts, w))

    def avg(rows, idx):
        num = sum(r[idx] * r[-1] for r in rows)
        den = sum(r[-1] for r in rows)
        return round(num / den, 2) if den else None

    similar = [r for r in away if r[0] is not None and abs(r[0] - km) <= band]

    return {
        "km": km,
        "home_ppg": avg(home, 0) if home else None,
        "away_ppg": avg(away, 1) if away else None,
        "similar_trips": len(similar),
        "similar_ppg": avg(similar, 1) if len(similar) >= 3 else None,
    }


def rest_days(pool: list, team_id, kickoff: int) -> int:
    """Days since this club last played. Zero when it cannot be worked out."""
    last = 0

    for m in pool:
        if team_id not in (m.get("home_team_id"), m.get("away_team_id")):
            continue
        ko = m.get("kickoff_utc") or 0
        if 0 < ko < kickoff:
            last = max(last, ko)

    return int((kickoff - last) / 86400) if last else 0


def adjust(p: dict, home_rest: int, away_rest: int, trip: dict) -> dict:
    """Nudge the probabilities for rest and for the journey.

    Small on purpose. These are real effects and modest ones, and a model that
    swings ten points on three days rest would be inventing a certainty nobody
    has. The shifts here are a point or two, which is about their size.

    Applied to the goal expectations rather than the outcome probabilities, so
    the three still sum correctly afterwards.
    """
    lam_h = p["expected_home_goals"]
    lam_a = p["expected_away_goals"]
    notes = []

    # Short rest costs a little. Two days or fewer is the case worth naming;
    # anything above four is a normal week.
    if home_rest and home_rest <= 2:
        lam_h *= 0.94
        notes.append(f"home on {home_rest} days rest")
    if away_rest and away_rest <= 2:
        lam_a *= 0.94
        notes.append(f"away on {away_rest} days rest")

    # A club that has genuinely struggled on trips this long gets marked down
    # for it — but only where there are enough of them to mean anything.
    if trip and trip.get("similar_ppg") is not None and trip.get("away_ppg"):
        gap = trip["similar_ppg"] - trip["away_ppg"]

        if abs(gap) >= 0.3:
            lam_a *= 1 + max(-0.08, min(0.08, gap * 0.08))
            worse = "worse" if gap < 0 else "better"
            notes.append(f"away side {worse} than usual on {trip['km']}km trips "
                         f"({trip['similar_trips']} of them)")

    if lam_h == p["expected_home_goals"] and lam_a == p["expected_away_goals"]:
        return {**p, "adjusted": False, "notes": []}

    home = draw = away = over25 = btts = 0.0

    for hg in range(MAX_GOALS + 1):
        for ag in range(MAX_GOALS + 1):
            q = _poisson(hg, lam_h) * _poisson(ag, lam_a)

            if hg > ag:
                home += q
            elif hg == ag:
                draw += q
            else:
                away += q

            if hg + ag > 2.5:
                over25 += q
            if hg > 0 and ag > 0:
                btts += q

    total = home + draw + away or 1

    return {
        "home": home / total,
        "draw": draw / total,
        "away": away / total,
        "over_2_5": over25 / total,
        "btts": btts / total,
        "expected_home_goals": round(lam_h, 2),
        "expected_away_goals": round(lam_a, 2),
        "adjusted": True,
        "notes": notes,
    }
