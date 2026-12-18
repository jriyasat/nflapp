"""
Sentiment analysis layer for NFL Edge.

Collects news, Reddit posts, and web search snippets for each team,
scores via LLM (confidence, morale, controversy), stores in Turso.
"""

import html
import os
import json
import random
import time
from datetime import datetime, timedelta
import string
from collections import Counter

import requests
import streamlit as st

import data as dl
import db

def _openrouter_key():
    """OpenRouter API key from env or .streamlit/secrets.toml."""
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        try:
            import tomllib
            sp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              ".streamlit", "secrets.toml")
            if os.path.exists(sp):
                with open(sp, "rb") as f:
                    key = tomllib.load(f).get("OPENROUTER_API_KEY")
        except Exception:
            pass
    return key


# ---------- configuration ----------
OPENROUTER_API_KEY = _openrouter_key()
OPENROUTER_AVAILABLE = bool(OPENROUTER_API_KEY)

OPENROUTER_URL = 'https://openrouter.ai/api/v1/chat/completions'
OPENROUTER_MODEL = 'deepseek/deepseek-v4.1-flash-1017'

EXA_API_KEY = os.environ.get("EXA_API_KEY")
EXA_AVAILABLE = bool(EXA_API_KEY)
EXA_URL = 'https://api.exa.ai/search'

REDDIT_HEADERS = {'User-Agent': 'nfl-edge-sentiment/1.0'}

# team name mapping for searches
TEAM_TO_FULL = {
    'ATL': 'Atlanta Falcons', 'BAL': 'Baltimore Ravens', 'BUF': 'Buffalo Bills',
    'CAR': 'Carolina Panthers', 'CHI': 'Chicago Bears', 'CIN': 'Cincinnati Bengals',
    'CLE': 'Cleveland Browns', 'DAL': 'Dallas Cowboys', 'DEN': 'Denver Broncos',
    'DET': 'Detroit Lions', 'GB': 'Green Bay Packers', 'HOU': 'Houston Texans',
    'IND': 'Indianapolis Colts', 'JAX': 'Jacksonville Jaguars',
    'KC': 'Kansas City Chiefs', 'LAC': 'Los Angeles Chargers',
    'LAR': 'Los Angeles Rams', 'LV': 'Las Vegas Raiders', 'MIA': 'Miami Dolphins',
    'MIN': 'Minnesota Vikings', 'NE': 'New England Patriots', 'NO': 'New Orleans Saints',
    'NYG': 'New York Giants', 'NYJ': 'New York Jets', 'PHI': 'Philadelphia Eagles',
    'PIT': 'Pittsburgh Steelers', 'SEA': 'Seattle Seahawks', 'SF': 'San Francisco 49ers',
    'TB': 'Tampa Bay Buccaneers', 'TEN': 'Tennessee Titans',
    'WAS': 'Washington Commanders',
}

# subreddit mapping (lowercase, without r/)
TEAM_TO_SUBREDDIT = {
    'ATL': 'falcons', 'BAL': 'ravens', 'BUF': 'buffalobills',
    'CAR': 'panthers', 'CHI': 'chibears', 'CIN': 'bengals',
    'CLE': 'browns', 'DAL': 'cowboys', 'DEN': 'denverbroncos',
    'DET': 'detroitlions', 'GB': 'GreenBayPackers', 'HOU': 'Texans',
    'IND': 'Colts', 'JAX': 'Jaguars', 'KC': 'KansasCityChiefs',
    'LAC': 'Chargers', 'LAR': 'LosAngelesRams', 'LV': 'raiders',
    'MIA': 'miamidolphins', 'MIN': 'minnesotavikings', 'NE': 'Patriots',
    'NO': 'Saints', 'NYG': 'NYGiants', 'NYJ': 'nyjets', 'PHI': 'eagles',
    'PIT': 'steelers', 'SEA': 'Seahawks', 'SF': '49ers',
    'TB': 'buccaneers', 'TEN': 'Tennesseetitans', 'WAS': 'Commanders',
}

