#!/usr/bin/env python3
"""Met à jour le Billboard Hot 100 et les liens Apple Music."""
import gzip
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit, urlunsplit, parse_qsl
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "src/data/billboard.json"
CACHE = Path(os.environ.get("BILLBOARD_CACHE", ROOT / "src/data/apple-music.json"))
BILLBOARD = "https://www.billboard.com/charts/hot-100/"
MIRROR = "https://raw.githubusercontent.com/mhollingshead/billboard-hot-100/main/recent.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def fetch(url, timeout=30):
    req = Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Accept-Encoding": "gzip",
    })
    with urlopen(req, timeout=timeout) as r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return body.decode("utf-8")


def clean(s):
    s = re.sub(r"\s+", " ", s or "").strip()
    return re.sub(r"\s+,", ",", s)


def number(s):
    if isinstance(s, int):
        return s
    s = str(s or "").strip()
    return int(s) if s.isdigit() else None


def validate(chart):
    datetime.strptime(chart["week"], "%Y-%m-%d")
    entries = chart["entries"]
    if [e["rank"] for e in entries] != list(range(1, 101)):
        raise ValueError("Le classement ne contient pas les 100 positions attendues")
    for e in entries:
        if not e["title"] or not e["artist"]:
            raise ValueError("Titre ou artiste manquant")
    return chart


def status_of(e, explicit=None):
    if explicit:
        return explicit
    if e["lastWeek"] is None:
        if e["weeks"] == 1:
            return "new"
        if e["weeks"] and e["weeks"] > 1:
            return "reentry"
        return "unknown"
    if e["lastWeek"] > e["rank"]:
        return "up"
    if e["lastWeek"] < e["rank"]:
        return "down"
    return "same"


def parse_billboard(html):
    soup = BeautifulSoup(html, "html.parser")
    picker = soup.select_one("#chart-date-picker[data-date]")
    if picker:
        week = picker["data-date"]
    else:
        m = re.search(r"Week of\s+([A-Z][a-z]+\s+\d{1,2},\s+\d{4})", soup.get_text(" "))
        if not m:
            raise ValueError("Date du classement introuvable")
        months = ["January","February","March","April","May","June","July","August","September","October","November","December"]
        d = re.match(r"([A-Z][a-z]+)\s+(\d{1,2}),\s+(\d{4})", m.group(1))
        week = f"{int(d[3]):04d}-{months.index(d[1])+1:02d}-{int(d[2]):02d}"
    entries = []
    for row in soup.select(".o-chart-results-list-row"):
        h = row.select_one("h3#title-of-a-story") or row.select_one("h3")
        if not h:
            raise ValueError("Titre introuvable dans une ligne")
        artist = h.find_next_sibling("span")
        cols = row.find_all("li", recursive=False)
        rank_text = cols[0].get_text(" ", strip=True) if cols else ""
        m = re.match(r"\s*(\d+)", rank_text)
        stats = {}
        labels = {"LW": "LW", "PEAK": "PEAK", "WEEKS ON CHART": "WEEKS ON CHART"}
        for label in row.select("span.c-span"):
            name = clean(label.get_text(" ", strip=True)).upper()
            if name in labels and name not in stats:
                value = label.find_next_sibling()
                if value is not None:
                    stats[name] = number(clean(value.get_text(" ", strip=True)))
        cover = None
        img = row.select_one("img")
        if img:
            for attr in ("data-lazy-src", "data-src", "src"):
                u = img.get(attr, "")
                if u.startswith("https://") and "lazyload-fallback" not in u:
                    cover = u
                    break
        badge = clean(" ".join(c.get_text(" ", strip=True) for c in cols[:3])).upper()
        badge_compact = re.sub(r"[\s-]", "", badge)
        explicit = None
        if "REENTRY" in badge_compact:
            explicit = "reentry"
        elif re.search(r"\bNEW\b", badge):
            explicit = "new"
        e = {
            "rank": int(m.group(1)) if m else 0,
            "title": clean(h.get_text(" ", strip=True)),
            "artist": clean(artist.get_text(" ", strip=True)) if artist else "",
            "lastWeek": stats.get("LW"),
            "peak": stats.get("PEAK"),
            "weeks": stats.get("WEEKS ON CHART"),
            "billboardCover": cover,
        }
        e["movement"] = status_of(e, explicit)
        entries.append(e)
    if not any(e["weeks"] is not None for e in entries):
        raise ValueError("Statistiques du classement introuvables")
    return validate({
        "week": week,
        "source": {"name": "Billboard", "url": BILLBOARD, "fallback": False},
        "entries": entries,
    })


