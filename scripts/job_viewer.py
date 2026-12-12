#!/usr/bin/env python3
"""Tiny web viewer for scheduled-job outputs, reachable only over Tailscale. Read-only, except "Run now".

Tapping a phone notification (sent by run_job.py through ntfy) opens a page here.
- Binds to the Mac's Tailscale IP (not Wi-Fi/LAN) and 127.0.0.1 (for `tailscale serve`), so only tailnet
  devices and programs on this Mac can connect.
- Every URL starts with a secret token from the config, so tailnet peers who don't know it get 404.
- Serves only the output/log files that run_job.py recorded in its state files, plus text files
  those outputs link to inside their own folder (e.g. Job Scout's letter.md / projects.md).

Pages:  /<token>/              all jobs, last run time and result
        /<token>/<slug>        that job's output (Markdown rendered as HTML; an .html output served as is)
        /<token>/<slug>/log    last 300 lines of that job's log
        /<token>/<slug>/file?p=rel   a text file the output links to (only inside the output's folder)
        POST /<token>/<slug>/run     "Run now": starts that job's launchd job (only jobs in RUNNABLE)
        /<token>/map           the system map (notes/system-map.html, served as is)
        /<token>/manifest.webmanifest, /sw.js, /icon-{180,192,512}.png   the "Mac Ops" Home Screen app
Every page shows the file's path (~/…) so the folder layout is visible from the phone.

PWA: pages carry a manifest + service worker (scripts/viewer_assets/sw.js): network first, and when the
Mac doesn't answer, the last saved copy with an "Offline · saved <time>" bar. Service workers need HTTPS,
so the phone uses `tailscale serve` (https://<machine>.<tailnet>.ts.net → http://127.0.0.1:<port>, which this
server also listens on: Tailscale's macOS app can't proxy to the Mac's own 100.x address). Job list and map
have a bottom tab bar; job pages have a back bar instead.

Config + state: ~/Library/Application Support/job-notify/ (config.json, state/<slug>.json).
Run by launchd (com.example.job-viewer, KeepAlive). Waits until Tailscale is connected, and keeps
retrying the bind while the Tailscale IP isn't on an interface yet (on wake, `tailscale ip` reports
it a few seconds to minutes before macOS assigns it: Errno 49).
Also re-sends phone pushes that run_job.py saved while offline (every 5 minutes at most).
"""
import datetime
import errno
import html
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import run_job  # same folder: re-sends phone pushes saved while offline

APP_DIR = Path.home() / "Library" / "Application Support" / "job-notify"
CONFIG = APP_DIR / "config.json"
STATE = APP_DIR / "state"
TAILSCALE = "/usr/local/bin/tailscale"
# Jobs with a "Run now" button: slug -> (launchd label, what to say before starting). The button starts the
# launchd job itself, so a manual run has the same environment, log and notifications as a scheduled one.
RUNNABLE = {
    "job-scout": ("com.example.job-scout",
                  "Takes about 10 minutes and uses Claude quota. The daily draft cap still applies, "
                  "and the digest is replaced by this run's."),
}
SYSTEM_MAP = Path(__file__).resolve().parent.parent / "notes" / "system-map.html"

