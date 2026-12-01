# qbittorrent-agent

Looks after the torrents in a qBittorrent instance:

- **Removes finished torrents with their data:** once a torrent's ratio reaches `MAX_RATIO` (default 1.0), or
  `MAX_AGE_DAYS` (default 15) days after it was added, whichever comes first. Each removal is posted to Discord
  with the reason, the ratio, the date added and the space freed.
- **Posts a daily report** at `REPORT_HOUR` (default 08:00): every torrent with its ratio, when it was added and
  when it goes.

It runs as a Docker container and talks to the qBittorrent Web API v2. It checks every `CHECK_MINUTES`
(default 15).

## The rules

- Only a **finished** torrent is ever removed: one qBittorrent shows as seeding, queued for seeding or stopped
  after completing. A torrent that is still downloading, checking, moving or in error is left alone, however
  old it is. Past `MAX_AGE_DAYS` it is listed in the report under *Past 15 days but not finished*.
- A torrent with a tag in `KEEP_TAGS` (default `keep`) is never removed.
- The ratio rule wins when both apply. `MAX_RATIO=0` or `MAX_AGE_DAYS=0` turns that rule off.
- Removal goes through qBittorrent's own delete (`deleteFiles=true`), so only files qBittorrent owns are
  removed. The agent then reads the list again: a torrent that is still there gets one warning and is tried
  again at every check.
- While qBittorrent can't be read, nothing is removed. You get one error message, and a *Resolved* message
  when it answers again.
- `REMOVE=false` removes nothing: the report says which torrents would be removed now.
- Leave qBittorrent's own seeding limits off, so the two don't race.

## The daily report

```
🧲 qBittorrent: 3 torrents, 43.3 GB

🌱 Seeding
`Some Game.nup` · ratio 0.36 · added Nov 19 (12 d) · 14.9 GB · removed Dec 04 unless it reaches 1.0 first
`Another Game.nup` · ratio 0.00 · added Dec 01 (0 d) · 21.6 GB · removed Dec 16 unless it reaches 1.0 first
`Keeper.iso` · ratio 2.10 · added Oct 02 (60 d) · 6.8 GB · kept: tagged keep

⚠️ Past 15 days but not finished
`Stuck.iso` · 40% · added Nov 01 (30 d) · 4.0 GB

🗑️ Removed since the last report
`Old Game.nup` · ratio reached 1.0 · ratio 1.02 · freed 7.1 GB
```

A new deployment sends its first report at the next `REPORT_HOUR`; the removal check starts at once.

## Bus tools

| Tool | What it does |
|---|---|
| `qbit_status` | Every torrent with its state, ratio, date added, age, size and what will happen to it, the settings, and the removals since the last report (read-only) |
| `agent_status`, `agent_last_diagnosis` | The agent's revision, uptime and open problems (read-only) |
| `agent_run_check` | Runs the removal check and posts the report now. It can remove torrents, so it goes through approval |

## Doing a run by hand

```bash
docker exec qbittorrent-agent python -m qbittorrent_agent check           # changes nothing, prints each torrent's fate
docker exec qbittorrent-agent touch /var/lib/qbittorrent-agent/run-now    # a real check and report, within a minute
```

## Deployment

Every push to `main` runs the tests, then deploys to the Docker host with `agent-deploy`, a small root-owned
script that builds the image and replaces the container. To run it elsewhere, build the `Dockerfile` and pass the
settings in `.env.example`. State (removals since the last report, problems already reported, unsent messages)
is in the `qbittorrent-agent-data` volume.

### Secrets and variables

| Kind | Name | |
|---|---|---|
| variable | `QBIT_URL` | Required. The Web UI, e.g. `http://qbittorrent.lan:8080` |
| secret | `NOTIFY_URLS` | Required. Discord webhook or Apprise URLs |
| variable / secret | `QBIT_USERNAME` / `QBIT_PASSWORD` | Only if the Web UI asks this host for a login |
| secret | `AGENT_BUS_TOKEN` | Bearer token for the agent bus; empty turns it off |
| secret | `APPROVAL_NOTIFY_URLS` | Audit channel for actions; without it `agent_run_check` always refuses |
| variable | `AGENT_HOST` | Docker host to deploy to; empty means no deploy |
| variable | `PRIORITY` | `high` or `low`: which runner deploys |
| variable | `BUS_HOST_PORT` | Host port for the bus |
| variable | `APPROVAL_MODE` | `client` (the assistant's buttons) or `code` |
| variable | `REPORT_HOUR`, `CHECK_MINUTES`, `MAX_RATIO`, `MAX_AGE_DAYS`, `KEEP_TAGS`, `REMOVE`, `AGENT_BUS_PORT` | Optional; see `.env.example` |
