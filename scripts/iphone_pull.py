#!/usr/bin/env python3
"""Copy the iPhone's daily Analytics files to the Mac (over USB, or over Wi-Fi when on the same network).

Needs pymobiledevice3, installed in its own venv (the job runs this file with that venv's python):
    VENV="$HOME/Library/Application Support/iphone-battery/venv"
    /opt/homebrew/opt/python@3.13/libexec/bin/python3 -m venv "$VENV"
    "$VENV/bin/pip" install pymobiledevice3

  iphone_pull.py pair            one time, iPhone plugged in by USB and unlocked: tap "Trust",
                                 turns on Wi-Fi connections, saves the pairing record + config
  iphone_pull.py pull OUT_DIR    copy every daily Analytics-*.ips.ca.synced file into OUT_DIR
                                 (never deletes anything on the phone; tries USB first, then
                                 Wi-Fi through macOS's own usbmuxd, as Finder's Wi-Fi sync does)
  iphone_pull.py status          show the config and whether the phone answers
  iphone_pull.py battery         print the battery serial read live from the phone (also saved by pull)

Exit codes: 0 ok, 3 not paired yet, 4 iPhone not reachable (not plugged in, not on the Mac's Wi-Fi),
5 iPhone seen but the connection refused (pairing no longer valid after a reset or new phone: re-pair).

Why not Tailscale (tested 2026-12-01): the iPhone accepts TCP 62078 on its Tailscale IP, then resets
the connection at the first lockdown request, plugged in or not. Wi-Fi sync only works on the
local network. Connecting to the phone's LAN IP straight from Python fails too ("No route to host":
macOS Local Network privacy blocks background CLI tools). Going through usbmuxd (a local Unix
socket; Apple's daemon makes the Wi-Fi connection) avoids both problems.
Config + pairing record: ~/Library/Application Support/iphone-battery/ (config.json, pairing/).
Called by scripts/iphone_battery.py; see notes/topics/iphone-battery-report-shortcut.md.
"""
import asyncio
import datetime as dt
import json
import re
import sys
from pathlib import Path

APP_DIR = Path.home() / "Library" / "Application Support" / "iphone-battery"
CONFIG = APP_DIR / "config.json"
LIVE = APP_DIR / "battery-live.json"   # battery serial read at the last pull (iphone_battery.py keeps the list)
PAIRING = APP_DIR / "pairing"
WAIT_SECONDS = 360  # how long to wait for an idle phone to appear on Wi-Fi
# Daily reports only: "Analytics-2026-11-26-080012.ips.ca.synced" (optionally ".0002" before .ips).
# The "...session.ips.ca.synced" files are one-off reports from a single service, no battery data.
DAILY = r"^Analytics-\d{4}-\d{2}-\d{2}-\d{6}(\.\d+)?\.ips\.ca\.synced$"


