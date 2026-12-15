# ETF Dashboard Deployment

This project is a static dashboard backed by CSV files in `outputs/`.

## GitHub Pages deployment

GitHub-hosted runners do not need a desktop session. All times below are
Beijing time (UTC+8); the schedule is best effort, not a realtime guarantee.

- The private collector runs the auction from 09:26 and checks it again at
  09:38 and during subsequent sessions. Market refreshes run roughly every
  half-hour during trading. The close runs at 16:20, with targeted recovery
  at 17:30, 19:30 and 22:00. Holidays are skipped using the exchange calendar.
- The independent public `leader-dip-daily.yml` job runs from 16:40, with
  multiple retries. It requires at least 95% coverage and a dated hot list.
- `deploy-pages.yml` publishes the site from main and compares the served
  bytes against the artifact. Pages must use the GitHub Actions source.
- `check-dashboard.yml` checks published data at 18:51 and 22:47. It retries
  missing deployments and leader snapshots. Investigate remaining errors in
  the private collector; do not advance timestamps by hand.

[Open the dashboard](https://zihengniu9.github.io/etf-rotation-desk/web/market_mode.html#data-health).
Morning data and the previous completed session have different expected
dates. Fund disclosures are quarterly, not daily trades. Keep both calendars
in sync with exchange announcements before each new year.

## Collection and access

In the private collector, **Collect market snapshots** runs in `verify`
mode by default for manual invocations. This performs real collection without
publishing. Use `live` for a session-aware rerun. Set the private repository
variable `CLOUD_ACTIVE` to `true` to enable scheduled runs, or `false`
to pause them. Check the Actions usage quota on the private account. Keep
market credentials and unpublished strategies out of this public repository.

Collection uses a reviewed source revision, a separate publish job, and a
repository-scoped deploy key. When changing the collector code, review and
update `source.sha` in the private repository, then run verification.
Only checked, tracked public data files may be uploaded; the publishing
job refuses concurrent changes to the same file.

## Emergency Windows fallback

Pause the private schedule and wait for active jobs to finish first. Sync the
local repository with main. This fallback needs the original Windows account,
local strategy scripts, user-level IWENCAI_API_KEY and the authenticated
local tun tunnel. Never write credentials in source files.

```powershell
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File scripts\install_dashboard_tasks.ps1
```

This registers the hidden Morning, Intraday and Close tasks, not the retired
financial factor job. Logs are in `outputs/task_*.log`. To return to the
cloud, run verify, confirm the live publication and the public status check,
then disable those three Windows tasks. Do not delete the local snapshots.

## News Gate

`python scripts/update_news_signal.py` collects public news from CLS, Eastmoney,
and Sina independently. Collection pages backward to the last 24 hours, up to
2,500 records per source. Source status and actual oldest/newest timestamps are
written to `outputs/news_signal.json`; hitting the cap is not full coverage.
These are real headlines, not the sample image bundled with the feature.

The morning task, half-hour intraday tasks, and 16:20 close task
also refresh news. The morning trigger is after the auction, not before 09:25.
The news card is advisory: keyword classification is not verification of an
announcement or an investment recommendation. Positive news cannot unlock an
otherwise blocked mode. Failed, invalid-dated, and older-than-24-hour news is
excluded from mode decisions. Coverage and source failures remain visible.
