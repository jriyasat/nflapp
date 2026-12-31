"""NFL Edge Finder -- Streamlit app.

Run:  streamlit run app.py
"""

import os
import secrets

import bcrypt
import pandas as pd
import streamlit as st

import analytics as an
import auth_setup
import data as dl
import db
import emailer
import journal
import predictor as pr
import props_model as pm
import sgp
import tracker
import weather as wx

st.set_page_config(page_title="NFL Edge Finder", page_icon="🏈", layout="wide")

st.markdown("""
<style>
@keyframes glowPulse {
  0%, 100% { opacity: .65; text-shadow: 0 0 4px #7cffb2, 0 0 10px #7cffb2; }
  50%      { opacity: 1;   text-shadow: 0 0 14px #7cffb2, 0 0 30px #39ff88; }
}
/* replace spinner icons with glowing LOADING text */
[data-testid="stSpinner"] svg,
[data-testid="stSpinner"] .st-emotion-cache-spinner,
[data-testid="stStatusWidget"] svg { display: none !important; }
[data-testid="stSpinner"] > div,
[data-testid="stStatusWidget"] {
  font-weight: 700 !important;
  letter-spacing: .22em !important;
  color: #7cffb2 !important;
  animation: glowPulse 1.2s ease-in-out infinite !important;
}
[data-testid="stSpinner"] > div::before { content: "⏳ LOADING — "; letter-spacing: .1em; }
/* compact help popover button beside metric labels */
[data-testid="stPopover"] > button {
  border: none !important; background: transparent !important;
  padding: 0 .15rem !important; margin-top: .55rem; font-size: .9rem;
}
</style>
""", unsafe_allow_html=True)

MODEL_EXPLAINER_MD = """
**In one sentence:** the model starts from the sportsbooks' own odds — the market is the
single best predictor of NFL games — then nudges that number with our Elo ratings and a few
backtest-proven adjustments, and only flags value when the gap between model and market is
big enough to beat the vig.

---

**How it works, in detail:**

**1. Market base (85% of the prediction).** Every book's moneyline implies a win probability
with the vig (their cut) baked in. We strip the vig from every book, take the median across
books, and use that as the "true" consensus. We tested the alternative: a pure stats model
(Elo) against the closing line went **51.1% ATS over 1,359 games — below the 52.4% needed
to break even at -110**. So the market leads; we don't fight it.

**2. Elo prior (15%).** FiveThirtyEight-style ratings updated game-by-game since 1999, with
margin-of-victory multipliers and offseason regression. Backtest: 62.9% straight-up win
accuracy. Its job: sanity-check the market and carry predictions before lines post.

**3. Backtest-validated adjustments (capped ±2.5 pts).** Only adjustments that proved
themselves against 5 years of closing lines are allowed in:
- *Injuries* — a starting QB Out moves the number ~5.5 pts; other starters ~0.4 each
- *Rest fade* — teams with 3+ extra rest days covered only 47% (the market overprices rest),
  so we shave half a point off the rested side

**4. Totals model.** Market total plus validated adjustments (capped ±3.5): wind 15+ mph
(−2.7), wind 10-14 (−1.2), close spread ≤3 (−1.3), blowout setup 7+ (+0.8), early season
(−1.0), extreme-under referees (−0.5 to −1.0).

**5. Edge → probability → money.** Model vs market gap becomes a cover probability
(NFL scoring margins are roughly normal, SD ≈ 13.3), then **EV%** at standard -110 odds,
then a **¼-Kelly** stake suggestion. If the edge is smaller than the vig, the app literally
says "no bet" — most games are.

**Honesty clause:** every angle badge shows its real 2021-25 record next to it, and the
📒 Bet Journal grades the model's picks against closing lines all season. If it stops
working, the numbers will say so.

---

**📖 Terms used above (plain English):**

- **Spread** — the handicap on a game. SEA -3.5 means Seattle must win by 4+ for a spread bet on them to win.
- **Cover** — beating the spread. SEA -3.5 "covers" if they win by 4 or more.
- **ATS (against the spread)** — a record measured against the spread, not wins/losses. A team can go 10-7 but 6-11 ATS.
- **Total / Over-Under** — combined points of both teams. Over 44.5 wins at 45+ combined points.
- **Moneyline (ML)** — a bet on who wins outright, no spread. Odds like -150 / +130.
- **-110** — standard odds: bet $110 to win $100. The $10 difference is the book's cut.
- **Vig (juice)** — the bookmaker's built-in cut. It's why both sides are -110 instead of +100, and why you must win 52.4% to break even.
- **De-vig** — removing that cut from the odds to reveal the book's *true* implied probability. That's how we find the real market price.
- **Closing line** — the final spread/total right before kickoff. The smartest number in betting — beating it consistently = real edge.
- **Elo** — a power rating per team (borrowed from chess). The gap between two ratings predicts the winner: +100 points ≈ 64% win chance, +200 ≈ 76%. Win and you take points from your opponent; upsets move ratings, expected wins barely do. Ours: home field = 48 pts (≈2 pts of spread), ratings pull ⅓ back to average each offseason. Full mini-lesson: the **❓ How It Works** page.
- **Cover probability** — the model's estimated chance a side covers. 55% means it expects to win that bet ~55 times out of 100.
- **EV (expected value)** — average profit per dollar bet, long run. +3% EV ≈ +$3 per $100 over many bets. Negative EV = the vig eats you.
- **Kelly / ¼-Kelly** — a formula for bet sizing from edge size. Full Kelly is aggressive; we show a quarter of it (¼-Kelly) to keep swings survivable.
- **Unit (u)** — your standard bet size, whatever it is. +2.5u profit = two and a half of your usual bets.
- **Push** — an exact tie against the number (lands exactly on the spread/total). Stake refunded.
- **No bet** — the model's edge is smaller than the vig, so betting would lose money long-term even if it "feels right." Discipline is the product.
"""

st.title("🏈 NFL Edge Finder")
st.caption("Predictor (sides+totals) • Props • SGP • Lines • Form • H2H (5y) • Injuries — click any game to expand")

# ---------------- auth gate ----------------
authenticator = auth_setup.get_authenticator()
if st.session_state.get("authentication_status") is not True:
    authenticator.login(location="main")
if st.session_state.get("authentication_status") is not True:
    st.stop()
if not st.session_state.get("username"):
    st.stop()  # authenticated but no username — never default to a real account
USER = st.session_state["username"]
NAME = st.session_state.get("name", USER)
LEVEL = db.user_level(USER)
IS_ADMIN = LEVEL == "admin"
IS_PAID = LEVEL in ("admin", "paid")  # full feature access (admins included)
CONTACT_EMAIL = "jeff.riyasat@gmail.com"

# central feature gates: feature -> minimum tier. Change tiers in ONE place.
_LEVEL_RANK = {"user": 0, "paid": 1, "admin": 2}
FEATURE_GATES = {"props": "paid", "sgp": "paid", "journal": "paid", "email_brief": "paid"}

# ONE value threshold everywhere: ★ stars, green cells, ⚡ badges, Completed
# receipts = exactly the Track Record bar (tracker.EDGE_MIN). "★ = the model
# bets this." No second, looser number for users to reconcile.
VALUE_EDGE_MIN = 2.0


def gate(feature):
    return _LEVEL_RANK.get(LEVEL, 0) >= _LEVEL_RANK[FEATURE_GATES.get(feature, "admin")]


def paywall(feature):
    """Upgrade wall shown to free-tier users behind gated features."""
    st.info(f"🔒 **{feature}** is a **Pro** feature.")
    st.markdown(
        "Pro unlocks: 🎰 **Player Props** (injury-aware projections vs live lines) · "
        "🧩 **SGP correlation finder** · 📒 **Bet Journal + CLV tracker** · "
        "📧 **daily email brief**\n\n"
        f"👉 To upgrade, contact us at [{CONTACT_EMAIL}](mailto:{CONTACT_EMAIL}).")

# ---------------- team logos (shared; same pattern as the games list) ----------------
TEAM_SET = {t for ts in an.DIVISIONS.values() for t in ts}
LOGO_ALIAS = {"STL": "LAR", "SD": "LAC", "OAK": "LV", "LA": "LAR"}  # relocated/legacy abbrs -> current logo
LOGO_CFG = {"Logo": st.column_config.ImageColumn("Logo", width="small")}

# Logo source: jsDelivr CDN mirror of the public repo's static/logos/.
# Streamlit Cloud's proxy/auth wall breaks its own /app/static/ route (logos 303/hang
# there despite enableStaticServing); the CDN works behind any auth, anywhere.
# NOTE: requires the repo to stay PUBLIC. If it ever goes private, switch LOGO_BASE
# back to "/app/static/logos" (works locally + on any VPS we control).
LOGO_BASE = "https://cdn.jsdelivr.net/gh/jriyasat/nflapp@main/static/logos"

def _logo_team(t):
    """Resolve a team abbr (incl. historical) to the abbr that has a logo PNG."""
    return t if t in TEAM_SET else LOGO_ALIAS.get(t)

def logo_img(t, size=24):
    """Inline logo <img> for markdown spots. Self-hides if the PNG is missing."""
    t = _logo_team(t)
    if not t:
        return ""
    return (f'<img src="{LOGO_BASE}/{t}.png" width="{size}" '
            f'style="vertical-align:middle;border-radius:4px;margin-right:4px" '
            f'onerror="this.style.display=\'none\'">')

def team_md(t, size=24):
    return f"{logo_img(t, size)}**{t}**"

_ABBR_TO_NAME = {v: k for k, v in dl.TEAM_NAME_TO_ABBR.items()}

def matchup_md(away, home, size=24):
    return f"{team_md(away, size)} @ {team_md(home, size)}"

def logo_url(t):
    """Logo URL for dataframe ImageColumn cells (None -> blank cell)."""
    t = _logo_team(t)
    return f"{LOGO_BASE}/{t}.png" if t else None

def pick_logo(t, picked=False, grade_icon=None, size=76, model=False):
    """Big pick'em-board logo. Green ring = your pick. Blue ring + 🤖 badge = model's
    side. Both on one logo = you're riding with the model; opposite logos = fading it."""
    lt = _logo_team(t)
    if not lt:
        return ""
    if picked:
        ring = "border:3px solid #7cffb2;box-shadow:0 0 14px #7cffb2aa;padding:3px;"
    elif model:
        ring = "border:3px solid #58a6ff;box-shadow:0 0 14px #58a6ff88;padding:3px;"
    else:
        ring = "border:3px solid transparent;"
    img = f'<img src="{LOGO_BASE}/{lt}.png" style="width:{size}px;border-radius:14px;{ring}">'
    robot = ("<span style='position:absolute;top:-10px;right:-10px;font-size:22px'>🤖</span>"
             if model else "")
    badge = f"<div style='font-size:20px;line-height:1'>{grade_icon}</div>" if grade_icon else ""
    return (f"<div style='text-align:center'>"
            f"<div style='position:relative;display:inline-block'>{img}{robot}</div>{badge}</div>")


# top-of-page link to the explainer (hidden when already on it)
if (st.session_state.get("nav_radio") != "❓ How It Works"
        and st.session_state.get("_goto") != "❓ How It Works"):
    if st.button("❓ HOW THE PREDICTOR WORKS", type="secondary"):
        st.session_state["_goto"] = "❓ How It Works"
        st.rerun()

# (loading overlay removed — app is fast enough post-optimization)

games = dl.load_games()

# visible warning if the cloud DB isn't wired (secrets missing/misconfigured)
if not db._turso_cfg()[0]:
    st.warning("⚠️ Not connected to the shared database (Turso secrets missing) — "
               "running on a temporary local DB. Logins and journals will NOT persist. "
               "Admin: check the secrets configuration.")

@st.cache_resource
def get_elo():
    return pr.Elo(games)

elo = get_elo()

@st.cache_data(ttl=12 * 3600)
def get_player_stats():
    ps = dl.load_player_stats()
    return ps, pm.defense_multipliers(ps)

try:
    player_stats, def_mults = get_player_stats()
except Exception:
    player_stats, def_mults = None, None

ABBR_TO_NAME = {v: k for k, v in dl.TEAM_NAME_TO_ABBR.items()}

@st.cache_data(ttl=300)
def get_user_settings(username):
    return db.get_user(username)

@st.cache_data(ttl=3600)
def get_projections(team, opp, inj_items, team_line=None):
    """Memoized per-matchup projections (the heaviest per-rerun compute).
    inj_items: tuple(sorted(injuries.items())) for hashability."""
    return pm.project_game(player_stats, def_mults, team, opp,
                           injuries=dict(inj_items), team_line=team_line)

def team_inj_map(team):
    m = {r["name"]: r["status"]
         for r in (nv_injuries.get(team) or {}).get("rows", []) if r.get("status")}
    return tuple(sorted(m.items()))

# ---------------- sidebar ----------------
st.sidebar.header("Controls")
_badge = {"admin": "🛠️ admin", "paid": "⭐ pro"}.get(LEVEL, "free")
st.sidebar.markdown(f"👤 **{NAME}** · {_badge}")
authenticator.logout("🚪 Log out", "sidebar")
st.sidebar.caption("21+ · Entertainment & informational purposes only — not betting advice. "
                   "If gambling stops being fun: **1-800-GAMBLER**. See **📜 Terms**.")
season, week = dl.current_season_week(games)
season = st.sidebar.number_input("Season", 2020, 2030, max(2020, min(2030, season)))
weeks = sorted(games[(games["season"] == season) & (games["game_type"].isin(["REG", "POST"]))]["week"].unique())
_round_lbl = (games[(games["season"] == season) & (games["game_round"] != "")]
              .groupby("week")["game_round"].first().to_dict())
week = st.sidebar.selectbox("Week", weeks, format_func=lambda wk: _round_lbl.get(wk, f"Week {wk}"),
                            index=weeks.index(week) if week in weeks else 0)
KEY_FILE = os.path.join(dl.CACHE, "odds_api_key.txt")
try:
    with open(KEY_FILE) as _f:
        saved_key = _f.read().strip()
except Exception:
    saved_key = ""
try:
    saved_key = st.secrets.get("ODDS_API_KEY", saved_key)  # house key on cloud
except Exception:
    pass
api_key = saved_key
if IS_ADMIN:
    api_key = st.sidebar.text_input("The Odds API key (optional)", value=saved_key, type="password",
                                    help="Free key at the-odds-api.com -> multi-book lines + line shopping")
    if api_key and api_key.strip() != saved_key:
        try:
            fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as _f:
                _f.write(api_key.strip())
            st.sidebar.success("Key saved to disk — persists across restarts")
        except Exception:
            pass
try:
    props_api_key = st.secrets.get("ODDS_API_KEY_PROPS", "") or api_key  # dedicated props quota pool
except Exception:
    props_api_key = api_key
def _lines_updated_at():
    # primary: the Turso single-fetcher payload (what Cloud actually serves —
    # its disk caches are usually empty, so the old disk-only check showed "—")
    try:
        _, ts = dl._sgo_board_raw()
        if ts:
            return ts
    except Exception:
        pass
    import glob as _g
    fs = _g.glob(os.path.join(dl.CACHE, "sgo_odds.json")) + _g.glob(os.path.join(dl.CACHE, "odds_api.json")) \
        + [f for f in _g.glob(os.path.join(dl.CACHE, "espn_*.json"))
           if not os.path.basename(f).startswith(("espn_live", "espn_sb", "espn_sum"))]
    return max((os.path.getmtime(f) for f in fs), default=None)


def _et(ts):
    """Epoch -> 'Sep 20, 4:25 PM ET'. Server-local formatting showed UTC on
    Streamlit Cloud ('it does local'); everything user-facing is ET now."""
    from zoneinfo import ZoneInfo
    return pd.Timestamp.fromtimestamp(ts, tz=ZoneInfo("America/New_York")).strftime("%b %-d, %-I:%M %p ET")


