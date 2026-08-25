import os
import re
import sqlite3
import threading
import time
from urllib.parse import urlparse

from flask import (
    Flask,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from markupsafe import Markup

from crawler_engine import crawl
from ranker import (
    add_seed,
    add_shortcut,
    delete_seed,
    delete_shortcut,
    ensure_schema,
    get_seeds,
    get_shortcuts,
    search_pages,
    search_shortcuts,
    suggest_terms,
    toggle_seed,
    toggle_shortcut,
)

import json
import random


def _domain_name(url: str) -> str:
    try:
        parsed = urlparse(url or "")
        return parsed.netloc or "Source"
    except Exception:
        return "Source"


def _plain_text(value):
    if value is None:
        return ""
    text = str(value)
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split())


def _build_media_results(items, kind: str):
    output = []
    for item in items:
        page_url = str(item.get("url") or "").strip()
        if not page_url:
            continue

        if kind == "images":
            image_url = item.get("image_url") or item.get("thumb_url") or item.get("favicon_url")
            if not image_url:
                continue
            output.append(
                {
                    "image": image_url,
                    "title": item.get("title") or page_url,
                    "source": _domain_name(page_url),
                    "url": page_url,
                }
            )
        else:
            thumb = item.get("image_url") or item.get("thumb_url") or item.get("favicon_url")
            output.append(
                {
                    "thumbnail": thumb,
                    "title": item.get("title") or page_url,
                    "site": _domain_name(page_url),
                    "description": _plain_text(item.get("snippet") or ""),
                    "duration": item.get("duration") or None,
                    "url": page_url,
                }
            )
    return output


def find_entity(query):
    try:
        with open("panel_data.json", "r", encoding="utf-8") as f:
            entities = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return None

    query = query.strip().lower()

    for entity in entities:
        name = entity.get("name", "").strip().lower()

        if name and re.search(rf"\b{re.escape(name)}\b", query):
            overview = entity.get("overview")
            if overview is None:
                overview = [entity.get("overview1"), entity.get("overview2")]
            if isinstance(overview, list):
                overviews = [
                    value
                    for value in overview
                    if isinstance(value, str) and value.strip()
                ]
                entity = dict(entity)
                entity["overview"] = random.choice(overviews) if overviews else ""
            return entity

    return None

app = Flask(__name__)
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("Orbit_DB", os.path.join(BASE_DIR, "database.db"))
_auto_crawl_started = False
app.secret_key = os.environ.get("Orbit_SECRET_KEY", "dev-secret-key-change-me")
_rate_lock = threading.Lock()
_rate_state: dict[tuple[str, str], tuple[int, float]] = {}
_crawl_wakeup = threading.Event()


def _env_bool(name: str, default: bool = False) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "y", "on"}


def start_auto_crawler() -> None:
    global _auto_crawl_started
    if _auto_crawl_started:
        return

    interval_s = float(os.environ.get("Orbit_CRAWL_INTERVAL_S", "600"))
    max_pages = int(os.environ.get("Orbit_CRAWL_MAX_PAGES", "50"))
    same_host = _env_bool("Orbit_CRAWL_SAME_HOST", True)
    delay_s = float(os.environ.get("Orbit_CRAWL_DELAY_S", "0.25"))

    def loop() -> None:
        while True:
            try:
                with sqlite3.connect(DB_PATH) as conn:
                    ensure_schema(conn)
                    enabled = [s["url"] for s in get_seeds(conn) if s["enabled"]]
                    seeds = enabled
                    if not seeds:
                        seeds_raw = os.environ.get("Orbit_SEEDS", "").strip()
                        seeds = [
                            s
                            for s in seeds_raw.split()
                            if s.startswith(("http://", "https://"))
                        ]
                    if not seeds:
                        # If no seeds are configured yet, wake up frequently so
                        # adding seeds in the admin panel starts crawling quickly.
                        _crawl_wakeup.wait(timeout=min(5.0, max(1.0, interval_s)))
                        _crawl_wakeup.clear()
                        continue
                    crawl(
                        conn,
                        seeds=seeds,
                        max_pages=max(1, max_pages),
                        same_host=same_host,
                        delay_s=max(0.0, delay_s),
                    )
            except Exception:
                pass
            _crawl_wakeup.wait(timeout=max(5.0, interval_s))
            _crawl_wakeup.clear()

    t = threading.Thread(target=loop, name="Orbit-AutoCrawler", daemon=True)
    t.start()
    _auto_crawl_started = True


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        g.db = conn
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/search")
def results():
    q = request.args.get("q", "").strip()
    tab_type = (request.args.get("type", "all") or "all").strip().lower()
    if tab_type not in {"all", "images", "videos"}:
        tab_type = "all"
    page = max(int(request.args.get("page", "1") or "1"), 1)
    per_page = 10
    offset = (page - 1) * per_page

    shortcuts = search_shortcuts(get_db(), q, limit=3)
    items, total = search_pages(
        get_db(),
        q,
        limit=per_page,
        offset=offset
    )

    media_results = []
    if tab_type in {"images", "videos"}:
        media_results = _build_media_results(items, tab_type)
        total = len(media_results)
        if page > 1 and len(media_results) < per_page:
            total = len(media_results)

    for item in items:
        item["snippet"] = Markup(item.get("snippet") or "")

    # Find a matching knowledge panel
    entity = find_entity(q)

    return render_template(
        "results.html",
        query=q,
        active_tab=tab_type,
        shortcuts=shortcuts,
        results=items if tab_type == "all" else [],
        media_results=media_results,
        total=total,
        page=page,
        per_page=per_page,
        entity=entity,
    )