def load_config():
    try:
        return json.loads(CONFIG.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


async def connect(cfg, quiet=False):
    """Lockdown client over USB if plugged in, else Wi-Fi via macOS usbmuxd.

    Returns (client, label, code): code 0 connected, 4 not reachable (macOS doesn't see the phone),
    5 macOS sees it but the connection is refused (pairing no longer valid: re-pair over USB).
    """
    from pymobiledevice3 import usbmux
    from pymobiledevice3.lockdown import create_using_usbmux

    # A locked, idle iPhone shows up on Wi-Fi only now and then (2026-12-01: 8 of 24 one-minute
    # checks, gaps up to ~4 minutes), so keep looking for up to WAIT_SECONDS before giving up.
    loop = asyncio.get_running_loop()
    deadline = loop.time() + WAIT_SECONDS
    while True:
        try:
            seen = {d.connection_type for d in await usbmux.list_devices() if d.serial == cfg["udid"]}
        except Exception:
            seen = set()
        if seen or loop.time() >= deadline:
            break
        await asyncio.sleep(10)
    err = None
    for kind, label in (("USB", "USB"), ("Network", "Wi-Fi")):
        if kind not in seen:
            continue
        try:
            client = await asyncio.wait_for(create_using_usbmux(
                serial=cfg["udid"], connection_type=kind, autopair=False, pairing_records_cache_folder=PAIRING), 30)
            return client, label, 0
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
    if seen:
        if not quiet:
            print(f"iPhone seen ({', '.join(sorted(seen))}) but the connection was refused ({err}). "
                  "If this repeats, re-pair: plug in, run `iphone_pull.py pair`, tap Trust")
        return None, "", 5
    if not quiet:
        print("iPhone not reachable: not plugged in and not on the same Wi-Fi as the Mac")
    return None, "", 4


async def pair():
    from pymobiledevice3.lockdown import create_using_usbmux

    PAIRING.mkdir(parents=True, exist_ok=True)
    print("Unlock the iPhone and tap Trust if it asks...")
    client = await create_using_usbmux(autopair=True, pair_timeout=120, pairing_records_cache_folder=PAIRING)
    await client.set_enable_wifi_connections(True)
    await client.save_pair_record()
    info = client.short_info
    cfg = load_config()
    cfg.update({"udid": client.identifier, "product_type": info.get("ProductType"), "name": info.get("DeviceName")})
    CONFIG.write_text(json.dumps(cfg, indent=2))
    print(f"paired {info.get('ProductType')} ({client.identifier}); Wi-Fi connections on; config {CONFIG}")
    await client.close()


async def read_battery(client):
    """Battery serial from the IORegistry (what coconutBattery reads). Not in the Analytics files.

    Skips BatteryData.ManufactureDate: iOS gives one fixed value (ASCII "816009") for every battery
    and every iPhone (checked 2026-12-04), so it isn't a real date."""
    from pymobiledevice3.services.diagnostics import DiagnosticsService

    diag = DiagnosticsService(client)
    try:
        reg = await diag.ioregistry(ioclass="IOPMPowerSource") or {}
    finally:
        await diag.close()
    serial = reg.get("Serial") or (reg.get("BatteryData") or {}).get("Serial")
    return {"serial": serial, "cycles": reg.get("CycleCount"),
            "read_at": dt.datetime.now().isoformat(timespec="seconds")} if serial else None


async def save_battery(client):
    try:
        info = await asyncio.wait_for(read_battery(client), 30)
    except Exception as e:  # the files matter more; a missed serial is read next time
        return f"battery serial not read ({type(e).__name__}: {e})"
    if not info:
        return "battery serial not in the IORegistry"
    LIVE.write_text(json.dumps(info, indent=2))
    return f"battery serial {info['serial']}"


async def battery():
    cfg = load_config()
    if not cfg.get("udid"):
        print("not paired yet")
        return 3
    client, via, code = await connect(cfg)
    if not client:
        return code
    try:
        print(json.dumps(await read_battery(client), indent=2))
    finally:
        await client.close()
    return 0


async def pull(out):
    from pymobiledevice3.services.crash_reports import CrashReportsManager

    cfg = load_config()
    if not cfg.get("udid"):
        print("not paired yet: plug the iPhone in and run `iphone_pull.py pair`")
        return 3
    client, via, code = await connect(cfg)
    if not client:
        return code
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    before = {p.name for p in out.iterdir()}
    mgr = CrashReportsManager(client)
    try:
        # Today's file sits at the root; earlier days (about a week) move to /Retired/.
        names = [n for n in await mgr.ls("/", depth=2)
                 if re.match(DAILY, Path(n).name) and str(Path(n).parent) in ("/", "/Retired")]
        for n in names:
            if Path(n).name not in before:
                await mgr.pull(str(out), entry=n, erase=False, progress_bar=False)
        batt = await save_battery(client)
    finally:
        await mgr.aclose()
        await client.close()
    new = sorted({p.name for p in out.iterdir()} - before)
    dates = sorted(re.match(r"Analytics-(\d{4}-\d{2}-\d{2})", Path(n).name).group(1) for n in names)
    span = f", {dates[0]} to {dates[-1]}" if dates else ""
    print(f"pulled {len(new)} new file(s) via {via} ({len(names)} daily files on the phone{span})")
    for n in new:
        print(f"  {n}")
    print(f"  {batt}")
    return 0


async def status():
    cfg = load_config()
    print(json.dumps(cfg, indent=2) if cfg else "no config (not paired yet)")
    if cfg.get("udid"):
        client, via, code = await connect(cfg)
        print(f"reachable via {via}" if client else f"not connected (code {code})")
        if client:
            await client.close()


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    if argv[1] == "pair":
        return asyncio.run(pair()) or 0
    if argv[1] == "pull" and len(argv) == 3:
        return asyncio.run(pull(argv[2]))
    if argv[1] == "battery":
        return asyncio.run(battery())
    if argv[1] == "status":
        return asyncio.run(status()) or 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