@st.cache_data(ttl=900, show_spinner=False)
def _board_rows(season, week):
    """Week-at-a-glance board: model vs market for every UPCOMING game (15-min cache).
    Completed games move to the Completed section (score + model receipts)."""
    wk = games[(games["season"] == season) & (games["game_type"].isin(["REG", "POST"])) &
               (games["week"] == week) & (games["result"].isna())].sort_values(["gameday", "gametime"])
    ts = _lines_updated_at()
    updated = _et(ts) if ts else "—"
    rows = []
    for _, g in wk.iterrows():
        away, home = g["away_team"], g["home_team"]
        wind_mph = None
        if pd.notna(g["gameday"]) and g["gameday"] <= pd.Timestamp.now() + pd.Timedelta(days=15):
            wind_mph, _ = wx.wind_for_game(g)
        pred = pr.predict_game(g, elo, books_by_abbr.get((away, home)), espn_odds.get((away, home)),
                               nv_injuries, wind_mph=wind_mph)
        ms, mk = pred.get("model_spread"), pred.get("market_spread")
        edge = pred.get("edge_pts")
        mt, kt = pred.get("model_total"), pred.get("market_total")
        rows.append({
            "Away": logo_url(away),
            "Home": logo_url(home),
            "Game": f"{away} @ {home}",
            "Model Line": fmt_spread(ms, home, away) if ms is not None else "—",
            "Market Line": fmt_spread(mk, home, away) if mk is not None else "—",
            "Edge": (f"{abs(edge):.1f} {home if edge > 0 else away}{' ★' if abs(edge) >= VALUE_EDGE_MIN else ''}"
                     if edge is not None and pred.get("market_src") == "books" else "—"),
            # ^ no edge shown vs fallback/implied lines — a star there is phantom value
            "Model Total": round(float(mt), 1) if mt is not None else None,
            "Market Total": round(float(kt), 1) if kt is not None else None,
            "Edge Total": round(float(mt - kt), 1) if mt is not None and kt is not None else None,
            "Updated": updated,
        })
    return rows


@st.cache_data(ttl=900, show_spinner=False)
def _completed_rows(season, week):
    """Completed games: final score + model receipts, graded at the nflverse
    CLOSING line (same standard as Track Record). Badges only where the model
    had a bettable lean (>=2.0 pts), matching the board's star/green rules."""
    wk = games[(games["season"] == season) & (games["game_type"].isin(["REG", "POST"])) &
               (games["week"] == week) & (games["result"].notna())].sort_values(["gameday", "gametime"])
    # honest receipts: each game's model line comes from an Elo that has NOT
    # absorbed that game's own result (one rebuild per distinct gameday)
    gd = pd.to_datetime(games["gameday"], errors="coerce")
    elo_by_day = {d: pr.Elo(games[gd < d]) for d in sorted(pd.to_datetime(wk["gameday"]).unique())}
    rows = []
    for _, g in wk.iterrows():
        away, home = g["away_team"], g["home_team"]
        pred = pr.predict_game(g, elo_by_day.get(pd.Timestamp(g["gameday"]), elo), None, None, nv_injuries)
        ms = pred.get("model_spread")          # home-perspective (neg = home)
        mt = pred.get("model_total")
        mk_home = -float(g["spread_line"]) if pd.notna(g["spread_line"]) else None
        kt = float(g["total_line"]) if pd.notna(g["total_line"]) else None
        margin = float(g["result"])            # home margin
        actual_total = float(g["total"]) if pd.notna(g["total"]) else None
        # spread receipt
        sp_pick_logo, sp_badge = "", "—"
        if ms is not None and mk_home is not None:
            edge_h = mk_home - ms              # >0: model likes home vs market
            if abs(edge_h) >= VALUE_EDGE_MIN:
                pick_home = edge_h > 0
                cover = margin + mk_home       # >0 home covers, <0 away covers
                hit = (cover > 0) if pick_home else (cover < 0)
                sp_badge = "➖" if cover == 0 else ("✅" if hit else "❌")
                sp_pick_logo = logo_url(home if pick_home else away)
        # total receipt
        tot_lean = "—"
        if mt is not None and kt is not None and actual_total is not None:
            diff = float(mt) - kt
            if abs(diff) >= VALUE_EDGE_MIN:
                over = diff > 0
                hit = (actual_total > kt) if over else (actual_total < kt)
                badge = "➖ push" if actual_total == kt else ("✅" if hit else "❌")
                tot_lean = f"{'OVER' if over else 'UNDER'} {kt:.1f} {badge}"
        winner = home if margin > 0 else (away if margin < 0 else "")
        rows.append({
            "Final": f"{away} {int(g['away_score'])} @ {home} {int(g['home_score'])}",
            "Winner": logo_url(winner) if winner else "",
            "Model Line": fmt_spread(ms, home, away) if ms is not None else "—",
            "Closing Line": fmt_spread(mk_home, home, away) if mk_home is not None else "—",
            "Spread pick": sp_pick_logo,
            "ATS": sp_badge,
            "Total lean": tot_lean,
        })
    return rows


if st.sidebar.button("🔄 Refresh live data",
                     help="Refreshes spreads, totals, injuries & news. Prop lines use the "
                          "24h daily cache — refresh those per game on the Props tab."):
    import glob
    import os
    for f in glob.glob(os.path.join(dl.CACHE, "espn_*.json")) + glob.glob(os.path.join(dl.CACHE, "odds_api.json")) \
            + glob.glob(os.path.join(dl.CACHE, "sgo_odds.json")):
        os.remove(f)
    _board_rows.clear()
    st.rerun()

week_games = games[(games["season"] == season) & (games["game_type"].isin(["REG", "POST"])) &
                   (games["week"] == week)].sort_values(["gameday", "gametime"])
if week_games.empty:
    st.warning("No games found for that week.")
    st.stop()

# ---------------- live data ----------------
espn_odds = {}
try:
    espn_odds = dl.espn_week_odds(season, week)
except Exception as e:
    if IS_ADMIN:
        st.sidebar.warning(f"ESPN odds unavailable: {e}")

books_by_abbr = {}
odds_err = None
odds_source = None
_sgo_key = dl.sgo_api_key()
try:
    raw = dl.cached_sgo_lines()  # free & keyless: Turso shared cache / disk (works on Cloud)
    odds_source = "SportsGameOdds" if raw else None
    if not raw and _sgo_key:  # live fetch only when the shared cache is empty
        raw = dl.sgo_lines(_sgo_key)
        odds_source = "SportsGameOdds"
    if not raw and api_key:  # last resort: The Odds API (quota-dead main key)
        raw = dl.odds_api_lines(api_key)
        odds_source = "The Odds API"
    for (away_name, home_name), books in (raw or {}).items():
        key = (dl.TEAM_NAME_TO_ABBR.get(away_name), dl.TEAM_NAME_TO_ABBR.get(home_name))
        if all(key):
            books_by_abbr[key] = books
except Exception as e:
    odds_err = str(e)
if odds_err and IS_ADMIN:
    st.sidebar.error(f"Odds ({odds_source or 'no key'}): {odds_err}")
elif not books_by_abbr and (_sgo_key or api_key) and IS_ADMIN:
    st.sidebar.info(f"{odds_source}: no NFL markets on the board right now.")

injuries = {}
injuries_err = None
try:
    injuries = dl.espn_injuries()
except Exception as e:
    injuries_err = str(e)

try:
    nv_injuries, nv_status = dl.nflverse_injuries()
    nv_injuries = dl.apply_manual_outs(nv_injuries, season, week)  # Jeff's manual bench list
    nv_injuries = dl.apply_sleeper_outs(nv_injuries, season, week)  # fast Sleeper outs (pre-official)
except Exception:
    nv_injuries, nv_status = {}, "unavailable"

st.sidebar.markdown(f"**{len(week_games)} games** loaded • injuries for {len(injuries)} teams")
_games_mt = os.path.getmtime(os.path.join(dl.CACHE, "games.csv")) \
    if os.path.exists(os.path.join(dl.CACHE, "games.csv")) else None
_lines_ts = _lines_updated_at()
st.sidebar.caption(f"🕐 Scores updated {_et(_games_mt) if _games_mt else '—'} · "
                   f"Lines updated {_et(_lines_ts) if _lines_ts else '—'}")
views = (["Games", "🔴 Live", "📒 Bet Journal", "📈 Track Record", "🏆 Pick'em", "📰 News", "🏅 Standings",
          "📊 Power Rankings", "🏟️ Playoff Picture", "❓ How It Works", "📜 Terms", "⚙️ Settings"] + (["👥 Users"] if IS_ADMIN else []))
_qp = st.query_params.get("page")
if _qp:  # deep-link support, e.g. ?page=journal from the bet-slip success link
    del st.query_params["page"]
    if _qp == "journal":
        st.session_state["_goto"] = "📒 Bet Journal"
if "_goto" in st.session_state:
    st.session_state["nav_radio"] = st.session_state.pop("_goto")
page = st.sidebar.radio("View", views, key="nav_radio")

# ---------------- bet journal page ----------------
def journal_page():
    st.header("📒 Bet Journal + CLV Tracker")
    st.caption(f"Private journal of **{NAME}** — only you can see this.")
    bets = journal.settle(journal.load_bets(USER), games, USER)
    s = journal.summary(bets)
    parlays = db.settle_parlays(games, USER)
    settled_parlays = [p for p in parlays if p["status"] in ("won", "lost", "push")]
    par_profit = sum(float(p["profit"] or 0) for p in settled_parlays)
    par_staked = sum(float(p["stake"] or 0) for p in settled_parlays)
    if par_staked:
        s["profit"] = s.get("profit", 0) + par_profit
        s["staked"] = s.get("staked", 0) + par_staked
        s["roi"] = 100 * s["profit"] / s["staked"] if s["staked"] else 0
    c = st.columns(5)
    c[0].metric("Record", s.get("record", "0-0-0"))
    c[1].metric("Profit", f"{s.get('profit', 0):+.2f}u" if s.get("staked") else "-")
    c[2].metric("ROI", f"{s.get('roi', 0):+.1f}%" if s.get("staked") else "-")
    c[3].metric("Avg CLV", f"{s.get('avg_clv', 0):+.2f}" if s.get("n_clv") else "-")
    c[4].metric("Beat the close", f"{s.get('beat_close_pct', 0):.0f}% ({s.get('n_clv', 0)})"
                if s.get("n_clv") else "-")
    me_u = get_user_settings(USER) or {}
    if me_u.get("bankroll"):
        br, un = me_u["bankroll"], me_u.get("unit") or 1.0
        pnl = s.get("profit", 0) * un
        st.metric("💰 Bankroll balance", f"${br + pnl:,.0f}",
                  f"started ${br:,.0f} · P/L ${pnl:+,.0f}")
    with st.expander("💰 Bankroll settings"):
        b1, b2 = st.columns(2)
        br_in = b1.number_input("Bankroll ($)", min_value=0.0,
                                value=float(me_u.get("bankroll") or 0), step=50.0)
        un_in = b2.number_input("Unit size ($)", min_value=0.0,
                                value=float(me_u.get("unit") or 0), step=5.0,
                                help="Journal stakes are in units — this converts them to $.")
        if st.button("Save bankroll"):
            db.update_bankroll(USER, br_in, un_in)
            get_user_settings.clear()
            st.success("Bankroll saved ✅")
            st.rerun()
    st.caption("CLV: positive = you got a better number than the close. Beating the close "
               ">53% of the time over 100+ bets is the strongest known signal of a real edge.")

    # 🎟️ bet slip review (legs added from the 🎟️ Slip tab on any game)
    slip = st.session_state.setdefault("slip", [])
    if slip:
        with st.expander(f"🎟️ Bet slip — {len(slip)} leg(s)", expanded=True):
            for i, leg in enumerate(slip):
                lc1, lc2 = st.columns([11, 1])
                txt = (f"**{leg['game']}** · {leg['bet_type']} **{leg['selection']}**"
                       + (f" {leg['line']:+.1f}" if leg.get("line") is not None else "")
                       + f" ({leg['odds']:+d})")
                lc1.markdown(txt)
                if lc2.button("✕", key=f"slip_rm_{i}"):
                    slip.pop(i)
                    st.rerun()
            dec = 1.0
            for leg in slip:
                dec *= db._american_to_dec(leg["odds"])
            auto_am = (round((dec - 1) * 100) if dec >= 2 else round(-100 / (dec - 1))) \
                if len(slip) > 1 else slip[0]["odds"]
            comb = st.number_input("Combined odds (auto — edit for boosts/SGP pricing)",
                                   value=auto_am, step=5, key=f"slip_comb_{len(slip)}")
            sc1, sc2 = st.columns(2)
            stake = sc1.number_input("Stake (units)", value=1.0, step=0.5, min_value=0.1,
                                     key="slip_stake")
            book = sc2.text_input("Book", key="slip_book")
            b1, b2 = st.columns(2)
            if b1.button("💾 Save parlay", disabled=len(slip) < 2, type="primary"):
                db.save_parlay(USER, slip, float(comb), float(stake), book, "parlay")
                st.session_state["slip"] = []
                st.success("Parlay saved — legs grade automatically as games finish.")
                st.rerun()
            if b2.button("💾 Save as round robin (manual result)", disabled=len(slip) < 3,
                         help="One ticket, total stake, you enter the result when it settles"):
                db.save_parlay(USER, slip, None, float(stake), book, "round_robin")
                st.session_state["slip"] = []
                st.success("Round robin saved — enter the result below when it settles.")
                st.rerun()

    with st.expander("➕ Log a bet", expanded=not len(bets)):
        gs = games[(games["season"] == season) & (games["game_type"].isin(["REG", "POST"]))].sort_values(["week", "gameday"])
        labels = [f"{r['away_team']} @ {r['home_team']} — {r['game_round'] or 'Week ' + str(int(r['week']))}"
                  for _, r in gs.iterrows()]
        pick = st.selectbox("Game", labels)
        glabel = pick.split(" — ")[0]
        away_t, home_t = glabel.split(" @ ")
        btype = st.selectbox("Bet type", ["spread", "ml", "total"])
        if btype == "total":
            sel = st.selectbox("Side", ["over", "under"])
            default_line = 45.5
        elif btype == "spread":
            sel = st.selectbox("Team", [away_t, home_t])
            default_line = -3.0
        else:
            sel = st.selectbox("Team", [away_t, home_t])
            default_line = 0.0
        c1, c2, c3 = st.columns(3)
        line = c1.number_input("Line (team's spread / total)", value=default_line, step=0.5,
                               disabled=(btype == "ml"))
        odds = c2.number_input("Odds (American)", value=-110, step=5)
        stake = c3.number_input("Stake (units)", value=1.0, step=0.5, min_value=0.1)
        book = st.text_input("Book", "")
        if st.button("💾 Save bet"):
            journal.save_bet({
                "date": pd.Timestamp.now().strftime("%Y-%m-%d"), "season": season,
                "week": int(pick.split("(W")[1].rstrip(")")), "game": glabel,
                "bet_type": btype, "selection": sel, "line": line, "odds": odds,
                "stake": stake, "book": book}, USER)
            st.success("Saved. CLV fills in at kickoff; grade lands after the final.")
            st.rerun()

    # ---------------- Logged (pending) vs Settled ----------------
    GR = {"won": "✅", "lost": "❌", "push": "➖", "pending": "⏳"}
    pend_s = bets[bets["status"] == "pending"] if len(bets) else bets.iloc[0:0]
    done_s = bets[bets["status"] != "pending"] if len(bets) else bets.iloc[0:0]
    pend_p = [p for p in parlays if p["status"] == "pending"]
    done_p = [p for p in parlays if p["status"] != "pending"]

    def _to_win(odds, stake):
        return f"{float(stake) * (db._american_to_dec(float(odds)) - 1):+.2f}u"

    def _singles_table(df, show_profit):
        show = df.copy()
        show["clv"] = show["clv"].apply(lambda v: f"{float(v):+.2f}" if str(v) not in ("", "nan") else "…")
        show.insert(0, "Logo", show["selection"].map(logo_url))
        show["To Win"] = show.apply(lambda r: _to_win(r["odds"], r["stake"]), axis=1)
        cols = ["id", "Logo", "selection", "date", "game", "bet_type", "line", "odds",
                "stake", "To Win", "book", "status"]
        if show_profit:
            cols += ["profit", "clv"]
        st.dataframe(show[cols], column_config=LOGO_CFG, hide_index=True, width="stretch")

    def _parlay_expander(pl):
        odds_txt = f"{int(pl['combined_odds']):+d}" if pl["combined_odds"] is not None else "manual"
        to_win = (f"To Win {_to_win(pl['combined_odds'], pl['stake'])}"
                  if pl["combined_odds"] is not None else "To Win: manual")
        profit_txt = (f" · {pl['profit']:+.2f}u"
                      if pl["status"] != "pending" and pl["profit"] is not None else "")
        with st.expander(f"{GR.get(pl['status'], '⏳')} {pl['kind'].replace('_', ' ').title()} · "
                         f"{len(pl['legs'])} legs · {odds_txt} · {pl['stake']:g}u · "
                         f"{to_win}{profit_txt} — {pl['created_at']}"):
            lrows = [{
                "Pick": logo_url(leg["selection"]),
                "Game": leg["game"], "Type": leg["bet_type"], "Sel": leg["selection"],
                "Line": f"{leg['line']:+.1f}" if leg.get("line") is not None else "-",
                "Closing": f"{leg['closing_line']:+.1f}" if leg.get("closing_line") is not None else "-",
                "Result": GR.get(leg["grade"], "⏳"),
            } for leg in pl["legs"]]
            st.dataframe(pd.DataFrame(lrows),
                         column_config={"Pick": st.column_config.ImageColumn("Pick", width="small")},
                         hide_index=True, width="stretch")
            if pl["kind"] == "round_robin" and pl["status"] == "pending":
                r1, r2 = st.columns(2)
                res = r1.selectbox("Settle round robin", ["won", "lost"], key=f"rr_res_{pl['id']}")
                payout = r2.number_input("Profit (units, excl. stake)", value=0.0, step=0.5,
                                         key=f"rr_pay_{pl['id']}", disabled=(res != "won"))
                if st.button("💾 Settle", key=f"rr_go_{pl['id']}"):
                    db.settle_rr(pl["id"], res, payout)
                    st.rerun()
            if pl["status"] == "pending":
                if st.button("🗑️ Delete ticket", key=f"par_del_{pl['id']}"):
                    db.delete_parlay(pl["id"])
                    st.rerun()

    if len(pend_s) or pend_p:
        st.subheader("📋 Logged")
    if len(pend_s):
        st.markdown("**Singles**")
        _singles_table(pend_s.sort_values(["week", "date"], ascending=False), show_profit=False)
        del_id = st.selectbox("Delete a pending bet (by id)", [""] + pend_s["id"].tolist())
        if del_id and st.button("🗑️ Delete"):
            journal.delete_bet(del_id, USER)
            st.rerun()
    if pend_p:
        st.markdown("**🎟️ Parlays & Round Robins**")
        for pl in pend_p:
            _parlay_expander(pl)

    if len(done_s) or done_p:
        st.subheader("✅ Settled")
    if len(done_s):
        st.markdown("**Singles**")
        _singles_table(done_s.sort_values(["week", "date"], ascending=False), show_profit=True)
    if done_p:
        st.markdown("**🎟️ Parlays & Round Robins**")
        for pl in done_p:
            _parlay_expander(pl)

