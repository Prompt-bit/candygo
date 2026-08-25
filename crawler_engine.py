import sqlite3
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ranker import ensure_schema, upsert_page


@dataclass(frozen=True)
class CrawlStats:
    indexed: int
    visited: int


def _canonicalize(base_url: str, href: str) -> str | None:
    if not href:
        return None
    url = urljoin(base_url, href)
    url, _frag = urldefrag(url)
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return None


def _pick_image_url(soup: BeautifulSoup, page_url: str) -> str | None:
    # Prefer social preview images.
    for attr, name in (("property", "og:image"), ("name", "twitter:image")):
        tag = soup.find("meta", attrs={attr: name})
        if tag and tag.get("content"):
            candidate = str(tag.get("content")).strip()
            img = _canonicalize(page_url, candidate)
            if img:
                return img

    img_tag = soup.find("img")
    if img_tag and img_tag.get("src"):
        return _canonicalize(page_url, str(img_tag.get("src")).strip())
    return None


def crawl(
    conn: sqlite3.Connection,
    *,
    seeds: list[str],
    max_pages: int = 100,
    same_host: bool = True,
    delay_s: float = 0.25,
    timeout_s: float = 10.0,
    user_agent: str = "Orbit/0.1 educational crawler",
) -> CrawlStats:
    ensure_schema(conn)

    visited: set[str] = set()
    queue: deque[str] = deque(seeds)
    seed_hosts = {urlparse(s).netloc for s in seeds}
    indexed = 0

    session = requests.Session()
    session.headers.update({"User-Agent": user_agent})

    while queue and len(visited) < max_pages:
        url = queue.popleft()
        if url in visited:
            continue
        visited.add(url)

        try:
            r = session.get(url, timeout=timeout_s)
            if r.status_code >= 400:
                continue

            soup = BeautifulSoup(r.text, "html.parser")
            title = (soup.title.string or "").strip() if soup.title else url
            text = soup.get_text(" ", strip=True).lower()
            image_url = _pick_image_url(soup, url)
            image_alt_text = ""
            image_source_page = url
            img_tag = soup.find("img")
            if img_tag is not None:
                image_alt_text = str(img_tag.get("alt") or "").strip()

            upsert_page(
                conn,
                title=title or url,
                url=url,
                content=text,
                image_url=image_url,
                image_alt_text=image_alt_text or None,
                image_source_page=image_source_page,
            )
            conn.commit()
            indexed += 1

            for link in soup.find_all("a"):
                nxt = _canonicalize(url, link.get("href"))
                if not nxt or nxt in visited:
                    continue
                if same_host and urlparse(nxt).netloc not in seed_hosts:
                    continue
                queue.append(nxt)

        except Exception:
            continue
        finally:
            if delay_s > 0:
                time.sleep(delay_s)

    return CrawlStats(indexed=indexed, visited=len(visited))
