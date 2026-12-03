#!/usr/bin/env python3
"""Daily iPhone battery report built on the Mac from the iPhone's Analytics files.

Does what the "Battery Report" shortcut does, without the iPhone or the shortcut:
1. Gets new daily Analytics files: copies them off the iPhone with scripts/iphone_pull.py
   (pymobiledevice3: USB, or Wi-Fi when the iPhone is on the Mac's network) and picks up any saved
   to ~/Downloads. The iPhone keeps ~a week of daily files, so missed days are filled in later.
2. Reads the battery record from each one and adds a row to ~/Documents/Health_Logs/iphone-battery.csv
   (one row per day; a cycle-count drop or a new manufacture week = a new battery).
3. Keeps the battery serial numbers (read live from the iPhone at each copy; not in the Analytics
   files) in ~/Documents/Health_Logs/iphone-battery-serials.json.
4. Writes the dashboard ~/Documents/Health_Logs/iphone-battery.html (overview, trend, history),
   which the phone opens through scripts/job_viewer.py over Tailscale.

  iphone_battery.py              pull + import + rebuild the dashboard (what launchd runs)
  iphone_battery.py --no-pull    import from the archive and ~/Downloads only
  iphone_battery.py show [N]     print the last N rows (default 10)

Exit 75 if the iPhone was paired but unreachable and there's no file for today yet (the evening
retry then runs; see run_job.py --every-days 1). Not paired yet = not an error.
Run daily 08:30 + 21:00 by launchd: ~/Library/LaunchAgents/com.example.iphone-battery.plist
Standard library only.
"""
import csv
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HOME = Path.home()
LOGS = HOME / "Documents" / "Health_Logs"
CSV_PATH = LOGS / "iphone-battery.csv"
HTML_PATH = LOGS / "iphone-battery.html"
ARCHIVE = LOGS / "iphone-analytics"          # raw daily files (kept KEEP_DAYS days)
DOWNLOADS = HOME / "Downloads"
APP_DIR = HOME / "Library" / "Application Support" / "iphone-battery"
VENV_PY = APP_DIR / "venv" / "bin" / "python3"
PULL = Path(__file__).resolve().parent / "iphone_pull.py"
KEEP_DAYS = 120
KEEP_ON_PHONE = 7    # days of daily files the iPhone keeps (seen 2026-12-01: today + /Retired back 6 days)
STATE = APP_DIR / "state.json"   # last successful copy from the phone
LIVE = APP_DIR / "battery-live.json"         # serial iphone_pull.py read at the last copy
SERIALS = LOGS / "iphone-battery-serials.json"  # {serial: {first_seen, last_seen, source}}

MODEL = "iPhone 13 Pro"
STORAGE_GB = 256
DESIGN_MAH = 3095      # Apple design capacity for the iPhone 13 Pro
APPLE_80_AT = 500      # Apple: iPhone 13 keeps 80% capacity at 500 full cycles

DAILY = re.compile(r"^Analytics-\d{4}-\d{2}-\d{2}-\d{6}(\.\d+)?\.ips\.ca\.synced$")
BLOCK = re.compile(r'\{"BatteryPackID":(\d+),[^{}]*"last_value_CycleCount"[^{}]*\}')

FIELDS = ["date", "file", "ios", "battery_no", "cycles", "health_pct", "ios_health_pct",
          "nominal_mah", "ncc_max_mah", "ncc_min_mah", "raw_max_mah", "max_fcc_mah", "min_fcc_mah",
          "design_mah", "avg_temp_c", "max_temp_c", "min_temp_c", "daily_min_soc", "daily_max_soc",
          "operating_hours", "week_mfd", "unexpected_shutdowns", "chem_id"]


# ---------------------------------------------------------------- parsing

def temp_c(v):
    """Max temperature comes in tenths (474 = 47.4 °C), average/min in whole degrees."""
    if v is None:
        return ""
    return round(v / 10, 1) if abs(v) >= 100 else v


def parse(path):
    """One CSV row from a daily Analytics file, or None if it has no battery record."""
    text = path.read_text(encoding="utf-8", errors="replace")
    first = text.split("\n", 1)[0]
    try:
        head = json.loads(first)
    except json.JSONDecodeError:
        return None
    # A file can hold more than one battery record (2026-12-02, the day after the battery swap: a full
    # one, then one with CycleCount null and capacity 0). Use the fullest; pack 0 before 255 on a tie.
    blocks = []
    for m in BLOCK.finditer(text):
        try:
            blocks.append((int(m.group(1)), json.loads(m.group(0))))
        except json.JSONDecodeError:
            pass
    if not blocks:
        return None
    filled = lambda pb: (pb[1].get("last_value_CycleCount") is not None,
                         bool(pb[1].get("last_value_NominalChargeCapacity")),
                         sum(v is not None for v in pb[1].values()), pb[0] == 0)
    b = max(blocks, key=filled)[1]
    g = lambda k: b.get("last_value_" + k)
    nominal = g("NominalChargeCapacity")
    ios = re.search(r"OS ([\d.]+)", head.get("os_version", ""))
    return {
        "date": head.get("timestamp", "")[:10], "file": path.name, "ios": ios.group(1) if ios else "",
        "battery_no": "", "cycles": g("CycleCount"),
        "health_pct": round(nominal / DESIGN_MAH * 100, 2) if nominal else "",
        "ios_health_pct": g("MaximumCapacityPercent"), "nominal_mah": nominal,
        "ncc_max_mah": g("NCCMax"), "ncc_min_mah": g("NCCMin"), "raw_max_mah": g("AppleRawMaxCapacity"),
        "max_fcc_mah": g("MaximumFCC"), "min_fcc_mah": g("MinimumFCC"), "design_mah": DESIGN_MAH,
        "avg_temp_c": temp_c(g("AverageTemperature")), "max_temp_c": temp_c(g("MaximumTemperature")),
        "min_temp_c": temp_c(g("MinimumTemperature")), "daily_min_soc": g("DailyMinSoc"),
        "daily_max_soc": g("DailyMaxSoc"), "operating_hours": g("TotalOperatingTime"),
        "week_mfd": g("WeekMfd"), "unexpected_shutdowns": g("LifetimeUPOCount"), "chem_id": g("ChemID"),
    }


