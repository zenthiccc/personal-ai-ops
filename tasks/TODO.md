# Task Tracker (EXAMPLE)

> Example file. The real task list is private. `weekly_review.py` reads the dated items below to
> find stale tasks, and the `check-jobs` skill ticks off "check that the job ran" items.

## In Progress

## Inbox / Next Up
- [ ] [2026-12-04] Check the first scheduled showcase sync pushed to GitHub: say "check the jobs"
- [ ] [2026-12-01] Example task with the date it was added, so the weekly review can flag it when stale

## Recurring & Scheduled
- [ ] **Job Scout (launchd `com.example.job-scout`)**: daily 07:00. Stop: `launchctl bootout gui/$(id -u)/com.example.job-scout`
- [ ] **iPhone battery (launchd `com.example.iphone-battery`)**: daily 08:30
- [ ] **Projects sync / Mac health / backup / showcase sync**: every 3 days (`run_job.py --every-days 3`)
- [ ] **Weekly review (launchd `com.example.weekly-review`)**: Saturdays 10:00
- [ ] **Job viewer (launchd `com.example.job-viewer`)**: always on (KeepAlive), Tailscale only

## Completed
- [x] [2026-11-27] Example of a finished task