if page == "📒 Bet Journal":
    if not gate("journal"):
        st.header("📒 Bet Journal + CLV Tracker")
        paywall("The Bet Journal + CLV Tracker")
        st.stop()
    journal_page()
    st.stop()

# ---------------- live page ----------------
def _live_score_map():
    """{(away, home): live event} — ESPN first, SGO when ESPN is WAF-banned."""
    try:
        evs = dl.espn_live_scores(season, week)
        if evs:
            return {(ev["away"], ev["home"]): ev for ev in evs}
    except Exception:
        pass
    try:
        key = dl.sgo_api_key()
        if key:
            return {(ev["away"], ev["home"]): ev for ev in dl.sgo_live_scores(key)}
    except Exception:
        pass
    return {}


def _live_body(season, week):
    live = list(_live_score_map().values())  # ESPN first, SGO fallback when WAF-banned
    if not live:
        st.info("Live scores unavailable right now (ESPN may be rate-limiting). Try again shortly.")
        return
    bets = journal.load_bets(USER)
    pending = bets[bets["status"] == "pending"] if not bets.empty else bets
    wk_picks = db.load_pickem_week(season, week)
    any_live = False
    for ev in live:
        state = ev["state"]
        if state == "in":
            any_live = True
            badge = f"🟢 LIVE Q{ev['period']} {ev['clock']}"
        elif state == "post":
            badge = "✅ Final"
        else:
            badge = f"⏰ {ev['detail'] or 'upcoming'}"
        if state != "pre":
            score_line = (f"**{ev['a_score']}** {logo_img(ev['away'], 22)} {_ABBR_TO_NAME.get(ev['away'], ev['away'])}"
                          f" @ **{ev['h_score']}** {logo_img(ev['home'], 22)} {_ABBR_TO_NAME.get(ev['home'], ev['home'])}")
            st.markdown(f"{score_line} — {badge}", unsafe_allow_html=True)
        else:
            st.markdown(f"{matchup_md(ev['away'], ev['home'], 22)} — {badge}",
                        unsafe_allow_html=True)
        margin = ev["h_score"] - ev["a_score"]
        notes = []
        if not pending.empty:
            for _, b in pending[pending["game"] == ev["label"]].iterrows():
                sel, line = str(b["selection"]), float(b["line"] or 0)
                if state == "pre":
                    notes.append(f"🎟️ your bet: {sel} {line:+g}")
                else:
                    tm = margin if sel == ev["home"] else -margin
                    if b["bet_type"] in ("over", "under"):
                        tot = ev["a_score"] + ev["h_score"]
                        diff = tot - line if b["bet_type"] == "over" else line - tot
                    else:
                        diff = tm + line
                    status = f"✅ by {diff:.0f}" if diff > 0 else (f"❌ by {-diff:.0f}" if diff < 0 else "➖ push")
                    notes.append(f"🎟️ {sel} {line:+g} {b['bet_type']}: {status}")
        if not wk_picks.empty:
            for _, pk in wk_picks[wk_picks["game"] == ev["label"]].iterrows():
                if state != "pre":
                    tm = margin if pk["pick"] == ev["home"] else -margin
                    diff = tm + (pk["line"] or 0)
                    status = "✅" if diff > 0 else ("❌" if diff < 0 else "➖")
                    notes.append(f"🏆 {pk['user']}: {pk['pick']} {pk['line']:+g} {status}")
                else:
                    notes.append(f"🏆 {pk['user']}: {pk['pick']} {pk['line']:+g}")
        if notes:
            st.caption("  •  ".join(notes))
    if not any_live and all(ev["state"] == "pre" for ev in live):
        st.caption("No games in progress — this page lights up at kickoff. Auto-refreshes every 60s.")


def live_page():
    st.header(f"🔴 Live — Week {week}")
    if hasattr(st, "fragment"):
        @st.fragment(run_every=60)
        def _frag():
            _live_body(season, week)
        _frag()
    else:
        _live_body(season, week)
        if st.button("🔄 Refresh"):
            st.rerun()

if page == "🔴 Live":
    live_page()
    st.stop()

# ---------------- pick'em page ----------------
def _kickoff_passed(g):
    """Pick lock for this game: 5 minutes before kickoff (mirrors db.PICK_LOCK)."""
    try:
        if pd.isna(g["gameday"]):
            return False
        gt = str(g.get("gametime", "13:00"))
        hh, mm = int(gt.split(":")[0]), int(gt.split(":")[1])
        return (pd.Timestamp.now()
                > g["gameday"] + pd.Timedelta(hours=hh, minutes=mm) - pd.Timedelta(minutes=5))
    except Exception:
        return True  # fail CLOSED: can't verify kickoff -> treat as locked


def pickem_page():
    st.header("🏆 Weekly Pick'em")
    st.caption("Up to **5 games** against the spread, every week. **Change picks freely until "
               "5 minutes before each kickoff** — then they lock. Tap a logo to pick, tap it "
               "again to remove. Your line is whatever's current at the moment you make "
               "(or change) a pick.")

    # 🤖 model picks — public immediately (transparency over gamesmanship; tailing is fine)
    st.subheader(f"🤖 Model picks — Week {week}")
    model_picks = db.load_pickem("model", season, week)
    if model_picks.empty:
        st.info("Model's picks drop with the Tuesday 8 AM brief (the first brief after the "
                "week's Monday-night game ends) — it plays its top-5 edge games, at the lines "
                "posted when it enters.")
    else:
        GRADE_ICON = {"won": "✅ won", "lost": "❌ lost", "push": "➖ push", "pending": "⏳ pending"}
        show = pd.DataFrame({
            "Game": model_picks["game"],
            "Pick": model_picks["pick"].map(logo_url),  # logo IS the pick
            "Line": model_picks["line"].apply(lambda v: f"{float(v):+g}" if pd.notna(v) else "-"),
            "Result": model_picks["grade"].map(lambda g: GRADE_ICON.get(g, g)),
        })
        st.dataframe(show,
                     column_config={"Pick": st.column_config.ImageColumn("Pick", width="small")},
                     hide_index=True, width="stretch")
        made_raw = model_picks["created_at"].dropna().max()
        if made_raw:
            ts = pd.Timestamp(made_raw)
            made = (f"{ts:%a} {ts:%b} {ts.day}, "
                    f"{ts.hour % 12 or 12}:{ts:%M} {'AM' if ts.hour < 12 else 'PM'}")
            st.caption(f"🕐 Picks made **{made}** — locked at the lines posted at that moment.")
        mrec = next((r for r in db.pickem_leaderboard(season) if r["user"] == "model"), None)
        if mrec:
            st.markdown(f"**Model pick'em record:** {mrec['record']} "
                        f"({mrec['win_pct']*100:.0f}%)")
        st.caption("⚠️ **PLEASE NOTE:** The model is **required to pick 5 games every week** in "
                   "pick'em — those are the rules of the game, same as you. On the 📈 **Track "
                   "Record** page it plays by its own discipline: it only logs picks where its "
                   "edge vs the market is **2+ points**, graded at the closing line. Pick'em "
                   "record = the model playing your game. Track Record = the model's real bets.")
    for w in range(1, week + 1):
        db.grade_pickem(games, season, w)

    mine = db.load_pickem(USER, season, week)
    picked = dict(zip(mine["game"], mine["pick"])) if not mine.empty else {}
    line_by_game = dict(zip(mine["game"], mine["line"])) if not mine.empty else {}
    grade_by_game = dict(zip(mine["game"], mine["grade"])) if not mine.empty else {}

    st.markdown("""<style>
.stElementContainer:has(.sticky-picks) { position: sticky; top: 2.9rem; z-index: 999;
  background: rgba(14,17,23,0.97); border-bottom: 1px solid #2a2f3a; }
.sticky-picks { padding: 0.45rem 0 0.35rem; font-size: 1.3rem; font-weight: 700; }
</style>""", unsafe_allow_html=True)
    st.markdown(f"<div class='sticky-picks'>🏆 Week {week} — your picks "
                f"(<span style='color:#7cffb2'>{len(picked)}/5</span>)</div>",
                unsafe_allow_html=True)
    model_side = (dict(zip(model_picks["game"], model_picks["pick"]))
                  if not model_picks.empty else {})
    GRADE_MARK = {"won": "✅", "lost": "❌", "push": "➖"}
    for _, g in week_games.iterrows():
        away, home = g["away_team"], g["home_team"]
        label = f"{away} @ {home}"
        mside = model_side.get(label)
        sp = g["spread_line"]
        locked = _kickoff_passed(g)
        my = picked.get(label)
        grade = grade_by_game.get(label)
        gicon = GRADE_MARK.get(grade) if my and grade != "pending" else None
        day = g["gameday"].strftime("%a %b %d") if pd.notna(g["gameday"]) else ""
        ca, cm, ch = st.columns([2, 1, 2])
        ca.markdown(pick_logo(away, my == away, gicon if my == away else None,
                              model=mside == away), unsafe_allow_html=True)
        ch.markdown(pick_logo(home, my == home, gicon if my == home else None,
                              model=mside == home), unsafe_allow_html=True)
        if pd.notna(sp):
            fav = sp if sp < 0 else -sp  # favorite's line, always negative
            lt = "PK" if sp == 0 else f"{fav:+.1f}"
        else:
            lt = "—"
        cm.markdown(f"<div style='text-align:center;padding-top:14px'>"
                    f"<span style='font-size:24px;font-weight:700'>{lt}</span><br>"
                    f"<span style='color:#888'>@</span><br>"
                    f"<small style='color:#888'>{day} {g.get('gametime', '')} ET"
                    f"{' 🔒' if locked else ''}</small></div>", unsafe_allow_html=True)
        if not locked and pd.notna(sp):
            full = len(picked) >= 5 and label not in picked
            if ca.button(f"{away}", key=f"pk_a_{label}",
                         type="primary" if my == away else "secondary",
                         use_container_width=True):
                if my == away:
                    db.delete_pickem(USER, season, week, label)
                    st.rerun()
                elif full:
                    st.warning("You're at 5/5 — tap one of your glowing picks to remove it first.")
                else:
                    db.save_pickem(USER, season, week, label, away, float(sp))
                    st.rerun()
            if ch.button(f"{home}", key=f"pk_h_{label}",
                         type="primary" if my == home else "secondary",
                         use_container_width=True):
                if my == home:
                    db.delete_pickem(USER, season, week, label)
                    st.rerun()
                elif full:
                    st.warning("You're at 5/5 — tap one of your glowing picks to remove it first.")
                else:
                    db.save_pickem(USER, season, week, label, home, float(-sp))
                    st.rerun()

    st.subheader("🏆 Leaderboard")
    lb = db.pickem_leaderboard(season)
    if lb:
        st.dataframe(pd.DataFrame([{"Player": r["user"], "Record": r["record"],
                                    "Win %": f"{r['win_pct']*100:.0f}%"} for r in lb]),
                     hide_index=True, width="stretch")
    else:
        st.info("No graded picks yet this season — standings appear after Week 1.")

    wk_all = db.load_pickem_week(season, week)
    if not wk_all.empty:
        locked_games = {f"{g['away_team']} @ {g['home_team']}"
                        for _, g in week_games.iterrows() if _kickoff_passed(g)}
        vis = wk_all[wk_all["game"].isin(locked_games)]
        if not vis.empty:
            st.subheader("Everyone's picks (locked games)")
            vis = vis.rename(columns={"user": "Player", "game": "Game", "pick": "Pick",
                                      "line": "Line", "grade": "Result"})
            vis["Pick"] = vis["Pick"].map(logo_url)  # logo IS the pick
            st.dataframe(vis, column_config={"Pick": st.column_config.ImageColumn("Pick", width="small")},
                         hide_index=True, width="stretch")

if page == "🏆 Pick'em":
    pickem_page()
    st.stop()

# ---------------- news page ----------------
@st.cache_data(ttl=900)
def get_news():
    return dl.merged_news()


def _ago(iso):
    try:
        t = pd.Timestamp(iso)
        if t.tzinfo is not None:
            t = t.tz_convert(None)
        d = pd.Timestamp.now() - t
        h = d.total_seconds() / 3600
        return f"{int(d.total_seconds()//60)}m ago" if h < 1 else (f"{int(h)}h ago" if h < 48 else t.strftime("%b %d"))
    except Exception:
        return ""


def news_page():
    st.header("📰 NFL News")
    view = st.radio("Feed", ["All news", "🏥 Injuries & roster moves"], horizontal=True)
    items = get_news()
    if view != "All news":
        items = [i for i in items if dl.is_injury_news(i)]
    if not items:
        st.info("News feed unavailable right now — try again in a few minutes.")
        return
    # top stories with images as cards
    with_img = [i for i in items if i.get("img")]
    top = with_img[:3]
    if top:
        cols = st.columns(len(top))
        for col, it in zip(cols, top):
            with col:
                st.image(it["img"], width="stretch")
                badge = "🏥 " if dl.is_injury_news(it) else ""
                title = f"[{it['title']}]({it['link']})" if it.get("link") else it["title"]
                st.markdown(f"{badge}**{title}**")
                st.caption(f"{it['source']} · {_ago(it.get('published',''))}")
        top_keys = {" ".join(i["title"].lower().split())[:80] for i in top}
        items = [i for i in items if " ".join(i["title"].lower().split())[:80] not in top_keys]
        st.divider()
    st.caption(f"{len(items)} stories • ESPN + CBS • 🏥 = moves lines")
    for it in items:
        badge = "🏥 " if dl.is_injury_news(it) else ""
        title = f"[{it['title']}]({it['link']})" if it.get("link") else it["title"]
        st.markdown(f"{badge}**{title}**  \n<small>{it['source']} · {_ago(it.get('published',''))}</small>",
                    unsafe_allow_html=True)
        if it.get("desc"):
            st.caption(it["desc"][:220])

