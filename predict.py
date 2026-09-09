#!/usr/bin/env python3
"""footballsoccerapi.com — fixture probabilities, explained.

    python3 predict.py

Everything is a menu. It asks for what it needs the first time, remembers it,
and never asks again.

How the two halves divide:

  * The **probability** is computed from the archive with a Poisson model you
    can read in fsapi/model.py. Every input is a row you can look up.
  * The **explanation** comes from whichever language model you point it at,
    and is given the numbers rather than asked to invent them.

That split is the whole design. Language models are fluent about likelihood
and poor at estimating it, so asking one for a win percentage gets you a
confident figure with nothing behind it. Better to compute the number and let
the model do the part it is actually good at.

Works with no model configured at all. The numbers are the product.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fsapi import config, model, providers, record, tui          # noqa: E402
from fsapi.api import Api, ApiError                 # noqa: E402


class C:
    """Colour, when there is a terminal to put it on.

    Turned off entirely when the output is piped or redirected, so a log file
    does not fill with escape codes.
    """

    _on = sys.stdout.isatty()

    RESET = "\033[0m" if _on else ""
    DIM   = "\033[2m" if _on else ""
    BOLD  = "\033[1m" if _on else ""
    GREEN = "\033[38;5;42m" if _on else ""
    BLUE  = "\033[38;5;39m" if _on else ""
    AMBER = "\033[38;5;214m" if _on else ""
    RED   = "\033[38;5;203m" if _on else ""
    GREY  = "\033[38;5;245m" if _on else ""

    @classmethod
    def edge(cls, v: float) -> str:
        """Green when the model is above the market, amber when below.

        Only past a point worth noticing. Colouring a difference of 0.3 the
        same as one of 6 would make the table look meaningful everywhere.
        """
        if abs(v) < 2:
            return cls.GREY
        return cls.GREEN if v > 0 else cls.AMBER


LINE = "=" * 74
THIN = "-" * 74


# --------------------------------------------------------------------- input

def ask(prompt: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    try:
        got = input(f"{prompt}{suffix}: ").strip()
    except (EOFError, KeyboardInterrupt):
        print("\nStopped.")
        sys.exit(0)
    return got or default


def choose(title: str, options: list) -> str:
    """Arrow keys where the terminal allows it, a numbered list where it does not."""
    picked = tui.select(title, options)

    if picked is None:
        print("\n  Nothing chosen.\n")
        sys.exit(0)

    return picked


def yes(prompt: str, default: bool = True) -> bool:
    got = ask(f"{prompt} (y/n)", "y" if default else "n").lower()
    return got.startswith("y")


# --------------------------------------------------------------------- setup

def setup_key(force: bool = False) -> None:
    """The footballsoccerapi.com key, on its own."""
    key = config.get("fsapi_key")

    if key and not force:
        print(f"\n  Key already saved ({key[:12]}…).")
        return

    print("\n  A key for footballsoccerapi.com. A free one takes a minute and")
    print("  needs no card: https://footballsoccerapi.com/free-key")

    if key:
        print(f"\n  {C.GREY}Currently: {key[:12]}…{C.RESET}")

    entered = ask("\n  Paste your key (or enter to keep the current one)").strip()

    if not entered:
        if not key:
            print("  Nothing entered.")
        return

    print("\n  Checking it…")

    try:
        usage = Api(entered, use_cache=False).check()
    except ApiError as err:
        print(f"\n  {C.AMBER}That key did not work: {err}{C.RESET}")
        print("  Nothing was saved.")
        return

    plan = str(usage.get("plan") or usage.get("plan_name") or "unknown")

    config.put("fsapi_key", entered)
    config.put("plan", plan)

    print(f"  {C.GREEN}Key works. Plan: {plan}.{C.RESET}")

    if "free" in plan.lower():
        plan_ok()


def setup_model(force: bool = False) -> None:
    """The AI service and which model of it, on its own."""
    provider = choose("Which model service?", providers.menu())
    config.put("provider", provider)

    if provider == "none":
        print("\n  No model. Numbers only, which is the honest half anyway.")
        return

    spec = providers.PROVIDERS[provider]
    existing = config.get(spec["key_name"])

    if existing and not force:
        print(f"\n  Key for {spec['label']} already saved.")
    else:
        print(f"\n  {spec['label']} keys start {spec['key_hint']}")
        print(f"  Get one: {spec['get_key']}")

        if existing:
            print(f"  {C.GREY}One is already saved — enter to keep it.{C.RESET}")

        mk = ask("\n  Paste it (or enter to skip)").strip()

        if mk:
            config.put(spec["key_name"], mk)
            print(f"  {C.GREEN}Saved.{C.RESET}")
        elif not existing:
            config.put("provider", "none")
            print("  Skipped. Numbers only.")
            return

    models = spec.get("models") or []

    if models:
        current = config.get(f"{provider}_model") or providers.default_model(provider)

        options = [(m, m + ("   (default)" if i == 0 else ""))
                   for i, m in enumerate(models)]
        options.append(("custom", "Something else — type the name"))

        print(f"\n  {C.GREY}Currently: {current}{C.RESET}")
        chosen = choose(f"Which {spec['label']} model?", options)

        if chosen == "custom":
            chosen = ask("  Model name", current).strip() or current

        config.put(f"{provider}_model", chosen)
        print(f"  {C.GREEN}Using {chosen}.{C.RESET}")

    # How much room the answer gets. It matters more than it looks: a
    # reasoning model that runs out mid-thought returns nothing at all.
    current_tokens = (int(config.get(f"{provider}_tokens") or 0)
                      or providers.default_tokens(provider))

    print(f"\n  {C.GREY}Answer budget: {current_tokens:,} tokens{C.RESET}")

    if provider == "minimax":
        print(f"  {C.GREY}MiniMax bills per request on a plan, so there is nothing to "
              f"save by{C.RESET}")
        print(f"  {C.GREY}capping this.{C.RESET}")
    else:
        print(f"  {C.GREY}{spec['label']} bills per token, so this is what you pay for."
              f"{C.RESET}")

    if yes("  Change it?", False):
        entered = ask("  Tokens", str(current_tokens)).strip()
        if entered.isdigit() and int(entered) >= 200:
            config.put(f"{provider}_tokens", int(entered))
            print(f"  {C.GREEN}Using {int(entered):,}.{C.RESET}")
        else:
            print("  Left as it was.")


def setup(force: bool = False) -> None:
    """First run does both. After that, whichever one is wanted."""
    print(f"\n{LINE}\nSetup\n{LINE}")

    if not config.get("fsapi_key"):
        setup_key()
        if config.get("fsapi_key"):
            setup_model()
    else:
        what = choose("What would you like to change?", [
            ("key",   "The footballsoccerapi.com key"),
            ("model", "The AI service and model"),
            ("both",  "Both"),
            ("back",  "Nothing — go back"),
        ])

        if what == "back":
            return
        if what in ("key", "both"):
            setup_key(force=True)
        if what in ("model", "both"):
            setup_model(force=True)

    print(f"\n{THIN}")
    print(f"  Settings are in {config.CONFIG.name}, and you can delete it any time.")


def spinner(label: str):
    """Something moving while a model thinks.

    Returns a function to call when the work is done. It waits for the drawing
    thread to clear its own line before returning — setting a flag and carrying
    on leaves the spinner frozen on screen, which is what happened the first
    time this was written.
    """
    import itertools
    import threading

    stop = threading.Event()
    width = len(label) + 14

    def spin() -> None:
        for ch in itertools.cycle("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"):
            if stop.is_set():
                break
            sys.stdout.write(f"\r  {C.BLUE}{ch}{C.RESET} {label}…   ")
            sys.stdout.flush()
            stop.wait(0.08)

        sys.stdout.write("\r" + " " * width + "\r")
        sys.stdout.flush()

    if not C._on:
        # No terminal, so say it once rather than animating into a log file.
        print(f"  {label}…")
        return lambda: None

    t = threading.Thread(target=spin, daemon=True)
    t.start()

    def done() -> None:
        stop.set()
        t.join(timeout=1.0)

    return done


def refuse(m: dict, why: list) -> None:
    """A fixture we will not price, said clearly enough to be believed."""
    tie = f"{m.get('home_team_name')} v {m.get('away_team_name')}"

    print()
    print(f"  {C.AMBER}┌{'─' * 70}┐{C.RESET}")
    print(f"  {C.AMBER}│{C.RESET} {C.BOLD}Not priced{C.RESET}"
          f"{' ' * (69 - 11)}{C.AMBER}│{C.RESET}")
    print(f"  {C.AMBER}│{C.RESET} {tie[:68]:<68} {C.AMBER}│{C.RESET}")
    print(f"  {C.AMBER}├{'─' * 70}┤{C.RESET}")

    for line in why:
        print(f"  {C.AMBER}│{C.RESET} {C.GREY}{line[:68]:<68}{C.RESET} {C.AMBER}│{C.RESET}")

    bf = m.get("betfair") or {}
    if bf.get("home_kickoff_price"):
        prices = (f"Market: {bf.get('home_kickoff_price')} / "
                  f"{bf.get('draw_kickoff_price')} / {bf.get('away_kickoff_price')}")
        print(f"  {C.AMBER}│{C.RESET} {C.BLUE}{prices[:68]:<68}{C.RESET} {C.AMBER}│{C.RESET}")

    print(f"  {C.AMBER}└{'─' * 70}┘{C.RESET}")
    print()


def as_json(m: dict, p: dict, s: dict, how: str, counts: dict) -> dict:
    """The same answer, as data.

    Everything the pretty output shows, in the shape a script would want —
    including how it was fitted, because a probability without its provenance
    is the thing this tool exists not to produce.
    """
    bf = m.get("betfair") or {}
    book = m.get("kickoff_book_pct") or 1.0

    market = {}
    difference = {}

    for key, price_key in (("home", "home_kickoff_price"),
                           ("draw", "draw_kickoff_price"),
                           ("away", "away_kickoff_price")):
        price = bf.get(price_key)
        market[key] = price
        gap = model.edge(p[key], price, book)
        difference[key] = round(gap, 2) if gap is not None else None

    ordered = sorted((p["home"], p["draw"], p["away"]), reverse=True)

    return {
        "match_id": m.get("match_id"),
        "kickoff_utc": m.get("kickoff_utc"),
        "kickoff_date": m.get("kickoff_date"),
        "competition": m.get("league_name"),
        "country": m.get("country_name"),
        "home_team_name": m.get("home_team_name"),
        "away_team_name": m.get("away_team_name"),
        "model": {
            "home": round(p["home"], 4),
            "draw": round(p["draw"], 4),
            "away": round(p["away"], 4),
            "over_2_5": round(p["over_2_5"], 4),
            "both_to_score": round(p["btts"], 4),
            "expected_home_goals": p["expected_home_goals"],
            "expected_away_goals": p["expected_away_goals"],
            "expected_total_goals": round(p["expected_home_goals"]
                                          + p["expected_away_goals"], 2),
        },
        "market_price": market,
        "difference_points": difference,
        "fit": {
            "matches": s.get("matches", 0),
            "source": how,
            "per_club": {str(k): v for k, v in (counts or {}).items()},
            "confidence": ("solid" if s.get("matches", 0) >= 200
                           else "reasonable" if s.get("matches", 0) >= 60 else "thin"),
            "margin_points": round((ordered[0] - ordered[1]) * 100, 1),
        },
    }


def price_one(api: Api, m: dict, explaining: bool = True,
              as_data: bool = False):
    """One fixture, fitted the best way available for it.

    Returns the result as a dict when as_data, otherwise prints it and returns
    whether it worked.
    """
    home_id, away_id = m.get("home_team_id"), m.get("away_team_id")
    league_id, season = m.get("league_id"), m.get("season_start_year")

    s, year, counts, how = {}, 0, {}, ""
    p = None

    if league_id and season:
        _, s, year = model.league_only(api, league_id, int(season))
        if s:
            p = model.predict(home_id, away_id, s)
            how = f"{m.get('league_name', 'the competition')} {year}"

    if p is None:
        _, s, counts, shared = model.from_clubs(api, home_id, away_id)

        if s and not shared:
            why = ["These two have no competition in common, so their records are",
                   "against different standards of opposition. Comparing them makes",
                   "whoever plays the weaker league look like the better side —",
                   "which is worse than saying nothing.",
                   "",
                   "Cross-league ties need a measure of league strength. This has none."]

            if as_data:
                return {"match_id": m.get("match_id"), "priced": False,
                        "reason": "cross_league",
                        "detail": " ".join(x for x in why if x)}
            refuse(m, why)
            return False

        if not s:
            have = " and ".join(str(v) for v in counts.values()) or "none"
            if as_data:
                return {"match_id": m.get("match_id"), "priced": False,
                        "reason": "not_enough_history",
                        "detail": f"{have} finished matches between them"}
            refuse(m, [f"Only {have} finished matches between them.",
                       "A club new to the archive does this, and so does one that",
                       "has barely played."])
            return False

        p = model.predict(home_id, away_id, s)
        how = "recent form, both clubs"

    if p is None:
        if as_data:
            return {"match_id": m.get("match_id"), "priced": False,
                    "reason": "no_record", "detail": f"no record in {how}"}
        refuse(m, ["Neither the competition nor their own form has enough on",
                   "one of these clubs to say anything."])
        return False

    if as_data:
        out = as_json(m, p, s, how, counts)
        out["priced"] = True
        return out

    # Everything is gathered before anything is printed, so the adjustments
    # are applied to the numbers shown rather than to a copy nobody sees.
    #
    # Rest and travel need the clubs' own recent fixtures, so the pool is
    # fetched once here and reused for the explanation below. It is cached, so
    # the second call costs nothing.
    pool, _, _, _ = model.from_clubs(api, home_id, away_id)
    ko = m.get("kickoff_utc") or 0

    trip = model.travel_profile(pool or [], away_id,
                                m.get("away_travel_km") or 0) if ko else {}

    p = model.adjust(p,
                     model.rest_days(pool or [], home_id, ko) if ko else 0,
                     model.rest_days(pool or [], away_id, ko) if ko else 0,
                     trip)

    scores = model.scorelines(home_id, away_id, s)
    shape = model.match_shape(api, home_id, away_id, m.get("season_start_year"))
    places = model.table_places(api, league_id, season, home_id, away_id)
    call = ""

    print(show(m, p, s, year, counts, how, places))

    if explaining:
        ctx = model.context(pool or [], home_id, away_id,
                            m.get("home_team_name", "Home"),
                            m.get("away_team_name", "Away"))
        ctx["shape"] = shape
        ctx["scorelines"] = scores
        ctx["places"] = places
        ctx["trip"] = trip
        call = explain(m, p, s, ctx) or ""

    print(verdict(m, p, s, scores, shape, call))

    # Written down before it can be forgotten. A prediction nobody kept is a
    # prediction nobody can check.
    record.remember(m, p, s, call)
    return True


def verdict(fixture: dict, p: dict, s: dict, scores: list = None,
            shape: dict = None, call: str = "") -> str:
    """The call, then what the match itself might look like."""
    W = 72
    home = (fixture.get("home_team_name") or "Home")[:22]
    away = (fixture.get("away_team_name") or "Away")[:22]

    def line(text: str) -> str:
        plain = re.sub(r"\033\[[0-9;]*m", "", text)
        if len(plain) > W:
            text = plain[:W - 1] + "…"
            plain = text
        return f"  {C.GREY}│{C.RESET} {text}{' ' * (W - len(plain))} {C.GREY}│{C.RESET}"

    def rule() -> str:
        return f"  {C.GREY}├{'─' * (W + 2)}┤{C.RESET}"

    o = ["", f"  {C.GREY}┌{'─' * (W + 2)}┐{C.RESET}"]

    # ---- the call, first, because it is the answer
    picks = [(home, p["home"], C.GREEN), ("Draw", p["draw"], C.BLUE),
             (away, p["away"], C.AMBER)]
    picks.sort(key=lambda r: r[1], reverse=True)

    top, second = picks[0], picks[1]
    margin = (top[1] - second[1]) * 100

    o.append(line(f"{C.BOLD}The call{C.RESET}"))
    o.append(rule())

    o.append(line(f"{top[2]}{C.BOLD}{top[0]}{C.RESET}  "
                  f"{top[2]}{C.BOLD}{top[1] * 100:.1f}%{C.RESET}"))
    o.append(line(f"{C.GREY}then {second[0]} at {second[1] * 100:.1f}%, "
                  f"{picks[2][0]} at {picks[2][1] * 100:.1f}%{C.RESET}"))

    if margin >= 20:
        sure, mark = "a strong lean", C.GREEN
    elif margin >= 10:
        sure, mark = "a clear lean", C.BLUE
    elif margin >= 4:
        sure, mark = "a slight lean", C.AMBER
    else:
        sure, mark = "too close to call", C.AMBER

    o.append(line(""))
    o.append(line(f"{mark}{sure.capitalize()}{C.RESET} {C.GREY}— {margin:.1f} points "
                  f"between the top two{C.RESET}"))

    if call:
        o.append(line(""))
        for chunk in [call[i:i + 68] for i in range(0, len(call), 68)]:
            o.append(line(f"{C.BLUE}{chunk}{C.RESET}"))

    # ---- the scoreline
    if scores:
        o.append(rule())
        o.append(line(f"{C.GREY}Likeliest scores{C.RESET}"))

        widest = max(sl["probability"] for sl in scores)

        for sl in scores[:5]:
            pct = sl["probability"] * 100
            # Scaled to the biggest bar rather than to a fixed percentage, so
            # five near-identical scores still look different from each other.
            filled = max(1, int(round(sl["probability"] / widest * 22)))
            bar = "█" * filled + f"{C.GREY}{'░' * (22 - filled)}{C.RESET}"
            o.append(line(f"  {C.BOLD}{sl['score']:<5}{C.RESET} {C.GREEN}{bar}{C.RESET}"
                          f" {pct:>5.1f}%"))

        o.append(line(""))
        o.append(line(f"{C.GREY}The likeliest is only "
                      f"{scores[0]['probability'] * 100:.0f}% — exact scores are hard."
                      f"{C.RESET}"))

    # ---- and what the game should look like
    goals = p["expected_home_goals"] + p["expected_away_goals"]

    o.append(rule())
    o.append(line(f"{C.GREY}{'Goals':<12}{C.RESET}{C.BOLD}{goals:>5.1f}{C.RESET}"
                  f"  {C.GREY}({max(0, goals - 1.4):.0f}–{goals + 1.4:.0f}){C.RESET}"
                  f"        {C.GREY}over 2.5{C.RESET} "
                  f"{C.BOLD}{p['over_2_5'] * 100:.0f}%{C.RESET}"))

    if p.get("notes"):
        o.append(line(""))
        for note in p["notes"]:
            o.append(line(f"{C.AMBER}Adjusted{C.RESET} {C.GREY}for {note}{C.RESET}"))

    if shape and shape.get("match"):
        mt = shape["match"]

        for label, key, spread in (("Corners", "corners", 3),
                                   ("Cards", "yellow_cards", 1.5),
                                   ("Fouls", "fouls", 4),
                                   ("Shots", "shots", 5)):
            v = mt.get(key)
            if v is None:
                continue
            o.append(line(f"{C.GREY}{label:<12}{C.RESET}{C.BOLD}{v:>5.1f}{C.RESET}"
                          f"  {C.GREY}({max(0, v - spread):.0f}–{v + spread:.0f}){C.RESET}"))

        base = min((x.get("matches", 0) for x in shape["per_club"].values()), default=0)
        o.append(line(""))
        o.append(line(f"{C.GREY}Corners onward from both clubs' own statistics, "
                      f"{base}+ each.{C.RESET}"))
    else:
        o.append(line(""))
        o.append(line(f"{C.GREY}No corner or card data held for these clubs.{C.RESET}"))

    o.append(f"  {C.GREY}└{'─' * (W + 2)}┘{C.RESET}")
    o.append("")

    return "\n".join(o)


def when_from_now(kickoff: int) -> str:
    """How long until it starts, in words.

    A price is only useful while the market is open, so the time left matters
    more than the timestamp does.
    """
    import time as _t

    if not kickoff:
        return ""

    left = kickoff - int(_t.time())

    if left < -10800:
        return "finished"
    if left < 0:
        return "in play"
    if left < 3600:
        return f"kicks off in {left // 60}m"
    if left < 86400:
        return f"kicks off in {left // 3600}h {(left % 3600) // 60}m"

    return f"kicks off in {left // 86400}d"


def suggest(p: dict, bf: dict, book: float) -> list:
    """Where the model and the market disagree enough to be worth naming.

    Deliberately conservative. A model fitted on one season disagreeing with a
    liquid market by two points is noise, so nothing under four is mentioned,
    and even then it is phrased as a disagreement rather than a bet.
    """
    out = []

    for label, key, price_key in (("home", "home", "home_kickoff_price"),
                                  ("the draw", "draw", "draw_kickoff_price"),
                                  ("away", "away", "away_kickoff_price")):
        price = bf.get(price_key)
        gap = model.edge(p[key], price, book)

        if gap is None or abs(gap) < 4:
            continue

        side = "back" if gap > 0 else "lay"
        out.append((side, label, gap, price))

    return out


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd — because "position 2" reads like a database field."""
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def show(fixture: dict, p: dict, s: dict, year: int = 0, counts: dict = None,
         how: str = "", places: dict = None) -> str:
    """One fixture, framed, so it reads rather than runs into the prompt."""
    W = 72
    home = (fixture.get("home_team_name") or "Home")[:26]
    away = (fixture.get("away_team_name") or "Away")[:26]

    bf = fixture.get("betfair") or {}
    book = fixture.get("kickoff_book_pct") or 1.0

    def row(text: str, colour: str = "") -> str:
        """One line inside the frame, padded to the same width as the rest.

        Padding is measured on the plain text, because escape codes have no
        width on screen but plenty in len(). Anything longer than the frame is
        cut rather than allowed to push the right-hand edge out, which is what
        makes a box look broken.
        """
        import re as _re

        plain = _re.sub(r"\033\[[0-9;]*m", "", text)

        if len(plain) > W:
            # Trimmed on the plain text, then rebuilt without colour — a cut
            # through the middle of an escape sequence prints garbage.
            text = plain[:W - 1] + "…"
            plain = text
            colour = colour or C.RESET

        pad = W - len(plain)
        return f"  {C.GREY}│{C.RESET} {colour}{text}{C.RESET}{' ' * pad} {C.GREY}│{C.RESET}"

    o = []
    o.append("")
    o.append(f"  {C.GREY}┌{'─' * (W + 2)}┐{C.RESET}")

    o.append(row(f"{C.GREEN}{home}{C.RESET} {C.GREY}v{C.RESET} {C.AMBER}{away}{C.RESET}"))

    where = fixture.get("league_name") or ""
    ko = fixture.get("kickoff_local_time") or ""
    day = fixture.get("kickoff_date") or ""
    left = when_from_now(fixture.get("kickoff_utc") or 0)

    meta = " · ".join(x for x in [where, f"{day} {ko}".strip(), left] if x)
    o.append(row(f"{C.GREY}{meta}{C.RESET}"))

    # Where they sit, and how far into the season. Second with four played is
    # not the same claim as second with thirty.
    if places:
        bits = []
        for side, name in (("home", home), ("away", away)):
            pl = places.get(side) or {}
            if pl.get("position"):
                played = f", {pl['played']} played" if pl.get("played") else ""
                bits.append(f"{name} {ordinal(int(pl['position']))}{played}")

        if bits:
            o.append(row(f"{C.GREY}{'   ·   '.join(bits)}{C.RESET}"))

    o.append(f"  {C.GREY}├{'─' * (W + 2)}┤{C.RESET}")

    o.append(row(f"{'':<20}{'model':>9}{'market':>10}{'difference':>14}"))
    o.append(row(f"{C.GREY}{'─' * 53}{C.RESET}"))

    best = max(p["home"], p["draw"], p["away"])

    for label, key, price_key in ((home, "home", "home_kickoff_price"),
                                  ("Draw", "draw", "draw_kickoff_price"),
                                  (away, "away", "away_kickoff_price")):
        price = bf.get(price_key)
        implied = (1 / price) / book * 100 if price and price > 1 else None
        gap = model.edge(p[key], price, book)

        lead = C.BOLD if p[key] == best else ""
        # Each outcome keeps its colour from the verdict box below: home green,
        # draw blue, away amber. One colour per thing, everywhere.
        tone = {"home": C.GREEN, "draw": C.BLUE, "away": C.AMBER}[key]

        line = (f"{tone}{label[:20]:<20}{C.RESET}"
                f"{lead}{tone}{p[key] * 100:>8.1f}%{C.RESET}")

        if implied is not None:
            line += f"{implied:>9.1f}%"
            line += f"{C.edge(gap)}{gap:>+13.1f}{C.RESET}"
        else:
            line += f"{C.GREY}{'—':>9}{'no price':>14}{C.RESET}"

        o.append(row(line))

    o.append(row(""))
    o.append(row(f"{C.GREY}Over 2.5{C.RESET} {C.BOLD}{p['over_2_5'] * 100:>5.1f}%{C.RESET}"
                 f"   {C.GREY}Both score{C.RESET} {C.BOLD}{p['btts'] * 100:>5.1f}%{C.RESET}"
                 f"   {C.GREY}xG{C.RESET} {C.GREEN}{p['expected_home_goals']}{C.RESET}"
                 f"{C.GREY}–{C.RESET}{C.AMBER}{p['expected_away_goals']}{C.RESET}"))

    # Where the two disagree enough to name, if they do.
    tips = suggest(p, bf, book)

    if tips:
        o.append(f"  {C.GREY}├{'─' * (W + 2)}┤{C.RESET}")
        for side, label, gap, price in tips:
            mark = C.GREEN if side == "back" else C.AMBER
            o.append(row(f"{mark}{side.upper():<4}{C.RESET} {label:<9} at {price:<6} "
                         f"{C.GREY}model is {abs(gap):.1f} pts "
                         f"{'above' if gap > 0 else 'below'} the price{C.RESET}"))

    o.append(f"  {C.GREY}├{'─' * (W + 2)}┤{C.RESET}")

    n = s.get("matches", 0)
    if n >= 200:
        conf, mark = "solid", C.GREEN
    elif n >= 60:
        conf, mark = "reasonable", C.BLUE
    else:
        conf, mark = "thin", C.AMBER

    detail = f"{n} matches"
    if counts:
        parts = [str(v) for v in counts.values() if v]
        if parts:
            detail += f" ({' and '.join(parts)} per club)"

    o.append(row(f"{mark}●{C.RESET} Fitted on {detail} — {mark}{conf}{C.RESET}"))

    # On its own line rather than appended, where it was being cut off.
    if how:
        o.append(row(f"  {C.GREY}from {how}{C.RESET}"))

    if not bf.get("home_kickoff_price"):
        o.append(row(f"{C.GREY}No market price held, so there is nothing to check it "
                     f"against.{C.RESET}"))

    o.append(f"  {C.GREY}└{'─' * (W + 2)}┘{C.RESET}")

    return "\n".join(o)


