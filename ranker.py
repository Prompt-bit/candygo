import re
import sqlite3
from datetime import datetime, timezone
from urllib.parse import urlparse


_WORD_RE = re.compile(r"[a-zA-Z0-9]+")
_PHRASE_RE = re.compile(r"\"([^\"]+)\"")


def _favicon_url(page_url: str) -> str | None:
    try:
        p = urlparse(page_url)
        if p.scheme not in {"http", "https"} or not p.netloc:
            return None
        return f"{p.scheme}://{p.netloc}/favicon.ico"
    except Exception:
        return None


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")

    _ensure_pages_table(conn)
    _ensure_fts(conn)
    _ensure_vocab(conn)
    _ensure_seeds(conn)
    _ensure_shortcuts(conn)


def _ensure_pages_table(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='pages'"
    ).fetchone()

    if row is None:
        conn.execute(
            """
            CREATE TABLE pages (
                id INTEGER PRIMARY KEY,
                title TEXT NOT NULL,
                url TEXT NOT NULL UNIQUE,
                content TEXT NOT NULL,
                image_url TEXT,
                image_alt_text TEXT,
                image_source_page TEXT,
                video_url TEXT,
                video_thumbnail TEXT,
                video_title TEXT,
                video_source TEXT,
                video_duration TEXT,
                fetched_at TEXT
            )
            """
        )
        return

    cols = [r[1] for r in conn.execute("PRAGMA table_info(pages)").fetchall()]
    if "id" in cols and "url" in cols:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS pages_url_unique ON pages(url)"
        )
        for col_name, col_def in (
            ("image_url", "TEXT"),
            ("image_alt_text", "TEXT"),
            ("image_source_page", "TEXT"),
            ("video_url", "TEXT"),
            ("video_thumbnail", "TEXT"),
            ("video_title", "TEXT"),
            ("video_source", "TEXT"),
            ("video_duration", "TEXT"),
            ("fetched_at", "TEXT"),
        ):
            if col_name not in cols:
                conn.execute(f"ALTER TABLE pages ADD COLUMN {col_name} {col_def}")
        return

    # Migrate legacy schema: (title, url, content) with no primary key.
    conn.executescript(
        """
        ALTER TABLE pages RENAME TO pages_old;
        CREATE TABLE pages (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            url TEXT NOT NULL UNIQUE,
            content TEXT NOT NULL,
            image_url TEXT,
            fetched_at TEXT
        );
        INSERT OR IGNORE INTO pages(title, url, content)
        SELECT title, url, content FROM pages_old;
        DROP TABLE pages_old;
        """
    )


def _ensure_fts(conn: sqlite3.Connection) -> None:
    desired_tokenize = "unicode61"
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='pages_fts'"
    ).fetchone()

    created = row is None
    needs_recreate = False
    if row is not None:
        sql = (row[0] or "").lower()
        needs_recreate = f"tokenize='{desired_tokenize}'" not in sql

    if created or needs_recreate:
        conn.executescript(
            """
            DROP TRIGGER IF EXISTS pages_ai;
            DROP TRIGGER IF EXISTS pages_ad;
            DROP TRIGGER IF EXISTS pages_au;
            DROP TABLE IF EXISTS pages_fts;
            """
        )
        conn.execute(
            f"""
            CREATE VIRTUAL TABLE pages_fts USING fts5(
                title,
                url,
                content,
                content='pages',
                content_rowid='id',
                tokenize='{desired_tokenize}'
            )
            """
        )
        created = True

    conn.executescript(
        """
        CREATE TRIGGER IF NOT EXISTS pages_ai AFTER INSERT ON pages BEGIN
            INSERT INTO pages_fts(rowid, title, url, content)
            VALUES (new.id, new.title, new.url, new.content);
        END;
        CREATE TRIGGER IF NOT EXISTS pages_ad AFTER DELETE ON pages BEGIN
            INSERT INTO pages_fts(pages_fts, rowid, title, url, content)
            VALUES ('delete', old.id, old.title, old.url, old.content);
        END;
        CREATE TRIGGER IF NOT EXISTS pages_au AFTER UPDATE ON pages BEGIN
            INSERT INTO pages_fts(pages_fts, rowid, title, url, content)
            VALUES ('delete', old.id, old.title, old.url, old.content);
            INSERT INTO pages_fts(rowid, title, url, content)
            VALUES (new.id, new.title, new.url, new.content);
        END;
        """
    )

    if created:
        conn.execute("INSERT INTO pages_fts(pages_fts) VALUES ('rebuild')")


def _ensure_vocab(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        DROP TABLE IF EXISTS pages_fts_vocab;
        CREATE VIRTUAL TABLE pages_fts_vocab USING fts5vocab(pages_fts, 'row');
        """
    )


def _ensure_seeds(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS crawl_seeds (
            id INTEGER PRIMARY KEY,
            url TEXT NOT NULL UNIQUE,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """
    )


