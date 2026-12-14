# Photon dataset refresh (Owner-run)

A weekly, standalone refresh of the worldwide Photon database on the Owner's
self-hosted Photon server (Location Services, decisions D-22 and D-23;
[Location Services §21.11](../architecture/location-services.md)).

The Owner installs and runs everything here on the Photon host. MyKhaya has
no SSH, filesystem or remote-execution access to that host, and nothing here
grants any. MyKhaya only reads the dataset date from Photon's `/status`
during scheduled monitoring; see the PCC Location Services **Dataset** card.

Files (in `infrastructure/photon/`):

| File | Install as |
|---|---|
| `photon-refresh.sh` | `/usr/local/sbin/photon-refresh.sh` (root, 0755) |
| `photon-refresh.conf.example` | `/etc/photon-refresh.conf` (root, 0640), edited for this host |
| `photon-refresh.service` | `/etc/systemd/system/photon-refresh.service` |
| `photon-refresh.timer` | `/etc/systemd/system/photon-refresh.timer` |

## Compatibility

- Installed: Photon 1.3.0, worldwide database, shared by DEV and PROD.
- Dumps must match the installed major version. Use the Photon 1.x dump
  (`photon-db-planet-1.0-latest.tar.bz2`). The script refuses a dump whose
  name or configured major does not match `PHOTON_VERSION`.
- Upstream notes say 1.x dumps since 1.1.0 need at least Photon 1.0.1. Before
  an upgrade of Photon itself, re-read the release notes; that upgrade is
  outside this procedure.

## One-time layout step

The script switches datasets by repointing one symlink, so Photon must read
its data through it:

```text
/srv/photon/                 PHOTON_BASE_DIR
  releases/<UTC stamp>/photon_data/
  current -> releases/<UTC stamp>
  staging/   state/   (history.jsonl, applied, refresh.lock)
```

1. Stop Photon.
2. Move the existing working database to
   `/srv/photon/releases/initial/photon_data`. Do not copy over it.
3. `ln -s /srv/photon/releases/initial /srv/photon/current`.
4. Change the Photon unit so Photon reads `-data-dir /srv/photon/current`.
5. Start Photon and confirm `/status` and a test search, then
   `systemctl daemon-reload`.

## What each run does

1. Takes an exclusive lock. A second run exits with code 75.
2. Reads the upstream dump's headers and published `.md5` over HTTPS. If the
   MD5 equals the last applied one, it records `up_to_date` and stops.
3. Checks version compatibility (above).
4. Checks free space for the download, the extracted copy
   (`EXTRACT_FACTOR` × download) and `MARGIN_GB`.
5. Downloads into `staging/` over HTTPS (retries). The file is named by the
   published MD5, so an interrupted download of the same dump resumes on the
   next run, and anything else left in `staging/` is removed first. It checks
   the MD5. MD5 detects corruption; it does **not** prove authenticity, which
   rests on HTTPS to the configured upstream host.
6. Lists the archive and requires only `photon_data/` entries, with no
   absolute or `..` paths. It then extracts into a new `releases/<stamp>/`.
   The working database is never written to.
7. Stops Photon, repoints `current` atomically, starts Photon.
8. Validates:
   - `/status` answers, and its date has not gone backwards;
   - fixed public searches (London, Eiffel Tower, Sydney Opera House,
     Edinburgh Castle) return the expected place among the first five.

   On failure it repoints to the previous release, restarts and revalidates.
   It records `rolled_back` (or `rolled_back_unhealthy`) and exits 1. The new
   release is kept for inspection.
9. Keeps the previous release for rollback and prunes older ones
   (`KEEP_RELEASES`). It appends one JSON line to `state/history.jsonl`
   (times, outcome, step, release, dump date, MD5). No search queries or
   customer data are ever recorded.

Exit codes: 0 success or up to date; 1 refresh failed (rolled back, or
nothing switched); 2 configuration or precondition problem (for example not
enough disk, or a version mismatch); 75 already running.

## Install and schedule

```sh
sudo install -m 0755 photon-refresh.sh /usr/local/sbin/photon-refresh.sh
sudo install -m 0640 photon-refresh.conf.example /etc/photon-refresh.conf   # then edit
sudo install -m 0644 photon-refresh.service photon-refresh.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start photon-refresh.service      # first run, watched
journalctl -u photon-refresh.service -f
sudo systemctl enable --now photon-refresh.timer # weekly, Monday ~03:30-04:00
systemctl list-timers photon-refresh.timer
```

## Monitoring during the switch

Photon is unavailable while it restarts on a worldwide database. Location
search then says it is unavailable, and manual entry keeps working. If the
restart takes longer than three `location.photon` check intervals (about 6
minutes at 120 s), MyKhaya opens an automated Location Services incident in
each environment.

What the public status page can show (tested in
`test_location_monitoring.py`):

| Public reporting | Location Services row | Overall banner | Core services |
|---|---|---|---|
| No override, restart over ~6 minutes | Partial Outage | "Partial service disruption" (external services are capped at Partial) | Operational |
| Override: Publish **Maintenance** | Maintenance | "Scheduled maintenance in progress" | Operational |
| Override: **Suppress** | Operational | No change | Operational |

None of these reports a platform-wide outage. Note that the Maintenance
banner wording is generic: it does not name Location Services, although only
that row changes.

No recurring maintenance override is required (D-22, amended by the Owner
on 14 December 2026): normal monitoring stays in place. PCC (Health → Public
reporting overrides) offers one-off overrides, with an expiry of 5 minutes to
7 days, when wanted. So:

- **Timer runs (recommended default):** no override. Most restarts finish
  well inside 6 minutes and nothing is published. If an incident does open,
  resolve it with a reason after checking the run's history.
- **Watched manual run, or a known slow switch:** create a short one-off
  **Suppress** override for Location Services (for example 30 minutes)
  before starting, in each environment. Suppress, not Maintenance, avoids the
  generic maintenance banner for a single external row.
- Never leave a long Suppress override in place to cover the weekly timer:
  it would hide a real Photon failure.

## Manual rollback

If a switched dataset misbehaves later:

```sh
sudo systemctl stop photon
ls -1 /srv/photon/releases            # choose the previous release
sudo ln -sfn /srv/photon/releases/<previous> /srv/photon/current.next
sudo mv -Tf /srv/photon/current.next /srv/photon/current
sudo systemctl start photon
curl -s http://127.0.0.1:2322/status
```

Then disable the timer (`systemctl disable --now photon-refresh.timer`) until
the cause is understood. Delete a release directory only after confirming it
is not `current`.

## History

`state/history.jsonl`: one line per run. Keep or rotate it under the host's
normal log policy; it holds no personal data.
