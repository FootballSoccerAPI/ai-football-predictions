# AI Football Predictions - Python

**Fixture probabilities computed from a decade of matches, explained by the model of your choice,
and scored against what actually happened.**

```bash
python3 predict.py
```

No dependencies. Standard library only, so it will still run in five years.

Built on [footballsoccerapi.com](https://footballsoccerapi.com), 680,000 matches back to 2012
across 158 countries, with kickoff prices, team statistics, lineups and travel distances.

---

## The one thing worth understanding

**The probability is computed. The language model explains it.**

Ask Claude or GPT for a win percentage and you get a confident figure with nothing behind it.
Language models are fluent about likelihood and poor at estimating it, which is what makes them
dangerous here: the answer *sounds* right.

So the numbers come from a Poisson model you can read in about a hundred lines, fitted on real
matches. The language model is handed those numbers along with the form behind them and asked what
is driving them. That is the part it is genuinely good at.

**It works with no AI key at all.** The numbers are the product.

---

<img width="655" height="950" alt="image" src="https://github.com/user-attachments/assets/d07a3828-275c-4027-9234-4cc4dc522703" />


## Getting started

```bash
git clone https://github.com/FootballSoccerAPI/ai-football-predictions.git
cd ai-football-predictions
python3 predict.py
```

First run asks for a key, checks it, and asks which model service you want. Everything is
remembered.

**A free key takes a minute and needs no card:**
[footballsoccerapi.com/free-key](https://footballsoccerapi.com/free-key)

A free key runs everything here, but it cannot check the model against the market: kickoff prices
are on the paid tiers. The tool says so before it does any work rather than after printing a table.

---

## Picking a fixture

No ids to look up. Start from a date and it reads what is actually playing.

```
  Which fixtures?
  ▸ Kicking off within the hour
    Kicking off in the next three hours
    Today (2026-09-09)
    Tomorrow (2026-09-10)
    Yesterday (2026-09-08)
    This coming Saturday
    Another date

  ↑↓ to move · enter to choose · q to quit
```

<img width="596" height="656" alt="image" src="https://github.com/user-attachments/assets/7254bebc-aa75-4b12-ac44-2fcf4d6260f8" />


Menus move with the arrow keys, and typing a letter jumps to the next option starting with it.
Where a terminal will not allow that (piped, cron, no tty), it falls back to a numbered list.

Then it lists the competitions playing that day, and the fixtures with their real match ids:

```
  match id     time    competition                fixture
  mt_02Z5WPQ   19:00   League One                 Stevenage v Luton
  mt_06XWAE9   19:00   UEFA Champions League      Slavia Praha v Lens
```

Type a match id, a club, or a competition. After pricing one it returns to the same list, so a
second fixture from the same evening costs nothing.

Or skip all of it:

```bash
python3 predict.py mt_02Z5WPQ
```

---

## What comes back

**The working**: model against market, the difference in percentage points, and where the two
disagree by enough to name.

```
  ┌──────────────────────────────────────────────────────────────────────┐
  │ Stevenage v Luton                                                    │
  │ League One · 2026-09-10 19:00 · kicks off in 2h 0m                   │
  │ Stevenage 6th, 8 played   ·   Luton 3rd, 8 played                    │
  ├──────────────────────────────────────────────────────────────────────┤
  │                         model    market    difference                │
  │ Stevenage               45.6%     40.8%         +4.8                 │
  │ Draw                    26.8%     28.8%         -2.0                 │
  │ Luton                   27.6%     31.6%         -4.0                 │
  │                                                                      │
  │ Over 2.5  52.2%   Both score  42.8%   xG 1.62–1.28                   │
  ├──────────────────────────────────────────────────────────────────────┤
  │ BACK home      at 2.4    model is 4.8 pts above the price            │
  ├──────────────────────────────────────────────────────────────────────┤
  │ ● Fitted on 380 matches - solid                                      │
  │   from League One 2026                                               │
  └──────────────────────────────────────────────────────────────────────┘
```

**Three reasons** from your chosen model, each citing a figure from the form rather than restating
the probabilities.

**The call, and how the match itself might go**: likeliest scorelines, expected goals, and where
the data exists, corners, cards, fouls and shots with rough ranges.

```
  ┌──────────────────────────────────────────────────────────────────────┐
  │ The call                                                             │
  ├──────────────────────────────────────────────────────────────────────┤
  │ Stevenage  45.6%                                                     │
  │ then Luton at 27.6%, Draw at 26.8%                                   │
  │                                                                      │
  │ A clear lean - 18.0 points between the top two                       │
  ├──────────────────────────────────────────────────────────────────────┤
  │ Likeliest scores                                                     │
  │   1-1   ██████████████████████  11.4%                                │
  │   2-1   ███████████████████░░░   9.8%                                │
  │                                                                      │
  │ The likeliest is only 11% - exact scores are hard.                   │
  ├──────────────────────────────────────────────────────────────────────┤
  │ Goals         2.9  (1–4)        over 2.5 52%                         │
  │ Corners      10.4  (7–13)                                            │
  │ Cards         3.8  (2–5)                                             │
  └──────────────────────────────────────────────────────────────────────┘
```

---

## What the model does

A Poisson model over recent matches, in [`fsapi/model.py`](fsapi/model.py). Every input is a row
you can look up through the API. Four things beyond the textbook version:

**Recency weighting.** Every match halves in weight each twelve matches back, so it follows current
form rather than counting last August the same as last week.

**Rest days.** A side playing two days after their last match is marked down a little.

**Travel, specifically this club, on trips this long, lately.** Not "does distance matter" in
general; we [tested that](https://github.com/FootballSoccerAPI/football-travel) and found the market
already prices it. This asks how *this* club has fared on journeys of roughly this length recently,
against their away record overall.

**Shrinkage.** A club with four recent matches is pulled toward the average rather than handed a
strength off one good week.

Adjustments are deliberately small: a point or two. A model that swung ten points on three days
rest would be inventing a certainty nobody has. Every adjustment is named in the output, because an
unexplained one is indistinguishable from a bug.

---

## What it refuses to do

**Cross-league fixtures.** Manchester United against a Malaysian club cannot be priced from their
own records: one scores freely in Malaysia, the other less often against Premier League defences,
and pooling them makes the weaker league's club look better. Confidently, and completely wrongly.

Doing it properly needs a measure of league strength this does not have. So it says so and shows
the market price instead: the market can compare across leagues; a Poisson fit on eighty matches
cannot.

---

## Every prediction is kept and scored

This is the part that matters, and the part most tools skip.

Each prediction is written to `data/predictions.jsonl` before the match. The menu grades them once
results land:

```
  ┌──────────────────────────────────────────────────────────────────────┐
  │ How the predictions have done                                        │
  ├──────────────────────────────────────────────────────────────────────┤
  │ Graded      41    still to play 6                                    │
  │ Called right 19  46%                                                 │
  │ Brier score  0.198  (0.25 is guessing, lower is better)              │
  ├──────────────────────────────────────────────────────────────────────┤
  │ ✓ Stevenage v Luton              said home  45%  2-1 home            │
  │ ✗ Como v RB Leipzig              said away  51%  1-1 draw            │
  └──────────────────────────────────────────────────────────────────────┘
```

**Two measures, deliberately.** Hit rate is what people ask for and is easy to flatter by only
backing favourites. **Brier score** asks whether the probabilities themselves were right: 0.25 is
what saying "one in three" to everything gets you, and if the score comes in above that the screen
says so rather than letting a decent hit rate hide it.

A tool that prints a probability and forgets it can never be shown to work.

---

## Models it can use

| provider | default model |
|---|---|
| Claude | `claude-sonnet-4-6` |
| ChatGPT | `gpt-4o` |
| MiniMax | `MiniMax-Text-01` |
| Gemini | `gemini-2.0-flash` |
| None | numbers only |

Pick a small one. The job is a few sentences about a table that has already been computed, and
paying for a large model to do that is money for nothing.

**On reasoning models.** MiniMax M2, the o-series and the thinking variants spend their token
budget internally before writing anything, so a tight limit returns an empty answer. The budget
here is generous: 32,000 for MiniMax, which bills per request on a plan, and 4,000 for the others,
which bill per token. Both adjustable in the menu, and it tells you which billing model applies
before you change it.

---

## JSON

```bash
python3 predict.py mt_02Z5WPQ --json
```

Everything the pretty output shows, including how it was fitted, because a probability without its
provenance is what this exists not to produce.

```json
{
  "match_id": "mt_02Z5WPQ",
  "model": { "home": 0.4561, "draw": 0.2683, "away": 0.2756,
             "expected_total_goals": 2.9 },
  "market_price": { "home": 2.4, "draw": 3.4, "away": 3.1 },
  "difference_points": { "home": 4.8, "draw": -2.0, "away": -4.0 },
  "fit": { "matches": 380, "source": "League One 2026",
           "confidence": "solid", "margin_points": 18.0 },
  "priced": true
}
```

A fixture that cannot be priced comes back as `"priced": false` with a `reason` (`cross_league`,
`not_enough_history` or `no_record`) rather than vanishing or carrying an invented number.

---

## Your keys

Saved to `config.json` here, readable by you only, used for nothing but the API they belong to.
Delete the file and they are gone. It is in `.gitignore`.

The API key is checked before any work, so a wrong one costs one line rather than a hundred
failures deep into a walk. If a model key is refused, it says which provider refused it and offers
to take a new one.

---

## What this is not

**Not a tipping service.** It disagrees with the market a few points either way, which is what a
simple model should do, and most of that difference is noise.

**Not calibrated at scale yet.** The [travel study](https://github.com/FootballSoccerAPI/football-travel)
shows how we test whether a set of probabilities is honest. Running that against this model is the
obvious next step; until then, the scoring screen is the evidence you have.

**And a calibrated model is not a beatable market.** Being right on average across a thousand
matches says nothing about whether any single price is wrong, which is where money is made or lost.

---

## Licence

MIT.

Questions: [support](https://footballsoccerapi.com/support). Every field: [documentation](https://footballsoccerapi.com/documentation).

Also from us: [the PHP client](https://github.com/FootballSoccerAPI/footballsoccerapi-php),
[the Python client](https://github.com/FootballSoccerAPI/footballsoccerapi-python) and
[the travel study](https://github.com/FootballSoccerAPI/football-travel).