def read_rows():
    try:
        with CSV_PATH.open(newline="") as f:
            return list(csv.DictReader(f))
    except OSError:
        return []


def write_rows(rows):
    tmp = CSV_PATH.with_suffix(".tmp")
    with tmp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(CSV_PATH)


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def number_batteries(rows):
    """A new battery = cycle count drops, or the manufacture week changes.

    Compares with the last day that had each value, so an empty day in between can't hide a swap."""
    n, pc, pw = 1, None, ""
    for r in rows:
        c, w = num(r["cycles"]), str(r["week_mfd"] or "")
        if (c is not None and pc is not None and c < pc - 5) or (w and pw and w != pw):
            n += 1
        r["battery_no"] = n
        pc = c if c is not None else pc
        pw = w or pw
    return rows


# ---------------------------------------------------------------- import

def pull():
    """Copy new files off the iPhone. Returns (exit code, message)."""
    if not VENV_PY.exists():
        return 3, "pymobiledevice3 not installed (see iphone_pull.py --help)"
    try:
        r = subprocess.run([str(VENV_PY), str(PULL), "pull", str(ARCHIVE)],
                           capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        return 4, "copying from the iPhone timed out"
    out = (r.stdout + r.stderr).strip()
    if out:
        print(out)
    return r.returncode, out.splitlines()[0] if out else ""


def import_files():
    """Copy daily files from ~/Downloads into the archive, then parse any not yet in the CSV."""
    ARCHIVE.mkdir(parents=True, exist_ok=True)
    for p in DOWNLOADS.glob("Analytics-*.ips.ca.synced"):
        if DAILY.match(p.name) and not (ARCHIVE / p.name).exists():
            shutil.copy2(p, ARCHIVE / p.name)
    rows = read_rows()
    known = {r["file"] for r in rows if num(r["cycles"]) is not None}   # empty rows are read again
    by_date = {r["date"]: r for r in rows}
    added = []
    for p in sorted(ARCHIVE.iterdir()):
        if DAILY.match(p.name) and p.name not in known:
            row = parse(p)
            if row and row["date"]:
                old = by_date.get(row["date"])
                if not old or old["file"] < row["file"] or (old["file"] == row["file"] and row["cycles"] is not None):
                    by_date[row["date"]] = row
                    added.append(row["date"])
    rows = number_batteries(sorted(by_date.values(), key=lambda r: r["date"]))
    write_rows(rows)
    cutoff = dt.date.today() - dt.timedelta(days=KEEP_DAYS)
    for p in ARCHIVE.iterdir():
        m = re.match(r"Analytics-(\d{4}-\d{2}-\d{2})", p.name)
        if m and dt.date.fromisoformat(m.group(1)) < cutoff:
            p.unlink()
    return rows, sorted(set(added))


def load_state():
    try:
        return json.loads(STATE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state):
    APP_DIR.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2))


