"""AMFI NAV publication with MFAPI fallback. No inferred or manufactured NAVs."""
from __future__ import annotations
import datetime as dt
import json
import math
import re
import urllib.request
import os
from collections import Counter
from zoneinfo import ZoneInfo

AMFI_URL = os.getenv("AMFI_NAV_URL", "https://portal.amfiindia.com/spages/NAVAll.txt")
IST = ZoneInfo("Asia/Kolkata")
TIMEOUT = int(os.getenv("HTTP_TIMEOUT", "45"))
SOURCE_AMFI = "AMFI NAVAll.txt"
SOURCE_MIRROR = "MFAPI AMFI mirror"

def today():
    return dt.datetime.now(dt.timezone.utc).astimezone(IST).date()

def date_of(value):
    for pattern in ("%d-%m-%Y", "%d-%b-%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(str(value or "").strip(), pattern).date()
        except ValueError:
            pass
    return None

def valid_nav(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n > 0 else None
    except (ValueError, TypeError):
        return None

def code_of(row):
    return str(row.get("schemeCode") or row.get("scheme_code") or "").strip()

def isin_of(row):
    s = str(row.get("isinGrowth") or row.get("isin_growth") or "").strip().upper()
    return s if re.fullmatch(r"[A-Z0-9]{12}", s) else ""

def parse_official(text):
    """Both six-column and eight-column (Plan/Option) NAVAll formats."""
    rows = []
    kind = category = amc = ""
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip()
        if not line or line.lower().startswith("scheme code;"):
            continue
        match = re.match(r"^(open ended schemes|close ended schemes|closed ended schemes|interval fund schemes)\s*\((.*)\)\s*$", line, re.I)
        if match:
            kind, category, amc = match.group(1), match.group(2), ""
            continue
        a = [s.strip() for s in line.split(";")]
        if not a[0].isdigit():
            if ";" not in line and "mutual fund" in line.lower():
                amc = line
            continue
        if len(a) not in (6, 8):
            continue
        d, n = date_of(a[-1]), valid_nav(a[-2])
        if not d or d > today() or n is None:
            continue
        name = a[3]
        if len(a) == 8:
            for part in a[4:6]:
                if part and part.lower() not in name.lower():
                    name += " - " + part
        rows.append({"schemeCode":a[0], "isinGrowth":a[1], "schemeName":name,
                     "schemeType":kind, "schemeCategory":category, "fundHouse":amc,
                     "nav":n, "date":d.strftime("%d-%m-%Y"), "navSource":SOURCE_AMFI})
    if not rows:
        raise RuntimeError("AMFI response has no valid NAV rows")
    return rows

def official_rows():
    req = urllib.request.Request(AMFI_URL, headers={"User-Agent":"Rupevia-NAV/3.0", "Accept":"text/plain,*/*", "Cache-Control":"no-cache"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
        return parse_official(response.read().decode("utf-8-sig", errors="replace"))

def combine(official, mirror):
    """Keep newest verified observation by scheme; AMFI wins equal-date ties.
    Keep known scheme metadata from mirror; reject conflicting ISIN mapping.
    """
    result = {}
    for records, label in ((mirror, SOURCE_MIRROR), (official, SOURCE_AMFI)):
        for row in records:
            if not isinstance(row, dict):
                continue
            code, d, n = code_of(row), date_of(row.get("date")), valid_nav(row.get("nav"))
            if not code.isdigit() or not d or d > today() or n is None:
                continue
            old = result.get(code)
            if old:
                old_isin, new_isin = isin_of(old), isin_of(row)
                if old_isin and new_isin and old_isin != new_isin:
                    print("NAV source ISIN conflict; ignoring replacement", code)
                    continue
                old_date = date_of(old["date"])
                if d < old_date or (d == old_date and label != SOURCE_AMFI):
                    continue
            # Keep existing reliable metadata for known schemes.
            item = dict(row) if old is None else dict(old)
            item.update(schemeCode=code, nav=n, date=d.strftime("%d-%m-%Y"), navSource=label)
            result[code] = item
    if not result:
        raise RuntimeError("Neither source supplied valid NAVs")
    print("Merged NAV sources:", dict(Counter(r["navSource"] for r in result.values())))
    return list(result.values())

def load_latest(mirror_loader):
    official, mirror = [], []
    try:
        official = official_rows()
        print("Official AMFI rows:", len(official), "latest row:", max(date_of(r["date"]) for r in official))
    except Exception as exc:
        print("Official AMFI unavailable:", str(exc)[:200])
    try:
        mirror = mirror_loader()
        if not isinstance(mirror, list):
            raise RuntimeError("MFAPI latest is not a list")
        print("MFAPI rows:", len(mirror))
    except Exception as exc:
        mirror = []
        print("MFAPI latest unavailable:", str(exc)[:200])
    return combine(official, mirror)

def aligned_points(points, nav_date, nav):
    """Use history only up to the valuation date and append actual published NAV."""
    cutoff = date_of(nav_date)
    n = valid_nav(nav)
    if not cutoff or cutoff > today() or n is None:
        raise ValueError("Invalid valuation point")
    valid = {d:float(v) for d,v in points if d <= cutoff and valid_nav(v) is not None}
    valid[cutoff] = n
    return sorted(valid.items())

def guard_existing(old, new):
    """Reject per-scheme or whole dataset regression rather than corrupting returns."""
    old_date, new_date = date_of(old.get("sourceAsOf")), date_of(new.get("sourceAsOf"))
    if old_date and old_date <= today() and (not new_date or new_date < old_date):
        raise RuntimeError("NAV dataset downgrade")
    def rows(doc):
        return doc.get("funds") or [f for b in (doc.get("categories") or {}).values() for f in b.get("funds", [])]
    previous = {code_of(f):date_of(f.get("navDate")) for f in rows(old)}
    for f in rows(new):
        before, after = previous.get(code_of(f)), date_of(f.get("navDate"))
        if before and before <= today() and (not after or after < before):
            raise RuntimeError("NAV date downgrade for scheme " + code_of(f))