# ---------- data collection ----------

def collect_news_snippets(team_abbr, days_back=7):
    """Return list of text snippets from ESPN/CBS news for the team."""
    full_name = TEAM_TO_FULL.get(team_abbr, team_abbr)
    keywords = [full_name, team_abbr]
    # get recent news
    items = dl.merged_news(limit=100)
    snippets = []
    for item in items:
        text = (item.get('title', '') + ' ' + item.get('desc', '')).lower()
        if any(kw.lower() in text for kw in keywords):
            snippets.append(text[:500])
    return snippets

@st.cache_data(ttl=600)
def collect_exa_snippets(team_abbr, query_suffix='week 4 news', limit=5):
    """Use Exa's REST search API to find recent articles and return highlight snippets."""
    if not EXA_AVAILABLE:
        return []
    full_name = TEAM_TO_FULL.get(team_abbr, team_abbr)
    query = f'{full_name} {query_suffix}'
    headers = {'x-api-key': EXA_API_KEY, 'Content-Type': 'application/json'}
    payload = {'query': query, 'numResults': limit, 'contents': {'highlights': {'numSentences': 2}}}
    try:
        resp = requests.post(EXA_URL, headers=headers, json=payload, timeout=15)
        resp.raise_for_status()
        results = resp.json().get('results', [])
        snippets = []
        for r in results:
            for h in (r.get('highlights') or []):
                if h:
                    snippets.append(h[:500])
        return snippets
    except Exception as e:
        print(f'Exa search error for {team_abbr}: {e}')
        return []

@st.cache_data(ttl=600)
def collect_reddit_snippets(team_abbr, limit=10):
    """Fetch recent hot posts from the team subreddit via Reddit's public JSON API."""
    subreddit = TEAM_TO_SUBREDDIT.get(team_abbr)
    if not subreddit:
        return []
    url = f'https://www.reddit.com/r/{subreddit}/hot.json?limit={limit}'
    try:
        resp = requests.get(url, headers=REDDIT_HEADERS, timeout=10)
        resp.raise_for_status()
        posts = resp.json().get('data', {}).get('children', [])
        snippets = []
        for post in posts:
            d = post.get('data', {})
            title = d.get('title', '')
            selftext = d.get('selftext', '')
            if selftext:
                snippets.append(f'{title}: {selftext}'[:500])
            elif title:
                snippets.append(title[:500])
        return snippets
    except Exception as e:
        print(f'Reddit error for {team_abbr}: {e}')
        return []

def collect_all_snippets(team_abbr, season, week):
    """Aggregate snippets from all sources (news + Exa + Reddit)."""
    snippets = []
    snippets.extend(collect_news_snippets(team_abbr))
    snippets.extend(collect_exa_snippets(team_abbr, f'week {week} news'))
    snippets.extend(collect_reddit_snippets(team_abbr))
    # deduplicate by simple hash
    seen = set()
    unique = []
    for s in snippets:
        if s not in seen:
            seen.add(s)
            unique.append(s)
    return unique[:20]  # cap total

# ---------- LLM scoring ----------

@st.cache_data(ttl=600)
def _openrouter_complete(prompt, max_tokens, temperature):
    """POST to OpenRouter, return content string or None.
    OpenRouter round-robins this model across many providers per call (not
    sticky -- confirmed different providers on consecutive requests), and
    most of them ignore the reasoning cap and burn the whole max_tokens
    budget thinking (finish_reason: length, content: null). A generous
    floor plus a few retries gives a well-behaved provider (confirmed:
    InferenceNet, River) room to land, instead of failing on provider luck."""
    headers = {'Authorization': f'Bearer {OPENROUTER_API_KEY}', 'Content-Type': 'application/json'}
    payload = {'model': OPENROUTER_MODEL, 'messages': [{'role': 'user', 'content': prompt}],
               'temperature': temperature, 'max_tokens': max(max_tokens, 900),
               'reasoning': {'max_tokens': 0}}
    last_err = 'unknown'
    for attempt in range(4):
        try:
            resp = requests.post(OPENROUTER_URL, headers=headers, json=payload, timeout=30)
            resp.raise_for_status()
            result = resp.json()
            content = result['choices'][0]['message'].get('content')
            if content:
                return content.strip()
            last_err = f"empty content, finish_reason={result['choices'][0].get('finish_reason')}"
        except Exception as e:
            last_err = str(e)
    print(f'LLM call error: {last_err}')
    return None


