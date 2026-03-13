# CandyGO (mini search engine)

CandyGO is a tiny Flask + SQLite search engine:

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

When running `python main.py`, CandyGO can crawl in the background.

It uses seeds from the Admin panel first (see below). If none are enabled there, it falls back to `CANDYGO_SEEDS`.

Background crawl settings:

- `CANDYGO_SEEDS` (space-separated URLs)
- `CANDYGO_CRAWL_INTERVAL_S` (default `600`)
- `CANDYGO_CRAWL_MAX_PAGES` (default `50`)
- `CANDYGO_CRAWL_SAME_HOST` (default `true`)
- `CANDYGO_CRAWL_DELAY_S` (default `0.25`)

Example:

```bash
set CANDYGO_SEEDS=http://example.com
python main.py
```

## Admin panel (seed list)

Open `http://127.0.0.1:5000/admin` to add/enable/disable/delete seed URLs.

Optional protection:

- Set `CANDYGO_ADMIN_TOKEN` to require login.
- Set `CANDYGO_SECRET_KEY` so sessions stay stable across restarts.

