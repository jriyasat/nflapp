# Pending Changes — batch for go-live (~2 weeks out, as of 2026-11-25)

Deliberately deferred and batched together so related changes don't get
built in isolation and then conflict/duplicate when the next one lands.
Do NOT implement individually without checking this list first — if a new
change touches the same code path as one below, fold it in here before
building either.

## Phasing (set 2026-11-25, REVISED 2026-11-26)

2026-11-25 plan was two-phase (stability now, UI later). **Reversed
2026-11-26 — Jeff: "no i want everything live this season."** All of
items **1-14** are now in scope for this season/go-live, not deferred.

**Item 15 (platform migration, Streamlit → Reflex/FastAPI+React) is a
different category of effort — a full presentation-layer rewrite, not an
additive feature — and stays flagged separately below rather than silently
folded into "everything live this season."** Confirm explicitly if that
one's in scope too; don't assume yes from "everything."

---

## 1. Auto-retrieve sentiment scores on a schedule

**In scope this season.** **Decided:** 2026-11-14. Status: not started.

**What:** Currently sentiment collection only runs when a human clicks
"Refresh sentiment scores for Week N" in admin.py (8505). Add a scheduled
job that calls the same pipeline automatically instead of relying on a
manual click.

**Why now, not already done:** Every run costs real money — each
not-yet-scored team triggers `collect_all_snippets()` (news/Exa/Reddit
calls) + `score_sentiment_llm()` (OpenRouter LLM call). Auto-running on a
schedule means spend happens even on weeks nobody checks the app. Fine to
accept once live and relying on fresh scores being there without a human
remembering to click refresh.

**How (plan):** Cron/scheduled job (`CronCreate` or a host cron entry)
calling the existing `sentiment.py` collection function directly —
skip-if-already-scored logic already in admin.py's loop, reuse it, don't
rebuild it. Pick frequency when we build it (daily? 2x/week?) — not
decided yet.

**Depends on / touches:** `sentiment.py`, `admin.py`'s refresh-button loop
(~line 723-754) — extract the loop body into a callable both admin.py's
button and the new scheduled job can call, instead of duplicating it.

---

## 2. Replace/augment "💰 Handle" tab's Action Network scrape

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25
(chose option 3 of 3 presented). Status: not started.

**What it is today:** `handle_tab()` in `views/game_detail.py:590`, backed
by `data.actionnetwork_public_betting()` (`data.py:744`) — scrapes
`actionnetwork.com/nfl/public-betting` HTML, regex-parses `\d+%` tokens out
of each row by *position* (percents[0], percents[1]...). Fragile: breaks
silently (misassigned values, not an error) if AN changes row layout or
percent count. Also AN's free tier only unlocks money% for 2 games/week —
most games only ever get bet% from this source.

**Why replace:** Real handle/bet% data is gated or costly everywhere
checked (AN free tier = 2 games/week; Sportradar/Unabated/SportsDataIO are
$799-$10k+/mo, sales-gated, see cost research below). Decided to build our
own proxy instead of paying for one.

**Chosen approach — derive a sharp-money proxy from line movement we
already capture:**

- We already have `db.line_history(game)` / `db.append_line_history()`
  (`db.py:99,365,371`) — a Turso table storing `(game, ts, spread_away,
  total)` snapshots. Already rendered in `views/game_detail.py:368`
  (`_line_history`) for the line-history chart in `lines_block`.