def from_mirror():
    d = json.loads(fetch(MIRROR))
    entries = []
    for x in d["data"]:
        e = {
            "rank": number(x.get("this_week")),
            "title": clean(x.get("song")),
            "artist": clean(x.get("artist")),
            "lastWeek": number(x.get("last_week")),
            "peak": number(x.get("peak_position")),
            "weeks": number(x.get("weeks_on_chart")),
            "billboardCover": None,
        }
        e["movement"] = status_of(e)
        entries.append(e)
    return validate({
        "week": d["date"],
        "source": {
            "name": "billboard-hot-100 (GitHub)",
            "url": "https://github.com/mhollingshead/billboard-hot-100",
            "fallback": True,
        },
        "entries": entries,
    })


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").lower()
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("&", " and ")
    s = re.sub("['’‘" + chr(96) + "]", "", s)
    return re.sub(r"[^\w]+", " ", s).strip()


def base_title(s):
    s = re.sub(r"\s*[\(\[](?:feat\.?|featuring|with|from|remaster(?:ed)?|.*remaster(?:ed)?.*|.*version|single version|radio edit)[^\)\]]*[\)\]]", "", s, flags=re.I)
    s = re.sub(r"\s+-\s+.*(?:remaster|version|edit|mono|stereo).*$", "", s, flags=re.I)
    return norm(s)


def primary_artist(s):
    return re.split(r"\s+(?:featuring|feat\.?|with|x)\s+|,|\s+&\s+|\s+duet\s+|\s+/\s+", s, maxsplit=1, flags=re.I)[0].strip() or s


def key(e):
    return e["title"] + " — " + e["artist"]


def match_score(e, r):
    title = r.get("trackName", "")
    artist = r.get("artistName", "")
    t1, t2 = norm(e["title"]), norm(title)
    b1, b2 = base_title(e["title"]), base_title(title)
    if t1 == t2:
        ts = 3
    elif b1 == b2:
        ts = 2
    else:
        ratio = SequenceMatcher(None, b1, b2).ratio()
        if ratio < 0.82:
            # Accept an Apple title with a parenthetical suffix only if the prefix matches.
            stripped = norm(re.sub(r"\s*[\(\[].*?[\)\]]", "", title))
            if stripped != t1 or not stripped:
                return 0
        ts = 1
    a1, a2 = norm(e["artist"]), norm(artist)
    p1 = norm(primary_artist(e["artist"]))
    parts = [norm(p) for p in re.split(r"\s+(?:featuring|feat\.?|with|x)\s+|,|\s+&\s+|\s+/\s+", e["artist"], flags=re.I) if p.strip()]
    matches_artist = bool(
        a1 == a2
        or (p1 and (" " + p1 + " ") in (" " + a2 + " "))
        or (a2 and (" " + a2 + " ") in (" " + a1 + " "))
    )
    if not matches_artist:
        matches_artist = any(len(p) >= 3 and (" " + p + " ") in (" " + a2 + " ") for p in parts)
    if not matches_artist:
        return 0
    bad = ("karaoke", "tribute", "instrumental", "lullaby", "cover version")
    hay = norm(title + " " + artist + " " + r.get("collectionName", ""))
    orig = norm(e["title"] + " " + e["artist"])
    if any(b in hay and b not in orig for b in bad):
        return 0
    score = ts * 10 + (5 if a1 == a2 else 0)
    if p1 and p1 in a2:
        score += 2
    return score


def apple_url(u):
    p = urlsplit(u)
    host = "music.apple.com" if p.netloc in ("itunes.apple.com", "music.apple.com") else p.netloc
    q = urlencode([(k, v) for k, v in parse_qsl(p.query) if k != "uo"])
    return urlunsplit(("https", host, p.path, q, ""))


last_request = 0.0