def score_sentiment_llm(snippets):
    """Send snippets to LLM, return dict with confidence, morale, controversy."""
    if not snippets:
        # neutral fallback
        return {'confidence': 0.0, 'morale': 0.0, 'controversy': 0.0}
    
    # build context
    if not OPENROUTER_AVAILABLE:
        return {"confidence": 0.0, "morale": 0.0, "controversy": 0.0}
    context = '\n'.join([f'- {s}' for s in snippets[:10]])  # up to 10 snippets
    prompt = f"""You are analyzing sentiment around an NFL team based on recent news, social media, and fan discussions.

Relevant excerpts:
{context}

Score the team's current situation on three dimensions (range -1.0 to +1.0):

- **confidence**: How confident is the team/fanbase about upcoming performance? High positive = strong belief in success, high negative = doubt.
- **morale**: Overall team morale (player mood, locker room vibe). Positive = upbeat, negative = low spirits.
- **controversy**: Level of external drama, conflict, or distraction (0 = calm, +1 = high controversy).

Return ONLY a JSON object with keys "confidence", "morale", "controversy" (floats). No commentary."""

    content = _openrouter_complete(prompt, max_tokens=400, temperature=0.1)
    if not content:
        # infra/API failure: return None so callers skip storing a fake score
        # (distinct from the "no snippets" case above, which is genuinely neutral)
        return None
    try:
        parsed = json.loads(content)
        for key in ('confidence', 'morale', 'controversy'):
            val = parsed.get(key, 0.0)
            if not isinstance(val, (int, float)):
                val = 0.0
            parsed[key] = max(-1.0, min(1.0, float(val)))
        return parsed
    except Exception as e:
        print(f'LLM scoring error: {e}')
        return None

def ask_llm(prompt, max_tokens=300, temperature=0.3):
    """Generic OpenRouter text completion. Returns stripped string, or None on failure."""
    if not OPENROUTER_AVAILABLE:
        return None
    return _openrouter_complete(prompt, max_tokens, temperature)


def cached_llm_text(key, prompt, max_tokens=300, temperature=0.3):
    """Cache-or-generate a plain-text LLM response under `key` in the shared cache.
    Generate-once discipline: every AI feature in the app pays for one call per
    key, ever, not one per pageview."""
    cached, _ = db.cache_get(key)
    if cached:
        return cached
    text = ask_llm(prompt, max_tokens=max_tokens, temperature=temperature)
    if text:
        db.cache_set(key, text)
    return text


def matchup_context_text(away, home, season, week, pred):
    """Compact plain-text summary of a game's already-computed numbers, for
    grounding an LLM prompt (matchup blurb, Q&A box) -- no new data fetched."""
    lines = [f"{away} @ {home}, season {season} week {week}"]
    if pred.get("market_spread") is not None:
        lines.append(f"Market spread (home perspective, negative=home favored): {pred['market_spread']:+.1f}")
    lines.append(f"Model spread (home perspective): {pred['model_spread']:+.1f}")
    if pred.get("edge_pts") is not None:
        side = home if pred["edge_pts"] > 0 else away
        lines.append(f"Model edge: {abs(pred['edge_pts']):.1f} pts toward {side}")
    if pred.get("model_total") is not None:
        lines.append(f"Model total: {pred['model_total']:.1f} (market total: {pred.get('market_total')})")
    for a in pred.get("adjustments", []):
        lines.append(f"Adjustment [{a['module']}]: {a['team']} {a['pts']:+.1f} pts")
    for team in (away, home):
        s = get_sentiment_score(team, season, week, 'combined')
        if s:
            lines.append(f"{team} sentiment: confidence {s['confidence']:+.2f}, "
                         f"morale {s['morale']:+.2f}, controversy {s['controversy']:+.2f}")
    return "\n".join(lines)