- **Gap found while scoping this:** the only writer is
  `scripts/morning_brief.py:219`, which snapshots **once per day**, one
  consensus number per game (not per-book). That's enough to see
  day-over-day drift direction, but NOT enough to detect intraday steam
  moves or true reverse-line-movement (which needs to know which side the
  public is on — we don't have that without real bet% data, which is the
  thing we're trying to avoid paying for).
- **Honest framing decided in chat:** this will ship as a "line-movement
  signal" (directional, drift-based), not represented as equivalent to
  AN's "public betting %". Don't let the UI imply it's measuring the same
  thing AN measures — flagged as an accuracy/honesty requirement during
  discussion, not just a nice-to-have.

**Still open before building:**
- Decide whether `morning_brief.py`'s once-daily snapshot cadence is
  acceptable for this, or whether it needs to run more often (requires
  touching the morning_brief cron, which overlaps with item #1's
  scheduling work — do both scheduling changes in the same pass).
- Decide the actual signal computation (e.g. net spread drift since
  snapshot N days ago, direction + magnitude) and how it's displayed
  (replace the AN metrics entirely, or show alongside as a second
  signal?).

**Depends on / touches:** `views/game_detail.py` (`handle_tab`,
`_line_history`), `db.py` (`line_history`/`append_line_history`),
`scripts/morning_brief.py` (snapshot cadence — shared scheduling work with
item #1).

---

## 3. v2 takes over v1's data paths at go-live

**In scope this season** (this one IS go-live by definition — v1 goes
away). **Decided:** 2026-11-25. Status: not started.

**Context:** v2 currently reads `auth.yaml`, `secrets.toml`, player/injury CSVs,
`sgo_odds.json`, `sleeper_players.json` via individual `:ro` bind mounts
from `/Users/jeff/nfl-edge` (v1) -- deliberate, to avoid v2 double-paying
for API calls/downloads v1 already makes. This is intentional, not a bug.

**What changes at go-live:** v1 goes away (or stops being the thing that
feeds data), so v2 needs to own fetching/writing this data itself instead
of passively reading v1's copies. Ties directly to the `data.py` fix made
2026-11-25 (`load_player_stats()` falling back to the stale on-disk file
instead of dropping the season when `os.replace()` fails) -- that fix
assumed v1 keeps feeding the files forever. Once v2 owns the paths, the
refresh-write path (currently broken by the read-only bind mount) needs
to actually work, not just fail gracefully.

**Depends on / touches:** `data.py` (`load_player_stats`, and likely other
`_fresh`/refresh-on-stale functions following the same pattern --
`actionnetwork_public_betting`, odds/injury loaders -- audit all of them,
not just the one that already crashed), the Docker mount config for
8503/8504 (remove the v1 `:ro` mounts, point at v2-owned paths or let the
container write its own cache), `auth.yaml`/`secrets.toml` migration to
v2-owned copies.

---

## 4. Port v1's "✈️ Travel" tab to v2

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started. (v1 reviewed read-only per
updated standing rule — review allowed, no edits made there.)

**What it is in v1:** a per-team travel map on the game page tab bar
(`/Users/jeff/nfl-edge/app.py:2229`, between Season and H2H). Shows a US
map (Plotly `Scattergeo`) of a team's season road trips, hub-and-spoke
lines from home stadium to each away venue, round-trip mileage per game,
W/L/T color-coded markers, cumulative season mileage, and this-week's trip
distance.

**v1 source (read, not copied yet):**
- `analytics.py:159-235` — `STADIUMS` dict (lat/lon/venue per team, all 32),
  `_haversine_mi()`, `travel_stops(df, team, season)`, `next_trip_mi(df,
  team, season, game_row)`.
- `app.py:1779-1833` — `travel_tab(g, away, home)`: team radio toggle,
  builds the Plotly figure, renders map + captions.
- `app.py:2229,2258` — wired into the game-page tab bar.

**What v2 needs:**
- `analytics.py` already exists in v2 but lacks these 4 pieces (has
  `team_stats`, `situational_spots`, `h2h`, `last_n`, `line_shopping`,
  etc. — not travel). Add `STADIUMS`/`_haversine_mi`/`travel_stops`/
  `next_trip_mi` to it.
- `views/game_detail.py` needs a `travel_tab()` function (port of v1's),
  wired into the `st.tabs([...])` list at `render_game()` (currently:
  Predictor/Props/SGP/Lines/Form/H2H/Injuries/Slip/Sentiment/Handle).
- **New dependency: `plotly` is not in `requirements.txt`** — v1 has it,
  v2 doesn't. Adding it means a `Dockerfile` rebuild, not just a file
  edit (same as the `game_detail.py`/`data.py` fixes earlier this
  session — both baked into the image).

**Depends on / touches:** `analytics.py`, `views/game_detail.py`,
`requirements.txt`, `Dockerfile` rebuild + recreate 8503/8504.

---

## 5. Power Rankings "Season Progression" chart — match v1 defaults

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started. (v1 reviewed read-only.)

**Scope, per Jeff:** just the chart behavior (defaults to top 10 + team
logos), not the whole page — the rankings table itself (`_rankings_data`)
is already equivalent between v1/v2.

**v1 has, v2 is missing** (v1: `app.py:1071-1119`, v2:
`views/rankings.py:44-71`):
1. **Defaults to top-10 highlighted**, not "all teams visible." v1 seeds
   the Vega-Lite selection with `value=[{"Team": t} for t in top10]`
   (top 10 by latest weekly rating) and tracks a `pr_chart_mode` session
   state (`"top10"` vs `"blank"`), with two buttons: "🧹 Clear graph" and
   "↺ Back to top 10" (`app.py:1091-1097`). v2's chart has no mode/buttons
   — `empty=False` with no seeded value, so nothing is pre-highlighted.
2. **Per-team logo markers at the latest point of each line** — v1 layers
   a second `mark_image` chart (`app.py:1111-1118`, using `logo_url`) on
   top of the line chart, same opacity/selection binding as the lines.
   v2 only has the line layer (`views/rankings.py:62-70`), no logos.

**Do NOT regress while porting:** v2 already fixed two real bugs v1 has
that aren't in scope to bring back — confirmed via this session's earlier
git log (`1fe2965`, `1e93f07`, `5465ea6`): legend-bound selection dropping
teams past Vega-Lite's legend limit, and click-to-toggle multi-select
(v1's `bind="legend", toggle="true"` is actually the same mechanism v2
uses — just double check v2's existing color/legend fix isn't undone
when the top-10-seed value and logo layer are added back in).

**Minor, not explicitly requested — flagging for awareness only:** the
two versions' Δ-week computation differs slightly (v1 `_rankings_data`
only counts a week once ALL its games are complete, comparing snap[lw] vs
snap[lw-1]; v2's `_rankings_data` in `views/rankings.py:21-36` refits Elo
excluding the current week's games and diffs against that). Not asked for
— don't change it unless raised separately.

**Depends on / touches:** `views/rankings.py` only (`game_detail.py`/
`analytics.py` not involved here) — app.py is NOT individually
bind-mounted the same way sentiment.py/sentiment_lab.py are, so check
current mount list before assuming hot-reload; likely needs the same
rebuild+recreate as the other `views/*.py` fixes this session if it's
baked into the image rather than mounted.

---

## 6. AI matchup blurb per game

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25
(approved from brainstorm). Status: not started.

One cheap LLM call (reuse OpenRouter deepseek-v3.2, same as sentiment) per
game, fed model spread, edge, key injuries, sentiment composite, and
travel fatigue (once item #4 lands) → 2-3 sentence "why the model likes
this side" blurb. **Cache per game/week in Turso, generate once, never
regenerate per pageview** — same discipline as sentiment scoring, so cost
stays bounded (one call per game per week, not per view).

**Depends on:** item #4 (Travel) for the fatigue input — can ship without
it and add that input later; item #2 below can share the same
context-assembly code (both need "gather this game's computed numbers
into a prompt context" — build that once, use for both).

---

## 7. "Ask the model" Q&A box on game detail page

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

User types a question, LLM answers grounded ONLY in that game's
already-computed numbers (edge, market, ELO gap, injuries, sentiment) fed
as context — no retrieval/search needed, everything's already on the page.
Cheap if scoped to short context + cheap model (deepseek-v3.2, consistent
with the rest of the app). Not cached (open-ended user input), so cost is
per-question, not per-pageview — still cheap since it's single-game-scoped
context, not whole-season data.

**Depends on:** shares context-assembly with item #6 above — build once.

---

## 8. Top-movers box at top of Power Rankings page

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

Weekly blurb — feed the Δwk table (`_rankings_data` in
`views/rankings.py:21-36`, already computed) through ONE LLM call/week
covering all 32 teams → "biggest risers/fallers and why." Displayed as a
box at the top of the Power Rankings page. One call total per week
(cheap) — cache in Turso keyed by season/week, same pattern as the rest.

**Depends on:** `views/rankings.py` only.

---

## 9. Market-vs-crowd panel (no AI needed)

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

Pure data combo, no new LLM calls: sentiment composite + line-movement
signal (item #2) + handle/public-bet data side by side in one panel so
divergence between "what the market/crowd thinks" and "what sentiment
says" is visible at a glance. Direct byproduct of item #2's work — build
after that lands, not before (needs the line-movement signal to exist
first).

**Depends on:** item #2 (Handle tab replacement) must land first.

---

## 10. Travel-fatigue badge on Predictor tab

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

No AI needed — cross-reference Travel tab's cumulative road miles / short
rest (`analytics.travel_stops`, once item #4 lands) against the model's
edge number on the Predictor tab (`views/game_detail.py`'s `predictor_tab`,
`game_detail.py:92`). Small badge, pure data combination of two things
that will both already exist.

**Depends on:** item #4 (Travel) must land first.

---

## Note on item #5 (injury report → plain English) — scoped down

Checked while reviewing: the model ALREADY handles injuries in the actual
predictions — `props_model.py:192-225` benches Out/Doubtful players and
redistributes their usage share to healthy teammates (`boost = 1 + 0.6 *
vacated/sel_total`), flags QB1-out games with a warning string;
`predictor.py:147` (`injury_adjustment`) feeds a separate adjustment into
the main spread/total. So this item is a **display-only layer** translating
the already-computed `benched`/`warnings` data into plain English via one
cheap LLM call — not new modeling, not new data input. Lower priority than
the others since it's cosmetic, same category as the word cloud.

---

## 11. News digest via LLM

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

**Where:** `views/news.py`'s `news_page()` (sidebar page "📰 News",
`app.py:486`) — a digest box above the existing headline/card feed, same
"box at top of page" pattern as item #8's movers box. Data source:
`dl.merged_news()` (`views/news.py:9`), already the feed's own source —
same underlying snippets already collected for sentiment
(`collect_all_snippets`), so this is one extra cheap summarization call on
data already paid to fetch, not a new fetch. Cache per day/week in Turso,
same discipline as the rest.

---

## 12. "Game of the week" spotlight

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

No AI needed — rank all of the week's games by signal disagreement
(model edge vs market vs line-movement vs sentiment) and surface the
single biggest-disagreement game as a featured card, likely on Live
(`views/live.py`) or the Games landing view. Pure ranking across signals
already computed per game each week.

**Depends on:** item #2 (line-movement signal) for that input — can ship
with just edge+sentiment first, add line-movement once #2 lands.

---

## 13. Fantasy-value divergence flag

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

`sleeper_players.json` (fantasy ownership/ADP) is already loaded/mounted
but unused for this. Cross-reference against the props model's
target-share/usage projection on the Props tab (`views/game_detail.py`'s
`props_tab`, `game_detail.py:161`) — flag players where model usage is
notably higher than fantasy ownership (value-play signal). Pure data
combination, no new fetch — file's already mounted into both 8503/8504.

---

## 14. "Why did the line move" auto-note

**In scope this season (revised 2026-11-26).** **Decided:** 2026-11-25. Status: not started.

When a line moves past a threshold, one cached LLM call referencing
injury/sentiment data around that timestamp → short explainer note. Ties
together item #2 (line-movement signal), sentiment, and injury data.
Natural home: next to the line-history chart in `lines_block`
(`views/game_detail.py:360`, which already renders `_line_history`).

**Depends on:** item #2 must land first (needs the line-movement signal
to exist and to know when/how much a line moved).

---

## 15. Platform migration (Streamlit → something more visually capable)

**Phase 2 — post-season, OPEN, not decided.** Raised 2026-11-25.

**Why it's realistic:** the model/data layer (`data.py`, `predictor.py`,
`props_model.py`, `analytics.py`, `sentiment.py`, `db.py`) is plain Python,
not coupled to Streamlit — Streamlit only calls into it. A platform move
means rewriting `views/*.py` (presentation only), not the model. Can be
done page-by-page (existing view-module boundaries already match pages).

**Two options surfaced:**
1. **Reflex** — Python, compiles to a real React app. Same language, real
   theming/animation/mobile responsiveness instead of CSS-hack workarounds.
   Lower migration effort.
2. **FastAPI + React/Next.js** — wrap existing Python modules as JSON API
   endpoints (mechanical), build a fully custom frontend. Highest ceiling
   for "flashy graphics, native mobile feel," but biggest rewrite effort —
   new skillset, new auth (replace `streamlit-authenticator`), real API
   design.

**Not decided, not urgent** — revisit after this season ends, alongside
the other Phase 2 UI items.

---

## Why batched

Both items touch scheduling (cron/automated jobs) and both were explicitly
deferred to be done together at go-live rather than one-off, specifically
so the scheduling mechanism gets built once and reused, not duplicated per
feature.