def explain(fixture: dict, p: dict, s: dict, ctx: dict = None) -> None:
    """Three reasons, from the form rather than the probabilities.

    Given only the numbers, a model paraphrases them — which reads as padding
    and tells nobody anything. Given the form underneath, it can point at what
    is driving them, and that is the part worth the call.
    """
    provider = config.get("provider", "none") or "none"
    if provider == "none":
        return ""

    spec = providers.PROVIDERS[provider]
    key = config.get(spec["key_name"])
    if not key:
        return ""

    system = (
        "You are given a football match, a set of probabilities that have already been "
        "computed, and the recent form behind them. Give exactly three numbered points "
        "explaining what is driving the result.\n\n"
        "Each point should cite a specific figure — a record, a form string, goals per "
        "game, a home or away split, a previous meeting, or the corner, card and foul "
        "figures if they are given. Avoid restating the "
        "probabilities, which the reader can already see, and never invent a number. Keep "
        "each point to one sentence. If the form and the probabilities disagree, say so.\n\n"
        "Write the three points as \"1.\", \"2.\", \"3.\".\n\n"
        "Then one final line beginning \"CALL:\" giving your own read in under fifteen "
        "words — which side you would expect to come out on top and why, in one clause. "
        "You may disagree with the model; if you do, say so in that line."
    )

    bf = fixture.get("betfair") or {}
    ctx = ctx or {}
    h, a = ctx.get("home", {}), ctx.get("away", {})

    lines = [
        f"{fixture.get('home_team_name')} v {fixture.get('away_team_name')}, "
        f"{fixture.get('league_name', '')}.",
        "",
        f"Model: home {p['home']*100:.1f}%, draw {p['draw']*100:.1f}%, "
        f"away {p['away']*100:.1f}%. Expected goals "
        f"{p['expected_home_goals']} to {p['expected_away_goals']}.",
    ]

    if bf.get("home_kickoff_price"):
        lines.append(f"Market: {bf.get('home_kickoff_price')} / "
                     f"{bf.get('draw_kickoff_price')} / {bf.get('away_kickoff_price')}.")

    for who, side in (("HOME", h), ("AWAY", a)):
        if not side:
            continue
        lines += [
            "",
            f"{who} — {side.get('name')}",
            f"  last {side.get('played')}: {side.get('record')}, form {side.get('form')}",
            f"  scoring {side.get('goals_for_per_game')} a game, "
            f"conceding {side.get('goals_against_per_game')}",
            f"  clean sheets {side.get('clean_sheets')}",
        ]

        hp, ap = side.get("home_points_per_game"), side.get("away_points_per_game")
        if hp is not None or ap is not None:
            lines.append(f"  points per game: {hp} at home, {ap} away")

    pl = ctx.get("places") or {}
    if pl:
        lines.append("")
        for side, label in (("home", "HOME"), ("away", "AWAY")):
            x = pl.get(side) or {}
            if x.get("position"):
                lines.append(f"{label} league position {x['position']}"
                             + (f" after {x['played']} played" if x.get("played") else "")
                             + (f", {x['points']} points" if x.get("points") else ""))

    if p.get("notes"):
        lines += ["", "Adjusted for: " + "; ".join(p["notes"])]

    tp = ctx.get("trip") or {}
    if tp.get("similar_ppg") is not None:
        lines.append(f"Away side takes {tp['similar_ppg']} points a game on trips near "
                     f"{tp['km']}km ({tp['similar_trips']} of them), against "
                     f"{tp['away_ppg']} away overall.")

    sh = (ctx.get("shape") or {}).get("match") or {}
    if sh:
        lines += ["", "Typical match, from both clubs' own statistics:"]
        for k, label in (("corners", "corners"), ("yellow_cards", "yellow cards"),
                         ("fouls", "fouls"), ("shots", "shots")):
            if sh.get(k) is not None:
                lines.append(f"  {label}: {sh[k]}")

    if ctx.get("scorelines"):
        top = ctx["scorelines"][0]
        lines += ["", f"Likeliest score: {top['score']} at "
                      f"{top['probability'] * 100:.0f}%"]

    if ctx.get("meetings"):
        lines += ["", "Previous meetings in this sample:"]
        lines += [f"  {x}" for x in ctx["meetings"]]

    lines.append("")
    lines.append(f"The model was fitted on {s.get('matches', 0)} matches.")

    prompt = "\n".join(lines)

    done = spinner(f"Asking {spec['label']}")

    try:
        said = providers.ask(provider, key, system, prompt,
                             config.get(f"{provider}_model"),
                             int(config.get(f"{provider}_tokens") or 0) or None)
        done()
    except providers.ProviderError as err:
        done()
        text = str(err).lower()

        if any(w in text for w in ("invalid api key", "unauthorized", "401",
                                   "invalid_api_key", "api key not valid",
                                   "authentication")):
            print(f"\n  {C.AMBER}{spec['label']} refused that key.{C.RESET}")

            if yes("  Enter a new one now?", True):
                fresh = ask(f"  {spec['label']} key ({spec['key_hint']})").strip()
                if fresh:
                    config.put(spec["key_name"], fresh)
                    try:
                        done2 = spinner(f"Asking {spec['label']}")
                        said = providers.ask(provider, fresh, system, prompt,
                                             config.get(f"{provider}_model"),
                                             int(config.get(f"{provider}_tokens") or 0)
                                             or None)
                        done2()
                    except providers.ProviderError as err2:
                        done2()
                        print(f"  {C.AMBER}Still refused: {err2}{C.RESET}")
                        return ""
                else:
                    config.put("provider", "none")
                    print("  Switched to numbers only.")
                    return ""
            else:
                config.put("provider", "none")
                print("  Switched to numbers only, so this stops asking.")
                return ""
        else:
            print(f"\n  {C.AMBER}The model could not answer: {err}{C.RESET}")
            return ""

    call = ""

    if not said or not said.strip():
        # Silence here used to mean nothing printed at all, which looks like
        # the tool broke. It is nearly always the model refusing the prompt or
        # returning an empty choice, and either is worth saying.
        print(f"\n  {C.AMBER}{spec['label']} returned an empty answer.{C.RESET}")
        print(f"  {C.GREY}The numbers above stand on their own. If it keeps happening, try "
              f"a different{C.RESET}")
        print(f"  {C.GREY}model from the menu — some refuse tightly constrained prompts."
              f"{C.RESET}")
        return ""

    import textwrap

    # The final CALL line is pulled out and handed to the box below rather
    # than printed here, so the model's read sits beside the model's numbers.
    kept = []
    for para in said.split("\n"):
        if para.strip().upper().startswith("CALL:"):
            call = para.strip()[5:].strip()
        else:
            kept.append(para)

    said = "\n".join(kept)

    print()
    print(f"  {C.GREY}Why{C.RESET}")

    for para in [x for x in said.split("\n") if x.strip()]:
        text = para.strip()

        # A numbered point gets its number picked out, so three reasons look
        # like three reasons rather than a paragraph with digits in it.
        m = re.match(r"^(\d)[.)]\s*(.*)", text)

        if m:
            first = True
            for line in textwrap.wrap(m.group(2), 66):
                if first:
                    print(f"  {C.BLUE}{m.group(1)}{C.RESET}  {line}")
                    first = False
                else:
                    print(f"     {line}")
        else:
            for line in textwrap.wrap(text, 69):
                print(f"     {C.GREY}{line}{C.RESET}")

    print()
    return call