# ---------- storage (Turso shared_cache; falls back to local SQLite via db.py
# if credentials are missing, same as team_ypp_history) ----------

def _score_key(team, season, week, source):
    return f"sentiment_score:{team}:{season}:{week}:{source}"


def store_sentiment_score(team, season, week, source, scores):
    """Upsert sentiment score into the shared cache."""
    db.cache_set(_score_key(team, season, week, source), json.dumps({
        'confidence': scores['confidence'],
        'morale': scores['morale'],
        'controversy': scores['controversy'],
    }))


def get_sentiment_score(team, season, week, source='combined'):
    """Retrieve stored sentiment scores."""
    payload, ts = db.cache_get(_score_key(team, season, week, source))
    if not payload:
        return None
    s = json.loads(payload)
    return {
        'confidence': s['confidence'],
        'morale': s['morale'],
        'controversy': s['controversy'],
        'composite': s['confidence'] + s['morale'] - s['controversy'],
        'created_at': datetime.fromtimestamp(ts).isoformat() if ts else None,
    }


def compute_combined_score(team, season, week):
    """Compute weighted average across sources (simple average for now)."""
    rows = []
    for source in ('news', 'reddit', 'exa'):
        s = get_sentiment_score(team, season, week, source)
        if s:
            rows.append(s)
    if not rows:
        return None
    conf = sum(r['confidence'] for r in rows) / len(rows)
    mor = sum(r['morale'] for r in rows) / len(rows)
    cont = sum(r['controversy'] for r in rows) / len(rows)
    # store combined
    store_sentiment_score(team, season, week, 'combined', {
        'confidence': conf, 'morale': mor, 'controversy': cont
    })
    return {'confidence': conf, 'morale': mor, 'controversy': cont, 'composite': conf + mor - cont}

# ---------- main pipeline ----------

def ensure_sentiment_for_week(season, week, teams=None):
    """Ensure sentiment scores exist for given teams (or all NFL teams)."""
    if teams is None:
        teams = list(TEAM_TO_FULL.keys())
    for team in teams:
        # check if already scored this week
        existing = get_sentiment_score(team, season, week, 'combined')
        if existing:
            print(f'{team} week {week} sentiment already scored')
            continue
        print(f'Collecting sentiment for {team} week {week}...')
        snippets = collect_all_snippets(team, season, week)
        if not snippets:
            print(f'  No snippets found')
            continue
        print(f'  {len(snippets)} snippets')
        scores = score_sentiment_llm(snippets)
        print(f'  scores: {scores}')
        if scores is None:
            print(f'  LLM scoring failed, not storing')
            continue
        # store per source (currently combined)
        store_sentiment_score(team, season, week, 'combined', scores)
        # Also store snippets for word clouds
        store_snippets(team, season, week, 'combined', snippets)
        time.sleep(1)  # rate limit
    print('Sentiment collection complete')

# ---------- word cloud generation ----------
def _snippet_key(team, season, week, source):
    return f"sentiment_snippets:{team}:{season}:{week}:{source}"


def store_snippets(team, season, week, source, snippets):
    """Store snippets in the shared cache for word cloud generation."""
    snippet_text = " ".join(snippets)
    db.cache_set(_snippet_key(team, season, week, source), snippet_text)