CSS = """:root{--bg:#f2f2f7;--card:#fff;--line:rgba(0,0,0,.08);--fg:#1d1d1f;--sub:#6e6e73;--blue:#0a7aff;
--code:#f2f2f7;--good:#248a3d;--bad:#d70015}
@media(prefers-color-scheme:dark){:root{--bg:#000;--card:#1c1c1e;--line:rgba(255,255,255,.09);--fg:#f5f5f7;
--sub:#98989f;--blue:#3b9bff;--code:#2c2c2e;--good:#34c759;--bad:#ff453a}}
*{box-sizing:border-box}html{background:var(--bg)}
body{font:14px/1.45 -apple-system,BlinkMacSystemFont,system-ui,sans-serif;margin:0 auto;max-width:760px;
padding:6px 12px 32px;color:var(--fg);-webkit-text-size-adjust:100%;overflow-wrap:anywhere}
a{color:var(--blue);text-decoration:none}
h1{font-size:20px;margin:6px 2px 4px;letter-spacing:-.01em}h1.big{font-size:30px;font-weight:800;margin:8px 2px 2px}h2{font-size:16px;margin:22px 2px 8px}
h3{font-size:14.5px;margin:18px 2px 6px}h4{font-size:13.5px;margin:14px 2px 4px}p,ul,ol{margin:6px 2px}
ul,ol{padding-left:20px}li{margin:3px 0}hr{border:0;border-top:1px solid var(--line);margin:16px 0}
blockquote{margin:8px 2px;padding:2px 10px;border-left:3px solid var(--line);color:var(--sub)}
code{font:12px ui-monospace,Menlo,monospace;background:var(--code);padding:1px 4px;border-radius:4px}
pre{font:10.5px/1.45 ui-monospace,Menlo,monospace;background:var(--card);border:1px solid var(--line);
border-radius:12px;padding:10px;overflow-x:auto;-webkit-overflow-scrolling:touch}
pre.wrap{white-space:pre-wrap;word-break:break-word}
.nav{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 10px}
.nav a{background:var(--card);border:1px solid var(--line);border-radius:99px;padding:5px 12px;font-size:13px;font-weight:600}
.path{font:11.5px/1.4 ui-monospace,Menlo,monospace;color:var(--sub);background:var(--card);border:1px solid var(--line);
border-radius:10px;padding:7px 10px;margin:8px 0 12px}.path b{color:var(--fg);font-weight:600}
.path:before{content:"📁 "}.path.log:before{content:"📄 "}
.status{display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center;color:var(--sub);font-size:12.5px;margin:4px 2px 0}
.pill{display:inline-block;font-size:11.5px;font-weight:700;padding:2px 8px;border-radius:99px;background:var(--code);color:var(--sub)}
.pill.ok{color:var(--good);background:color-mix(in srgb,var(--good) 14%,transparent)}
.pill.bad{color:var(--bad);background:color-mix(in srgb,var(--bad) 14%,transparent)}
.job{display:block;background:var(--card);border:1px solid var(--line);border-radius:16px;padding:12px 14px;margin:0 0 10px;color:inherit}
.job .t{display:flex;justify-content:space-between;gap:8px;align-items:center;font-weight:700;font-size:15px}
.job .m{font-size:13px;margin:4px 0 6px}.job .w{color:var(--sub);font-size:12px}
.job .path{margin:8px 0 0;padding:5px 8px;font-size:10.5px}.job .links{display:flex;gap:16px;margin-top:8px;font-size:13px;font-weight:600}
.doc{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:6px 14px 12px}
table{border-collapse:collapse;width:100%;font-size:12.5px;margin:8px 0}
th,td{border-bottom:1px solid var(--line);padding:6px 6px;vertical-align:top;text-align:left}th{font-size:11.5px;color:var(--sub)}
@media(max-width:640px){table.stack,table.stack tbody,table.stack tr,table.stack td{display:block;width:100%}
table.stack tr:first-child{display:none}table.stack tr{border:1px solid var(--line);border-radius:12px;padding:6px 10px;margin:0 0 8px;background:var(--bg)}
table.stack td{border:0;padding:3px 0;display:grid;grid-template-columns:76px 1fr;gap:8px}
table.stack td:before{content:attr(data-label);color:var(--sub);font-size:11px;font-weight:600;padding-top:1px}
table.stack td:first-child{font-weight:700;grid-template-columns:1fr}table.stack td:first-child:before{display:none}}
.lp{display:block;font:10.5px ui-monospace,Menlo,monospace;color:var(--sub)}
.pill.run{color:var(--blue);background:color-mix(in srgb,var(--blue) 14%,transparent)}
.runbox{margin:10px 0 0}.runbox summary,.runbox button{display:inline-block;list-style:none;cursor:pointer;
font-family:inherit;font-size:14px;font-weight:600;line-height:1.2;border:0;border-radius:99px;padding:10px 18px;-webkit-tap-highlight-color:transparent}
.runbox summary::-webkit-details-marker{display:none}
.runbox summary{color:var(--blue);background:color-mix(in srgb,var(--blue) 14%,transparent)}
.runbox[open] summary{color:var(--sub);background:var(--code)}.runbox[open] summary span{display:none}
.runbox[open] summary:after{content:"Cancel"}
.runbox p{font-size:13px;color:var(--sub);margin:10px 2px}.runbox button{color:#fff;background:#0a7aff}
#jv-offline~.runbox,#jv-offline~* .runbox{display:none}
.ok{color:var(--good)}.bad{color:var(--bad)}"""