if page == "📰 News":
    news_page()
    st.stop()

# ---------------- standings page ----------------
def standings_page():
    st.header("🏅 Standings")
    played = sorted(games[games["result"].notna()]["season"].unique())
    default = int(played[-1]) if len(played) else season
    yr = st.selectbox("Season", sorted(set(played + [season])), index=len(set(played + [season])) - 1)
    stats = an.team_stats(games, yr)
    t1, t2 = st.tabs(["🏅 Standings", "🎯 ATS Standings"])
    with t1:
        if yr == default and default != season:
            st.caption("2026 hasn't kicked off yet — showing last season. Flips automatically in Week 1.")
        afc, nfc = st.columns(2)
        for conf, col in (("AFC", afc), ("NFC", nfc)):
            seeds = an.playoff_seeds(stats, conf)
            with col:
                for div in [d for d in an.DIVISIONS if d.startswith(conf)]:
                    rows = []
                    for t in sorted(an.DIVISIONS[div], key=lambda x: an._winpct(stats[x]), reverse=True):
                        s = stats[t]
                        rows.append({"Team": t, "Logo": logo_url(t), "W": s["w"], "L": s["l"],
                                     "T": s["t"], "PF": s["pf"], "PA": s["pa"],
                                     "Seed": str(seeds[t]) if t in seeds else ""})
                    st.markdown(f"**{div}**")
                    st.dataframe(pd.DataFrame(rows), column_config=LOGO_CFG,
                                 hide_index=True, width="stretch")
        st.caption("Seeds 1-4 = division leaders • 5-7 = wildcards")
    with t2:
        rows = []
        for t, s in stats.items():
            n = s["ats_w"] + s["ats_l"]
            rows.append({"Team": t, "Logo": logo_url(t),
                         "ATS": f"{s['ats_w']}-{s['ats_l']}-{s['ats_p']}",
                         "Cover %": round(100 * s["ats_w"] / n, 1) if n else 0.0})
        rows.sort(key=lambda r: -r["Cover %"])
        st.dataframe(pd.DataFrame(rows), column_config=LOGO_CFG, hide_index=True, width="stretch")
        st.caption("Against-the-spread record vs closing lines — the standings that pay.")

if page == "🏅 Standings":
    standings_page()
    st.stop()

# ---------------- power rankings page ----------------
@st.cache_data(ttl=3600)
def _rankings_data(season):
    elo = pr.Elo(games)
    cur = elo.ratings
    snap = {wk: ratings for s, wk, ratings in elo.history if s == season}
    # Δ wk = movement in the last FULLY completed week (mid-week, partial results
    # would show "– +0" for everyone who hasn't played yet — confusing)
    sg = games[(games["season"] == season) & games["game_type"].isin(["REG", "POST"])]
    complete = [wk for wk, grp in sg.groupby("week") if grp["result"].notna().all()]
    delta = {}
    if complete:
        lw = max(complete)
        if lw in snap and (lw - 1) in snap:
            delta = {t: snap[lw].get(t, 0) - snap[lw - 1].get(t, 0) for t in snap[lw]}
    rows = []
    for t, r in sorted(cur.items(), key=lambda kv: -kv[1]):
        if t not in TEAM_SET:
            continue  # defunct franchises (STL/SD/OAK) — in history, not in current rankings
        d = delta.get(t, 0)
        rows.append({"#": len(rows) + 1, "Team": t, "Logo": logo_url(t), "Rating": round(r),
                     "Δ wk": f"{'↑' if d > 0.5 else ('↓' if d < -0.5 else '–')} {d:+.0f}" if delta else "–"})
    return rows


TEAM_COLORS = {  # official primary brand color per team, for the progression chart
    "ARI": "#97233F", "ATL": "#A71930", "BAL": "#241773", "BUF": "#00338D",
    "CAR": "#0085CA", "CHI": "#0B162A", "CIN": "#FB4F14", "CLE": "#311D00",
    "DAL": "#041E42", "DEN": "#FB4F14", "DET": "#0076B6", "GB": "#203731",
    "HOU": "#03202F", "IND": "#002C5F", "JAX": "#006778", "KC": "#E31837",
    "LAC": "#0080C6", "LAR": "#003594", "LV": "#000000", "MIA": "#008E97",
    "MIN": "#4F2683", "NE": "#002244", "NO": "#D3BC8D", "NYG": "#0B2265",
    "NYJ": "#125740", "PHI": "#004C54", "PIT": "#FFB612", "SEA": "#002244",
    "SF": "#AA0000", "TB": "#D50A0A", "TEN": "#4B92DB", "WAS": "#5A1414",
}


@st.cache_data(ttl=3600)
def _elo_history_df(season):
    """[(week, team, rating)] for every played week this season — one cached
    Elo fit, snapshots taken during its normal pass (no extra refits)."""
    elo = pr.Elo(games)
    rows = [{"Week": wk, "Team": t, "Rating": round(r)}
            for s, wk, ratings in elo.history if s == season
            for t, r in ratings.items() if t in TEAM_SET]
    return pd.DataFrame(rows)


def rankings_page():
    st.header("📊 Elo Power Rankings")
    st.caption("Our model's power ratings — updated after every game. "
               "Gap between two ratings predicts the winner (+100 pts ≈ 64% win chance). "
               "More: ❓ How It Works.")
    rows = _rankings_data(season)
    half = (len(rows) + 1) // 2
    c1, c2 = st.columns(2)
    c1.dataframe(pd.DataFrame(rows[:half]), column_config=LOGO_CFG, hide_index=True, width="stretch")
    c2.dataframe(pd.DataFrame(rows[half:]), column_config=LOGO_CFG, hide_index=True, width="stretch")

    hist = _elo_history_df(season)
    if not hist.empty:
        import altair as alt
        st.subheader("📈 Season Progression")
        st.caption("Starts with the current top 10 — click teams in the legend to "
                   "toggle them off/on and build any comparison.")
        # top 10 by latest weekly snapshot
        latest_wk = hist["Week"].max()
        top10 = (hist[hist["Week"] == latest_wk].nlargest(10, "Rating")["Team"].tolist())
        st.session_state.setdefault("pr_chart_mode", "top10")
        b1, b2, _ = st.columns([1, 1.3, 6])
        if b1.button("🧹 Clear graph", key="pr_clear"):
            st.session_state["pr_chart_mode"] = "blank"
        if b2.button("↺ Back to top 10", key="pr_reset"):
            st.session_state["pr_chart_mode"] = "top10"
        mode = st.session_state["pr_chart_mode"]
        # distinct key per mode forces a fresh chart with fresh selection state
        sel = alt.selection_point(fields=["Team"], bind="legend", toggle="true", empty=True,
                                  value=[{"Team": t} for t in (top10 if mode == "top10" else [])])
        domain = sorted(TEAM_COLORS)
        lines = (alt.Chart(hist).mark_line(point=True)
                 .encode(x=alt.X("Week:O"), y=alt.Y("Rating:Q", scale=alt.Scale(zero=False)),
                         color=alt.Color("Team:N",
                                         scale=alt.Scale(domain=domain, range=[TEAM_COLORS[t] for t in domain]),
                                         legend=alt.Legend(symbolLimit=40, columns=2)),
                         opacity=alt.condition(sel, alt.value(1), alt.value(0.06)),
                         tooltip=["Team", "Week", "Rating"])
                 .properties(height=440))
        # team logos at the latest point of each line (fade with the same selection)
        last = hist[hist["Week"] == latest_wk].copy()
        last["logo"] = last["Team"].map(logo_url)
        logos = (alt.Chart(last).mark_image(width=24, height=24)
                 .encode(x=alt.X("Week:O"), y=alt.Y("Rating:Q", scale=alt.Scale(zero=False)),
                         url="logo:N",
                         opacity=alt.condition(sel, alt.value(1), alt.value(0.06)),
                         tooltip=["Team", "Week", "Rating"]))
        chart = alt.layer(lines, logos).add_params(sel)
        st.altair_chart(chart, width="stretch", key=f"pr_chart_{mode}")

# ---------------- playoff picture page ----------------
# projected wild-card slots (NFL assigns real slots late — labeled projected)
_WC_SLOTS = [("AFC", 2, 7, "Sat", "4:35 PM"), ("NFC", 2, 7, "Sat", "8:15 PM"),
             ("AFC", 3, 6, "Sun", "1:05 PM"), ("NFC", 3, 6, "Sun", "4:40 PM"),
             ("AFC", 4, 5, "Sun", "8:20 PM"), ("NFC", 4, 5, "Mon", "8:15 PM")]


@st.cache_data(ttl=3600)
def _playoff_bundle(season):
    """Everything the Playoff Picture page needs, computed once per hour."""
    g = games[(games["season"] == season) & (games["game_type"] == "REG")]
    played = g[g["result"].notna()]
    stats = an.team_stats(games, season)
    elo = pr.Elo(games)
    snap = {wk: r for s, wk, r in getattr(elo, "history", []) if s == season}

    # week containing Dec 1 (for the "power ranking since Dec 1" delta)
    dec1 = pd.Timestamp(f"{season}-12-01")
    dec_wk = None
    for wk, grp in played.groupby("week"):
        d = pd.to_datetime(grp["gameday"])
        if d.min() <= dec1 <= d.max() + pd.Timedelta(days=2):
            dec_wk = wk
            break

    # projected wild-card dates: Sat/Sun/Mon after the final W18 Sunday
    w18 = g[g["week"] == g["week"].max()]
    last_day = pd.to_datetime(w18["gameday"]).max()
    wc_dates = {d: last_day + pd.Timedelta(days=off) for d, off in
                (("Sat", 6), ("Sun", 7), ("Mon", 8))}
    w18_gday = {}
    for r in g[g["week"] == g["week"].max()].itertuples():
        gd = pd.Timestamp(r.gameday)
        w18_gday[r.home_team] = gd
        w18_gday[r.away_team] = gd

    def team_form(team):
        tg = played[(played["home_team"] == team) | (played["away_team"] == team)]
        tg = tg.sort_values(["week", "gameday"]).tail(5)
        w = l = ats_w = ats_l = pf = pa = 0
        for r in tg.itertuples():
            home = r.home_team == team
            res = r.result if home else -r.result
            w += res > 0; l += res < 0
            pf += r.home_score if home else r.away_score
            pa += r.away_score if home else r.home_score
            if pd.notna(r.spread_line):
                cover = r.result > r.spread_line if home else r.result < r.spread_line
                push = r.result == r.spread_line
                ats_w += cover; ats_l += (not cover and not push)
        streak = ""
        for r in tg.iloc[::-1].itertuples():
            res = r.result if r.home_team == team else -r.result
            s = "W" if res > 0 else ("L" if res < 0 else "T")
            if not streak:
                streak = s
            elif s == streak[0]:
                streak += s
            else:
                break
        streak = f"{streak[0]}{len(streak)}" if streak else "–"
        return {"last5": f"{w}-{l}", "ats": f"{ats_w}-{ats_l}",
                "pf": round(pf / max(len(tg), 1), 1), "pa": round(pa / max(len(tg), 1), 1),
                "streak": streak}

    def h2h(a, b):
        m = games[(((games["away_team"] == a) & (games["home_team"] == b)) |
                   ((games["away_team"] == b) & (games["home_team"] == a)))
                  & games["result"].notna()].sort_values("gameday").tail(5)
        wa = sum((r.home_team == a and r.result > 0) or (r.away_team == a and r.result < 0)
                 for r in m.itertuples())
        return f"{a} {wa}-{len(m) - wa}" if len(m) else "no meetings"

    teams = {}
    for t in TEAM_SET:
        f = team_form(t)
        dec_delta = None
        if dec_wk in snap and dec_wk is not None and snap:
            latest = snap[max(snap)]
            dec_delta = latest.get(t, 0) - snap[dec_wk].get(t, latest.get(t, 0))
        f["elo_dec"] = dec_delta
        f["rest"] = None
        # trend chip: Elo movement since Dec 1 confirmed by last-5 record.
        # Descriptive (form), NOT a predictive signal — the market sees form too.
        wins5 = int(f["last5"].split("-")[0])
        if dec_delta is None:
            f["trend"] = "➖ Steady"
        elif dec_delta >= 25 and wins5 >= 4:
            f["trend"] = "🔥 Surging"
        elif dec_delta >= 10:
            f["trend"] = "📈 Trending up"
        elif dec_delta <= -25 and wins5 <= 1:
            f["trend"] = "🧊 Free fall"
        elif dec_delta <= -10:
            f["trend"] = "📉 Slipping"
        else:
            f["trend"] = "➖ Steady"
        teams[t] = f

    try:
        nv, _ = dl.nflverse_injuries(max_age_h=6)
    except Exception:
        nv = {}

    matchups = []
    for conf, hi, lo, dayname, slot in _WC_SLOTS:
        seeds = an.playoff_seeds(stats, conf)
        by_seed = {v: k for k, v in seeds.items()}
        if hi not in by_seed or lo not in by_seed:
            continue
        home, away = by_seed[hi], by_seed[lo]
        wc_date = wc_dates[dayname]
        for t in (home, away):
            gd = w18_gday.get(t)
            if gd is not None:
                teams[t]["rest"] = (wc_date - gd).days
        p_home, proj = elo.predict(away, home)
        matchups.append({
            "conf": conf, "hi": hi, "lo": lo, "home": home, "away": away,
            "date": wc_date, "slot": slot, "dayname": dayname,
            "p_home": p_home, "proj": proj, "h2h": h2h(home, away),
            "venue": an.STADIUMS.get(home, (None, None, "?"))[2],
            "inj_home": (nv.get(home) or {}).get("rows", []),
            "inj_away": (nv.get(away) or {}).get("rows", []),
        })
    byes = {conf: {v: k for k, v in an.playoff_seeds(stats, conf).items()}.get(1)
            for conf in ("AFC", "NFC")}
    return {"matchups": matchups, "byes": byes, "teams": teams,
            "dec_wk": dec_wk, "wc_dates": wc_dates}


def _inj_brief(rows):
    """'3 Out · 1 Q' + up to 4 names, worst first. Designated players only —
    the report also carries practice-only rows with empty status."""
    sev_rank = {"Out": 0, "Doubtful": 1, "Questionable": 2}
    rows = [r for r in rows if str(r.get("status", "")) in sev_rank]
    if not rows:
        return "none designated"
    rows = sorted(rows, key=lambda r: sev_rank.get(str(r.get("status")), 3))
    counts = {}
    for r in rows:
        s = str(r.get("status", "?"))
        counts[s] = counts.get(s, 0) + 1
    head = " · ".join(f"{n} {s}" for s, n in
                      sorted(counts.items(), key=lambda kv: sev_rank.get(kv[0], 3)))
    names = ", ".join(f"{r.get('name', '?')} ({r.get('position', '')}, {r.get('status', '')})"
                      for r in rows[:4])
    return f"{head} — {names}" + (" …" if len(rows) > 4 else "")