def search(needle: str, items: list, label) -> list:
    """Find things by typing part of a name.

    Substring first, because that is what people mean nearly all of the time.
    Only when nothing matches does it fall back to close-enough spelling, so a
    real match is never buried under guesses.

    The fallback compares against the parts as well as the whole. "eridivisie"
    is barely half similar to "netherlands · eredivisie" but nearly identical
    to "eredivisie", and it is the second one somebody typed.
    """
    import difflib

    q = needle.strip().lower()
    if not q:
        return []

    hits = [it for it in items if q in label(it).lower()]
    if hits:
        return hits

    keys = {}
    for it in items:
        whole = label(it).lower()
        keys.setdefault(whole, it)

        for part in re.split(r"[·|,]|\bv\b", whole):
            part = re.sub(r"\(.*?\)", "", part).strip()
            if len(part) > 3:
                keys.setdefault(part, it)

    out, seen = [], set()
    for c in difflib.get_close_matches(q, list(keys), n=20, cutoff=0.6):
        it = keys[c]
        marker = id(it)
        if marker not in seen:
            seen.add(marker)
            out.append(it)

    return out


def plan_ok(quiet: bool = False) -> bool:
    """Does this key reach what pricing needs?

    The model compares itself against the market, and market prices are on the
    paid tiers. A free key still returns matches, so the tool would run and
    print a table with an empty market column and no way to check anything —
    which looks like a working answer and is not one.

    So it is said plainly, once, with the link.
    """
    plan = (config.get("plan") or "unknown").lower()

    if "free" not in plan:
        return True

    if quiet:
        return False

    W = 70
    print()
    print(f"  {C.AMBER}┌{'─' * (W + 2)}┐{C.RESET}")

    for line in [
        f"{C.BOLD}Your key is on the free plan{C.RESET}",
        "",
        f"{C.GREY}Pricing a fixture compares the model against the market, and{C.RESET}",
        f"{C.GREY}kickoff prices are on the paid tiers. On a free key the market{C.RESET}",
        f"{C.GREY}column comes back empty, so there is nothing to check against{C.RESET}",
        f"{C.GREY}and no back or lay to name.{C.RESET}",
        "",
        f"{C.GREY}The archive is also delayed, so recent fixtures may be missing.{C.RESET}",
        "",
        f"{C.BLUE}https://footballsoccerapi.com/pricing{C.RESET}",
    ]:
        plain = re.sub(r"\033\[[0-9;]*m", "", line)
        print(f"  {C.AMBER}│{C.RESET} {line}{' ' * max(0, W - len(plain))} "
              f"{C.AMBER}│{C.RESET}")

    print(f"  {C.AMBER}└{'─' * (W + 2)}┘{C.RESET}")
    return False


