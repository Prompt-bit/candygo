import argparse
import os
import sqlite3

from crawler_engine import crawl


def main() -> int:
    p = argparse.ArgumentParser(description="CandyGO crawler + indexer (SQLite FTS5).")
    base_dir = os.path.dirname(os.path.abspath(__file__))
    default_db = os.path.join(base_dir, "database.db")
    p.add_argument(
        "--db",
        default=default_db,
        help="SQLite database path (default: database.db)",
    )
    p.add_argument(
        "--seed",
        action="append",
        required=True,
        help="Seed URL (repeatable)",
    )
    p.add_argument("--max-pages", type=int, default=100, help="Max pages to index")
    p.add_argument(
        "--same-host",
        action="store_true",
        help="Only follow links on the same host as the seeds",
    )
    p.add_argument("--delay", type=float, default=0.25, help="Delay between requests (s)")

    args = p.parse_args()

    with sqlite3.connect(args.db) as conn:
        stats = crawl(
            conn,
            seeds=args.seed,
            max_pages=max(1, args.max_pages),
            same_host=bool(args.same_host),
            delay_s=max(0.0, args.delay),
        )
        print(f"Done. Indexed {stats.indexed} pages (visited {stats.visited}).")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
