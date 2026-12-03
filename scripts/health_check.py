#!/usr/bin/env python3
"""Every-3-days battery + SSD health log for this Mac.

Appends one row per run (max one a day) to ~/Documents/Health_Logs/health.csv and posts a macOS
notification when a problem first appears (battery < 80%, SSD wear/errors,
low disk space).

  health_check.py            collect a row (skips if already logged today)
  health_check.py --force    collect even if today is already logged
  health_check.py show [N]   print the last N rows (default 10) and the trend

Run every 3 days (12:00, via run_job.py --every-days 3) by launchd: ~/Library/LaunchAgents/com.example.health-checks.plist
Needs smartmontools (brew install smartmontools). Standard library only.
"""
import csv
import datetime
import contextlib
import io
import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

CSV_PATH = Path.home() / "Documents" / "Health_Logs" / "health.csv"
REPORT_PATH = CSV_PATH.with_name("latest-report.txt")  # opened by the run_job.py notification
SMARTCTL = shutil.which("smartctl") or "/opt/homebrew/bin/smartctl"

FIELDS = [
    "date", "device", "source",
    "batt_cycles", "batt_max_pct", "batt_condition", "batt_nominal_mah", "batt_design_mah",
    "ssd_used_pct", "ssd_spare_pct", "ssd_written_tb", "ssd_read_tb",
    "ssd_power_on_hours", "ssd_power_cycles", "ssd_unsafe_shutdowns",
    "ssd_media_errors", "ssd_temp_c", "ssd_smart_passed", "disk_free_gb",
]

# Alert thresholds
BATT_MIN_PCT = 80
SSD_MAX_USED_PCT = 80
DISK_MIN_FREE_GB = 30


def sh(cmd):
    return subprocess.run(cmd, capture_output=True, timeout=120).stdout


def device_name():
    hw = json.loads(sh(["system_profiler", "SPHardwareDataType", "-json"]))["SPHardwareDataType"][0]
    return f"{hw.get('machine_name', 'Mac')} {hw.get('chip_type', '').replace('Apple ', '')}".strip()


def battery():
    out = {}
    sp = json.loads(sh(["system_profiler", "SPPowerDataType", "-json"]))["SPPowerDataType"]
    info = next((x for x in sp if x.get("_name") == "spbattery_information"), None)
    if not info:
        return out  # desktop Mac
    h = info.get("sppower_battery_health_info", {})
    out["batt_cycles"] = h.get("sppower_battery_cycle_count", "")
    out["batt_max_pct"] = str(h.get("sppower_battery_health_maximum_capacity", "")).rstrip("%")
    out["batt_condition"] = h.get("sppower_battery_health", "")
    try:
        bd = plistlib.loads(sh(["ioreg", "-rn", "AppleSmartBattery", "-a"]))[0].get("BatteryData", {})
        out["batt_nominal_mah"] = bd.get("NominalChargeCapacity", "")
        out["batt_design_mah"] = bd.get("DesignCapacity", "")
    except Exception:
        pass
    return out


def ssd():
    # smartctl's exit code is a bitmask; bit 2 is set on Apple SSDs because the
    # error-log page can't be read, so trust the JSON instead of the exit code.
    d = json.loads(sh([SMARTCTL, "-j", "-a", "disk0"]) or b"{}")
    h = d.get("nvme_smart_health_information_log")
    if not h:
        return {}
    tb = lambda units: round(units * 512000 / 1e12, 2)
    return {
        "ssd_used_pct": h["percentage_used"],
        "ssd_spare_pct": h["available_spare"],
        "ssd_written_tb": tb(h["data_units_written"]),
        "ssd_read_tb": tb(h["data_units_read"]),
        "ssd_power_on_hours": h["power_on_hours"],
        "ssd_power_cycles": h["power_cycles"],
        "ssd_unsafe_shutdowns": h["unsafe_shutdowns"],
        "ssd_media_errors": h["media_errors"],
        "ssd_temp_c": h["temperature"],
        "ssd_smart_passed": "yes" if d.get("smart_status", {}).get("passed")
                            and not h.get("critical_warning") else "NO",
        "_spare_threshold": h.get("available_spare_threshold", 0),
    }