def get_seeds(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, url, enabled, created_at FROM crawl_seeds ORDER BY id DESC"
    ).fetchall()
    out: list[dict] = []
    for r in rows:
        enabled = int(r[2]) if not isinstance(r, sqlite3.Row) else int(r["enabled"])
        out.append(
            {
                "id": r[0] if not isinstance(r, sqlite3.Row) else r["id"],
                "url": r[1] if not isinstance(r, sqlite3.Row) else r["url"],
                "enabled": bool(enabled),
                "created_at": r[3] if not isinstance(r, sqlite3.Row) else r["created_at"],
            }
        )
    return out


def add_seed(conn: sqlite3.Connection, url: str) -> None:
    u = (url or "").strip()
    if not (u.startswith("http://") or u.startswith("https://")):
        return
    created_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO crawl_seeds(url, enabled, created_at)
        VALUES (?, 1, ?)
        ON CONFLICT(url) DO UPDATE SET enabled = 1
        """,
        (u, created_at),
    )


def toggle_seed(conn: sqlite3.Connection, seed_id: int) -> None:
    conn.execute(
        """
        UPDATE crawl_seeds
        SET enabled = CASE enabled WHEN 1 THEN 0 ELSE 1 END
        WHERE id = ?
        """,
        (int(seed_id),),
    )


def delete_seed(conn: sqlite3.Connection, seed_id: int) -> None:
    conn.execute("DELETE FROM crawl_seeds WHERE id = ?", (int(seed_id),))


def pages_count(conn: sqlite3.Connection) -> int:
    try:
        return int(conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0])
    except Exception:
        return 0


def last_fetched_at(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute(
            "SELECT fetched_at FROM pages WHERE fetched_at IS NOT NULL ORDER BY fetched_at DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return row[0] if not isinstance(row, sqlite3.Row) else row["fetched_at"]
    except Exception:
        return None


def _ensure_shortcuts(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS shortcuts (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            url TEXT NOT NULL UNIQUE,
            keywords TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        )
        """
    )

    created_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO shortcuts(title, url, keywords, enabled, created_at)
        VALUES (?, ?, ?, 1, ?)
        """,
        ("YouTube", "https://www.youtube.com/", "youtube video music", created_at),
    )


def get_shortcuts(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT id, title, url, keywords, enabled, created_at FROM shortcuts ORDER BY id DESC"
    ).fetchall()
    out: list[dict] = []
    for r in rows:
        if isinstance(r, sqlite3.Row):
            out.append(
                {
                    "id": int(r["id"]),
                    "title": r["title"],
                    "url": r["url"],
                    "keywords": r["keywords"],
                    "enabled": bool(int(r["enabled"])),
                    "created_at": r["created_at"],
                }
            )
        else:
            out.append(
                {
                    "id": int(r[0]),
                    "title": r[1],
                    "url": r[2],
                    "keywords": r[3],
                    "enabled": bool(int(r[4])),
                    "created_at": r[5],
                }
            )
    return out


def add_shortcut(conn: sqlite3.Connection, title: str, url: str, keywords: str) -> None:
    t = (title or "").strip() or url.strip()
    u = (url or "").strip()
    if not (u.startswith("http://") or u.startswith("https://")):
        return
    k = (keywords or "").strip()
    created_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO shortcuts(title, url, keywords, enabled, created_at)
        VALUES (?, ?, ?, 1, ?)
        ON CONFLICT(url) DO UPDATE SET
            title = excluded.title,
            keywords = excluded.keywords,
            enabled = 1
        """,
        (t, u, k, created_at),
    )


def toggle_shortcut(conn: sqlite3.Connection, shortcut_id: int) -> None:
    conn.execute(
        """
        UPDATE shortcuts
        SET enabled = CASE enabled WHEN 1 THEN 0 ELSE 1 END
        WHERE id = ?
        """,
        (int(shortcut_id),),
    )


def delete_shortcut(conn: sqlite3.Connection, shortcut_id: int) -> None:
    conn.execute("DELETE FROM shortcuts WHERE id = ?", (int(shortcut_id),))


def search_shortcuts(conn: sqlite3.Connection, user_query: str, *, limit: int = 3) -> list[dict]:
    q = (user_query or "").strip().lower()
    if not q:
        return []

    rows = conn.execute(
        """
        SELECT id, title, url, keywords
        FROM shortcuts
        WHERE enabled = 1
          AND (
            lower(title) LIKE '%' || ? || '%'
            OR lower(url) LIKE '%' || ? || '%'
            OR lower(keywords) LIKE '%' || ? || '%'
          )
        ORDER BY
          CASE WHEN lower(title) LIKE ? || '%' THEN 0 ELSE 1 END,
          id DESC
        LIMIT ?
        """,
        (q, q, q, q, int(limit)),
    ).fetchall()

    out: list[dict] = []
    for r in rows:
        if isinstance(r, sqlite3.Row):
            favicon_url = _favicon_url(r["url"])
            out.append(
                {
                    "title": r["title"],
                    "url": r["url"],
                    "keywords": r["keywords"],
                    "favicon_url": favicon_url,
                    "thumb_url": favicon_url,
                    "thumb_kind": "favicon",
                }
            )
        else:
            favicon_url = _favicon_url(r[2])
            out.append(
                {
                    "title": r[1],
                    "url": r[2],
                    "keywords": r[3],
                    "favicon_url": favicon_url,
                    "thumb_url": favicon_url,
                    "thumb_kind": "favicon",
                }
            )
    return out