PATH_BAR = ('<div style="font:11px/1.4 ui-monospace,Menlo,monospace;color:#8e8e93;text-align:center;'
            'padding:10px 14px calc(14px + env(safe-area-inset-bottom));word-break:break-all">📁 {}</div>')
TEXT_FILES = {".md", ".txt", ".csv", ".json", ".log", ".yml", ".yaml"}
ASSETS = Path(__file__).resolve().parent / "viewer_assets"   # sw.js + icons for the Mac Ops PWA
APP_NAME = "Mac Ops"

# Chrome shared by every page: Home Screen app tags, the service worker, the status-bar backdrop,
# the bottom tab bar (job list, map) and the top back bar (job pages). The back bar is solid and only pinned
# in the installed app: in Safari with the top address bar, Safari fades whatever is pinned under it. Styles are jv- prefixed so they
# don't clash with pages served as is (battery dashboard, system map).
CHROME_CSS = """<style>
.jv-sb{position:fixed;top:0;left:0;right:0;height:env(safe-area-inset-top);z-index:2147483600;background:#f2f2f7}
.jv-sp{height:env(safe-area-inset-top)}#jv-offline~.jv-sp{display:none}
.jv-top{position:relative;z-index:2147483500;display:grid;grid-template-columns:1fr auto 1fr;
align-items:center;gap:8px;margin:0 0 10px;padding:calc(env(safe-area-inset-top) + 14px) 14px 11px;background:#f2f2f7;border-bottom:.5px solid rgba(0,0,0,.14);
font:600 15px/1.2 -apple-system,system-ui,sans-serif;color:#1d1d1f}
.jv-top a{color:#0a7aff;text-decoration:none;font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.jv-top .jv-r{text-align:right}.jv-top .jv-t{max-width:52vw;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.jv-back:before{content:"";display:inline-block;width:9px;height:9px;border:solid currentColor;border-width:0 0 2.2px 2.2px;
transform:rotate(45deg);margin:0 4px 1px 3px}
.jv-tabs{position:fixed;left:0;right:0;bottom:0;z-index:2147483500;display:flex;justify-content:space-around;
padding:6px 0 calc(6px + env(safe-area-inset-bottom));background:rgba(249,249,249,.88);
-webkit-backdrop-filter:blur(20px);backdrop-filter:blur(20px);border-top:.5px solid rgba(0,0,0,.15);
font:500 10.5px/1.2 -apple-system,system-ui,sans-serif}
.jv-tabs a{display:flex;flex-direction:column;align-items:center;gap:3px;min-width:96px;color:#8e8e93;text-decoration:none}
.jv-tabs a.on{color:#0a7aff}.jv-tabs svg{width:25px;height:25px}
.jv-in.jv-top{margin:-6px -12px 10px}
@media(display-mode:standalone){.jv-top{position:sticky;top:0}}.jv-tsp{height:calc(64px + env(safe-area-inset-bottom))}
@media(prefers-color-scheme:dark){.jv-sb{background:#000}.jv-top{background:#161618;border-color:rgba(255,255,255,.12);color:#f5f5f7}
.jv-top a,.jv-tabs a.on{color:#3b9bff}.jv-tabs{background:rgba(22,22,24,.88);border-color:rgba(255,255,255,.12)}}
.jv-dark.jv-sb{background:#000}.jv-dark.jv-top{background:#161618;border-color:rgba(255,255,255,.12);color:#f5f5f7}
.jv-dark.jv-top a{color:#3b9bff}
</style>"""

