# Orbit (mini search engine)

Orbit is a tiny Flask + SQLite search engine:

- Crawl web pages into `database.db`
- Index with SQLite FTS5 (BM25 ranking)
- Search with snippets + highlighted matches
- Optional background auto-crawler

## Setup

```bash
pip install -r requirements.txt
```

## Crawl (build the index)

```bash
python crawler.py --seed http://example.com --max-pages 50 --same-host
```

## Run

```bash
python main.py
```

Open `http://127.0.0.1:5000`.

## Auto-crawler (optional)

When running `python main.py`, Orbit can crawl in the background.

It uses seeds from the Admin panel first (see below). If none are enabled there, it falls back to `Orbit_SEEDS`.

Background crawl settings:

- `Orbit_SEEDS` (space-separated URLs)
- `Orbit_CRAWL_INTERVAL_S` (default `600`)
- `Orbit_CRAWL_MAX_PAGES` (default `50`)
- `Orbit_CRAWL_SAME_HOST` (default `true`)
- `Orbit_CRAWL_DELAY_S` (default `0.25`)

Example:

```bash
set Orbit_SEEDS=http://example.com
python main.py
```

## Admin panel (seed list)

Open `http://127.0.0.1:5000/admin` to add/enable/disable/delete seed URLs.

Optional protection:

- Set `Orbit_ADMIN_TOKEN` to require login.
- Set `Orbit_SECRET_KEY` so sessions stay stable across restarts.
