---
name: mac-fix
description: >-
  Diagnose and fix a problem on the user's Mac or iPhone setup (an app misbehaving, macOS settings,
  remote access over Tailscale/SSH/Mosh/VNC, notifications, permissions, Homebrew, disk or battery)
  and record the fix. Use when the user reports something on the Mac or phone setup is broken,
  glitchy, slow, or "stopped working". Not for bugs in code (use a debugging skill) or scheduled
  jobs (use check-jobs).
---

# Mac Fix

The user: 14" MacBook Pro M2 Pro (32 GB, macOS, zsh) + iPhone 13 Pro, both on Tailscale; prompts
this folder from the phone over Termius (Mosh + tmux). Details live in `memory/MEMORY.md`.

## 1. Check past fixes first

`python3 scripts/assistant.py search "<symptom keyword>"`, and read the matching topic note.
Notes so far: [remote access](../../../notes/topics/iphone-remote-access-tailscale.md),
[Chrome tiling](../../../notes/topics/chrome-macos-window-tiling.md),
[Quick Look code/Markdown](../../../notes/topics/quick-look-code-markdown.md). If a past fix covers it,
apply that and stop.

## 2. Diagnose before changing anything

- Get the exact symptom, when it started, and what changed then (an update, a new app, a setting).
  Check versions and dates yourself instead of asking:
  `sw_vers`, app version (`mdls -name kMDItemVersion /Applications/X.app`), `brew info <pkg>`, the
  app's update date, `log show --last 1h --predicate 'process == "X"' | tail`.
- Reproduce it if you can (AppleScript, a command, a test notification), so you can prove the fix.
- Change one thing at a time and re-test.
- Separate "fixed" from "waiting on a vendor" (e.g. a bug in a Chrome build). For the second, add a
  dated TODO: "after X updates past <version>, check whether <symptom> is gone".

## 3. Known gotchas on this Mac

| Area | Gotcha |
|---|---|
| `sudo` | Can't prompt for a password through the AI tool's shell or Claude's `!` prefix ("a terminal is required"). Give the user the exact command to run in a separate Terminal/Termius tab, or use the System Settings path. |
| Privacy (TCC) | Background jobs and new binaries are blocked from `~/Desktop`/`~/Documents` until allowed, and may hang on an on-screen "Allow" prompt. Homebrew Python 3.13 is allowed; `/bin/bash` is not. |
| Homebrew | `brew upgrade` changes Cellar paths and removed `/opt/homebrew/bin/python3` (2026-11-14). Point at `/opt/homebrew/opt/<formula>/…` paths. Firewall exceptions keyed to a Cellar path (mosh-server) must be re-added after upgrades. |
| Mosh / Termius | mosh-server needs a UTF-8 locale: server command `LANG=en_US.UTF-8 /opt/homebrew/bin/mosh-server`. The firewall is on, so UDP 60000–61000 needs the mosh-server exception. |
| SSH | Key-only since 2026-11-28 (`/etc/ssh/sshd_config.d/100-keys-only.conf`). "Permission denied (publickey)" = that Termius host has no key attached. |
| VNC | RealVNC needs the legacy "VNC viewers may control screen with password" option, else macOS answers `RFB 003.889`. |
| Notifications | `terminal-notifier` exit 3 = blocked in System Settings → Notifications. |
| Chrome scripting | Gmail enforces TrustedHTML: use `innerText`/DOM nodes, not `innerHTML`. |
| RAM | Judge by Memory Pressure, swap (`sysctl vm.swapusage`) and `memory_pressure`, not "Memory Used". 21/32 GB with 0 swap was healthy (2026-11-28). |
| App Translocation | An app still carrying `com.apple.quarantine` runs from `/private/var/folders/.../AppTranslocation/` and may not self-update (VS Code, 2026-11-28). Check with `xattr -l`. |
| iPhone over Wi-Fi from scripts | Python connecting straight to the iPhone's LAN IP gets `Errno 65 No route to host` (Local Network privacy; even with Python allowed, even from launchd). The iPhone refuses lockdown over Tailscale. Use pymobiledevice3 `create_using_usbmux(connection_type="Network")` (Apple's usbmuxd makes the Wi-Fi hop). usbmuxd only sees the phone on Wi-Fi if its **Private Wi-Fi Address is Off** for that network (it matches the real MAC). See `notes/topics/iphone-battery-report-shortcut.md`. |
| Quick Look | Old `.qlgenerator` plugins no longer load; previews need app extensions (open the app once, then `qlmanage -r`). Check with `pluginkit -m -p com.apple.quicklook.preview`. |
| Chrome local LAN (`192.168.x.x`) | Chrome updates/web-app shims create duplicate "Google Chrome" entries in System Settings → Privacy & Security → Local Network; if the active build's entry is off, Chrome fails while Safari (exempt) works. Enable all Chrome entries (or toggle off→on) and `⌘Q` restart Chrome. |

Add each new gotcha you confirm to this table (one line).

## 4. Safety

- Ask before: deleting files (move to `~/.Trash/<name>-<date>` instead), uninstalling apps,
  editing `/etc` or security settings (firewall, SSH, sharing), turning off FileVault, the
  firewall, 2FA or other protections, or opening a port beyond Tailscale.
- Never weaken remote-access security to fix a convenience problem without saying what it costs.

## 5. Record the result

- Reusable fix → update the matching topic note or create `notes/topics/<slug>.md` (symptom,
  cause, fix commands, how to verify, how to undo) and add it to `notes/INDEX.md`.
- Log it: `python3 scripts/assistant.py log "<symptom> → <cause> → <fix>"`.
- Changed setup facts (new app, setting, device) → `memory/MEMORY.md` → User Profile.
- Reply with: cause, what you changed, how you verified it, anything left for the user.