def pick_date() -> str:
    """A date, or the next couple of hours.

    Somebody at a terminal on a Tuesday evening almost always wants what is
    about to start rather than a calendar, so that is first and it is the
    default.
    """
    from datetime import date, timedelta

    today = date.today()

    when = choose("Which fixtures?", [
        ("soon1",     "Kicking off within the hour"),
        ("soon3",     "Kicking off in the next three hours"),
        ("today",     f"Today ({today})"),
        ("tomorrow",  f"Tomorrow ({today + timedelta(days=1)})"),
        ("yesterday", f"Yesterday ({today - timedelta(days=1)})"),
        ("saturday",  "This coming Saturday"),
        ("other",     "Another date"),
    ])

    if when == "soon1":
        return "soon:1"
    if when == "soon3":
        return "soon:3"
    if when == "today":
        return today.isoformat()
    if when == "tomorrow":
        return (today + timedelta(days=1)).isoformat()
    if when == "yesterday":
        return (today - timedelta(days=1)).isoformat()
    if when == "saturday":
        ahead = (5 - today.weekday()) % 7 or 7
        return (today + timedelta(days=ahead)).isoformat()

    return ask("  Date (YYYY-MM-DD)", today.isoformat())


def day_fixtures(api: Api, day: str) -> tuple:
    """Fixtures for a date, or for the next few hours.

    "Soon" crosses midnight often enough that it reads two days and filters by
    kickoff time rather than trusting one date.
    """
    import time as _t
    from datetime import date, timedelta

    if not day.startswith("soon:"):
        print(f"\n  Looking at {day}…")
        return list(api.walk("/v1/matches", date_from=day, date_to=day)), day

    hours = int(day.split(":")[1])
    now = int(_t.time())
    until = now + hours * 3600

    print(f"\n  Looking for kickoffs in the next {hours} hour"
          f"{'' if hours == 1 else 's'}…")

    today = date.today()
    rows = []

    for d in (today, today + timedelta(days=1)):
        rows += list(api.walk("/v1/matches", date_from=d.isoformat(),
                              date_to=d.isoformat()))

    # Anything already started is dropped. The point of this view is fixtures
    # somebody could still act on.
    soon = [m for m in rows if now <= (m.get("kickoff_utc") or 0) <= until]

    return soon, f"the next {hours} hour{'' if hours == 1 else 's'}"