def read_rows():
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(newline="") as f:
        return list(csv.DictReader(f))


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def alerts(row, spare_threshold=None):
    a = []
    if (v := num(row.get("batt_max_pct"))) is not None and v < BATT_MIN_PCT:
        a.append(f"Battery capacity {v:.0f}% (below {BATT_MIN_PCT}%)")
    if row.get("batt_condition") not in (None, "", "Good", "Normal"):
        a.append(f"Battery condition: {row['batt_condition']}")
    if row.get("ssd_smart_passed") == "NO":
        a.append("SSD SMART check FAILED")
    if (v := num(row.get("ssd_media_errors"))) and v > 0:
        a.append(f"SSD media errors: {v:.0f}")
    if (v := num(row.get("ssd_used_pct"))) is not None and v >= SSD_MAX_USED_PCT:
        a.append(f"SSD wear {v:.0f}% used")
    if spare_threshold and (v := num(row.get("ssd_spare_pct"))) is not None and v < spare_threshold:
        a.append(f"SSD spare {v:.0f}% (below threshold)")
    if (v := num(row.get("disk_free_gb"))) is not None and v < DISK_MIN_FREE_GB:
        a.append(f"Disk space low: {v:.0f} GB free")
    return a


def notify(lines):
    if os.environ.get("JOB_NOTIFY"):  # run_job.py sends the notification
        return
    msg = "; ".join(lines).replace('"', "'")
    subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "Mac health check"'])


def collect(force=False):
    today = datetime.date.today().isoformat()
    rows = read_rows()
    device = device_name()
    mine = [r for r in rows if r["device"] == device]
    if mine and mine[-1]["date"] == today and not force:
        print(f"already logged {today}; use --force to log again")
        return 0
    s = ssd()
    spare_threshold = s.pop("_spare_threshold", None)
    row = {"date": today, "device": device, "source": "auto", **battery(), **s,
           "disk_free_gb": round(shutil.disk_usage("/").free / 1e9)}
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    new = not CSV_PATH.exists()
    with CSV_PATH.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)
    print(", ".join(f"{k}={row.get(k, '')}" for k in FIELDS))
    print(f"done: battery {row.get('batt_max_pct', '?')}% ({row.get('batt_cycles', '?')} cycles), "
          f"SSD {row.get('ssd_used_pct', '?')}% used, {row['disk_free_gb']} GB free")
    fresh = [a for a in alerts(row, spare_threshold)
             if a not in (alerts(mine[-1], spare_threshold) if mine else [])]
    if fresh:
        notify(fresh)
        print("ALERT: " + "; ".join(fresh))
    if os.environ.get("JOB_PHONE_FILE"):  # full results for the phone push (run_job.py)
        now = alerts(row, spare_threshold)
        Path(os.environ["JOB_PHONE_FILE"]).write_text("\n".join([
            ("PROBLEMS: " + "; ".join(now)) if now else "No problems.",
            f"Battery: {row.get('batt_max_pct', '?')}% capacity, {row.get('batt_cycles', '?')} cycles, "
            f"condition {row.get('batt_condition') or '?'}",
            f"SSD: {row.get('ssd_used_pct', '?')}% wear, {row.get('ssd_written_tb', '?')} TB written, "
            f"{row.get('ssd_media_errors', '?')} media errors, SMART {row.get('ssd_smart_passed') or '?'}",
            f"Disk: {row['disk_free_gb']} GB free",
        ]))
    return 0


def show(n=10):
    rows = read_rows()
    if not rows:
        print(f"no data yet in {CSV_PATH}")
        return 0
    cols = ["date", "batt_cycles", "batt_max_pct", "ssd_used_pct", "ssd_written_tb",
            "ssd_power_on_hours", "ssd_media_errors", "disk_free_gb"]
    for device in dict.fromkeys(r["device"] for r in rows):
        mine = [r for r in rows if r["device"] == device]
        print(f"\n{device}  ({len(mine)} rows, {mine[0]['date']} → {mine[-1]['date']})")
        print("  " + "  ".join(f"{c:>14}" for c in cols))
        for r in mine[-n:]:
            print("  " + "  ".join(f"{r.get(c, ''):>14}" for c in cols))
        first, last = mine[0], mine[-1]
        days = (datetime.date.fromisoformat(last["date"]) - datetime.date.fromisoformat(first["date"])).days
        a, b = num(first.get("ssd_written_tb")), num(last.get("ssd_written_tb"))
        if days > 0 and a is not None and b is not None:
            print(f"  writes: {b - a:.1f} TB over {days} days ≈ {(b - a) / days * 1000:.0f} GB/day")
    print(f"\nfile: {CSV_PATH}")
    return 0


def write_report():
    """Save the `show` table to REPORT_PATH so a notification click can open it."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        show()
    REPORT_PATH.write_text(f"Mac health report, {datetime.datetime.now():%Y-%m-%d %H:%M}\n{buf.getvalue()}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["show"]:
        sys.exit(show(int(args[1]) if len(args) > 1 else 10))
    rc = collect(force="--force" in args)
    write_report()
    sys.exit(rc)