@app.route("/suggest")
def suggest():
    q = request.args.get("q", "").strip()
    return jsonify({"suggestions": suggest_terms(get_db(), q, limit=8)})

def _admin_token() -> str:
    return os.environ.get("Orbit_ADMIN_TOKEN", "").strip()


def _is_admin() -> bool:
    token = _admin_token()
    if not token:
        return True
    return bool(session.get("admin") is True)


def _require_admin():
    token = _admin_token()
    if not token:
        return None
    if not _is_admin():
        return redirect(url_for("admin_login", next=request.path))
    return None


def _client_ip() -> str:
    xff = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    return xff or (request.remote_addr or "unknown")


def _looks_like_bot(user_agent: str) -> bool:
    ua = (user_agent or "").lower()
    if not ua:
        return True
    bad = [
        "bot",
        "spider",
        "crawler",
        "scan",
        "nikto",
        "sqlmap",
        "masscan",
        "nmap",
        "zgrab",
        "curl",
        "wget",
        "python-requests",
        "httpclient",
        "go-http-client",
    ]
    return any(x in ua for x in bad)


def _rate_limit(scope: str, *, limit: int, window_s: int) -> bool:
    key = (_client_ip(), scope)
    now = time.time()
    with _rate_lock:
        count, reset_at = _rate_state.get(key, (0, now + window_s))
        if now > reset_at:
            count, reset_at = (0, now + window_s)
        if count >= limit:
            _rate_state[key] = (count, reset_at)
            return False
        _rate_state[key] = (count + 1, reset_at)
        return True


@app.before_request
def _protect_admin_from_bots():
    if not request.path.startswith("/admin"):
        return None

    # Optional: keep /admin open to everyone, but block obvious scanners and rate limit.
    if _looks_like_bot(request.headers.get("User-Agent", "")):
        return abort(403)

    if request.method == "POST":
        if not _rate_limit("admin_write", limit=25, window_s=60):
            return abort(429)
        # Honeypot: bots often fill hidden inputs.
        if (request.form.get("email") or "").strip():
            return abort(400)
    else:
        if not _rate_limit("admin_read", limit=120, window_s=60):
            return abort(429)

    return None


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    token = _admin_token()
    if not token:
        session["admin"] = True
        return redirect(url_for("admin"))

    error = None
    if request.method == "POST":
        provided = (request.form.get("token") or "").strip()
        if provided == token:
            session["admin"] = True
            nxt = request.args.get("next") or url_for("admin")
            return redirect(nxt)
        error = "Invalid token."

    return render_template("admin_login.html", error=error)


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("home"))


@app.route("/admin")
def admin():
    guard = _require_admin()
    if guard is not None:
        return guard
    seeds = get_seeds(get_db())
    shortcuts = get_shortcuts(get_db())
    return render_template(
        "admin.html",
        seeds=seeds,
        shortcuts=shortcuts,
        token_required=bool(_admin_token()),
    )


@app.route("/admin/seeds/add", methods=["POST"])
def admin_seeds_add():
    guard = _require_admin()
    if guard is not None:
        return guard
    url = (request.form.get("url") or "").strip()
    if url:
        add_seed(get_db(), url)
        get_db().commit()
        _crawl_wakeup.set()
    return redirect(url_for("admin"))


@app.route("/admin/seeds/toggle/<int:seed_id>", methods=["POST"])
def admin_seeds_toggle(seed_id: int):
    guard = _require_admin()
    if guard is not None:
        return guard
    toggle_seed(get_db(), seed_id)
    get_db().commit()
    _crawl_wakeup.set()
    return redirect(url_for("admin"))


@app.route("/admin/seeds/delete/<int:seed_id>", methods=["POST"])
def admin_seeds_delete(seed_id: int):
    guard = _require_admin()
    if guard is not None:
        return guard
    delete_seed(get_db(), seed_id)
    get_db().commit()
    _crawl_wakeup.set()
    return redirect(url_for("admin"))


@app.route("/admin/shortcuts/add", methods=["POST"])
def admin_shortcuts_add():
    title = (request.form.get("title") or "").strip()
    url = (request.form.get("url") or "").strip()
    keywords = (request.form.get("keywords") or "").strip()
    if url:
        add_shortcut(get_db(), title, url, keywords)
        get_db().commit()
    return redirect(url_for("admin"))


@app.route("/admin/shortcuts/toggle/<int:shortcut_id>", methods=["POST"])
def admin_shortcuts_toggle(shortcut_id: int):
    toggle_shortcut(get_db(), shortcut_id)
    get_db().commit()
    return redirect(url_for("admin"))


@app.route("/admin/shortcuts/delete/<int:shortcut_id>", methods=["POST"])
def admin_shortcuts_delete(shortcut_id: int):
    delete_shortcut(get_db(), shortcut_id)
    get_db().commit()
    return redirect(url_for("admin"))


if __name__ == "__main__":
    with sqlite3.connect(DB_PATH) as conn:
        ensure_schema(conn)
    # In debug mode, Werkzeug runs a reloader parent process and a child process.
    # Only start background threads in the child.
    if os.environ.get("WERKZEUG_RUN_MAIN") == "true" or not _env_bool("FLASK_DEBUG", False):
        start_auto_crawler()
    app.run(host="0.0.0.0", port="5050", debug=True)