TAB_ICONS = {
    "jobs": '<path d="M9 6h11M9 12h11M9 18h11"/><path d="m3.5 6 1.2 1.2L7 5M3.5 12l1.2 1.2L7 11M3.5 18l1.2 1.2L7 17"/>',
    "map": '<path d="M9 4 3.5 6v14L9 18l6 2 5.5-2V4L15 6z"/><path d="M9 4v14M15 6v14"/>',
}


def pwa_head(base):
    return (f'<link rel="manifest" href="{base}/manifest.webmanifest">'
            f'<link rel="apple-touch-icon" href="{base}/icon-180.png">'
            f'<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
            f'<meta name="apple-mobile-web-app-title" content="{APP_NAME}">'
            '<meta name="apple-mobile-web-app-status-bar-style" content="default">'  # solid: page starts below the clock, so iOS's top-edge blur never covers the back bar
            '<meta name="theme-color" media="(prefers-color-scheme: light)" content="#f2f2f7">'
            '<meta name="theme-color" media="(prefers-color-scheme: dark)" content="#000000">'
            f"{CHROME_CSS}<script>if('serviceWorker' in navigator)"
            f"navigator.serviceWorker.register('{base}/sw.js',{{scope:'{base}/'}}).catch(function(){{}})</script>")


def top_chrome(base, *, title="", back=None, right="", spacer=True, dark=False, inside=True):
    """Status-bar backdrop, spacer, and (if `back`) the sticky back bar. back = (href, label).
    inside=True: the page is one of ours, whose body has 12px side padding the bar stretches across."""
    d = (" jv-dark" if dark else "") + (" jv-in" if inside else "")
    if back:  # the bar itself reaches the top edge (behind the clock): iOS then tints the status area with
        # the bar's colour instead of blurring whatever sits just under the clock
        return (f'<nav class="jv-top{d}"><a class="jv-back" href="{back[0]}">{html.escape(back[1])}</a>'
                f'<span class="jv-t">{html.escape(title)}</span><span class="jv-r">{right}</span></nav>')
    return f'<div class="jv-sb{d}"></div>' + ('<div class="jv-sp"></div>' if spacer else "")


def tab_bar(base, on):
    tabs = [("jobs", "Jobs", f"{base}/"), ("map", "Map", f"{base}/map")]
    links = "".join(
        f'<a href="{href}" class="{"on" if key == on else ""}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{TAB_ICONS[key]}</svg>{label}</a>'
        for key, label, href in tabs)
    return f'<div class="jv-tsp"></div><nav class="jv-tabs">{links}</nav>'


def manifest(base):
    return json.dumps({
        "name": APP_NAME, "short_name": APP_NAME, "id": f"{base}/", "start_url": f"{base}/", "scope": f"{base}/",
        "display": "standalone", "background_color": "#000000", "theme_color": "#000000",
        "description": "Scheduled jobs, dashboards and the system map from the Mac, over Tailscale.",
        "icons": [{"src": f"{base}/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png"} for n in (180, 192, 512)],
    })


