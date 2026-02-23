"""Step 1: Collect top-rated SCP IDs from scp-wiki.wikidot.com.

Primary: Wikidot AJAX ListPagesModule (tags=scp, order=rating desc)
Fallback: Scrape https://scp-wiki.wikidot.com/top-rated-pages
"""

from __future__ import annotations

import logging
import re

import httpx
from bs4 import BeautifulSoup
from tqdm import tqdm

from config import (
    SCP_ID_LIST_PATH,
    TOP_N,
    WIKIDOT_AJAX_URL,
    WIKIDOT_BASE_URL,
    ensure_directories,
)
from models import SCPIdentifier, save_json_list

logger = logging.getLogger(__name__)

_TOKEN = "123456"  # Wikidot CSRF token — any fixed string works
_PER_PAGE = 250  # Wikidot max per page
_MODULE_BODY = "\n".join(f"||{f}||%%{f}%% ||" for f in ("fullname", "title", "rating"))


# ── Public API ─────────────────────────────────────────────────────────────
async def collect_scp_ids() -> list[SCPIdentifier]:
    """Collect top-rated SCP IDs. Returns list sorted by rating descending."""
    ensure_directories()

    if SCP_ID_LIST_PATH.exists():
        logger.info("scp_id_list.json already exists — skipping collection")
        from models import load_json_list

        return load_json_list(SCP_ID_LIST_PATH, SCPIdentifier)

    async with httpx.AsyncClient(timeout=30.0) as client:
        try:
            ids = await _collect_via_ajax(client)
            logger.info("AJAX collection succeeded: %d items", len(ids))
        except Exception:
            logger.warning("AJAX collection failed, falling back to HTML scraping", exc_info=True)
            ids = await _collect_via_html(client)
            logger.info("HTML fallback succeeded: %d items", len(ids))

    ids.sort(key=lambda x: x.rating, reverse=True)
    ids = ids[:TOP_N]
    save_json_list(SCP_ID_LIST_PATH, ids)
    logger.info("Saved %d SCP IDs to %s", len(ids), SCP_ID_LIST_PATH)
    return ids


# ── Wikidot AJAX approach ─────────────────────────────────────────────────
async def _collect_via_ajax(client: httpx.AsyncClient) -> list[SCPIdentifier]:
    """Fetch SCP pages via Wikidot AJAX ListPagesModule."""
    all_items: list[SCPIdentifier] = []
    page_num = 1
    total_pages = 1

    with tqdm(desc="Collecting SCP IDs (AJAX)", unit="page") as pbar:
        while page_num <= total_pages:
            data: dict[str, str] = {
                "moduleName": "list/ListPagesModule",
                "callbackIndex": "1",
                "wikidot_token7": _TOKEN,
                "category": "_default",
                "tags": "scp",
                "order": "rating desc",
                "perPage": str(_PER_PAGE),
                "module_body": _MODULE_BODY,
            }
            if page_num > 1:
                data["offset"] = str(_PER_PAGE * (page_num - 1))

            resp = await client.post(
                WIKIDOT_AJAX_URL,
                data=data,
                headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
                cookies={"wikidot_token7": _TOKEN},
            )
            resp.raise_for_status()
            result = resp.json()
            if result.get("status") != "ok":
                raise RuntimeError(f"Wikidot AJAX error: {result}")

            items, detected_total = _parse_ajax_body(result["body"])
            all_items.extend(items)

            if detected_total > total_pages:
                total_pages = detected_total
                pbar.total = total_pages

            pbar.update(1)
            page_num += 1

            if len(all_items) >= TOP_N:
                break

    return all_items


def _parse_ajax_body(html: str) -> tuple[list[SCPIdentifier], int]:
    """Parse AJAX response body HTML. Returns (items, total_pages)."""
    soup = BeautifulSoup(html, "html.parser")
    items: list[SCPIdentifier] = []

    for item_div in soup.select("div.list-pages-item"):
        row_data: dict[str, str] = {}
        for row in item_div.find_all("tr"):
            cells = row.find_all("td")
            if len(cells) >= 2:
                row_data[cells[0].text.strip()] = cells[1].text.strip()

        fullname = row_data.get("fullname", "")
        if not fullname:
            continue

        scp_id = _normalize_scp_id(fullname)
        if not scp_id:
            continue

        items.append(
            SCPIdentifier(
                scp_id=scp_id,
                title=row_data.get("title", ""),
                rating=int(row_data.get("rating", "0")),
            )
        )

    # Detect total pages from pager
    total_pages = 1
    pager = soup.find(class_="pager-no")
    if pager:
        match = re.search(r"of\s+(\d+)", pager.text)
        if match:
            total_pages = int(match.group(1))

    return items, total_pages


# ── HTML fallback approach ─────────────────────────────────────────────────
async def _collect_via_html(client: httpx.AsyncClient) -> list[SCPIdentifier]:
    """Scrape top-rated-pages for SCP entries."""
    all_items: list[SCPIdentifier] = []
    page_num = 1

    with tqdm(desc="Collecting SCP IDs (HTML)", unit="page") as pbar:
        while True:
            url = f"{WIKIDOT_BASE_URL}/top-rated-pages/p/{page_num}"
            resp = await client.get(url)
            resp.raise_for_status()

            items, has_next = _parse_top_rated_html(resp.text)
            all_items.extend(items)
            pbar.update(1)

            if not has_next or len(all_items) >= TOP_N:
                break
            page_num += 1

    return all_items


def _parse_top_rated_html(html: str) -> tuple[list[SCPIdentifier], bool]:
    """Parse a top-rated-pages listing page. Returns (items, has_next_page)."""
    soup = BeautifulSoup(html, "html.parser")
    items: list[SCPIdentifier] = []

    page_content = soup.select_one("#page-content")
    if not page_content:
        return items, False

    for item_div in page_content.select("div.list-pages-item"):
        link = item_div.select_one("a")
        if not link:
            continue

        href = link.get("href", "")
        scp_id = _normalize_scp_id(href.strip("/").split("/")[-1])
        if not scp_id:
            continue

        title = link.text.strip()

        # Try to extract rating from the item text
        rating_el = item_div.select_one("span.rating")
        if rating_el:
            rating_text = rating_el.text.strip().replace("+", "")
        else:
            # Fallback: look for a number pattern after the link
            full_text = item_div.get_text()
            match = re.search(r"rating:\s*\+?(\d+)", full_text, re.IGNORECASE)
            if match:
                rating_text = match.group(1)
            else:
                rating_text = "0"

        try:
            rating = int(rating_text)
        except ValueError:
            rating = 0

        items.append(SCPIdentifier(scp_id=scp_id, title=title, rating=rating))

    # Check for next page
    has_next = bool(soup.select_one("span.pager-next a, a.pager-next"))
    return items, has_next


# ── Helpers ────────────────────────────────────────────────────────────────
def _normalize_scp_id(raw: str) -> str | None:
    """Convert a page name like 'scp-049' to 'SCP-049'. Returns None if not SCP."""
    raw = raw.strip().lower()
    if re.match(r"^scp-\d{3,4}(-[a-z]+)?$", raw):
        return raw.upper()
    return None