def load_serials():
    try:
        return json.loads(SERIALS.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def record_serial():
    """Add the serial iphone_pull.py just read to the list (first and last day it was seen)."""
    try:
        live = json.loads(LIVE.read_text())
    except (OSError, json.JSONDecodeError):
        return
    serial, day = live.get("serial"), (live.get("read_at") or "")[:10]
    if not serial or not day:
        return
    serials = load_serials()
    e = serials.setdefault(serial, {"first_seen": day, "last_seen": day, "source": "iPhone IORegistry"})
    e["first_seen"], e["last_seen"] = min(e["first_seen"], day), max(e["last_seen"], day)
    SERIALS.write_text(json.dumps(serials, indent=2) + "\n")


def batteries(rows):
    """One entry per battery: its rows, install date, and serial.

    Install date: the day of the last old-battery report when the next report already shows the new
    one (each daily report covers the day before it); else the two report dates it falls between.
    A serial belongs to the battery that was in the phone on the last day it was seen."""
    out = []
    for r in rows:
        if not out or out[-1]["no"] != r["battery_no"]:
            out.append({"no": r["battery_no"], "rows": [], "serial": None, "installed": None, "between": None})
        out[-1]["rows"].append(r)
    for prev, b in zip(out, out[1:]):
        last_old, first_new = d(prev["rows"][-1]["date"]), d(b["rows"][0]["date"])
        if (first_new - last_old).days <= 1:
            b["installed"] = last_old
        else:
            b["between"] = (last_old, first_new)
    for serial, e in sorted(load_serials().items(), key=lambda kv: kv[1]["last_seen"]):
        seen = d(e["last_seen"])
        match = [b for b in out if d(b["rows"][0]["date"]) - dt.timedelta(days=1) <= seen] or out[:1]
        match[-1]["serial"] = serial
    return out


def installed_text(b):
    if b["installed"]:
        return f"{b['installed']:%b %-d, %Y}"
    if b["between"]:
        a, z = b["between"]
        return f"{a:%b %-d} – {z:%b %-d, %Y}"
    return ""


def first_power_on(batt_rows):
    """Report time minus the battery's powered hours (TotalOperatingTime): the day it was first powered,
    about its production date. coconutBattery calculates its iPhone battery date the same way.

    The hour count is only updated every day or two, so a stale count gives a date that's too late;
    the earliest result over the battery's reports is the closest (±1 day)."""
    out = []
    for r in batt_rows:
        h = num(r["operating_hours"])
        m = re.match(r"Analytics-(\d{4}-\d{2}-\d{2}-\d{6})", r["file"])
        if h and m:
            out.append(dt.datetime.strptime(m.group(1), "%Y-%m-%d-%H%M%S") - dt.timedelta(hours=h))
    return min(out).date() if out else None


def production_row(batt_rows):
    """Production date row: first power-on, checked against the pack's own date code (WeekMfd)."""
    last = batt_rows[-1]
    made = first_power_on(batt_rows)
    code = production(last["week_mfd"], d(last["date"]))
    if not made:
        return row("cal", "Production date", code.strftime("%B %Y") if code else "Unavailable",
                   f"from the pack's date code {last['week_mfd']}" if code else ""), code
    sub = f"first power-on, from its {num(last['operating_hours']):,.0f} powered hours"
    if code and abs((code - made).days) <= 45:
        sub += f"; date code {last['week_mfd']} agrees"
    elif code:
        sub += f"; its date code says {code:%B %Y} (wrong)"
    return row("cal", "Production date", f"{made:%b %-d, %Y}", sub), made


def old_battery_card(b, nxt):
    """Card for a replaced battery: serial, production, install and removal dates, last reading."""
    last = b["rows"][-1]
    prod_row, prod = production_row(b["rows"])
    removed = installed_text(nxt)
    life = f"{(d(last['date']) - prod).days / 365.25:.1f} years after production" if prod else ""
    inst = installed_text(b)
    return card(
        row("batt", "Serial", b["serial"] or "Unavailable", "", "" if b["serial"] else "na"),
        prod_row,
        row("cal", "Installed", inst or f"Before {d(b['rows'][0]['date']):%b %-d, %Y}",
            "" if inst else "date unknown; tracking started then"),
        row("cal", "Replaced", removed or "Unavailable", life),
        row("heart", "Last reading", f"{fmt(last['health_pct'], ' %', 2)} · {fmt(last['cycles'])} cycles",
            f"{d(last['date']):%b %-d, %Y} · iOS showed {fmt(last['ios_health_pct'], '%')}"),
        title=f'{icon("bolt")} Battery {html.escape(str(b["no"]))} (replaced)')


# ---------------------------------------------------------------- stats

def d(s):
    return dt.date.fromisoformat(s)


def production(week_mfd, ref):
    """WeekMfd 148 = year ending in 1, ISO week 48 → the most recent such year up to the file date."""
    s = str(week_mfd or "")
    if not s.isdigit() or len(s) < 2:
        return None
    digit, week = int(s[0]), int(s[1:])
    year = next(y for y in range(ref.year, ref.year - 10, -1) if y % 10 == digit)
    try:
        return dt.date.fromisocalendar(year, max(1, min(week, 52)), 4)
    except ValueError:
        return None


def rate(rows, days=None):
    """Cycles per day across rows (optionally only the last `days` days). None if < 7 days of data."""
    if days and rows:
        end = d(rows[-1]["date"])
        rows = [r for r in rows if d(r["date"]) >= end - dt.timedelta(days=days)]
    if len(rows) < 2:
        return None
    span = (d(rows[-1]["date"]) - d(rows[0]["date"])).days
    c0, c1 = num(rows[0]["cycles"]), num(rows[-1]["cycles"])
    if span < 7 or c0 is None or c1 is None:
        return None
    return (c1 - c0) / span


def health_forecast(rows):
    """Date health reaches 80% from a straight-line fit of the last 90 days (needs ≥ 30 days)."""
    end = d(rows[-1]["date"])
    pts = [((d(r["date"]) - end).days, num(r["health_pct"])) for r in rows
           if d(r["date"]) >= end - dt.timedelta(days=90) and num(r["health_pct"]) is not None]
    if len(pts) < 2 or pts[-1][0] - pts[0][0] < 30:
        return None, f"needs 30 days of data ({max(0, pts[-1][0] - pts[0][0]) if pts else 0} so far)"
    n = len(pts)
    mx, my = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
    slope = sum((x - mx) * (y - my) for x, y in pts) / (sum((x - mx) ** 2 for x, _ in pts) or 1)
    now = pts[-1][1]
    if now <= 80:
        return None, "already below 80%"
    if slope >= 0:
        return None, "not dropping yet"
    return end + dt.timedelta(days=round((80 - now) / slope)), f"{slope * 30:+.2f}% per month"


# ---------------------------------------------------------------- dashboard

ICON = {  # 24px stroke icons
    "phone": '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 5h2"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    "cal": '<rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 9.5h17M8 3v4M16 3v4"/>',
    "chip": '<path d="M12 3l2.2 1.6 2.7-.2.9 2.6 2.3 1.4-.6 2.6 1 2.5-2 1.8-.4 2.7-2.7.4L13.6 21 12 20l-2.4 1-1.8-2-2.7-.4-.4-2.7-2-1.8 1-2.5-.6-2.6L5.4 7.6l.9-2.6 2.7.2z"/>',
    "heart": '<path d="M12 20s-7.5-4.6-7.5-10.1A4.3 4.3 0 0 1 12 7.2a4.3 4.3 0 0 1 7.5 2.7C19.5 15.4 12 20 12 20z"/>',
    "cycle": '<path d="M20 12a8 8 0 0 1-13.7 5.6M4 12a8 8 0 0 1 13.7-5.6"/><path d="M18 3v4h-4M6 21v-4h4"/>',
    "batt": '<rect x="7" y="3.5" width="10" height="18" rx="2.5"/><path d="M10 2h4"/>',
    "bars": '<path d="M5 20v-6M10 20V8M15 20v-9M20 20V4"/>',
    "therm": '<path d="M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0z"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "bolt": '<path d="M13 2 5 13h6l-1 9 8-11h-6z"/>',
    "warn": '<path d="M12 3 2 20h20zM12 9v5M12 17h.01"/>',
    "list": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "back": '<path d="M15 5l-7 7 7 7"/>',
}


def icon(name):
    return (f'<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICON[name]}</svg>')


def row(ic, label, value, sub="", cls=""):
    e = html.escape
    sub = f'<div class="sub">{e(sub)}</div>' if sub else ""
    return (f'<div class="row">{icon(ic)}<div class="lab"><div>{e(label)}</div>{sub}</div>'
            f'<div class="val {cls}">{e(value)}</div></div>')


def card(*rows_, title=""):
    t = f'<div class="ctitle">{title}</div>' if title else ""
    return f'<section class="card">{t}{"".join(rows_)}</section>'


def fmt(v, unit="", nd=0):
    x = num(v)
    if x is None:
        return "Unavailable"
    return f"{x:,.{nd}f}{unit}"


def plain(v):
    """Whole number without thousands separators (fits the narrow History columns)."""
    x = num(v)
    return "–" if x is None else f"{x:.0f}"


def health_cls(p):
    p = num(p)
    return "" if p is None else "good" if p >= 85 else "warn" if p >= 80 else "bad"


def trend_html(rows):
    """Monthly bars (last reading of each month, up to 12), tap one to see its cycle count.

    Works like the Battery Report shortcut: the selected bar turns blue, its month label too, and a
    callout above shows that month's last cycle count and the change from the month before."""
    months = {}
    for r in rows:
        months[r["date"][:7]] = r
    ms = list(months.items())[-12:]
    if not ms:
        return ""
    vals = [num(r["health_pct"]) or 0 for _, r in ms]
    # Zoomed to the data, like the shortcut. Not capped at 100: a new battery reads ~105-110 %.
    lo, hi = max(0, min(vals) - 8), max(vals) + 4
    step = 5 if hi - lo <= 30 else 10
    w, h, top, bot = 340, 200, 52, 24
    slot = w / len(ms)
    bw = min(32, slot * 0.46)
    ys = lambda v: top + (hi - v) / (hi - lo) * (h - top - bot)
    out = [f'<svg viewBox="0 0 {w} {h}" class="chart" role="img" aria-label="Battery health by month">'
           '<defs><linearGradient id="gb" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#3db8ff"/>'
           '<stop offset="1" stop-color="#1767d8"/></linearGradient><linearGradient id="gg" x1="0" y1="0" x2="0" y2="1">'
           '<stop offset="0" stop-color="#a5a1a6"/><stop offset="1" stop-color="#57545a"/></linearGradient></defs>']
    for gv in range(int(lo // step + 1) * step, int(hi) + 1, step):
        if lo < gv <= hi:
            y = ys(gv)
            out.append(f'<line x1="0" x2="{w}" y1="{y:.1f}" y2="{y:.1f}" class="grid"/>'
                       f'<text x="{w}" y="{y - 3:.1f}" class="gl">{gv}%</text>')
    out.append(f'<line id="tl" class="tl" x1="0" x2="0" y1="{top - 14}" y2="{top}"/>'
               '<text id="tc" class="tc" x="0" y="20"></text><text id="td" class="td" x="0" y="32"></text>')
    data, prev = [], None
    for i, (m, r) in enumerate(ms):
        v = num(r["health_pct"]) or 0
        cx = i * slot + slot / 2
        y = ys(v)
        c = num(r["cycles"])
        if prev is None or c is None or num(prev["cycles"]) is None:
            delta = ""
        elif prev["battery_no"] != r["battery_no"]:
            delta = "new battery"
        else:
            delta = f"{c - num(prev['cycles']):+,.0f} vs previous month"
        prev = r
        data.append({"x": round(cx, 1), "y": round(y, 1), "c": f"{c:,.0f} Cycles" if c is not None else "Unavailable", "d": delta})
        out.append(f'<g class="b" data-i="{i}"><rect x="{i * slot:.1f}" y="0" width="{slot:.1f}" height="{h}" fill="transparent"/>'
                   f'<rect x="{cx - bw / 2:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h - bot - y:.1f}" rx="6" class="bar"/>'
                   f'<text x="{cx:.1f}" y="{y - 6:.1f}" class="bv">{v:.2f}</text>'
                   f'<text x="{cx:.1f}" y="{h - 6}" class="bm">{dt.date.fromisoformat(m + "-01"):%b}</text></g>')
    out.append("</svg>")
    script = """<script>(function(){var D=%s,s=document.querySelector('.chart'),W=%d,T=%d;
function pick(i){var p=D[i];s.querySelectorAll('.b').forEach(function(g){g.classList.toggle('sel',+g.dataset.i===i)});
var c=document.getElementById('tc'),d=document.getElementById('td'),l=document.getElementById('tl');
c.textContent=p.c;d.textContent=p.d;l.setAttribute('x1',p.x);l.setAttribute('x2',p.x);l.setAttribute('y2',p.y-16);
[c,d].forEach(function(t){t.setAttribute('x',p.x);t.setAttribute('text-anchor','middle');var b=t.getBBox();
if(b.x<0){t.setAttribute('text-anchor','start');t.setAttribute('x',Math.max(0,p.x-14))}
else if(b.x+b.width>W){t.setAttribute('text-anchor','end');t.setAttribute('x',Math.min(W,p.x+14))}});}
s.querySelectorAll('.b').forEach(function(g){g.addEventListener('click',function(){pick(+g.dataset.i)})});
pick(D.length-1);})();</script>""" % (json.dumps(data), w, top)
    return "".join(out) + script


def history_html(rows):
    """Daily rows grouped by month (newest first); months older than 31 days fold to their last reading."""
    e = html.escape
    cells = lambda r: "".join(f"<span>{e(str(v))}</span>" for v in (
        d(r["date"]).strftime("%m/%d"), plain(r["cycles"]), plain(r["raw_max_mah"]), plain(r["nominal_mah"]),
        fmt(r["health_pct"], "%", 2), r["ios"], fmt(r["daily_min_soc"], "%"), fmt(r["daily_max_soc"], "%")))
    cutoff = d(rows[-1]["date"]) - dt.timedelta(days=31)
    out, group, month, batt, prev_date = [], [], None, None, None

    def close():
        if not group:
            return
        recent = [r for r in group if d(r["date"]) > cutoff]
        if len(recent) == len(group):
            inner = "".join(f"<div class='hrow'>{cells(r)}</div>" for r in group)
        else:
            inner = (f"<details><summary class='hrow'>{cells(group[0])}</summary>"
                     + "".join(f"<div class='hrow'>{cells(r)}</div>" for r in group[1:]) + "</details>")
        out.append(f"<section class='hcard'>{inner}</section>")
        group.clear()

    for r in reversed(rows):
        if prev_date and (gap := (prev_date - d(r["date"])).days - 1) > 0:
            close()
            out.append(f'<div class="gap">No data for {gap} day{"s" if gap > 1 else ""} '
                       f'(not copied before the iPhone deleted them)</div>')
        prev_date = d(r["date"])
        if batt is not None and r["battery_no"] != batt:
            close()
            out.append(f'<div class="swap">{icon("bolt")} Battery {e(str(batt))} fitted (cycle count reset)</div>')
        batt = r["battery_no"]
        m = d(r["date"]).strftime("%B %Y")
        if m != month:
            close()
            out.append(f'<h3 class="mon">{m}</h3>')
            month = m
        group.append(r)
    close()
    head = "".join(f"<span>{h}</span>" for h in ("Date", "Cycle<br>Count", "Raw<br>Cap.", "Nom.<br>Cap.",
                                                  "Nom.<br>Health", "iOS", "Min<br>SoC", "Max<br>SoC"))
    note = ("<div class='note'>Months older than 31 days show their last reading; tap one to see every day.</div>"
            if d(rows[0]["date"]) <= cutoff else "")
    return f'<div class="hrow hhead">{head}</div>{"".join(out)}{note}'


CSS = """
:root{color-scheme:dark;--card:rgba(30,30,32,.8);--line:rgba(255,255,255,.08);--sub:#98989f;--blue:#2f8cf6;
--good:#34c759;--warn:#ff9f0a;--bad:#ff453a}
*{box-sizing:border-box}html{background:#000}
body{margin:0;color:#f5f5f7;font:15px/1.3 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;
-webkit-text-size-adjust:100%}
body:before{content:"";position:fixed;inset:0;z-index:-1;background:
radial-gradient(60% 40% at 85% 10%,rgba(90,70,60,.45),transparent 70%),
radial-gradient(55% 45% at 10% 60%,rgba(60,60,75,.4),transparent 70%),#050505}
main{max-width:520px;margin:0 auto;padding:14px 14px 32px}  /* job_viewer's bar handles the notch */
header{display:flex;align-items:center;gap:12px;margin:4px 4px 14px}
.logo{width:32px;height:42px;border:2px solid #e5e5ea;border-radius:8px;position:relative;flex:none}
.logo:before{content:"";position:absolute;top:-5px;left:9px;width:10px;height:3px;border-radius:2px 2px 0 0;background:#e5e5ea}
.logo i{position:absolute;left:3px;right:3px;bottom:3px;border-radius:4px;background:linear-gradient(#ff6b5e,#d92d20)}
.logo i.good{background:linear-gradient(#5fe07a,#24a148)}.logo i.warn{background:linear-gradient(#ffc35a,#f08c00)}
h1{font-size:22px;font-weight:800;letter-spacing:-.02em;margin:0}
.date{color:var(--sub);font-size:12.5px;margin-top:2px}
.card{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:2px 16px;margin:0 0 12px;
-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px)}
.ctitle{display:flex;align-items:center;gap:12px;font-weight:700;font-size:14px;padding:14px 0 2px}
.row{display:flex;align-items:center;gap:13px;padding:11px 0;border-top:1px solid var(--line)}
.ctitle+.row,.row:first-child{border-top:0}
.ic{width:20px;height:20px;flex:none;color:#e5e5ea}
.lab{flex:1;min-width:0;font-weight:500}.sub{color:var(--sub);font-size:12px;font-weight:400;margin-top:2px}
.val{color:#c7c7cc;font-weight:500;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.val.good{color:var(--good)}.val.warn{color:var(--warn)}.val.bad{color:var(--bad)}
.val.na{color:var(--sub);font-style:italic}
.chart{width:100%;height:auto;display:block;margin:4px 0 6px;-webkit-tap-highlight-color:transparent;user-select:none}
.grid{stroke:rgba(255,255,255,.1);stroke-width:1}.gl{fill:#636366;font-size:8.5px;text-anchor:end}
.b{cursor:pointer}.bar{fill:url(#gg);transition:fill .15s}.b.sel .bar{fill:url(#gb)}
.bv{fill:#aeaeb2;font-size:9.5px;font-weight:500;text-anchor:middle}
.bm{fill:#98989f;font-size:10px;font-weight:600;text-anchor:middle}.b.sel .bm{fill:var(--blue)}
.tl{stroke:var(--blue);stroke-width:1}.tc{fill:var(--blue);font-size:11px;font-weight:700}.td{fill:#98989f;font-size:9px}
.pill{display:flex;align-items:center;gap:10px;width:max-content;margin:4px auto 14px;padding:9px 20px;
border-radius:99px;background:rgba(60,60,64,.55);border:1px solid var(--line);color:#f5f5f7;font-weight:700;
font-size:14px;text-decoration:none}.pill .ic{width:17px;height:17px}
.note{color:var(--sub);font-size:11.5px;padding:0 0 12px}
#history{display:none}#history:target{display:block}#history:target~#home{display:none}
.top{display:grid;grid-template-columns:40px 1fr 40px;align-items:center;margin:2px 0 16px}
.top h1{text-align:center;font-size:18px}
.back{width:40px;height:40px;border-radius:50%;border:1px solid rgba(255,255,255,.14);background:rgba(40,40,44,.7);
display:grid;place-items:center;color:#f5f5f7}.back .ic{width:18px;height:18px}
.hrow{display:grid;grid-template-columns:1.05fr .95fr .95fr .95fr 1.3fr 1.05fr .85fr .95fr;gap:2px;align-items:center;
padding:11px 2px;font-variant-numeric:tabular-nums;font-size:clamp(9.5px,2.8vw,11px);font-weight:500;color:#e5e5ea}
.hrow span{text-align:center;min-width:0;white-space:nowrap}.hrow span:first-child{text-align:left;padding-left:6px}
.hhead{background:var(--card);border:1px solid var(--line);border-radius:22px;padding:9px 2px;font-weight:700;
font-size:clamp(8.5px,2.5vw,10px);line-height:1.15;color:#f5f5f7}
.hhead span+span{border-left:1px solid rgba(255,255,255,.12)}.hhead span:first-child{text-align:center;padding:0}
.hcard{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:2px 8px}
.hcard .hrow+.hrow,.hcard details .hrow{border-top:1px solid var(--line)}.hcard details>summary{border-top:0}
.hcard .hrow:not(:first-child){color:#aeaeb2}
.mon{color:#aeaeb2;font-size:14px;font-weight:700;margin:18px 6px 8px}
.gap{color:#98989f;font-size:11.5px;font-style:italic;text-align:center;margin:12px 4px 0}
.swap{display:flex;gap:8px;align-items:center;color:var(--warn);font-size:12px;font-weight:600;margin:14px 4px 0}
.swap .ic{color:var(--warn);width:16px;height:16px}
details>summary{list-style:none;cursor:pointer}details>summary::-webkit-details-marker{display:none}
details>summary span:first-child:after{content:" ▸";color:#6e6e73}details[open]>summary span:first-child:after{content:" ▾"}
#history .note{text-align:center;margin-top:14px}
footer{color:#6e6e73;font-size:11px;text-align:center;margin-top:22px;line-height:1.6}
footer a{color:var(--blue);text-decoration:none}footer code{font:10.5px ui-monospace,Menlo,monospace;color:#8e8e93}
"""


def dashboard(rows, state=None):
    e = html.escape
    cur = rows[-1]
    no = cur["battery_no"]
    batt = [r for r in rows if r["battery_no"] == no]
    last_date = d(cur["date"])
    hp = num(cur["health_pct"])
    nominal, nccmax = num(cur["nominal_mah"]), num(cur["ncc_max_mah"])
    raw = num(cur["raw_max_mah"])

    first = batt[0]
    since = d(first["date"])
    tracked = (last_date - since).days
    overall, recent = rate(batt), rate(batt, 30)
    when80, why = health_forecast(batt)
    cyc = num(cur["cycles"])
    if recent and cyc is not None and cyc < APPLE_80_AT:
        at500 = last_date + dt.timedelta(days=round((APPLE_80_AT - cyc) / recent))
        c500 = row("cal", f"{APPLE_80_AT} cycles", at500.strftime("%b %Y"), "Apple's 80%-capacity mark, at the 30-day rate")
    else:
        c500 = ""
    prev_month = [r for r in batt if d(r["date"]) <= last_date - dt.timedelta(days=28)]
    delta = f"+{int(cyc - num(prev_month[-1]['cycles']))} vs a month ago" if prev_month and cyc is not None else ""

    na = lambda v: "na" if v == "Unavailable" else ""
    o_val = f"{overall:.2f}" if overall is not None else "Unavailable"
    r_val = f"{recent:.2f}" if recent is not None else "Unavailable"
    f_val = when80.strftime("%b %Y") if when80 else "Unavailable"
    hours = num(cur["operating_hours"])

    bats = batteries(rows)
    now_b = bats[-1]
    inst = installed_text(now_b)
    when = ""
    if inst and len(bats) > 1:
        a_, z_ = d(bats[-2]["rows"][-1]["date"]), d(now_b["rows"][0]["date"])
        when = row("cal", "Installed", inst, f"between the {a_:%b %-d} and {z_:%b %-d} reports")
    batt_card = card(production_row(batt)[0], when, row("batt", "Serial", now_b["serial"] or "Unavailable",
                               "" if now_b["serial"] else "read the next time the Mac reaches the iPhone",
                               "" if now_b["serial"] else "na"),
                     title=f'{icon("bolt")} Battery {e(str(no))}' + (" (current)" if len(bats) > 1 else ""))
    old_cards = "".join(old_battery_card(b, nxt) for b, nxt in reversed(list(zip(bats, bats[1:]))))
    trend = trend_html(rows)
    tilde = lambda p: str(p).replace(str(HOME), "~", 1)

    body = f"""
<header><div class="logo"><i class="{health_cls(hp)}" style="height:{max(8, min(100, hp or 0)) * 0.32:.0f}px"></i></div>
<div><h1>iPhone Battery</h1><div class="date">Analysis of {last_date:%A, %B %-d, %Y}</div></div></header>
{card(row("phone", "Model", f"{MODEL} {STORAGE_GB} GB"), row("info", "iOS version", f"iOS {cur['ios']}"),
      row("chip", "Apple design capacity", f"{DESIGN_MAH:,} mAh"))}
{batt_card}
{card(row("heart", "Battery health", fmt(hp, " %", 2), "current full charge ÷ design capacity", health_cls(hp)),
      row("cycle", "Cycle count", fmt(cyc, " cycles"), delta))}
{card(row("batt", "Battery health in iOS Settings", fmt(cur["ios_health_pct"], " %"), "value reported by the Analytics file"))}
{card(row("heart", "Nominal capacity", fmt(nominal, " mAh"), f"{hp:.2f} % of design" if hp else ""),
      row("heart", "Max nominal", fmt(nccmax, " mAh"),
          f"{nominal / nccmax * 100:.2f} % (now ÷ best recorded)" if nominal and nccmax else ""),
      row("heart", "Raw capacity", fmt(raw, " mAh"), f"{raw / DESIGN_MAH * 100:.2f} % of design" if raw else ""))}
<section class="card"><div class="ctitle">{icon("bars")} Battery Health Trend</div>{trend}
<a class="pill" href="#history">{icon("list")} History</a></section>
{card(row("cycle", "Cycles/day (overall)", o_val, f"since {since:%b %-d} ({tracked} days tracked)", na(o_val)),
      row("cycle", "Cycles/day (recent)", r_val, "last 30 days", na(r_val)), c500,
      row("cal", "Health reaches 80%", f_val, why, na(f_val)), title=f'{icon("bars")} Usage &amp; forecast')}
{card(row("therm", "Average temperature", fmt(cur["avg_temp_c"], " °C"),
          f"{fmt(cur['min_temp_c'], '°C')} – {fmt(cur['max_temp_c'], '°C')} lifetime range"),
      row("bolt", "Daily charge range", f"{fmt(cur['daily_min_soc'], '%')} – {fmt(cur['daily_max_soc'], '%')}",
          "lowest and highest charge yesterday"),
      row("warn", "Unexpected shutdowns", fmt(cur["unexpected_shutdowns"]), "lifetime, battery-related"),
      row("clock", "Total usage time", f"{hours / 24:,.0f} days" if hours else "Unavailable",
          "since the battery's first power-on"))}
{old_cards}
<footer>{len(rows)} daily reports · from the iPhone's Analytics files, read on the Mac<br>
Last copy from the iPhone: {e(last_copy_text(state))}<br>
Data <code>{e(tilde(CSV_PATH))}</code><br>
Built {dt.datetime.now():%b %-d, %Y %H:%M} · <a href="./">All jobs</a></footer>"""
    hist = (f'<div id="history"><div class="top"><a class="back" href="#" onclick="history.back();return false" '
            f'aria-label="Back">{icon("back")}</a><h1>History</h1><span></span></div>{history_html(rows)}'
            f'<footer>{len(rows)} daily reports · <code>{e(tilde(CSV_PATH))}</code></footer></div>')
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            f'<meta name="theme-color" content="#000000"><title>iPhone Battery</title><style>{CSS}</style></head>'
            f'<body><main>{hist}<div id="home">{body}</div></main></body></html>')


# ---------------------------------------------------------------- main

def last_copy_text(state):
    t = (state or {}).get("last_copy")
    if not t:
        return "never (files from ~/Downloads only)"
    t = dt.datetime.fromisoformat(t)
    days = (dt.date.today() - t.date()).days
    return f"{t:%b %-d, %H:%M}" + (f" ({days} days ago)" if days > 1 else "")


def summary(rows):
    c = rows[-1]
    return (f"iPhone battery {fmt(c['health_pct'], '%', 2)} (iOS {fmt(c['ios_health_pct'], '%')}), "
            f"{fmt(c['cycles'])} cycles, {c['date']}")


def main(argv):
    if argv[1:2] in (["-h"], ["--help"]):
        print(__doc__)
        return 0
    if argv[1:2] == ["show"]:
        n = int(argv[2]) if len(argv) > 2 else 10
        rows = read_rows()
        for r in rows[-n:]:
            print(f"{r['date']}  batt {r['battery_no']}  {r['cycles']:>5} cycles  health {r['health_pct']}%  "
                  f"iOS {r['ios_health_pct']}%  nominal {r['nominal_mah']} mAh  iOS {r['ios']}")
        return 0

    LOGS.mkdir(parents=True, exist_ok=True)
    rc, msg = (0, "skipped (--no-pull)") if "--no-pull" in argv else pull()
    state = load_state()
    now = dt.datetime.now()
    if rc == 0 and "--no-pull" not in argv:
        state["last_copy"] = now.isoformat(timespec="seconds")
        save_state(state)
    record_serial()
    rows, added = import_files()
    if not rows:
        print("done: no daily Analytics file yet (pair the iPhone, or save one to ~/Downloads)")
        return 1
    HTML_PATH.write_text(dashboard(rows, state), encoding="utf-8")

    text, alert, code = summary(rows) + (f"; {len(added)} new day(s)" if added else "; no new day"), "", 0
    last = dt.datetime.fromisoformat(state["last_copy"]) if state.get("last_copy") else None
    away = (now.date() - last.date()).days if last else None
    newest = d(rows[-1]["date"])
    if rc == 0 and "--no-pull" not in argv and (now.date() - newest).days >= 2:
        # Reachable, but iOS stopped writing daily files: usually analytics sharing was turned off.
        alert = (f"no new Analytics file since {newest:%b %-d}. Check iPhone Settings → Privacy & Security → "
                 "Analytics & Improvements → Share iPhone Analytics is on")
    elif rc == 4:
        if away is None or away <= 3:
            text += f"; iPhone not reachable (last copy {away if away is not None else '?'} day(s) ago, nothing lost yet)"
        else:
            keep_until = last.date() + dt.timedelta(days=KEEP_ON_PHONE)
            alert = (f"{away} days since the last copy from the iPhone. It deletes daily files after about "
                     f"{KEEP_ON_PHONE} days, so " + (f"connect it (same Wi-Fi or USB) by {keep_until:%b %-d} to keep every day"
                     if away < KEEP_ON_PHONE else f"the days from {last.date() + dt.timedelta(days=1):%b %-d} to about "
                     f"{now.date() - dt.timedelta(days=KEEP_ON_PHONE):%b %-d} are probably lost; connect it soon. "
                     "Current totals (cycles, capacity) are not lost"))
            code = 75
    elif rc == 5:
        alert = "the Mac sees the iPhone but it refused the connection: re-pair over USB (iphone_pull.py pair)"
        code = 75
    elif rc == 3:
        text += " (iPhone not paired yet)"
    elif rc:
        alert = f"copy from the iPhone failed: {msg}"
        code = 75
    if phone := os.environ.get("JOB_PHONE_FILE"):
        Path(phone).write_text((f"⚠️ {alert}\n" if alert else "") + text + "\n")
    if alert:
        print(f"ALERT: {alert}")
    print(f"done: {text}")
    return code  # 75 = run_job.py counts it as failed, so the 21:00 run tries again


if __name__ == "__main__":
    sys.exit(main(sys.argv))