def say(msg):
    print(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def tailscale_ip():
    try:
        r = subprocess.run([TAILSCALE, "ip", "-4"], capture_output=True, text=True, timeout=10)
        ip = r.stdout.strip().splitlines()[0] if r.returncode == 0 and r.stdout.strip() else ""
        return ip if ip.startswith("100.") else ""
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return ""


def tilde(p):
    return str(p).replace(str(Path.home()), "~", 1)


def path_bar(p, cls=""):
    """Where the file lives: folders in grey, file name bold."""
    t = tilde(p)
    folder, _, name = t.rpartition("/")
    folder = "/<wbr>".join(html.escape(x) for x in folder.split("/"))  # wrap at slashes, not mid-name
    return f"<div class='path {cls}'>{folder}/<wbr><b>{html.escape(name)}</b></div>"


def inline(s, link=None):
    s = html.escape(s, quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<i>\1</i>", s)
    s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)

    def local(m):  # a link to a file next to the output: open it here if allowed, else show where it is
        text, href = m.group(1), html.unescape(m.group(2))
        url, shown = link(href) if link else (None, href)
        if url:
            return f'<a href="{html.escape(url)}">{text}</a>'
        return f'{text}<span class="lp">{html.escape(shown)}</span>'
    return re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", local, s)


def markdown(text, link=None):
    out, table, lst, code = [], [], None, None
    il = lambda t: inline(t, link)

    def flush_table():
        if table:
            rows = [r for r in table if not re.fullmatch(r"\|?[\s:|-]+\|?", r)]
            cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
            head = cells[0] if cells else []
            cls = " class=stack" if len(head) > 3 else ""
            out.append(f"<table{cls}>" + "".join(
                "<tr>" + "".join(
                    f"<th>{il(c)}</th>" if i == 0 else
                    f"<td data-label='{html.escape(re.sub(r'[*`]', '', head[k]) if k < len(head) else '')}'><div>{il(c)}</div></td>"
                    for k, c in enumerate(row)) + "</tr>" for i, row in enumerate(cells)) + "</table>")
            table.clear()

    def close_list():
        nonlocal lst
        if lst:
            out.append(f"</{lst}>")
            lst = None

    for line in text.splitlines():
        if code is not None:
            if line.strip().startswith("```"):
                out.append(f"<pre>{html.escape(chr(10).join(code))}</pre>")
                code = None
            else:
                code.append(line)
            continue
        if line.strip().startswith("```"):
            flush_table()
            close_list()
            code = []
            continue
        if line.lstrip().startswith("|"):
            table.append(line)
            continue
        flush_table()
        if m := re.match(r"\s*(?:([-*])|\d+[.)]) (.*)", line):
            kind = "ul" if m.group(1) else "ol"
            if lst != kind:
                close_list()
                out.append(f"<{kind}>")
                lst = kind
            out.append(f"<li>{il(m.group(2))}</li>")
            continue
        close_list()
        if m := re.match(r"(#{1,4}) (.*)", line):
            n = len(m.group(1))
            out.append(f"<h{n}>{il(m.group(2))}</h{n}>")
        elif re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
            out.append("<hr>")
        elif line.startswith(">"):
            out.append(f"<blockquote>{il(line.lstrip('> '))}</blockquote>")
        elif line.strip() and not line.startswith("<!--"):
            out.append(f"<p>{il(line)}</p>")
    if code is not None:
        out.append(f"<pre>{html.escape(chr(10).join(code))}</pre>")
    flush_table()
    close_list()
    return "\n".join(out)


def result(j):
    rc = j.get("rc")
    return ("", "not run yet") if rc is None else ("ok", "OK") if rc == 0 else ("bad", f"FAILED (exit {rc})")


def running(slug):
    """How long a RUNNABLE job has been running ("04:12"), or "" if it isn't."""
    if slug not in RUNNABLE:
        return ""
    try:
        r = subprocess.run(["/bin/launchctl", "print", f"gui/{os.getuid()}/{RUNNABLE[slug][0]}"],
                           capture_output=True, text=True, timeout=3)
        m = re.search(r"^\tpid = (\d+)", r.stdout, re.M)
        if not m:
            return ""
        t = subprocess.run(["/bin/ps", "-o", "etime=", "-p", m.group(1)], capture_output=True, text=True, timeout=3)
        return t.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def start(slug):
    """Start the job's launchd job. Returns an error text, or "" if it started (or was already running)."""
    if running(slug):
        return ""
    try:
        r = subprocess.run(["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/{RUNNABLE[slug][0]}"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    return "" if r.returncode == 0 else (r.stderr or r.stdout).strip() or f"launchctl exit {r.returncode}"


def pill(slug, j, up):
    return (f"<span class='pill run'>Running · {html.escape(up)}</span>" if up else
            f"<span class='pill {result(j)[0]}'>{result(j)[1]}</span>")


def run_box(base, slug, up):
    """The Run now button. First tap opens the note and Start, so a stray tap doesn't start a run."""
    if slug not in RUNNABLE or up:
        return ""
    return (f"<details class=runbox><summary><span>Run now</span></summary><p>{html.escape(RUNNABLE[slug][1])}</p>"
            f"<form method=post action='{base}/{slug}/run' onsubmit=\"this.querySelector('button').disabled=true\">"
            "<button>Start</button></form></details>")


def jobs():
    res = {}
    for f in sorted(STATE.glob("*.json")):
        try:
            res[f.stem] = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            pass
    return res


def linked_file(root, rel):
    """A file a job output links to (path relative to `root`, or absolute), only inside the output's
    own folder and only text files."""
    try:
        f = (root / rel).resolve()
    except (OSError, ValueError):
        return None
    if root.resolve() in f.parents and f.suffix.lower() in TEXT_FILES and f.is_file():
        return f
    return None


class Handler(BaseHTTPRequestHandler):
    token = ""

    def log_message(self, fmt, *args):  # keep the launchd log quiet
        pass

    def send(self, code, body, title="Jobs", top="", bottom=""):
        base = f"/{self.token}"
        page = (f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,"
                f"initial-scale=1,viewport-fit=cover'><meta name=color-scheme content='light dark'>"
                f"<title>{html.escape(title)}</title><style>{CSS}</style>{pwa_head(base)}</head>"
                f"<body>{top or top_chrome(base)}{body}{bottom}</body></html>")
        self.raw(code, page.encode())

    def raw(self, code, data, ctype="text/html; charset=utf-8", cache="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", cache)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def as_is(self, p, top="", bottom=""):
        """Serve a finished HTML page (dashboard, system map) with the app chrome and its file path added."""
        page = p.read_text(errors="replace")
        head = pwa_head(f"/{self.token}")
        page = page.replace("</head>", head + "</head>", 1) if "</head>" in page else head + page
        if m := re.search(r"<body[^>]*>", page):
            page = page[:m.end()] + top + page[m.end():]
        else:
            page = top + page
        tail = PATH_BAR.format(html.escape(tilde(p))) + bottom
        page = page.replace("</body>", tail + "</body>", 1) if "</body>" in page else page + tail
        self.raw(200, page.encode())

    def do_POST(self):
        self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 4096))
        parts = [p for p in urllib.parse.urlsplit(self.path).path.split("/") if p]
        if len(parts) != 3 or parts[0] != self.token or parts[2] != "run" or parts[1] not in RUNNABLE:
            return self.send(404, "<p>Not found.</p>", "Not found")
        base, slug = f"/{self.token}", parts[1]
        err = start(slug)
        say(f"run now: {slug}: {err or 'started (or already running)'}")
        if err:
            return self.send(500, f"<p>Could not start it: {html.escape(err)}</p>", "Not started",
                             top=top_chrome(base, title="Not started", back=(f"{base}/", "Jobs")))
        self.send_response(303)  # back to the job list, which shows it running; a reload can't start it again
        self.send_header("Location", f"{base}/")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        parts = [p for p in url.path.split("/") if p]
        if not parts or parts[0] != self.token:
            return self.send(404, "<p>Not found.</p>", "Not found")
        base = f"/{self.token}"
        if parts[1:] == ["manifest.webmanifest"]:
            return self.raw(200, manifest(base).encode(), "application/manifest+json", "no-cache")
        if parts[1:] == ["sw.js"]:
            return self.raw(200, (ASSETS / "sw.js").read_bytes(), "text/javascript; charset=utf-8", "no-cache")
        if len(parts) == 2 and re.fullmatch(r"icon-(180|192|512)\.png", parts[1]):
            return self.raw(200, (ASSETS / parts[1]).read_bytes(), "image/png", "max-age=86400")
        if parts[1:] == ["map"]:
            if not SYSTEM_MAP.is_file():
                return self.send(404, "<p>No system map yet.</p>", "Not found", bottom=tab_bar(base, "map"))
            return self.as_is(SYSTEM_MAP, top_chrome(base, spacer=False, inside=False), tab_bar(base, "map"))
        js = jobs()
        if len(parts) == 1:
            up = {slug: running(slug) for slug in js}
            cards = "".join(
                f"<div class=job><div class=t><a href='{base}/{slug}'>{html.escape(j['name'])}</a>"
                f"{pill(slug, j, up[slug])}</div>"
                f"<div class=m>{html.escape(re.sub(r'^done: ', '', j.get('message', '')))}</div>"
                f"<div class=w>Last run {html.escape(j.get('finished') or '-')}</div>"
                f"{path_bar(j.get('open') or '-') if j.get('open') else ''}"
                f"<div class=links><a href='{base}/{slug}'>Output</a><a href='{base}/{slug}/log'>Log</a></div>"
                f"{run_box(base, slug, up[slug])}</div>"
                for slug, j in js.items())
            urls = [f"{base}/", f"{base}/map"] + [u for slug in js for u in (f"{base}/{slug}", f"{base}/{slug}/log")]
            refresh = ("<script>if(!document.getElementById('jv-offline')&&navigator.serviceWorker)"
                       "navigator.serviceWorker.ready.then(function(r){r.active&&r.active.postMessage("
                       f"{{type:'refresh',urls:{json.dumps(urls)}}})}})</script>")
            if any(up.values()):  # keep the running time and result current
                refresh += "<script>setTimeout(function(){location.reload()},20000)</script>"
            return self.send(200, f"<h1 class=big>Jobs</h1><p class=status>{len(js)} scheduled jobs · tap one for its output</p>"
                                  f"<div style='height:8px'></div>{cards}{refresh}", APP_NAME,
                             bottom=tab_bar(base, "jobs"))
        slug = parts[1]
        jobs_back = (f"{base}/", "Jobs")
        if slug not in js:
            return self.send(404, "<p>No such job.</p>", "Not found", top=top_chrome(base, title="Not found", back=jobs_back))
        j = js[slug]
        name = j["name"]
        up = running(slug)
        status = (f"<div class=status>{pill(slug, j, up)}"
                  f"<span>Last run {html.escape(j.get('finished') or '-')}</span></div>{run_box(base, slug, up)}")
        if len(parts) > 2 and parts[2] == "log":
            p = Path(j.get("log") or "")
            try:
                tail = "\n".join(p.read_text(errors="replace").splitlines()[-300:])
            except OSError as e:
                tail = f"cannot read {p}: {e}"
            top = top_chrome(base, title=f"{name} log", back=jobs_back, right=f"<a href='{base}/{slug}'>Output</a>")
            return self.send(200, f"{status}{path_bar(p, 'log')}<pre class=wrap>{html.escape(tail)}</pre>"
                                  "<script>scrollTo(0,document.body.scrollHeight)</script>", name + " log", top=top)
        top = top_chrome(base, title=name, back=jobs_back, right=f"<a href='{base}/{slug}/log'>Log</a>")
        out = Path(j.get("open") or "")
        root = out.parent

        def link_for(here):
            def link(href):
                href = urllib.parse.unquote(href.split("#")[0])
                f = linked_file(root, here.parent / href) if href and not href.startswith("/") else None
                if f:
                    return f"{base}/{slug}/file?p={urllib.parse.quote(str(f.relative_to(root.resolve())))}", ""
                return None, tilde(here.parent / href)
            return link

        if len(parts) > 2 and parts[2] == "file":
            rel = urllib.parse.parse_qs(url.query).get("p", [""])[0]
            f = linked_file(root, rel) if rel else None
            ftop = top_chrome(base, title=Path(rel).name or "File", back=(f"{base}/{slug}", name),
                              right=f"<a href='{base}/'>Jobs</a>")
            if not f:
                return self.send(404, "<p>That file can't be opened here (only text files in the "
                                      "output's folder).</p>", "Not found", top=ftop)
            text = f.read_text(errors="replace")
            here = root / rel
            body = markdown(text, link_for(here)) if f.suffix == ".md" else f"<pre>{html.escape(text)}</pre>"
            return self.send(200, f"{path_bar(here)}<div class=doc>{body}</div>", f.name, top=ftop)
        if out.suffix == ".html" and out.is_file():  # a job's own dashboard page (iPhone battery): serve as is
            dark = "color-scheme:dark" in out.read_text(errors="replace")[:4000]
            return self.as_is(out, top_chrome(base, title=name, back=jobs_back,
                                              right=f"<a href='{base}/{slug}/log'>Log</a>", dark=dark,
                                              inside=False))
        try:
            text = out.read_text(errors="replace")
        except OSError as e:
            return self.send(200, f"{status}{path_bar(out)}<p>Cannot read it: {html.escape(str(e))}</p>", name, top=top)
        body = markdown(text, link_for(out)) if out.suffix == ".md" else f"<pre>{html.escape(text)}</pre>"
        self.send(200, f"{status}{path_bar(out)}<div class=doc>{body}</div>", name, top=top)


def retry_pushes():
    if run_job.OUTBOX.exists() and any(run_job.OUTBOX.glob("*.json")) and run_job.online():
        if n := run_job.flush_outbox():
            say(f"re-sent {n} saved phone push(es)")


class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        err = sys.exc_info()[1]
        if isinstance(err, (ConnectionResetError, BrokenPipeError, TimeoutError)):
            return  # phone dropped the connection (left the page, lost signal): normal
        say(f"request from {client_address[0]} failed: {type(err).__name__}: {err}")


def bind(port, wait=10):
    """Start the server on the Tailscale IP, retrying until macOS has assigned it."""
    waiting = said = ""
    while True:
        ip = tailscale_ip()
        if not ip:
            if waiting != "ts":
                say("waiting for Tailscale to connect…")
                waiting = "ts"
            retry_pushes()
            time.sleep(60)
            continue
        try:
            return Server((ip, port), Handler), ip
        except OSError as e:
            why = "not on an interface yet" if e.errno == errno.EADDRNOTAVAIL else str(e)
            if said != why:
                say(f"can't bind {ip}:{port} ({why}); retrying every {wait}s")
                said = why
            waiting = "bind"
            time.sleep(wait)


def serve_local(port):
    """Also listen on 127.0.0.1 for `tailscale serve` (the HTTPS address). Tailscale's macOS app can't
    proxy to the Mac's own 100.x address (requests hang), only to localhost. Local programs only."""
    try:
        local = Server(("127.0.0.1", port), Handler)
    except OSError as e:
        say(f"can't bind 127.0.0.1:{port} ({e}); the HTTPS address won't work")
        return
    threading.Thread(target=local.serve_forever, daemon=True).start()
    say(f"serving on http://127.0.0.1:{port}/<token>/ (for tailscale serve → https)")


def main():
    cfg = json.loads(CONFIG.read_text())
    Handler.token = cfg["token"]
    port = cfg.get("port", 8787)
    serve_local(port)
    srv, ip = bind(port)
    say(f"serving on http://{ip}:{port}/<token>/")
    srv.timeout = 300
    while True:  # exit if the Tailscale IP goes away so launchd restarts us and we rebind
        srv.handle_request()
        retry_pushes()
        if tailscale_ip() != ip:
            say("Tailscale IP changed or disconnected; restarting")
            return 1


if __name__ == "__main__":
    sys.exit(main())