def playoff_page():
    st.header("🏟️ Playoff Picture")
    st.caption("Projected bracket if the season ended today — seeds by win%, "
               "division winners 1–4, wild cards 5–7. Dates, times and matchups are "
               "**projections** until the league announces them. Trend chips describe "
               "current form — they are not a betting signal (the market sees form too).")
    b = _playoff_bundle(season)
    teams = b["teams"]

    for conf in ("AFC", "NFC"):
        st.subheader(f"{conf}")
        bye = b["byes"].get(conf)
        if bye:
            t = teams[bye]
            st.success(f"🛋️ **#1 {bye}** — bye week · {t['trend']} · last 5: {t['last5']} "
                       f"(ATS {t['ats']}) · streak {t['streak']}")
        for m in [m for m in b["matchups"] if m["conf"] == conf]:
            with st.container(border=True):
                dt = m["date"]
                wx = "⛅ forecast TBD (in range ~2 wks out)"
                try:
                    import weather
                    gust = weather.kickoff_gust(m["venue"], dt.strftime("%Y-%m-%d"), m["slot"])
                    if gust is not None:
                        wx = f"💨 gusts ~{gust:.0f} mph at kickoff (fcst)"
                except Exception:
                    pass
                st.markdown(f"**#{m['lo']} {m['away']} @ #{m['hi']} {m['home']}** — "
                            f"{dt.strftime('%a %b %-d')} · {m['slot']} PM ET *(projected)* · {wx}")
                fav = m["home"] if m["p_home"] >= 0.5 else m["away"]
                p_fav = m["p_home"] if m["p_home"] >= 0.5 else 1 - m["p_home"]
                st.markdown(f"🤖 Model: **{fav} {p_fav:.0%}** · projected line "
                            f"**{fav} {abs(m['proj']):.1f}** · H2H last 5: **{m['h2h']}**")
                ca, cb = st.columns(2)
                for col, t, inj in ((ca, m["away"], m["inj_away"]), (cb, m["home"], m["inj_home"])):
                    tm = teams[t]
                    dec = (f"{'+' if tm['elo_dec'] >= 0 else ''}{tm['elo_dec']:.0f} since Dec 1"
                           if tm.get("elo_dec") is not None else "–")
                    rest = f"{tm['rest']}d rest" if tm.get("rest") is not None else "rest TBD"
                    col.markdown(f"**{t}** {tm['trend']} — last 5 **{tm['last5']}** (ATS {tm['ats']}) · "
                                 f"{tm['pf']} PF / {tm['pa']} PA · streak {tm['streak']} · {rest}")
                    col.caption(f"Elo {dec} · 🏥 {_inj_brief(inj)}")


if page == "📊 Power Rankings":
    rankings_page()
    st.stop()

if page == "🏟️ Playoff Picture":
    playoff_page()
    st.stop()

# ---------------- how-it-works page ----------------
def help_page():
    st.header("❓ How the Predictor Works")
    st.caption("The short version of what every number on the Predictor tab means.")

    st.subheader("🤖 Model line")
    st.markdown("The model's **fair spread** for the game. It's built from three parts: "
                "**85%** the de-vigged consensus of every sportsbook, **15%** our Elo ratings, "
                "plus small backtest-proven adjustments (injuries, rest). "
                "*Example: 'SEA -3.4' means the model thinks Seattle should be favored by 3.4 points.*")

    st.subheader("📚 Market")
    st.markdown("The number the **sportsbooks are actually dealing** right now. The arrow note "
                "beneath tells you the source: **'9 book(s)'** = the median of 9 live books; "
                "**'nflverse current line'** = the reference line when live books aren't loaded. "
                "The market is the toughest opponent in sports betting — the model never fades it without a reason.")

    st.subheader("⚡ Edge")
    st.markdown("**Model minus market, in points**, for the team named. "
                "**'within noise'** = the gap is under 1.5 points — ordinary disagreement, ignore it. "
                "**'value'** = the gap is 1.5+ — the model genuinely disagrees with the books. "
                "*Example: 'Edge 2.3 CAR' = the model likes Carolina 2.3 points more than the market does.*")

    st.subheader("🎚️ Model total")
    st.markdown("The model's fair **combined-points** line: the market total plus validated "
                "adjustments (wind, tight spreads, early season, referee). The note beneath — "
                "*'mkt 44.0 → UNDER 1.0'* — means the model's number is 1.0 lower than the market's, "
                "so the lean is UNDER by 1.0 point.")

    st.subheader("💰 When is a bet suggested?")
    st.markdown("""
- **Only when EV is positive** — the edge beats the book's cut (the vig). That's the whole game.
- **≥2 pts** → the Edge card flips to **'value'**, the board shows ★, **and** it's logged as an official model pick on the 📈 Track Record page, graded at the closing line. One number, everywhere.
- **Stake** → the ¼-Kelly column (a fraction of your bankroll)
- **Everything else → NO BET.** Most games are no-bets. That's discipline, not a bug.
""")

    st.subheader("📐 What is Elo, anyway?")
    st.markdown("""
Elo is a **power rating** — one number per team. The whole idea: **the gap between two
teams' ratings predicts who wins.** A team rated 100 points higher wins about 64% of the
time; 200 points higher, about 76%. Ratings move after every game: win and you take points
from your opponent — beat a *good* team and you take more, lose to a *bad* team and you lose more.

**The actual math (one line each, promise):**

- **Win chance:** `1 / (1 + 10^(-(rating gap + home bonus)/400))`
  *Example: Seattle (1703) at home vs a 1550 team → gap 153 + 48 home bonus = 201 → ~76% win chance.*
- **Update after the game:** `new rating = old + 20 × (actual result − expected)`, scaled by margin
  *Seattle wins as a 76% favorite: +20 × (1 − 0.76) ≈ +5 points. Barely moves — it was expected.
  If they'd LOST: −20 × 0.76 ≈ −15. Upsets move ratings; chalk doesn't.*

**Our version, specifically:** home field is worth ~48 Elo points (≈2 points of spread),
winning big counts more (with a dampener so running it up doesn't), and every offseason
ratings pull one-third of the way back to average (1500) — rosters change, so last year
only counts so much.

**The honest part:** Elo alone picked 51.1% against the closing line over 5 seasons — below
breakeven. That's exactly why it's only 15% of our model: a smart prior, not the prediction.
""")

    st.subheader("📺 45-second video version")
    vcol, _ = st.columns([3, 2])
    with vcol:
        st.video("https://www.youtube.com/watch?v=VXGviaMi03E")

    st.subheader("🗺️ The diagrams")
    GH = "https://jriyasat.github.io/nflapp"
    d1, d2, d3 = st.columns(3)
    with d1:
        st.markdown(f"[![Data map]({GH}/data-map-preview.png)]({GH}/data-map.html)")
        st.caption("⤴ Data map — click to open the full interactive version")
    with d2:
        st.markdown(f"[![Model pipeline]({GH}/model-diagram-preview.png)]({GH}/model-diagram.html)")
        st.caption("⤴ Model pipeline — click to open the full interactive version")
    with d3:
        st.markdown(f"[![Props & SGP system]({GH}/props-system-diagram-preview.png)]({GH}/props-system-diagram.html)")
        st.caption("⤴ Props & SGP system — click to open the full interactive version")

    st.caption("Want the deep dive with backtest numbers? Click the ❓ next to 'Model line' on any Predictor tab.")

if page == "❓ How It Works":
    help_page()
    st.stop()

# ---------------- terms / disclaimer page ----------------
TERMS_MD = """
**Last updated: August 2026**

**1. What this is.** NFL Edge Finder ("the Service") is an analytics and entertainment
tool that displays publicly available sports data, statistical models, and historical
backtest results. It is **not** a sportsbook: we do not accept, place, or settle wagers
of any kind.

**2. Entertainment & informational purposes only.** Nothing in the Service — predictions,
"edges," projections, suggested stakes, or any other content — constitutes financial,
investment, or legal advice, or a recommendation to place any bet. Sports outcomes are
inherently uncertain; **past performance (including backtests) does not guarantee future
results.** You can lose money. Any betting decision you make is yours alone.

**3. 21+ only.** The Service is intended for users aged 21 or older. By using it you
represent that you are 21+ and that sports betting is legal in your jurisdiction. You are
solely responsible for complying with the laws where you live.

**4. No warranty.** The Service is provided **"as is" and "as available,"** with no
warranties of any kind, express or implied — including accuracy, completeness, uptime,
or fitness for a particular purpose. Data feeds (odds, injuries, weather) come from third
parties and may be delayed, wrong, or unavailable.

**5. Limitation of liability.** To the maximum extent permitted by law, the Service and
its operator(s) are not liable for any losses — including gambling losses, lost profits,
or indirect/consequential damages — arising from use of, or inability to use, the Service.
If you are a paying subscriber, total liability is capped at the amount you paid in the
3 months before the claim.

**6. Responsible gambling.** Bet only what you can afford to lose. If gambling stops
being fun, help is available 24/7: **call or text 1-800-GAMBLER** (US National Problem
Gambling Helpline) or visit ncpgambling.org.

**7. Accounts.** You are responsible for keeping your password confidential and for
activity under your account. We may suspend accounts that abuse the Service (sharing
logins, scraping, reselling access).

**8. Changes.** We may update these terms; continued use after changes means acceptance.
The "last updated" date above always reflects the current version.

**9. Contact.** Questions about these terms: jeff.riyasat@gmail.com.
"""


def terms_page():
    st.header("📜 Terms of Use & Disclaimer")
    st.markdown(TERMS_MD)


if page == "📜 Terms":
    terms_page()
    st.stop()

# ---------------- admin: user management page ----------------
def users_page():
    st.header("👥 User Management")
    with st.expander("➕ Add user", expanded=True):
        c1, c2 = st.columns(2)
        fname = c1.text_input("First name", key="new_fname")
        email = c2.text_input("Email", key="new_email")
        level = st.selectbox("Level", list(db.LEVELS), index=1, key="new_level",
                             help="user = free tier · paid = full features · admin = full + this page")
        if st.button("Create user"):
            uname = fname.strip().lower()
            if not uname:
                st.error("First name is required.")
            elif uname in [u["username"] for u in db.list_users()]:
                st.error(f"'{uname}' already exists.")
            else:
                pw = "edge-" + secrets.token_urlsafe(5)
                db.add_user(uname, fname.strip().title(), email.strip(), level,
                            bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode())
                st.success(f"✅ User **{uname}** created. Temp password — share it now, "
                           f"it won't be shown again:")
                st.code(pw)
    st.subheader("Accounts")
    _lvl_label = {"user": "free", "paid": "⭐ pro", "admin": "🛠️ admin"}
    for u in db.list_users():
        cols = st.columns([2, 3, 1.8, 2, 1.5])
        cols[0].markdown(f"**{u['name']}** (`{u['username']}`)")
        cols[1].markdown(u["email"] or "—")
        if u["username"] != USER:
            new_lvl = cols[2].selectbox("Level", list(db.LEVELS), key=f"lvl_{u['username']}",
                                        index=list(db.LEVELS).index(u["level"]),
                                        format_func=lambda l: _lvl_label[l],
                                        label_visibility="collapsed")
            if new_lvl != u["level"]:
                if u["level"] == "admin" and db.admin_count() <= 1:
                    st.error("Can't demote the last admin.")
                else:
                    db.set_level(u["username"], new_lvl)
                    st.success(f"**{u['username']}** → {_lvl_label[new_lvl]}")
                    st.rerun()
        else:
            cols[2].markdown(_lvl_label[u["level"]])
        if u["username"] != USER:
            if cols[3].button("🔑 Reset password", key=f"rst_{u['username']}"):
                pw = "edge-" + secrets.token_urlsafe(5)
                db.set_password(u["username"],
                                bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode())
                st.success(f"New temp password for **{u['username']}** (shown once):")
                st.code(pw)
            if cols[4].button("🗑️", key=f"del_{u['username']}", help="Delete user"):
                db.delete_user(u["username"])
                st.rerun()
        else:
            cols[3].caption("(that's you)")

    st.subheader("📣 Email all users")
    if not emailer.configured():
        st.caption("⚠️ Email not configured yet — needs Gmail or Resend credentials "
                   "(see docs/BUSINESS.md §email).")
    else:
        st.caption(f"Transport: **{emailer.transport()}**"
                   + (" — upgrade to Resend for better deliverability at scale "
                      "(docs/BUSINESS.md §email)" if emailer.transport() == "gmail" else ""))
        with st.form("broadcast_form"):
            b_subj = st.text_input("Subject")
            b_body = st.text_area("Message (plain text)")
            if st.form_submit_button("Send to all users with emails"):
                recips = [u["email"] for u in db.list_users() if u["email"]]
                if not (b_subj.strip() and b_body.strip()):
                    st.error("Subject and message are both required.")
                elif not recips:
                    st.warning("No users have email addresses saved.")
                else:
                    sent, errors = emailer.broadcast(
                        recips, b_subj.strip(),
                        emailer.brief_html(b_body.strip(),
                                           footer_note="Announcement from NFL Edge Finder."))
                    if errors:
                        st.warning(f"Sent to {sent}/{len(recips)}. Errors: {'; '.join(errors)}")
                    else:
                        st.success(f"✅ Sent to all {sent} users.")

if page == "👥 Users":
    if not IS_ADMIN:
        st.error("Admins only.")
        st.stop()
    users_page()
    st.stop()