def run_predictions() -> None:
    api = Api()

    if not plan_ok():
        if not yes("\n  Carry on anyway with model numbers only?", False):
            return

    day = pick_date()
    rows, day = day_fixtures(api, day)

    if not rows:
        print(f"\n  Nothing for {day}. A free key sees the archive on a delay, so today")
        print("  and tomorrow may be empty on one — try a date a week or two back.")
        return

    # The list is kept and returned to. Making somebody choose a date again to
    # price a second fixture from the same evening is asking them to redo work
    # the tool has already done.
    while True:
        again = show_fixtures(api, rows, day)

        if again == "stop":
            return
        if again == "newday":
            day = pick_date()
            rows, day = day_fixtures(api, day)
            if not rows:
                print(f"\n  Nothing for {day}.")
                return


def show_fixtures(api: Api, rows: list, day: str) -> str:
    """The list, a choice from it, and what to do afterwards."""
    comps = {}
    for m in rows:
        lid = m.get("league_id")
        if lid is None:
            continue
        c = comps.setdefault(lid, {"name": m.get("league_name", "Unknown"),
                                   "country": m.get("country_name") or "",
                                   "fixtures": []})
        c["fixtures"].append(m)

    listed = sorted(comps.items(), key=lambda kv: (-len(kv[1]["fixtures"]),
                                                   kv[1]["country"]))

    print(f"\n  {len(rows)} fixtures on {day}, across {len(listed)} competitions:\n")

    names = [f"{c['name']} ({len(c['fixtures'])})" for _, c in listed[:40]]
    line = "  " + ", ".join(names)

    wrapped = []
    for word in line.split(" "):
        if wrapped and len(wrapped[-1]) + len(word) > 76:
            wrapped.append("  " + word)
        else:
            wrapped.append((wrapped.pop() + " " + word) if wrapped else word)
    print("\n".join(wrapped))

    if len(listed) > 40:
        print(f"\n  … and {len(listed) - 40} more.")

    rows.sort(key=lambda m: (m.get("kickoff_utc") or 0))
    shown = rows[:30]

    print(f"\n{THIN}")
    print(f"  {'match id':<12} {'time':<7} {'competition':<26} fixture")
    print(THIN)

    for m in shown:
        ko = (m.get("kickoff_local_time") or "")[:5]
        print(f"  {C.BLUE}{m.get('match_id', ''):<12}{C.RESET} {ko:<7} "
              f"{C.GREY}{(m.get('league_name') or '')[:26]:<26}{C.RESET} "
              f"{m.get('home_team_name')} v {m.get('away_team_name')}")

    if len(rows) > len(shown):
        print(f"\n  {C.GREY}… {len(rows) - len(shown)} more. Type a club or competition "
              f"to narrow it.{C.RESET}")
    print(THIN)

    want = ask("\n  Match id, club, or competition (or enter to go back)", "").strip()

    if not want:
        return "stop"

    picked = [m for m in rows if str(m.get("match_id", "")).lower() == want.lower()]

    if not picked:
        picked = search(want, rows, lambda m:
                        f"{m.get('league_name', '')} {m.get('country_name', '')} "
                        f"{m.get('home_team_name', '')} {m.get('away_team_name', '')}")

    if not picked:
        print(f"\n  {C.AMBER}Nothing matching \"{want}\".{C.RESET}")
        return "again"

    explaining = len(picked) == 1
    if not explaining and config.get("provider", "none") != "none":
        explaining = yes(f"\n  Ask the model to explain all {len(picked)}?", False)

    priced = skipped = 0

    for m in picked:
        if price_one(api, m, explaining):
            priced += 1
        else:
            skipped += 1

    if priced > 1:
        print(f"  {C.GREY}{priced} priced"
              + (f", {skipped} skipped" if skipped else "") + f".{C.RESET}")

    # Back to the same list, which is already in hand and cost nothing to keep.
    return choose("Now what?", [
        ("again",  f"Another from {day}"),
        ("newday", "A different day"),
        ("stop",   "Back to the menu"),
    ])


