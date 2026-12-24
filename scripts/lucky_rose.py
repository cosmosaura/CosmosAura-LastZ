#!/usr/bin/env python3
"""CosmosAura Lucky Rose agent.

Runs from GitHub Actions every Monday after the Last Z weekly reset.
Fetches this week's Lucky Rose number, checks that it belongs to the new
week, and writes it to lucky-rose/data.json (which the page reads).

Environment variables:
  MANUAL_NUMBER   1-10: skip fetching and publish this number for the current week
  FORCE           "true": re-fetch even if this week is already published
  RESET_UTC_HOUR  hour (UTC) of the Monday reset, default 2 (= 00:00 Last Z server time)
"""
import html
import json
import os
import re
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "lucky-rose" / "data.json"
CALENDAR = ROOT / "lucky-rose" / "calendar.json"
# Checked in order; the first one that has this week's number wins.
SOURCES = [
    "https://lastz.gg/guides/lucky-rose",            # reports in-game verification
    "https://lastzplanner.com/en/lucky-rose/",
    "https://ztools.co.uk/tools/lucky-rose/",
    "https://www.ldshop.gg/blog/last-z/lucky-rose.html",
]
# words that must appear next to the number, so a stray digit is never taken
KEYWORDS = {1: "construction", 2: "load", 3: "gathering", 4: "assist|help", 5: "research",
            6: "assist|help", 7: "attack|atk", 8: "construction", 9: "research", 10: "attack|atk"}
BUFFS = {
    1: ("+20% Construction Speed", "2 hours"),
    2: ("+15% Troop Load", "24 hours"),
    3: ("+30% Gathering Speed", "24 hours"),
    4: ("Allied Assist +120s", "24 hours"),
    5: ("+20% Research Speed", "2 hours"),
    6: ("Allied Assist +120s", "24 hours"),
    7: ("+10% Troop ATK", "2 hours"),
    8: ("+20% Construction Speed", "2 hours"),
    9: ("+20% Research Speed", "2 hours"),
    10: ("+10% Troop ATK", "2 hours"),
}
MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], 1)}

RESET_HOUR = int(os.environ.get("RESET_UTC_HOUR", "2"))