# ---------------- settings page ----------------
def settings_page():
    st.header("⚙️ Settings")
    me = db.get_user(USER)

    if IS_ADMIN:
        st.subheader("🏥 Pipeline health (admin)")
        st.caption("Every cron job reports its run status here (written to the shared DB by the "
                   "job wrapper). ⚠️ = no successful report in 26h — the job is hung, crash-looping, "
                   "or its schedule stopped.")
        try:
            import json as _json
            _raw, _ = db.cache_get("cron_health")
            _health = _json.loads(_raw) if isinstance(_raw, str) and _raw else {}
        except Exception:
            _health = {}
        if _health:
            _now = pd.Timestamp.now().timestamp()
            _rows = []
            for _job, _v in sorted(_health.items()):
                _age_h = (_now - float(_v.get("ts", 0))) / 3600
                _rows.append({
                    "job": _job,
                    "last run": _et(_v.get("ts")) or "—",
                    "status": ("✅ ok" if _v.get("status") == "ok" else f"❌ {_v.get('status')}")
                              + (" ⚠️ stale" if _age_h > 26 else ""),
                    "note": _v.get("note", ""),
                })
            st.dataframe(pd.DataFrame(_rows), hide_index=True, width="stretch")
        else:
            st.caption("No health reports yet — jobs begin reporting after their next scheduled run.")

        st.subheader("🚑 Manual injury outs (admin)")
        st.caption("News-known outs BEFORE the official report publishes (Wed–Fri) — e.g. a QB "
                   "ruled out Monday night. The model benches them everywhere immediately "
                   "(props, SGP, spread adjustment, brief, radar). Entries apply only to the "
                   "week shown and are **ignored automatically once the official report for "
                   "that team publishes** — no cleanup needed.")
        entries = dl.manual_outs()
        wk_teams = sorted({t for ts in an.DIVISIONS.values() for t in ts})
        with st.form("manual_out_form"):
            c = st.columns(5)
            f_team = c[0].selectbox("Team", wk_teams)
            f_name = c[1].text_input("Player", placeholder="Jaxson Dart")
            f_pos = c[2].selectbox("Pos", ["QB", "RB", "WR", "TE", "other"])
            f_status = c[3].selectbox("Status", ["Out", "Doubtful"])
            f_note = c[4].text_input("Note", placeholder="ruled out Mon night")
            if st.form_submit_button("➕ Bench him"):
                if not f_name.strip():
                    st.error("Player name required.")
                else:
                    entries.append({"season": int(season), "week": int(week), "team": f_team,
                                    "name": f_name.strip(), "position": f_pos, "status": f_status,
                                    "note": f_note.strip(), "ts": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")})
                    dl.save_manual_outs(entries)
                    st.success(f"{f_name} ({f_team}) benched for Week {week} ✅")
                    st.rerun()
        for i, o in enumerate(entries):
            cc = st.columns([6, 1])
            cc[0].markdown(f"**{o['name']}** ({o['team']}, {o.get('position','')}) — "
                           f"**{o['status']}** · W{o.get('week')} · {o.get('note','')}")
            if cc[1].button("✖️", key=f"del_manual_out_{i}", help="Remove override"):
                entries.pop(i)
                dl.save_manual_outs(entries)
                st.rerun()

    st.subheader("🔑 Change password")
    with st.form("pw_form"):
        cur = st.text_input("Current password", type="password")
        new1 = st.text_input("New password", type="password")
        new2 = st.text_input("Confirm new password", type="password")
        if st.form_submit_button("Update password"):
            if not bcrypt.checkpw(cur.encode(), me["pw_hash"].encode()):
                st.error("Current password is wrong.")
            elif len(new1) < 6:
                st.error("New password must be at least 6 characters.")
            elif new1 != new2:
                st.error("New passwords don't match.")
            else:
                db.set_password(USER, bcrypt.hashpw(new1.encode(), bcrypt.gensalt()).decode())
                st.success("Password updated ✅")

    st.subheader("🔔 Notifications")
    st.caption("The morning brief only sends on days something changed — no news, no message.")
    em_col, tg_col = st.columns(2)
    with em_col:
        st.markdown("**📧 Daily email brief**")
        new_email = st.text_input("Your email", value=me["email"] or "", key="set_email")
        if st.button("Save email"):
            db.update_email(USER, new_email.strip())
            st.success("Email saved ✅")
            st.rerun()
        if gate("email_brief"):
            email_on = st.checkbox("Send me the daily email brief",
                                   value=bool(me["email_enabled"]),
                                   disabled=not (me["email"] or new_email.strip()))
            if not (me["email"] or new_email.strip()):
                st.caption("Add your email above to enable this.")
        else:
            email_on = False
            st.caption("🔒 The daily email brief is a **Pro** feature — "
                       "contact us to upgrade.")
    with tg_col:
        st.markdown("**📱 Daily Telegram brief**")
        if me["telegram_chat_id"]:
            st.success("Telegram linked ✅")
        else:
            st.info("To link: open Telegram and send ANY message to the bot you chat with Jeff's agent on, "
                    "then tell Jeff — he'll confirm the link on his side.")
        tg_on = st.checkbox("Send me the daily Telegram brief",
                            value=bool(me["telegram_enabled"]),
                            disabled=not me["telegram_chat_id"])
        if not me["telegram_chat_id"]:
            st.caption("Available once your Telegram is linked.")
    if st.button("💾 Save notification preferences"):
        db.update_prefs(USER, email_enabled=email_on, telegram_enabled=tg_on)
        st.success("Preferences saved ✅")
        st.rerun()

    st.subheader("🔔 Alert subscriptions")
    st.caption("Choose which alerts you want and where they land. Telegram delivery "
               "needs your Telegram linked (above); email needs your email saved.")
    _ap = db.get_alert_prefs(USER)
    _ch_disp = {"off": "Off", "telegram": "📱 Telegram", "email": "📧 Email", "both": "📱+📧 Both"}
    _ch_keys = list(_ch_disp)
    _new = {}
    for _ak, _alabel in db.ALERT_TYPES.items():
        _cur = _ap.get(_ak, "off")
        _new[_ak] = st.selectbox(_alabel, _ch_keys, index=_ch_keys.index(_cur),
                                 format_func=lambda k: _ch_disp[k], key=f"ap_{_ak}")
    if st.button("💾 Save alert subscriptions"):
        for _ak, _ch in _new.items():
            db.set_alert_pref(USER, _ak, _ch)
        st.success("Alert subscriptions saved ✅")
        st.rerun()
    if IS_ADMIN:
        st.caption("🛠️ You (admin) also get every watchdog alert on Telegram via the bot, "
                   "regardless of these settings.")

    st.subheader("🗑️ Delete account")
    st.warning("This deletes your account AND your private bet journal. Permanent.")
    confirm = st.text_input("Type DELETE to confirm", key="del_confirm")
    del_pw = st.text_input("Re-enter your password", type="password", key="del_pw")
    if st.button("Delete my account", disabled=(confirm != "DELETE" or not del_pw)):
        if IS_ADMIN and db.admin_count() <= 1:
            st.error("You're the last admin — promote someone else first, or the app locks everyone out.")
        elif not bcrypt.checkpw(del_pw.encode(), db.get_user(USER)["pw_hash"].encode()):
            st.error("Password doesn't match — account not deleted.")
        else:
            db.delete_user(USER)
            for k in list(st.session_state.keys()):
                del st.session_state[k]
            st.rerun()

if page == "⚙️ Settings":
    settings_page()
    st.stop()

# ---------------- track record page ----------------
def _pick_clv(p):
    """Closing line value: pts of line the model captured vs the close, in its favor.
    market_val_log is home-perspective; closing_line is team-perspective (set at grading)."""
    if p["grade"] not in ("won", "lost", "push"):
        return None
    try:
        if p["pick_type"] == "spread":
            away_team = str(p["game"]).split(" @ ")[0]
            log_line = float(p["market_val_log"])
            team_log = -log_line if p["side"] == away_team else log_line
            return team_log - float(p["closing_line"])
        sign = 1.0 if p["side"] == "over" else -1.0
        return sign * (float(p["closing_line"]) - float(p["market_val_log"]))
    except Exception:
        return None


def track_record_page():
    st.header("📈 Model Track Record")
    picks = tracker.grade_predictions(games)
    if not len(picks):
        st.info("No picks logged yet. The morning brief logs every |edge| ≥ 2 pt call the model "
                "makes (sides + totals) and grades them against the **closing line**.")
        return
    # data-quality flagged rows (fallback-line logging bug, W1-2 2026) are excluded
    # from every metric but stay visible in the table — receipts stay honest
    clean = picks[picks["flag"].isna()] if "flag" in picks.columns else picks
    s = tracker.summary(picks)
    st.caption("📌 **Post-Fix Era begins Week 3, 2026.** Weeks 1–2 ran on a pipeline with a "
               "data bug: 10 picks were logged against non-market lines and all lost. They are "
               "excluded from every record on this page but stay visible in the table below. "
               "Honest W1-2 record: **3-4 spreads, 9-9 totals**. Pipeline fixed Sep 21 — from "
               "Week 3, every pick logs only against real multi-book lines.")
    _cur_season, _ = dl.current_season_week(games)
    # regular season only — playoff picks (week >= POST_WEEK_MIN) are segmented below
    era = picks[(picks["season"] == _cur_season) & (picks["week"] >= 3)
                & (picks["week"] < dl.POST_WEEK_MIN)]
    st.subheader("🆕 Post-Fix Era (Week 3+)")
    se = tracker.summary(era)
    if se["spread"]["n"] + se["total"]["n"] == 0:
        st.info("No graded picks in this era yet — Week 3 picks log daily at the 8 AM brief and "
                "grade at the closing line. First receipts land after the Sunday games.")
    else:
        ce = st.columns(4)
        ce[0].metric("Sides (at close)", se["spread"]["record"],
                     f"{se['spread']['win_pct']:.1f}%" if se["spread"]["win_pct"] is not None else "—")
        ce[1].metric("Totals (at close)", se["total"]["record"],
                     f"{se['total']['win_pct']:.1f}%" if se["total"]["win_pct"] is not None else "—")
        ce[2].metric("Profit (flat -110)", f"{se['spread']['profit'] + se['total']['profit']:+.2f}u")
        ce[3].metric("Graded picks", se["spread"]["n"] + se["total"]["n"])
    st.subheader("📜 All-Time (incl. W1-2)")
    c = st.columns(5)
    c[0].metric("Sides (at close)", s["spread"]["record"],
                f"{s['spread']['win_pct']:.1f}%" if s["spread"]["win_pct"] is not None else "—")
    c[1].metric("Totals (at close)", s["total"]["record"],
                f"{s['total']['win_pct']:.1f}%" if s["total"]["win_pct"] is not None else "—")
    profit = s["spread"]["profit"] + s["total"]["profit"]
    c[2].metric("Profit (flat -110)", f"{profit:+.2f}u")
    c[3].metric("Graded picks", s["spread"]["n"] + s["total"]["n"])
    c[4].metric("Pending", s["pending"])

    # ---- Playoffs: separate segment (Jeff, 2026-11-25) — same 2.0-pt discipline and
    # books-only logging, but tracked apart so REG receipts stay apples-to-apples.
    post = picks[(picks["week"] >= dl.POST_WEEK_MIN)]
    post = post[post["flag"].isna()] if "flag" in post.columns else post
    st.subheader("🏆 Playoffs (tracked separately)")
    sp = tracker.summary(post)
    if sp["spread"]["n"] + sp["total"]["n"] == 0 and sp["pending"] == 0:
        st.caption("No playoff picks yet — they log here in January with the same rules "
                   "(edge ≥ 2.0 vs real book lines, graded at close), counted apart from "
                   "the regular-season record above.")
    else:
        cpo = st.columns(5)
        cpo[0].metric("Sides (at close)", sp["spread"]["record"],
                      f"{sp['spread']['win_pct']:.1f}%" if sp["spread"]["win_pct"] is not None else "—")
        cpo[1].metric("Totals (at close)", sp["total"]["record"],
                      f"{sp['total']['win_pct']:.1f}%" if sp["total"]["win_pct"] is not None else "—")
        cpo[2].metric("Profit (flat -110)", f"{sp['spread']['profit'] + sp['total']['profit']:+.2f}u")
        cpo[3].metric("Graded picks", sp["spread"]["n"] + sp["total"]["n"])
        cpo[4].metric("Pending", sp["pending"])
    # CLV vs closing line — the fast signal. Did the line the model locked (market_val_log,
    # converted to the pick's perspective) beat the number it closed at?
    clvs = []
    for _, p in clean[clean["grade"].isin(["won", "lost", "push"])].iterrows():
        if pd.isna(p["closing_line"]) or pd.isna(p["market_val_log"]):
            continue
        if p["pick_type"] == "spread":
            home_t = p["game"].split(" @ ")[1]
            taken = float(p["market_val_log"]) if p["side"] == home_t else -float(p["market_val_log"])
            clvs.append(taken - float(p["closing_line"]))
        else:
            taken = float(p["market_val_log"])
            clvs.append((float(p["closing_line"]) - taken) if p["side"] == "over"
                        else (taken - float(p["closing_line"])))
    if clvs:
        beat = sum(1 for v in clvs if v > 0)
        st.markdown(f"**📏 CLV vs close:** avg **{sum(clvs)/len(clvs):+.2f} pts** · "
                    f"beat the close **{beat/len(clvs)*100:.0f}%** ({beat}/{len(clvs)}) — "
                    f"the fast signal: positive avg + >52% beat-rate = real edge forming, "
                    f"readable weeks before win% is.")
    else:
        st.caption("📏 CLV vs the closing line appears once picks grade — it becomes "
                   "meaningful weeks before the win% above it is.")
    st.caption("Breakeven at -110 is 52.4%. Picks lock the morning an edge first hits 2+ pts "
               "(8 AM brief) at that morning's line — never edited after. "
               "Graded at the **closing** line — the honest number.")
    if s.get("flagged"):
        st.caption(f"⚠️ **{s['flagged']} picks excluded** from the record above — they were logged "
                   "against fallback/implied lines (W1-2 data bug), not real book lines. "
                   "They stay visible in the table below; the bug is fixed going forward.")

    clv = clean.apply(_pick_clv, axis=1).dropna()
    if len(clv):
        cc = st.columns(2)
        cc[0].metric("📈 Avg CLV", f"{clv.mean():+.2f} pts")
        cc[1].metric("🎯 Beat the close", f"{(clv > 0).mean()*100:.0f}% "
                     f"({int((clv > 0).sum())}/{len(clv)})")
        st.caption("CLV = the line the model took vs where it closed, in the model's favor. "
                   "Positive = the model was ahead of the market. Beating the close >53% over "
                   "100+ picks is the strongest known signal of a real edge — and it becomes "
                   "meaningful in weeks, not seasons.")
    else:
        st.caption("CLV metrics appear once picks are graded — the fast signal: does the model "
                   "beat the closing line?")

    col1, col2 = st.columns(2)
    with col1:
        st.subheader("By edge size")
        rows = tracker.edge_buckets(picks)
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            st.caption("If bigger edges don't win more, the signal is noise. This table is the truth serum.")
        else:
            st.info("No graded picks yet.")
    with col2:
        st.subheader("Calibration")
        rows = tracker.calibration(picks)
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
            st.caption("When the model says 56%, it should win ~56%.")
        else:
            st.info("No graded picks yet.")

    # 🧪 paper trades (experimental) — live trial, never in the headline record
    if "experimental" in picks.columns and (picks["experimental"] == 1).any():
        exp = picks[picks["experimental"] == 1].copy()
        exp["rule"] = exp["paper_rule"].fillna("gust20") if "paper_rule" in exp.columns else "gust20"
        st.subheader("🧪 Paper trades (experimental)")
        st.caption("Weather rules being trialed live before any model change — graded at close "
                   "like real picks, but **not model picks** and excluded from every number above.")
        _RULE_LBL = {"gust20": "💨 Gust ≥20 mph → UNDER (hist. 60–70%, n=290)",
                     "rain": "🌧️ Rain > 0 → UNDER (hist. ~65%, n=80)",
                     "snow": "❄️ Snow > 0 → OVER (hist. 73%, n=15 — smallest sample)",
                     "divdog": "🏈 Div dog ≤3, normal rest, W12+ → DOG ATS (hist. 68.9%, n=61, 5/5 seasons)"}
        for rule, grp in exp.groupby("rule"):
            g_ = grp[grp["grade"].isin(["won", "lost", "push"])]
            w_ = int((g_["grade"] == "won").sum()); l_ = int((g_["grade"] == "lost").sum())
            p_ = int((g_["grade"] == "push").sum())
            rate = f" — {w_/(w_+l_):.1%}" if (w_ + l_) else ""
            pend = int((grp["grade"] == "pending").sum())
            st.markdown(f"**{_RULE_LBL.get(rule, rule)}**  ·  {w_}-{l_}-{p_}{rate}"
                        + (f" · {pend} pending" if pend else ""))
        _exp = exp[["week", "game", "rule", "side", "model_val", "market_val_log", "closing_line", "grade"]].copy()
        _exp.columns = ["week", "game", "rule", "side", "trigger", "total @ log", "closing", "grade"]
        st.dataframe(_exp.iloc[::-1], hide_index=True, width="stretch")

    st.subheader("All picks")
    show = picks.copy()
    show["profit"] = show["profit"].apply(lambda v: f"{float(v):+.2f}" if pd.notna(v) and str(v) != "" else "…")
    show["closing_line"] = show["closing_line"].apply(lambda v: f"{float(v):+.1f}" if pd.notna(v) and str(v) != "" else "…")
    # 1 decimal everywhere — raw floats were rendering full precision on mobile
    for _c in ("model_val", "market_val_log", "edge_log"):
        show[_c] = show[_c].apply(lambda v: f"{float(v):+.1f}" if pd.notna(v) and str(v) != "" else "…")
    show["clv"] = picks.apply(_pick_clv, axis=1).apply(lambda v: f"{v:+.2f}" if pd.notna(v) else "…")
    if "flag" in show.columns:
        show["grade"] = show.apply(
            lambda r: f"{r['grade']} ⚠️" if pd.notna(r.get("flag")) else r["grade"], axis=1)
    if "experimental" in show.columns:
        show["grade"] = show.apply(
            lambda r: f"{r['grade']} 🧪" if r.get("experimental") == 1 else r["grade"], axis=1)
    show.insert(0, "Logo", show["side"].map(logo_url))
    _cols = ["Logo", "logged_at", "game", "pick_type", "side", "model_val",
             "market_val_log", "edge_log", "closing_line", "clv", "grade", "profit"]

    def _grade_row(row):
        # whole-row receipt color: green = won, red = lost (translucent so it
        # reads on both dark and light themes, phone included)
        g = str(row.get("grade", "")).lower().split()[0]  # "lost ⚠️" -> "lost"
        bg = {"won": "background-color: rgba(22,163,74,0.28)",
              "lost": "background-color: rgba(220,38,38,0.28)"}.get(g, "")
        return [bg] * len(row)

    st.dataframe(show[_cols].iloc[::-1].style.apply(_grade_row, axis=1),
                 column_config=LOGO_CFG, hide_index=True, width="stretch")

if page == "📈 Track Record":
    track_record_page()
    st.stop()

# ---------------- render helpers ----------------
def fmt_ml(v):
    return f"{v:+d}" if isinstance(v, (int, float)) else "-"

@st.cache_data(ttl=600, show_spinner=False)
def _line_history(game_label):
    """Line-movement history per game (Turso roundtrip — cache 10 min so open
    games don't each pay a network call on every rerun)."""
    return db.line_history(game_label)


def lines_block(g, away, home, espn_o, books):
    _pre_game_tag(away, home)
    # model context — shared by the chart overlay and the pinned table row
    wind_mph = None
    if pd.notna(g["gameday"]) and g["gameday"] <= pd.Timestamp.now() + pd.Timedelta(days=15):
        wind_mph, _ = wx.wind_for_game(g)
    pred = pr.predict_game(g, elo, books=books, espn=espn_o,
                           injuries=nv_injuries, wind_mph=wind_mph)
    hist = _line_history(f"{away} @ {home}")
    if len(hist) >= 2:
        st.caption("📉 Line movement (daily snapshots, away-team spread) — flat line = current model")
        m1, m2 = st.columns(2)
        move = hist.set_index("ts")[["spread_away"]].copy()
        move["🤖 model (now)"] = round(-pred["model_spread"], 2)  # home-persp -> away-persp
        m1.line_chart(move, y_label="spread (away)")
        tot = hist.set_index("ts")[["total"]].copy()
        if pred.get("model_total") is not None:
            tot["🤖 model (now)"] = round(pred["model_total"], 1)
        m2.line_chart(tot, y_label="total")
    rows = []
    if books:
        for bk, e in books.items():
            rows.append({
                "Book": e.get("title", bk),
                "Spread": f"{home} {e['home_spread']:+.1f} ({fmt_ml(e.get('home_spread_price'))})"
                          if e.get("home_spread") is not None else "-",
                "Total": f"{e['total']:.1f} (O {fmt_ml(e.get('over_price'))})"
                         if e.get("total") is not None else "-",
                "ML": f"{away} {fmt_ml(e.get('away_ml'))} / {home} {fmt_ml(e.get('home_ml'))}",
            })
    elif espn_o:
        rows.append({
            "Book": espn_o.get("provider", "ESPN") + " (single book)",
            "Spread": f"{espn_o.get('details', '-')}",
            "Total": f"{espn_o['over_under']:.1f}" if espn_o.get("over_under") else "-",
            "ML": f"{away} {fmt_ml(espn_o.get('away_ml'))} / {home} {fmt_ml(espn_o.get('home_ml'))}",
        })
    # pinned 🤖 MODEL row: model spread + total next to the market, ⚡ when |edge| >= VALUE_EDGE_MIN
    edge = pred.get("edge_pts")
    badge = " ⚡ VALUE" if edge is not None and abs(edge) >= VALUE_EDGE_MIN else ""
    side = home if (edge or 0) > 0 else away
    rows.insert(0, {
        "Book": f"🤖 MODEL{badge}",
        "Spread": fmt_spread(pred["model_spread"], home, away)
                  + (f" (edge {abs(edge):.1f} on {side})" if badge else ""),
        "Total": f"{pred['model_total']:.1f}" if pred.get("model_total") is not None else "-",
        "ML": "—",
    })
    st.table(pd.DataFrame(rows))
    if not books and not espn_o:
        st.caption("No live lines posted yet — model row is an Elo-only estimate.")
    if books:
        best = an.line_shopping(books)
        if best.get("books_disagree"):
            st.success("⚡ Books disagree on the number -- line shopping value available")
        tags = []
        if best.get("home_spread"):
            b = best["home_spread"]; tags.append(f"Best {team_md(home, 18)} spread: {b['point']:+.1f} @ {b['book']}")
        if best.get("away_spread"):
            b = best["away_spread"]; tags.append(f"Best {team_md(away, 18)} spread: {b['point']:+.1f} @ {b['book']}")
        if best.get("over"):
            tags.append(f"Best Over: {best['over']['point']:.1f} @ {best['over']['book']}")
        if best.get("under"):
            tags.append(f"Best Under: {best['under']['point']:.1f} @ {best['under']['book']}")
        if tags:
            st.markdown(" • ".join(tags), unsafe_allow_html=True)

def form_df(team):
    rows = an.last_n(games[games["season"] == season], team, 99)
    if not rows:
        return None
    out = pd.DataFrame([{
        "Date": r["date"], "Game": f"{r['loc']} {r['opp']}", "Score": r["score"],
        "W/L": r["result"], "Line": f"{r['line']:+.1f}" if pd.notna(r["line"]) else "-",
        "ATS": r["ats"], "Total": f"{r['total_line']:.1f}" if pd.notna(r["total_line"]) else "-",
        "O/U": r["ou"],
    } for r in rows])
    return out

def travel_tab(g, away, home):
    import plotly.graph_objects as go
    team = st.radio("Team", [away, home], horizontal=True, key=f"travel_{g.name}", label_visibility="collapsed")
    stops = an.travel_stops(games, team, season)
    if not stops:
        st.info("No games played yet this season.")
        return
    mapped = [dict(s) for s in stops if s["lat"] is not None]
    offmap = [s for s in stops if s["lat"] is None]
    seen = {}
    for s in mapped:  # stack repeat venues downward (labels under each other)
        seen[s["venue"]] = seen.get(s["venue"], 0) + 1
        s["_dlat"] = s["lat"] - 0.38 * (seen[s["venue"]] - 1)
    base = an.STADIUMS.get(team)
    fig = go.Figure()
    # hub-and-spokes: one line per ROAD game, home base → venue (teams fly home after)
    if base:
        lat_pts, lon_pts = [], []
        for s in mapped:
            if not s["home"]:
                lat_pts += [base[0], s["lat"], None]
                lon_pts += [base[1], s["lon"], None]
        fig.add_trace(go.Scattergeo(lat=lat_pts, lon=lon_pts, mode="lines",
                                    line=dict(width=1.5, color="rgba(100,116,139,0.65)"),
                                    hoverinfo="skip", showlegend=False))
    # markers: road games show round-trip miles, home games an "H" — green = win, red = loss
    for res, color in (("W", "#16a34a"), ("L", "#dc2626"), ("T", "#78716c")):
        pts = [s for s in mapped if s["res"] == res]
        if not pts:
            continue
        fig.add_trace(go.Scattergeo(
            lat=[s["_dlat"] for s in pts], lon=[s["lon"] for s in pts],
            mode="text",
            text=["H" if s["home"] else f"{s['leg_mi']:,}" for s in pts],
            textfont=dict(size=15, color=color, family="Arial Black, Arial, sans-serif"),
            hovertext=[f"W{s['week']} {'vs' if s['home'] else '@'} {s['opp']} — {s['res']} {s['score']} · {s['venue']}"
                       for s in pts],
            hoverinfo="text", showlegend=False))
    fig.update_geos(scope="usa", projection_type="albers usa", showland=True, landcolor="#f8fafc",
                    showlakes=True, lakecolor="white", showsubunits=True, subunitcolor="#e2e8f0",
                    bgcolor="white")
    fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), height=420, dragmode=False, paper_bgcolor="white")
    st.plotly_chart(fig, width="stretch",
                    config={"scrollZoom": False, "displayModeBar": False, "doubleClick": False})
    road = sum(1 for s in stops if not s["home"])
    total = mapped[-1]["cum_mi"] if mapped else 0
    trip = an.next_trip_mi(games, team, season, g)
    this_week = ("home game — no travel" if trip == 0
                 else (f"road trip to {g['home_team']} — {trip:,} mi round trip" if trip is not None else "neutral site"))
    st.caption(f"🟢 = win · 🔴 = loss · road games show round-trip miles · H = home · hover for details  |  ✈️ {team}: {len(stops)} games, {road} road trips, "
               f"{total:,} mi traveled (round trips from home) — this week: {this_week}")
    for s in offmap:
        st.caption(f"🌍 W{s['week']} {'vs' if s['home'] else '@'} {s['opp']} — {s['res']} {s['score']} · "
                   f"{s['venue']} (neutral site, off map)")