def review(api: Api) -> None:
    """How the past predictions actually did.

    Two measures on purpose. Hit rate is what people ask for and is easy to
    flatter by only ever backing favourites. Brier score asks whether the
    probabilities themselves were right, which is harder and more useful —
    lower is better, and 0.25 is what saying "one in three" to everything
    gets you.
    """
    done = spinner("Checking results")

    try:
        r = record.score(api)
    finally:
        done()

    if not r.get("predictions"):
        print(f"\n  {C.GREY}Nothing recorded yet. Price a fixture and it will be kept "
              f"here.{C.RESET}\n")
        return

    W = 72

    def line(text: str) -> str:
        plain = re.sub(r"\033\[[0-9;]*m", "", text)
        if len(plain) > W:
            text = plain[:W - 1] + "…"
            plain = text
        return f"  {C.GREY}│{C.RESET} {text}{' ' * (W - len(plain))} {C.GREY}│{C.RESET}"

    print()
    print(f"  {C.GREY}┌{'─' * (W + 2)}┐{C.RESET}")
    print(line(f"{C.BOLD}How the predictions have done{C.RESET}"))
    print(f"  {C.GREY}├{'─' * (W + 2)}┤{C.RESET}")

    if not r.get("graded"):
        print(line(f"{r['predictions']} recorded, none played yet."))
        print(line(f"{C.GREY}Come back once they have been.{C.RESET}"))
        print(f"  {C.GREY}└{'─' * (W + 2)}┘{C.RESET}\n")
        return

    rate = r["hit_rate"]
    brier = r["brier"]

    mark = C.GREEN if rate >= 50 else C.BLUE if rate >= 40 else C.AMBER
    bmark = C.GREEN if brier < 0.21 else C.BLUE if brier < 0.25 else C.AMBER

    print(line(f"{C.GREY}Graded{C.RESET}      {C.BOLD}{r['graded']}{C.RESET}"
               f"    {C.GREY}still to play{C.RESET} {r['pending']}"))
    print(line(f"{C.GREY}Called right{C.RESET} {mark}{C.BOLD}{r['hits']}{C.RESET}"
               f"  {mark}{rate:.0f}%{C.RESET}"))
    print(line(f"{C.GREY}Brier score{C.RESET}  {bmark}{C.BOLD}{brier:.3f}{C.RESET}"
               f"  {C.GREY}(0.25 is guessing, lower is better){C.RESET}"))

    if brier >= 0.25:
        print(line(""))
        print(line(f"{C.AMBER}That is no better than saying one in three to "
                   f"everything.{C.RESET}"))

    if r.get("recent"):
        print(f"  {C.GREY}├{'─' * (W + 2)}┤{C.RESET}")

        for x in r["recent"]:
            tick = f"{C.GREEN}✓{C.RESET}" if x["right"] else f"{C.AMBER}✗{C.RESET}"
            print(line(f"{tick} {x['match'][:34]:<34} {C.GREY}said{C.RESET} "
                       f"{x['said']:<5} {x['said_pct']:>4.0f}%  "
                       f"{C.GREY}{x['score']} {x['happened']}{C.RESET}"))

    print(f"  {C.GREY}└{'─' * (W + 2)}┘{C.RESET}")
    print()