def log(msg):
    print(msg, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(msg + "\n\n")


def current_week_start(now):
    """Date of the Monday whose reset most recently passed."""
    monday = (now - timedelta(days=now.weekday())).replace(
        hour=RESET_HOUR, minute=0, second=0, microsecond=0)
    if now < monday:
        monday -= timedelta(days=7)
    return monday.date()


def page_text(raw):
    raw = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", raw)
    title = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    alts = " ".join(re.findall(r'(?i)alt="([^"]*)"', raw))
    text = re.sub(r"(?s)<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text)
    return (html.unescape(title.group(1)).strip() if title else ""), text, alts


def parse_range(s, year_hint):
    """'December 7 to December 13' / 'Dec 29 to Jan 4' -> (start_date, end_date)."""
    def month(name):
        name = (name or "").lower()
        if len(name) < 3:
            return None
        for full, i in MONTHS.items():
            if full.startswith(name):
                return i
        return None
    for m in re.finditer(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})\s*(?:to|-|–|—)\s*(?:([A-Za-z]{3,9})\.?\s+)?(\d{1,2})\b", s):
        m1 = month(m.group(1))
        m2 = month(m.group(3)) if m.group(3) else m1
        if m1 and m2:
            break
    else:
        return None
    d1, d2 = int(m.group(2)), int(m.group(4))
    # pick the year that puts the start closest to the hint
    best = None
    for y in (year_hint.year - 1, year_hint.year, year_hint.year + 1):
        try:
            start = datetime(y, m1, d1).date()
        except ValueError:
            continue
        if best is None or abs((start - year_hint).days) < abs((best - year_hint).days):
            best = start
    end_year = best.year + (1 if m2 < m1 else 0)
    return best, datetime(end_year, m2, d2).date()


def parse_number(text):
    found = []
    m = re.search(r"WEEKLY LUCKY ROSE NUMBER(.{0,300})", text, re.I)
    if m:
        n = re.search(r"\b(10|[1-9])\b", m.group(1))
        if n:
            found.append(int(n.group(1)))
    m = re.search(r"Send exactly (10|[1-9]) Yellow Roses?", text, re.I)
    if m:
        found.append(int(m.group(1)))
    m = re.search(r"lucky rose number (?:this week )?is (10|[1-9])\b", text, re.I)
    if m:
        found.append(int(m.group(1)))
    if not found:
        return None, "number not found on page"
    if len(set(found)) > 1:
        return None, f"page disagrees with itself: {found}"
    return found[0], None


def date_patterns(d):
    mon, full = d.strftime("%b"), d.strftime("%B")
    day = str(d.day)
    return [d.isoformat(), rf"{day}(?:st|nd|rd|th)? (?:{full}|{mon})\.?(?: {d.year})?",
            rf"(?:{full}|{mon})\.? {day}(?:st|nd|rd|th)?(?:,? {d.year})?"]


def parse_dated(text, week_start):
    """Find 'this week's date … N … <matching buff>' anywhere on the page."""
    found = set()
    for dp in date_patterns(week_start):
        for m in re.finditer(rf"(?i)\b(?:{dp})\b[\s|·:\-–]*(?:lucky\s*(?:#|number)?\s*)?#?(10|[1-9])\b(.{{0,90}})", text):
            n = int(m.group(1))
            if re.search(KEYWORDS[n], m.group(2), re.I):
                found.add(n)
    if len(found) == 1:
        return found.pop(), None
    if found:
        return None, f"several numbers next to this week's date: {sorted(found)}"
    return None, f"no entry for the week of {week_start:%b %d} yet"


def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
        "Cache-Control": "no-cache",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def try_sources(week_start):
    problems, hits = [], []
    for url in SOURCES:
        try:
            raw = fetch(url)
        except Exception as e:  # network / blocked
            problems.append(f"{url}: fetch failed ({e})")
            continue
        title, text, _ = page_text(raw)
        number, err = parse_dated(title + " " + text, week_start)
        if number is None and "ldshop" in url:
            # ldshop writes the range in the title and the number under a label
            n2, err2 = parse_number(text)
            rng = parse_range(title, week_start)
            if n2 and rng and abs((rng[0] - week_start).days) <= 1:
                number, err = n2, None
            elif n2 and rng:
                err = f"still shows the week of {rng[0]:%b %d} (number {n2})"
        if number is None:
            problems.append(f"{url}: {err}")
            continue
        log(f"🔎 {url.split('/')[2]} says {number}")
        hits.append((url, number))
        if len(hits) >= 2:
            break  # two sources is enough to cross-check
    if not hits:
        return None, problems
    nums = {n for _, n in hits}
    if len(nums) > 1:
        problems.append(f"sources disagree {hits}; using {hits[0][1]} from {hits[0][0].split('/')[2]}")
    url, number = hits[0]
    return {"number": number, "source": url.split("/")[2].replace("www.", ""),
            "source_url": url}, problems


def calendar_number(week_start):
    try:
        weeks = json.loads(CALENDAR.read_text(encoding="utf-8"))["weeks"]
    except Exception:
        return None
    for w in weeks:
        if w["week_start"] == week_start.isoformat():
            return int(w["number"])
    return None


def load():
    if DATA.exists():
        return json.loads(DATA.read_text(encoding="utf-8"))
    return {"current": None, "history": []}


def save(data, entry):
    hist = [h for h in data.get("history", []) if h["week_start"] != entry["week_start"]]
    hist.append(entry)
    hist.sort(key=lambda h: h["week_start"], reverse=True)
    data["history"] = hist[:52]
    data["current"] = hist[0]
    data["reset_utc_hour"] = RESET_HOUR
    DATA.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    now = datetime.now(timezone.utc)
    week_start = current_week_start(now)
    data = load()
    cur = data.get("current") or {}
    manual = (os.environ.get("MANUAL_NUMBER") or "").strip()
    force = os.environ.get("FORCE", "").lower() == "true"

    if manual:
        if not manual.isdigit() or not 1 <= int(manual) <= 10:
            log(f"❌ Manual number must be 1-10, got '{manual}'")
            return 1
        result = {"number": int(manual), "source": "manual", "source_url": None}
    else:
        if cur.get("week_start") == week_start.isoformat() and cur.get("source") != "calendar" and not force:
            log(f"✅ Week of {week_start} already published: {cur['number']}. Nothing to do.")
            return 0
        result, problems = try_sources(week_start)
        cal = calendar_number(week_start)
        if result and cal and cal != result["number"]:
            problems.append(f"trackers say {result['number']} but the rose calendar says {cal}; using the trackers")
        if not result and cal:
            log(f"📅 Trackers not updated yet; using the rose calendar: {cal}")
            result = {"number": cal, "source": "calendar", "source_url": None}
            if cur.get("week_start") == week_start.isoformat():
                log("✅ Already published from the calendar; will upgrade once a tracker confirms.")
                return 0
        for p in problems:
            log(f"⚠️ {p}")
        if not result:
            # Fail loudly (GitHub emails the owner) only once Tuesday evening passes
            hours_in = (now - datetime.combine(week_start, datetime.min.time(), timezone.utc)
                        - timedelta(hours=RESET_HOUR)).total_seconds() / 3600
            if hours_in >= 42:
                log("❌ Still no number for this week. Set it by hand: Actions → "
                    "Lucky Rose weekly update → Run workflow → enter the number.")
                return 1
            log("⏳ Not published yet, will try again next hour.")
            return 0

    n = result["number"]
    buff, dur = BUFFS[n]
    entry = {
        "week_start": week_start.isoformat(),
        "week_end": (week_start + timedelta(days=6)).isoformat(),
        "number": n,
        "buff": buff,
        "duration": dur,
        "source": result["source"],
        "source_url": result["source_url"],
        "updated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    save(data, entry)
    log(f"🌹 Lucky Rose for week of {week_start}: **{n}** — {buff} ({dur}) [source: {result['source']}]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