def injuries_block(away, home):
    any_data = False
    _upd = dl.injury_report_updated_at(season)
    for team in (away, home):
        nv = nv_injuries.get(team)
        if nv and nv["rows"]:
            any_data = True
            st.markdown(f"{team_md(team)} — official NFL report ({nv['label']})",
                        unsafe_allow_html=True)
            if _upd:
                note = f"🕐 updated {_et(_upd)}"
                if not any(r["status"] for r in nv["rows"]):
                    note += " · practice only so far — game statuses (Q/D/Out) post Friday"
                st.caption(note)
            st.dataframe(pd.DataFrame([{
                "Player": r["name"], "Pos": r["position"], "Status": r["status"],
                "Injury": r["detail"], "Practice": r["practice"],
            } for r in nv["rows"]]), hide_index=True, width="stretch")
        else:
            rows = injuries.get(team, [])
            if rows:
                any_data = True
                st.markdown(f"{team_md(team)} — via ESPN", unsafe_allow_html=True)
                st.dataframe(pd.DataFrame([{
                    "Player": r["name"], "Pos": r["position"],
                    "Status": r["status"], "Injury": r["detail"],
                } for r in rows]), hide_index=True, width="stretch")
    if not any_data:
        if injuries_err and nv_status != "ok":
            st.warning("Injury feeds temporarily unavailable — hit 🔄 Refresh in a few minutes.")
        else:
            st.info("No injuries listed (official report publishes Wednesday of game week).")

# ---------------- predictor UI ----------------
def fmt_spread(sp, home, away):
    """home-perspective spread (neg=home fav) -> 'SEA -3.1'"""
    return f"{home} {sp:.1f}" if sp < 0 else f"{away} {-sp:.1f}"

def predictor_tab(g, away, home):
    _pre_game_tag(away, home)
    key = (away, home)
    wind_mph = None
    if pd.notna(g["gameday"]) and g["gameday"] <= pd.Timestamp.now() + pd.Timedelta(days=15):
        wind_mph, _ = wx.wind_for_game(g)
    pred = pr.predict_game(g, elo, books_by_abbr.get(key), espn_odds.get(key), nv_injuries,
                           wind_mph=wind_mph)
    if pred["mode"] == "elo-only":
        st.info("No market lines posted yet — showing Elo-only estimate (edges compute once books post).")
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        mcol, icol = st.columns([5, 1])
        mcol.metric("🤖 Model line", fmt_spread(pred["model_spread"], home, away))
        with icol:
            with st.popover("❓", help="Explain the Model"):
                st.markdown(MODEL_EXPLAINER_MD)
    if pred.get("market_spread") is not None:
        src = f"{pred['n_books']} book(s)" if pred["n_books"] else "nflverse current line"
        c2.metric("📚 Market", fmt_spread(pred["market_spread"], home, away), src)
        edge = pred["edge_pts"]
        side = home if edge > 0 else away
        c3.metric("⚡ Edge", f"{abs(edge):.1f} {side}",
                  "value" if abs(edge) >= VALUE_EDGE_MIN else "within noise",
                  delta_color="normal" if abs(edge) >= VALUE_EDGE_MIN else "off")
        if pred.get("model_total") is not None:
            gap = pred["model_total"] - pred["market_total"]
            lean = "UNDER" if gap < 0 else "OVER"
            c4.metric("🎚️ Model total", f"{pred['model_total']:.1f}",
                      f"mkt {pred['market_total']:.1f} → {lean} {abs(gap):.1f}")
        elif pred.get("market_total"):
            c4.metric("Total (market)", f"{pred['market_total']:.1f}")
        p = pred["p_home_cover"]
        st.markdown(f"**Cover probability:** {team_md(home, 20)} {p*100:.0f}% / {team_md(away, 20)} {(1-p)*100:.0f}%",
                    unsafe_allow_html=True)
        st.progress(min(max(p, 0.0), 1.0))
        rows = []
        br = (get_user_settings(USER) or {}).get("bankroll")
        for side, team in (("home", home), ("away", away)):
            ev = pred.get(f"ev_{side}")
            if ev is not None:
                k = pred[f"kelly_{side}"]
                ktxt = (f"{k*100:.1f}% of bankroll" + (f" (${k*br:.0f})" if br else "")) if k > 0 else "no bet"
                rows.append({"Logo": logo_url(team), "Side": team, "EV @-110": f"{ev*100:+.1f}%",
                             "¼ Kelly stake": ktxt})
        for side in ("over", "under"):
            ev = pred.get(f"ev_{side}")
            if ev is not None:
                k = pred[f"kelly_{side}"]
                ktxt = (f"{k*100:.1f}% of bankroll" + (f" (${k*br:.0f})" if br else "")) if k > 0 else "no bet"
                rows.append({"Logo": None, "Side": side.upper(), "EV @-110": f"{ev*100:+.1f}%",
                             "¼ Kelly stake": ktxt})
        st.dataframe(pd.DataFrame(rows), column_config=LOGO_CFG, hide_index=True, width="stretch")
        if pred.get("total_adjustments"):
            st.markdown("**Total adjustments:** " + " • ".join(
                f"{n} {v:+.1f}" for n, v in pred["total_adjustments"]))
    else:
        c2.metric("Elo win prob", f"{home} {pred['p_elo']*100:.0f}%")
    if pred["adjustments"]:
        st.markdown("**Adjustments applied:** " + " • ".join(
            f"{a['module']} {logo_img(a['team'], 16)}{a['team']} {a['pts']:+.1f}"
            for a in pred["adjustments"]), unsafe_allow_html=True)
    for name, info in pred["angles"]:
        st.success(f"📐 **Angle:** {info['note']} — backtest: {info['record']} (2021-25)")
    st.caption("Base = de-vigged market consensus (85%) + Elo prior (15%) + backtested adjustments. "
               "EV assumes -110; Kelly shown at ¼ fraction. Historical ≠ future — size accordingly.")

# ---------------- props UI ----------------
PROJ_COLS = [("proj_pass", "Pass Yds"), ("proj_rush", "Rush Yds"),
             ("proj_rec_yds", "Rec Yds"), ("proj_rec", "Receptions")]

BOOK_NAMES = {"draftkings": "DraftKings", "fanduel": "FanDuel", "betmgm": "BetMGM",
              "caesars": "Caesars", "bovada": "Bovada", "mybookieag": "MyBookie",
              "betonlineag": "BetOnline", "williamhill_us": "Caesars", "espnbet": "ESPN BET",
              "betrivers": "BetRivers", "fanatics": "Fanatics", "hardrockbet": "Hard Rock"}


def _book_name(key):
    if not key:
        return "—"
    return BOOK_NAMES.get(key, key.replace("_", " ").title())

def props_tab(g, away, home):
    if player_stats is None:
        st.warning("Player stats feed unavailable right now.")
        return
    # team lines (negative = favored) for the v2 rushing game-script factor
    mkt = pr.consensus(books_by_abbr.get((away, home)))
    hs = mkt.get("home_spread")
    if hs is None and pd.notna(g.get("spread_line")):
        hs = -float(g["spread_line"])  # nflverse is away-perspective -> flip to home
    lines = st.session_state.get(f"props_{away}_{home}", {})
    if not lines and api_key:  # shared daily cache: show today's lines free, no button press
        cached, ts = dl.cached_event_props(ABBR_TO_NAME[away], ABBR_TO_NAME[home])
        if cached:
            lines = cached
            st.session_state[f"props_{away}_{home}"] = cached
            st.session_state[f"props_ts_{away}_{home}"] = ts
    for team, opp in ((away, home), (home, away)):
        st.markdown(f"{team_md(team)} (vs {team_md(opp, 20)})", unsafe_allow_html=True)
        tl = (-hs if team == away else hs) if hs is not None else None
        res = get_projections(team, opp, team_inj_map(team), tl)
        # 🧪 injury what-if simulator: pretend any player is OUT, watch volume reshuffle
        sim = st.multiselect(f"🧪 Simulate OUT ({team})",
                             [p["player"] for p in res["players"]],
                             key=f"sim_{away}_{home}_{team}",
                             placeholder="What-if: bench a player…")
        if sim:
            inj = dict(team_inj_map(team))
            for nm in sim:
                inj[nm] = "Out"
            res = get_projections(team, opp, tuple(sorted(inj.items())), tl)
        for w in res["warnings"]:
            st.error(w)
        if res["benched"]:
            st.warning("🚑 Benched: " + ", ".join(f"{b['player']} ({b['status']})" for b in res["benched"])
                       + " — volume redistributed")
        projs = pm.edges_vs_lines(res["players"], lines)
        rows = []  # one table per team, under its header (edge-sorted)
        for p in projs:
            name = p["player"] + (" ⚠️" if p.get("flag") else "")
            if p.get("boost"):
                name += f" ↑{p['boost']:.2f}x"
            if p.get("rush_v2"):
                name += " ⚡"
            for col, label in PROJ_COLS:
                v = p.get(col)
                if v is None:
                    continue
                e = p.get("edges", {}).get(col)
                if e:
                    over = e["lean"] == "OVER"
                    book = e.get("over_book") if over else e.get("under_book")
                    price = e.get("over_price") if over else e.get("under_price")
                    bb = _book_name(book)
                    if book and price is not None:
                        bb += f" {price:+.0f}"
                    mark = "🟢" if abs(e["edge_pct"]) >= 8 else "⚪"
                    hr = (pm.hit_rate(player_stats, p["player_id"], col, e["line"])
                          if p.get("player_id") else None)
                    l5 = (f"{'O' if hr['overs'] >= hr['unders'] else 'U'} "
                          f"{max(hr['overs'], hr['unders'])}-{min(hr['overs'], hr['unders'])}") if hr else ""
                    rows.append({"Player": name, "Prop": label,
                                 "Proj": round(float(v)), "Line": e["line"], "Best Book": bb,
                                 "Edge": f"{mark} {e['lean']} {e['edge_pct']:+.0f}%",
                                 "L5": l5, "_sort": abs(e["edge_pct"])})
                else:
                    rows.append({"Player": name, "Prop": label,
                                 "Proj": round(float(v)), "Line": None, "Best Book": "—",
                                 "Edge": "—", "L5": "", "_sort": -1})
        # group by player: each player's markets stacked (best edge first within
        # the player), players ordered by their best edge. Name prints only on
        # the first row of each block — reads like merged cells, not duplicates.
        _by_p = {}
        for r in rows:
            _by_p.setdefault(r["Player"], []).append(r)
        rows = []
        for p in sorted(_by_p, key=lambda p: -max(x["_sort"] for x in _by_p[p])):
            for i, r in enumerate(sorted(_by_p[p], key=lambda x: -x["_sort"])):
                rows.append(r if i == 0 else dict(r, Player=""))
        for r in rows:
            r.pop("_sort")
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("**Proj** = NFL Edge model projection — *our* number, built from player stats. "
               "Not a book line.")
    if lines:
        ts = st.session_state.get(f"props_ts_{away}_{home}")
        if ts:
            st.caption(f"🕐 Lines as of {pd.Timestamp.fromtimestamp(ts).strftime('%a %-I:%M %p')} "
                       "— prop lines auto-load Mon & Sat, cached between runs "
                       "(spreads/totals stay live).")
        st.caption("🟢 = edge ≥8% (line = median across books) · **Best Book** = best price for the lean · "
                   "**L5** = his over/under record vs that line over his last 10 games · "
                   "⚡ = v2 rushing model (backtest-validated: 61% lean hit 2023-25, see docs/BACKTESTS.md).")
    else:
        st.caption("No prop lines posted for this game yet — books hang Thursday-game props "
                   "Mon–Tue and the Sunday slate Thu–Sat; they appear here automatically as they post.")