def _to_fts_query(user_query: str) -> str:
    q = (user_query or "").strip()
    if not q:
        return ""

    parts: list[str] = []
    for phrase in _PHRASE_RE.findall(q):
        phrase = " ".join(_WORD_RE.findall(phrase.lower()))
        if phrase:
            escaped = phrase.replace('"', '""')
            parts.append(f'"{escaped}"')

    q_wo_phrases = _PHRASE_RE.sub(" ", q)
    for w in _WORD_RE.findall(q_wo_phrases.lower()):
        if w:
            parts.append(w)

    if not parts:
        return ""
    return " AND ".join(parts)


def search_pages(
    conn: sqlite3.Connection, user_query: str, *, limit: int = 10, offset: int = 0
) -> tuple[list[dict], int]:
    fts_query = _to_fts_query(user_query)
    if not fts_query:
        return ([], 0)

    cur = conn.cursor()
    try:
        total = cur.execute(
            "SELECT COUNT(*) FROM pages_fts WHERE pages_fts MATCH ?",
            (fts_query,),
        ).fetchone()[0]

        rows = cur.execute(
            """
            SELECT
                p.url AS url,
                p.title AS title,
                p.image_url AS image_url,
                snippet(pages_fts, 2, '<mark>', '</mark>', '…', 18) AS snippet,
                bm25(pages_fts, 2.0, 1.0, 1.0) AS score
            FROM pages_fts
            JOIN pages p ON p.id = pages_fts.rowid
            WHERE pages_fts MATCH ?
            ORDER BY score
            LIMIT ? OFFSET ?
            """,
            (fts_query, int(limit), int(offset)),
        ).fetchall()
    except sqlite3.OperationalError:
        return ([], 0)

    items: list[dict] = []
    for r in rows:
        image_url = r["image_url"]
        favicon_url = _favicon_url(r["url"])
        thumb_url = image_url or favicon_url
        items.append(
            {
                "url": r["url"],
                "title": r["title"],
                "image_url": image_url,
                "favicon_url": favicon_url,
                "thumb_url": thumb_url,
                "thumb_kind": "image" if image_url else "favicon",
                "snippet": r["snippet"],
                "score": r["score"],
            }
        )
    return (items, int(total))


def suggest_terms(conn: sqlite3.Connection, prefix: str, *, limit: int = 8) -> list[str]:
    p = (prefix or "").strip().lower()
    if len(p) < 2:
        return []

    like = p.replace("%", r"\%").replace("_", r"\_") + "%"
    rows = conn.execute(
        """
        SELECT term
        FROM pages_fts_vocab
        WHERE term LIKE ? ESCAPE '\\'
        ORDER BY cnt DESC, term
        LIMIT ?
        """,
        (like, int(limit)),
    ).fetchall()
    return [r[0] for r in rows]


def upsert_page(
    conn: sqlite3.Connection,
    *,
    title: str,
    url: str,
    content: str,
    image_url: str | None = None,
    image_alt_text: str | None = None,
    image_source_page: str | None = None,
    video_url: str | None = None,
    video_thumbnail: str | None = None,
    video_title: str | None = None,
    video_source: str | None = None,
    video_duration: str | None = None,
) -> None:
    fetched_at = datetime.now(timezone.utc).isoformat()
    conn.execute(
        """
        INSERT INTO pages(
            title,
            url,
            content,
            image_url,
            image_alt_text,
            image_source_page,
            video_url,
            video_thumbnail,
            video_title,
            video_source,
            video_duration,
            fetched_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(url) DO UPDATE SET
            title = excluded.title,
            content = excluded.content,
            image_url = excluded.image_url,
            image_alt_text = excluded.image_alt_text,
            image_source_page = excluded.image_source_page,
            video_url = excluded.video_url,
            video_thumbnail = excluded.video_thumbnail,
            video_title = excluded.video_title,
            video_source = excluded.video_source,
            video_duration = excluded.video_duration,
            fetched_at = excluded.fetched_at
        """,
        (
            title,
            url,
            content,
            image_url,
            image_alt_text,
            image_source_page,
            video_url,
            video_thumbnail,
            video_title,
            video_source,
            video_duration,
            fetched_at,
        ),
    )
