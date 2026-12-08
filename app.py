"""Hoops & Pokéballs: live NBA stats matched to Pokémon.

pip install -r requirements.txt
uvicorn app:app --reload
"""
import os, json, time, datetime, threading, unicodedata
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import requests
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from nba_api.stats.endpoints import leaguedashplayerstats

BASE = os.path.dirname(os.path.abspath(__file__))
POKE_FILE = os.path.join(BASE, "data", "pokemon.json")
SNAP_FILE = os.path.join(BASE, "data", "players_snapshot.json")
TTL = 3600                      # refresh NBA stats at most once an hour
MIN_GAMES, MIN_MINUTES = 5, 10  # early season: keep cutoffs low

POKEMON = []                    # each: id, name, stats, pct
PLAYERS = {"rows": {}, "season": None, "updated": None, "stale": False, "fetched": 0}
REFRESHING = False


# ---------- stat math ----------
def add_pct(rows):
    """Percentile rank of every stat within its own group (ties share the midpoint)."""
    for c in range(6):
        col = sorted(r["stats"][c] for r in rows)
        n = len(col)
        for r in rows:
            v = r["stats"][c]
            lo, hi = bisect_left(col, v), bisect_right(col, v)
            r.setdefault("pct", [0] * 6)[c] = round((lo + (hi - lo) / 2) / n * 100, 1)


def distance(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


def norm(s):
    return unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()


# ---------- Pokémon (PokéAPI, cached to disk) ----------
def fetch_pokemon_one(i):
    for _ in range(3):
        try:
            d = requests.get(f"https://pokeapi.co/api/v2/pokemon/{i}", timeout=20).json()
            s = {x["stat"]["name"]: x["base_stat"] for x in d["stats"]}
            return {"id": i, "name": d["name"].replace("-", " ").title(),
                    "stats": [s["hp"], s["attack"], s["defense"],
                              s["special-attack"], s["special-defense"], s["speed"]]}
        except Exception:
            continue
    raise RuntimeError(f"Could not fetch Pokémon #{i}")


def load_pokemon():
    rows = []
    if os.path.exists(POKE_FILE):
        rows = json.load(open(POKE_FILE, encoding="utf-8"))
    if len(rows) < 1000:
        print("Fetching Pokémon from PokéAPI (about a minute, first run only)...")
        with ThreadPoolExecutor(max_workers=8) as ex:
            rows = list(ex.map(fetch_pokemon_one, range(1, 1026)))
        os.makedirs(os.path.dirname(POKE_FILE), exist_ok=True)
        json.dump(rows, open(POKE_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    add_pct(rows)
    POKEMON[:] = rows


# ---------- NBA (nba_api, refreshed in the background) ----------
def current_season():
    t = datetime.date.today()
    y = t.year if t.month >= 10 else t.year - 1
    return f"{y}-{str(y + 1)[-2:]}"


def fetch_players(season):
    df = leaguedashplayerstats.LeagueDashPlayerStats(
        season=season, per_mode_detailed="PerGame", timeout=60).get_data_frames()[0]
    df = df[(df.GP >= MIN_GAMES) & (df.MIN >= MIN_MINUTES)]
    # Order matches Pokémon stats: HP, Atk, Def, Sp.Atk, Sp.Def, Speed
    return [{"id": int(r.PLAYER_ID), "name": r.PLAYER_NAME, "team": r.TEAM_ABBREVIATION,
             "stats": [round(float(v), 1) for v in (r.MIN, r.PTS, r.REB + r.BLK, r.FG3M, r.STL, r.AST)]}
            for r in df.itertuples()]


def set_players(rows, season, updated, stale):
    add_pct(rows)
    PLAYERS.update(rows={r["id"]: r for r in rows}, season=season, updated=updated,
                   stale=stale, fetched=time.time())


def refresh_players():
    global REFRESHING
    try:
        season = current_season()
        rows = fetch_players(season)
        today = datetime.date.today().isoformat()
        set_players(rows, season, today, False)
        json.dump({"season": season, "updated": today, "rows": rows},
                  open(SNAP_FILE, "w", encoding="utf-8"), ensure_ascii=False)
        print(f"Loaded {len(rows)} players for {season}")
    except Exception as e:
        print("NBA fetch failed:", e)
        if not PLAYERS["rows"] and os.path.exists(SNAP_FILE):
            snap = json.load(open(SNAP_FILE, encoding="utf-8"))
            set_players(snap["rows"], snap["season"], snap["updated"], True)
        PLAYERS["fetched"] = time.time() - TTL + 300   # retry in 5 minutes
    finally:
        REFRESHING = False


def ensure_fresh():
    global REFRESHING
    if time.time() - PLAYERS["fetched"] > TTL and not REFRESHING:
        REFRESHING = True
        threading.Thread(target=refresh_players, daemon=True).start()


def ready():
    ensure_fresh()
    if not PLAYERS["rows"]:
        raise HTTPException(503, "Stats are still loading. Try again in a few seconds.")


# ---------- API ----------
@asynccontextmanager
async def lifespan(app):
    load_pokemon()
    ensure_fresh()
    yield


app = FastAPI(lifespan=lifespan)


@app.get("/")
def index():
    return FileResponse(os.path.join(BASE, "static", "index.html"))


@app.get("/api/meta")
def meta():
    ensure_fresh()
    return {"season": PLAYERS["season"], "updated": PLAYERS["updated"],
            "stale": PLAYERS["stale"], "players": len(PLAYERS["rows"])}


@app.get("/api/players")
def players(q: str = ""):
    ready()
    rows = PLAYERS["rows"].values()
    t = norm(q.strip())
    hits = [r for r in rows if t in norm(r["name"])] if t else sorted(rows, key=lambda r: -r["stats"][1])
    return [{"id": r["id"], "name": r["name"], "team": r["team"]} for r in hits[:12]]


@app.get("/api/match/{player_id}")
def match(player_id: int):
    ready()
    p = PLAYERS["rows"].get(player_id)
    if not p:
        raise HTTPException(404, "Player not found")
    best = sorted(POKEMON, key=lambda m: distance(p["pct"], m["pct"]))[:5]
    return {"player": p,
            "matches": [{"pokemon": m, "distance": round(distance(p["pct"], m["pct"]), 1)} for m in best]}


# ---------- Pokémon-first search ----------
FAVORITES = [25, 6, 9, 3, 150, 94, 149, 143, 448, 445, 658, 133]


@app.get("/api/pokemon")
def pokemon_search(q: str = ""):
    t = norm(q.strip())
    hits = [m for m in POKEMON if t in norm(m["name"])] if t else [m for m in POKEMON if m["id"] in FAVORITES]
    return [{"id": m["id"], "name": m["name"]} for m in hits[:12]]


@app.get("/api/pokemon-match/{pokemon_id}")
def pokemon_match(pokemon_id: int):
    ready()
    m = next((x for x in POKEMON if x["id"] == pokemon_id), None)
    if not m:
        raise HTTPException(404, "Pokémon not found")
    best = sorted(PLAYERS["rows"].values(), key=lambda p: distance(m["pct"], p["pct"]))[:5]
    return {"pokemon": m,
            "matches": [{"player": p, "distance": round(distance(m["pct"], p["pct"]), 1)} for p in best]}