def itunes(term, country="fr"):
    global last_request
    url = "https://itunes.apple.com/search?" + urlencode({
        "term": term, "entity": "song", "country": country, "limit": 10
    })
    for attempt in range(3):
        wait = 3.2 - (time.monotonic() - last_request)
        if wait > 0:
            time.sleep(wait)
        last_request = time.monotonic()
        try:
            return json.loads(fetch(url, timeout=20)).get("results", [])
        except HTTPError as err:
            if err.code in (403, 429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(30 * (attempt + 1))
                continue
            raise
        except Exception:
            if attempt < 2:
                time.sleep(5)
                continue
            raise
    return []


def load(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def save_cache(cache):
    CACHE.write_text(dump(dict(sorted(cache.items()))))


def main():
    previous = load(DATA, {})
    cache = load(CACHE, {})
    chart = None
    for attempt in range(2):
        try:
            chart = parse_billboard(fetch(BILLBOARD))
            print("Billboard:", chart["week"], len(chart["entries"]), flush=True)
            break
        except Exception as err:
            print(f"Billboard indisponible (essai {attempt+1}): {err}", file=sys.stderr, flush=True)
            if attempt == 0:
                time.sleep(3)
    if chart is None:
        chart = from_mirror()
        print("Source de secours:", chart["week"], len(chart["entries"]), flush=True)

    now = datetime.now(timezone.utc)
    week = datetime.strptime(chart["week"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if previous.get("week") and chart["week"] < previous["week"]:
        raise RuntimeError(f"Classement plus ancien ({chart['week']}) que celui du site ({previous['week']})")
    if now - week > timedelta(days=21):
        raise RuntimeError(f"Classement trop ancien : {chart['week']}")

    previous_entries = {key(e): e for e in previous.get("entries", [])}
    started = time.monotonic()
    consecutive_errors = 0

    for e in chart["entries"]:
        k = key(e)
        cached = cache.get(k)
        need = cached is None
        if cached is not None and not cached.get("url"):
            checked = datetime.fromisoformat(cached.get("checked", "2000-01-01T00:00:00+00:00"))
            need = now - checked >= timedelta(days=2)
        if need and consecutive_errors < 3 and time.monotonic() - started < 20 * 60:
            term = f'{e["title"]} {primary_artist(e["artist"])}'
            try:
                results = itunes(term)
                best = max(results, key=lambda r: match_score(e, r), default=None)
                if best is None or match_score(e, best) == 0:
                    # Une chanson peut être absente de la boutique française.
                    results = itunes(term, country="us")
                    best = max(results, key=lambda r: match_score(e, r), default=None)
                if best is not None and match_score(e, best) > 0 and best.get("trackViewUrl"):
                    art = best.get("artworkUrl100")
                    cached = {
                        "url": apple_url(best["trackViewUrl"]),
                        "cover": art.replace("100x100bb", "300x300bb") if art else None,
                        "track": best.get("trackName"),
                        "artist": best.get("artistName"),
                        "checked": now.isoformat(timespec="seconds"),
                    }
                else:
                    cached = {"url": None, "cover": None, "checked": now.isoformat(timespec="seconds")}
                cache[k] = cached
                save_cache(cache)
                consecutive_errors = 0
                print(e["rank"], k, "=>", cached.get("track"), "/", cached.get("artist"), flush=True)
            except Exception as err:
                consecutive_errors += 1
                print(f"iTunes indisponible pour {k}: {err}", file=sys.stderr, flush=True)

        old = previous_entries.get(k, {})
        cached = cached or {}
        e["appleMusic"] = cached.get("url") or (
            "https://music.apple.com/fr/search?term=" + quote(f'{e["title"]} {e["artist"]}', safe="")
        )
        e["appleMatch"] = bool(cached.get("url"))
        e["cover"] = cached.get("cover") or e["billboardCover"] or old.get("cover")
        del e["billboardCover"]

    old_comparable = {k: v for k, v in previous.items() if k != "updatedAt"}
    if old_comparable == chart and previous.get("updatedAt"):
        print("Aucun changement du classement.")
        return
    chart["updatedAt"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    DATA.write_text(dump(chart))
    print("Données enregistrées :", DATA)


if __name__ == "__main__":
    main()