def main() -> None:
    """Menus by default, or a match id and a flag for a script."""
    argv = sys.argv[1:]
    want_json = "--json" in argv
    args = [a for a in argv if not a.startswith("-")]

    if want_json:
        # Nothing but JSON on stdout, so the output can be piped straight into
        # something else. Anything to say goes to stderr.
        C._on = False

    # A match id skips every menu. Once the table is in front of somebody,
    # making them walk the menus again for a second fixture wastes their time.
    if args and re.fullmatch(r"mt_[0-9A-Za-z]+", args[0]):
        if not config.get("fsapi_key"):
            print("No key yet — run without arguments once to set up.", file=sys.stderr)
            sys.exit(1)

        api = Api()

        try:
            res = api.get(f"/v1/matches/{args[0]}")
        except ApiError as err:
            print(str(err), file=sys.stderr)
            sys.exit(1)

        m = res["data"]

        if not m:
            print(f"No match with id {args[0]}.", file=sys.stderr)
            sys.exit(1)

        if want_json:
            import json as _json
            out = price_one(api, m, False, as_data=True)

            # A script needs to know the key is the reason the market is empty,
            # rather than inferring it from nulls.
            if not plan_ok(quiet=True):
                out["plan_note"] = ("Free key: market prices are on the paid tiers, "
                                    "so market_price and difference_points are empty. "
                                    "https://footballsoccerapi.com/pricing")

            print(_json.dumps(out, indent=2))
            return

        if not plan_ok():
            print()

        price_one(api, m, config.get("provider", "none") != "none")
        return

    if want_json and not args:
        print("--json needs a match id: predict.py mt_XXXXXXX --json",
              file=sys.stderr)
        sys.exit(1)

    print(f"\n{LINE}")
    print("footballsoccerapi.com — fixture probabilities, explained")
    print(LINE)

    if not config.get("fsapi_key"):
        print("\nFirst run, so a little setup.")
        setup()

    while True:
        plan = config.get("plan", "unknown")
        prov = config.get("provider", "none")
        label = providers.PROVIDERS.get(prov, {}).get("label", "none")

        if prov != "none":
            mdl = config.get(f"{prov}_model") or providers.default_model(prov)
            if mdl:
                label += f" · {mdl}"

        print(f"\n{THIN}")
        print(f"  key: {plan}   ·   model: {label}")
        print(THIN)

        pick = choose("What would you like to do?", [
            ("predict", "Price a fixture"),
            ("review",  "How past predictions did"),
            ("key",     "Change the footballsoccerapi.com key"),
            ("model",   "Change the AI service or model"),
            ("cache",   "Clear the cached data"),
            ("quit",    "Quit"),
        ])

        if pick == "predict":
            try:
                run_predictions()
            except ApiError as err:
                print(f"\n  {C.AMBER}{err}{C.RESET}")
            except (ValueError, IndexError):
                print("\n  That was not something I could use.")

        elif pick == "review":
            try:
                review(Api())
            except ApiError as err:
                print(f"\n  {C.AMBER}{err}{C.RESET}")

        elif pick == "key":
            setup_key(force=True)

        elif pick == "model":
            setup_model(force=True)

        elif pick == "cache":
            from fsapi.api import CACHE
            n = 0
            for f in CACHE.glob("*.json"):
                f.unlink()
                n += 1
            print(f"\n  Cleared {n} cached response{'' if n == 1 else 's'}.")

        else:
            print("\nRight you are.\n")
            return


if __name__ == "__main__":
    main()