# ---------------- SGP UI ----------------
def sgp_tab(g, away, home):
    lines = st.session_state.get(f"props_{away}_{home}", {})
    if not lines and api_key:  # shared daily cache (same as Props tab)
        cached, ts = dl.cached_event_props(ABBR_TO_NAME[away], ABBR_TO_NAME[home])
        if cached:
            lines = cached
            st.session_state[f"props_{away}_{home}"] = cached
            st.session_state[f"props_ts_{away}_{home}"] = ts
    if not lines:
        st.info("No prop lines posted for this game yet — books hang Thursday-game props "
                "Mon–Tue and the Sunday slate Thu–Sat. Games light up here as lines post "
                "(auto-loads with the slate; or grab a game now in the 🎰 Props tab).")
        return
    key = (away, home)
    pred = pr.predict_game(g, elo, books_by_abbr.get(key), espn_odds.get(key), nv_injuries)
    projs = []
    for team, opp in ((away, home), (home, away)):
        res = get_projections(team, opp, team_inj_map(team))
        projs += pm.edges_vs_lines(res["players"], lines)
    legs = sgp.build_legs(projs, pred, home, away)
    if not legs:
        st.info("No usable legs found for this game.")
        return
    combos = sgp.best_combos(legs)
    if not combos:
        st.info("No correlated combos found.")
        return
    rows = []
    for c in combos:
        a, b = c["legs"]
        def _px(leg):
            return f"{leg['price']:+d} ({leg['book']})" if leg.get("price") is not None else "—"
        avg_book = sgp.parlay_american([a.get("price_avg"), b.get("price_avg")])
        if avg_book is None:
            avg_cell = "—"
        else:
            # green when the book pays LONGER than fair (the +EV pocket), red when shorter
            mark = "🟢" if avg_book > c["fair_american"] else "🔴"
            avg_cell = f"{mark} {avg_book:+d}"
        rows.append({
            "Leg 1": f"{a['label']} ({a['p']*100:.0f}%)",
            "Best 1": _px(a),
            "Leg 2": f"{b['label']} ({b['p']*100:.0f}%)",
            "Best 2": _px(b),
            "Boost": f"×{c['lift']:.2f} (n={c['n']})",
            "Both hit": f"{c['p_joint']*100:.0f}%",
            "Avg book price": avg_cell,
            "Fair price": f"{c['fair_american']:+d}",
            "No-boost price": f"{c['naive_american']:+d}",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption("**How to use:** 🟢 **Avg book price LONGER than Fair price = the +EV pocket** — the books' "
               "average parlay price for these legs beats our correlation-adjusted fair value. "
               "Fair price includes the measured combo boost (2024-25, n=544); No-boost price is the same "
               "combo with zero correlation credit. Avg book price averages each leg's odds across all "
               "books (shown for player-prop legs only). Boost ≠ guaranteed edge.")

# ---------------- bet slip UI ----------------
def slip_tab(g, away, home):
    """Add this game as a parlay leg. The slip is reviewed & saved on the Journal page."""
    slip = st.session_state.setdefault("slip", [])
    label = f"{away} @ {home}"
    flash = st.session_state.get("slip_flash")
    if flash is not None and flash != len(slip):
        st.session_state.pop("slip_flash", None)  # slip changed since (saved/edited) -> clear
        flash = None
    if flash is not None:
        st.markdown(f"✅ Leg added to your bet slip ({flash} legs) — review & save in the "
                    f"<a href='?page=journal' target='_self'>Bet Journal</a>",
                    unsafe_allow_html=True)
    bt = st.selectbox("Bet type", ["spread", "ml", "total"], key=f"slip_bt_{label}")
    if bt == "total":
        sel = st.selectbox("Side", ["over", "under"], key=f"slip_sel_{label}")
        default_line = float(g["total_line"]) if pd.notna(g["total_line"]) else 45.5
    else:
        sel = st.selectbox("Team", [away, home], key=f"slip_sel_{label}")
        if bt == "spread" and pd.notna(g["spread_line"]):
            base = float(g["spread_line"])
            default_line = base if sel == away else -base
        else:
            default_line = 0.0
    line = st.number_input("Line (team spread / total)", value=float(default_line), step=0.5,
                           key=f"slip_line_{bt}_{label}", disabled=(bt == "ml"))
    odds = st.number_input("Leg odds (American)", value=-110, step=5, key=f"slip_odds_{label}")
    dupe = any(l["game"] == label and l["bet_type"] == bt and l["selection"] == sel for l in slip)
    if st.button("➕ Add to bet slip", key=f"slip_add_{label}", type="primary", disabled=dupe,
                 help=("Already on your slip — that exact leg is there. Add a different leg or game."
                       if dupe else "Add this leg to your bet slip")):
        slip.append({"game": label, "bet_type": bt, "selection": sel,
                     "season": int(g["season"]), "week": int(g["week"]),
                     "line": None if bt == "ml" else float(line), "odds": int(odds)})
        st.session_state["slip_flash"] = len(slip)
        st.rerun()
    if slip:
        st.caption("Slip: " + " · ".join(f"{l['selection']} {l['bet_type']}" for l in slip))

# ---------------- upcoming games board (model vs market, sortable/downloadable) ----------------
st.subheader(f"📋 Week {week} Upcoming Games")
_board = _board_rows(int(season), int(week))
if _board:
    _bdf = pd.DataFrame(_board)

    def _board_style(df):
        """Green-highlight value cells: spread edge >=1.5 (⭐ rows) and |total edge| >=1.5."""
        HILITE = "background-color: #7cffb2; color: #000000; font-weight: 700"
        s = pd.DataFrame("", index=df.index, columns=df.columns)
        s.loc[df["Edge"].astype(str).str.contains("★", regex=False), "Edge"] = HILITE
        m = pd.to_numeric(df["Edge Total"], errors="coerce").abs() >= VALUE_EDGE_MIN
        s.loc[m.fillna(False), "Edge Total"] = HILITE
        return s

    st.dataframe(_bdf.style.apply(_board_style, axis=None), column_config={
        "Away": st.column_config.ImageColumn("Away", width="small"),
        "Home": st.column_config.ImageColumn("Home", width="small"),
        "Model Total": st.column_config.NumberColumn("Model Total", format="%.1f"),
        "Market Total": st.column_config.NumberColumn("Market Total", format="%.1f"),
        "Edge Total": st.column_config.NumberColumn("Edge Total", format="%.1f")},
        hide_index=True, width="stretch")
    st.caption("**★ = the model bets this** — edge vs the books ≥2 pts, the exact bar the 📈 Track Record "
               "is graded on; **no ★ on any game = no spread bet this week** · 🟩 green cell = bettable edge "
               "(≥2 pts) · **Edge Total** negative = model leans UNDER, positive = OVER · click a column "
               "header to sort · hover the table's top-right corner for search & CSV download.")

# ---------------- main loop (lazy: only open games render — huge rerun win) ----------------
open_set = st.session_state.setdefault("open_games", {0})


@st.fragment(run_every=60)
def _live_strip(away, home, g):
    """Auto-updating live-game strip above an open game. Loud by design.
    The LOCK banner keys off kickoff time (schedule), so it shows even when
    every score feed is down; the score fills in when ESPN or SGO answers."""
    try:
        _gt = str(g.get("gametime", "") or "0:00")
        _hh, _mm = (int(x) for x in _gt.split(":")[:2])
        kickoff = pd.Timestamp(g["gameday"]).replace(hour=_hh, minute=_mm)
        in_progress = kickoff <= pd.Timestamp.now() and pd.isna(g.get("result"))
    except Exception:
        in_progress = False
    ev = _live_score_map().get((away, home))
    if ev and ev["state"] == "post":
        st.success(f"🏁 **Final: {ev['away']} {ev['a_score']} @ {ev['home']} {ev['h_score']}** "
                   f"— this game moves to 🏁 Completed on the next data refresh.")
        return
    if not in_progress and not (ev and ev["state"] == "in"):
        return
    score_txt = (f"🔴 **LIVE: {ev['away']} {ev['a_score']} @ {ev['home']} {ev['h_score']}**"
                 f"  —  {ev['detail']}" if ev else
                 "🔴 **game in progress** — live score feed unavailable, but the lock is real")
    st.error(f"🔒 **LOCKED AT KICKOFF** — the lines, edges & model numbers below are the "
             f"**pre-game** numbers, frozen at kickoff. They do NOT move during the game.\n\n"
             + score_txt)


def _pre_game_tag(away, home):
    """Small lock note on Predictor/Lines tabs while the game is live."""
    ev = _live_score_map().get((away, home))
    if ev and ev["state"] == "in":
        st.caption("🔒 Pre-game numbers — locked at kickoff. Live score in the banner above.")


@st.fragment
def render_game(gi, g):
    away, home = g["away_team"], g["home_team"]
    spots = an.situational_spots(games, g)
    if pd.notna(g["gameday"]) and g["gameday"] <= pd.Timestamp.now() + pd.Timedelta(days=15):
        mph, wflag = wx.wind_for_game(g)
        if wflag == "under":
            spots.append(("🌬️ WIND", f"{mph:.0f} mph forecast at kickoff — under angle (60.9% unders 2021-25, n=87)", "UNDER"))
        elif wflag == "breezy":
            spots.append(("🌬️ BREEZY", f"{mph:.0f} mph forecast at kickoff — monitor", None))
    if spots:
        cols = st.columns(min(len(spots), 4))
        for i, (tag, detail, lean) in enumerate(spots):
            cols[i % len(cols)].warning(f"**{tag}**{' → ' + lean if lean else ''}\n\n{detail}")

    tabs = st.tabs(["🎯 Predictor", "🎰 Props", "🧩 SGP", "📊 Lines", "📈 Season", "✈️ Travel", "⚔️ H2H (5y)", "🏥 Injuries", "🎟️ Slip"])
    with tabs[0]:
        predictor_tab(g, away, home)
    with tabs[1]:
        if gate("props"):
            props_tab(g, away, home)
        else:
            paywall("Player Props")
    with tabs[2]:
        if gate("sgp"):
            sgp_tab(g, away, home)
        else:
            paywall("The SGP correlation finder")
    with tabs[3]:
        lines_block(g, away, home, espn_odds.get((away, home)), books_by_abbr.get((away, home)))
    with tabs[4]:
        c1, c2 = st.columns(2)
        for col, team in ((c1, away), (c2, home)):
            col.markdown(team_md(team), unsafe_allow_html=True)
            df_team = form_df(team)
            if df_team is not None:
                _w = int((df_team["W/L"] == "W").sum()); _l = int((df_team["W/L"] == "L").sum())
                col.caption(f"{len(df_team)} games this season · {_w}-{_l}"
                            + (" · scroll for full season ↕" if len(df_team) > 5 else ""))
                col.dataframe(df_team, hide_index=True, width="stretch",
                              height=38 + 35 * min(len(df_team), 5))  # 5 rows visible, scroll for the rest
            else:
                col.info("No games played yet this season.")
    with tabs[5]:
        travel_tab(g, away, home)
    with tabs[6]:
        rows, summ = an.h2h(games, away, home, seasons=5)
        if rows:
            st.markdown(
                f"**Last {summ['n']} meetings:** {team_md(away, 20)} {summ[away]['w']}W / "
                f"{team_md(home, 20)} {summ[home]['w']}W "
                f"• ATS: {away} {summ[away]['ats']}-{summ[home]['ats']} {home} "
                f"• Totals: {summ['over']}O-{summ['under']}U" +
                (f"-{summ['push']}P" if summ["push"] else ""), unsafe_allow_html=True)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        else:
            st.info("No meetings in the last 5 seasons.")
    with tabs[7]:
        injuries_block(away, home)
    with tabs[8]:
        if gate("journal"):
            slip_tab(g, away, home)
        else:
            paywall("The bet slip (parlays + journal)")


upcoming_games = week_games[week_games["result"].isna()]
completed_games = week_games[week_games["result"].notna()]
_live_scores = _live_score_map()

for gi, (_, g) in enumerate(upcoming_games.iterrows()):
    away, home = g["away_team"], g["home_team"]
    day = g["gameday"].strftime("%a %b %d") if pd.notna(g["gameday"]) else ""
    label = f"{away} @ {home}  •  {day} {g.get('gametime', '')} ET"
    is_open = gi in open_set
    _ev = _live_scores.get((away, home))
    _live_txt = (f"  •  🔴 **LIVE {_ev['away']} {_ev['a_score']} @ "
                 f"{_ev['home']} {_ev['h_score']}** ({_ev['detail']})"
                 if _ev and _ev["state"] == "in" else "")
    hc1, hc2 = st.columns([11, 1])
    hc1.markdown(f"{matchup_md(away, home, 28)}"
                 f"  •  {day} {g.get('gametime', '')} ET{_live_txt}", unsafe_allow_html=True)
    if hc2.button("▾" if is_open else "▸", key=f"tog_{gi}", help="open/close game"):
        st.session_state["open_games"] = open_set ^ {gi}
        st.rerun()
    if is_open:
        with st.container(border=True):
            _live_strip(away, home, g)
            render_game(gi, g)

# ---------------- completed games (auto-moved here as finals post) ----------------
if not completed_games.empty:
    with st.expander(f"🏁 Completed — Week {week} ({len(completed_games)} final)",
                     expanded=False):
        _cr = _completed_rows(int(season), int(week))
        if _cr:
            st.dataframe(pd.DataFrame(_cr), column_config={
                "Winner": st.column_config.ImageColumn("Winner", width="small"),
                "Spread pick": st.column_config.ImageColumn("Spread pick", width="small")},
                hide_index=True, width="stretch")
            st.caption("Badges appear only where the model had a bettable lean (≥2 pts vs the "
                       "closing line — same bar as the ★/🟩 on the board above). Graded at the "
                       "nflverse **closing** line, same standard as 📈 Track Record. **Model line "
                       "= pre-game** (Elo rebuilt without that game's own result — no hindsight).")

st.caption("Historical lines: nflverse closing lines. Live: ESPN + The Odds API. For entertainment/research — bet responsibly.")