_WORDCLOUD_STOPWORDS = {
    'the', 'and', 'for', 'are', 'with', 'this', 'that', 'was',
    'were', 'have', 'has', 'had', 'but', 'not', 'you', 'your',
    'they', 'their', 'them', 'from', 'about', 'will', 'would',
    'should', 'could', 'when', 'where', 'which', 'who', 'whom',
    'what', 'how', 'why', 'then', 'than', 'also', 'just', 'like',
    'more', 'most', 'some', 'such', 'only', 'out', 'into', 'over',
    'under', 'after', 'before', 'during', 'while', 'because',
    'since', 'until', 'through', 'again', 'further', 'too', 'very',
    # NFL/sports-news boilerplate: shows up in every team's cloud
    # regardless of actual sentiment, so it's noise, not signal.
    'nfl', 'week', 'weeks', 'season', 'game', 'games', 'news',
    'said', 'according', 'report', 'reports', 'reported', 'sunday',
    'monday', 'thursday', 'league', 'players', 'time', 'new', 'one',
    'two', 'first', 'second', 'last', 'year', 'years', 'getty',
    'images', 'photo', 'via', 'com', 'www', 'http', 'https',
    'football', 'team', 'rankings', 'ranking', 'field', 'fantasy',
}


def tokenize_for_wordcloud(text, extra_stopwords=None):
    """Lowercase, strip punctuation, drop stopwords/short/numeric tokens.

    `extra_stopwords` lets callers exclude context-specific noise (e.g. the
    team's own name, which would otherwise dominate every cloud).

    Pure function (no DB/network) so the word-frequency logic can be
    unit tested in isolation from word_cloud_html's snippet fetching.
    """
    stopwords = _WORDCLOUD_STOPWORDS | (extra_stopwords or set())
    text_lower = text.lower()
    translator = str.maketrans(string.punctuation, ' ' * len(string.punctuation))
    cleaned = text_lower.translate(translator)
    words = cleaned.split()
    words = [w for w in words if w.isalpha() and len(w) >= 3]
    return [w for w in words if w not in stopwords]


def word_cloud_html(team, season, week, source='combined'):
    """Build an inline HTML tag cloud for the team's sentiment snippets.

    Returns None if no snippets available.
    """
    # First get snippets (they're stored in the shared cache)
    payload, _ = db.cache_get(_snippet_key(team, season, week, source))

    # If no snippets cached yet, try to extract from news
    if not payload:
        # Fallback: collect news snippets now
        snippets = collect_news_snippets(team)
        if not snippets:
            return None
        # Store for future use
        store_snippets(team, season, week, source, snippets)
        snippet_text = " ".join(snippets)
    else:
        snippet_text = payload or ""
    
    if not snippet_text.strip():
        return None

    team_stopwords = {team.lower()}
    team_stopwords.update(w.lower() for w in TEAM_TO_FULL.get(team, '').split())
    filtered_words = tokenize_for_wordcloud(snippet_text, extra_stopwords=team_stopwords)
    if not filtered_words:
        return None

    # Count frequencies
    word_counts = Counter(filtered_words)
    top_words = word_counts.most_common(30)  # Get top 30
    if not top_words:
        return None

    # Build inline HTML spans sized by frequency, colored by rank tier
    max_count = top_words[0][1]
    spans = []
    for word, count in top_words:
        size = 14 + round((count / max_count) * 34)  # 14px - 48px
        if count >= max_count * 0.66:
            color = '#7cffb2'
        elif count >= max_count * 0.33:
            color = '#58a6ff'
        else:
            color = '#c9d1d9'
        weight = 600 if size > 30 else 400
        spans.append(
            f'<span style="font-size:{size}px;color:{color};margin:4px 8px;'
            f'font-weight:{weight};display:inline-block">{html.escape(word)}</span>'
        )
    random.shuffle(spans)
    return (
        '<div style="line-height:1.8;text-align:center;padding:12px;'
        'background:#0d1117;border-radius:8px">' + ''.join(spans) + '</div>'
    )


if __name__ == '__main__':
    # test with current week
    import sys
    if len(sys.argv) >= 3:
        s, w = int(sys.argv[1]), int(sys.argv[2])
    else:
        # default to week 4 2026
        s, w = 2026, 4
    ensure_sentiment_for_week(s, w)