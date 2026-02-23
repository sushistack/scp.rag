"""Step 2: Fetch SCP pages + related documents and cache in data/raw/.

For each SCP:
  1. Fetch main page HTML → extract text + metadata (tags, related links)
  2. Follow links to related documents (tales, interviews, experiment logs)
  3. Cache everything in data/raw/{SCP-ID}/ directory

Requests are sequential with delay to avoid overloading the server.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

import httpx
from bs4 import BeautifulSoup
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_fixed,
)
from tqdm import tqdm

from config import (
    FAILED_IDS_PATH,
    FETCH_DELAY_SECONDS,
    FETCH_MAX_RETRIES,
    FETCH_RETRY_WAIT_SECONDS,
    RAW_DIR,
    SCP_ID_LIST_PATH,
    WIKIDOT_BASE_URL,
    ensure_directories,
)
from models import PageMeta, RelatedDocument, SCPIdentifier, load_json_list

logger = logging.getLogger(__name__)

# Patterns for detecting related document links (order matters: more specific first)
_RELATED_PATTERNS = [
    (r"experiment[- ]?log", "experiment_log"),
    (r"interview[- ]?log", "interview"),
    (r"exploration[- ]?log", "exploration_log"),
    (r"recovery[- ]?log", "recovery_log"),
    (r"test[- ]?log", "test_log"),
    (r"incident[- ]?report", "incident_report"),
    (r"incident", "incident_report"),
    (r"document", "addendum"),
    (r"addendum", "addendum"),
    (r"supplement", "addendum"),
    (r"attachment", "addendum"),
    (r"tale", "tale"),
    (r"interview", "interview"),
    (r"log", "addendum"),
]


async def fetch_all_pages(ids: list[SCPIdentifier] | None = None) -> tuple[int, int]:
    """Fetch all SCP pages + related documents. Returns (success_count, failure_count)."""
    ensure_directories()

    if ids is None:
        ids = load_json_list(SCP_ID_LIST_PATH, SCPIdentifier)
        if not ids:
            raise RuntimeError(f"No SCP IDs found. Run Step 1 first or check {SCP_ID_LIST_PATH}")

    success = 0
    failed: list[dict[str, str]] = []

    if FAILED_IDS_PATH.exists():
        with open(FAILED_IDS_PATH, encoding="utf-8") as f:
            failed = json.load(f)

    async with httpx.AsyncClient(
        timeout=30.0,
        headers={"User-Agent": "SCP-RAG-Crawler/1.0 (educational project)"},
        follow_redirects=True,
    ) as client:
        for ident in tqdm(ids, desc="Fetching SCP pages", unit="page"):
            scp_dir = RAW_DIR / ident.scp_id
            main_path = scp_dir / "main.txt"
            meta_path = scp_dir / "meta.json"

            # Skip if already fully fetched
            if main_path.exists() and meta_path.exists():
                success += 1
                continue

            try:
                await _fetch_scp_with_related(client, ident, scp_dir)
                success += 1
            except Exception as e:
                logger.warning("Failed to fetch %s: %s", ident.scp_id, e)
                failed.append({"scp_id": ident.scp_id, "error": str(e)})

            await asyncio.sleep(FETCH_DELAY_SECONDS)

    if failed:
        with open(FAILED_IDS_PATH, "w", encoding="utf-8") as f:
            json.dump(failed, f, ensure_ascii=False, indent=2)
        logger.info("Failed items saved to %s", FAILED_IDS_PATH)

    return success, len(failed)


async def _fetch_scp_with_related(
    client: httpx.AsyncClient,
    ident: SCPIdentifier,
    scp_dir: Path,
) -> None:
    """Fetch main page, extract metadata, then fetch related documents."""
    from pathlib import Path  # noqa: F811

    scp_dir.mkdir(parents=True, exist_ok=True)
    main_path = scp_dir / "main.txt"
    meta_path = scp_dir / "meta.json"

    # 1. Fetch main page
    soup = await _fetch_page_soup(client, ident.scp_id.lower())
    content_div = soup.select_one("#page-content")
    if not content_div:
        raise ValueError(f"No #page-content found for {ident.scp_id}")

    # Extract and save main text
    main_text = _extract_text(content_div)
    if not main_text:
        raise ValueError(f"Empty content for {ident.scp_id}")
    main_path.write_text(main_text, encoding="utf-8")

    # 2. Extract metadata: tags and related doc links
    tags = _extract_tags(soup)
    related_docs = _extract_related_links(content_div, ident.scp_id)
    meta = PageMeta(scp_id=ident.scp_id, tags=tags, related_docs=related_docs)
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta.to_dict(), f, ensure_ascii=False, indent=2)

    # 3. Fetch related documents
    if related_docs:
        related_dir = scp_dir / "related"
        related_dir.mkdir(exist_ok=True)

        for doc in related_docs:
            slug = doc.url.strip("/").replace("/", "_")
            doc_path = related_dir / f"{slug}.txt"
            if doc_path.exists():
                continue

            try:
                related_soup = await _fetch_page_soup(client, doc.url.lstrip("/"))
                related_content = related_soup.select_one("#page-content")
                if related_content:
                    text = _extract_text(related_content)
                    if text:
                        doc_path.write_text(text, encoding="utf-8")
                        logger.info("  Fetched related: %s", doc.title)
                await asyncio.sleep(FETCH_DELAY_SECONDS)
            except Exception:
                logger.warning("  Failed to fetch related doc: %s", doc.url)


@retry(
    stop=stop_after_attempt(FETCH_MAX_RETRIES),
    wait=wait_fixed(FETCH_RETRY_WAIT_SECONDS),
    retry=retry_if_exception_type((httpx.HTTPStatusError, httpx.ConnectError, httpx.ReadTimeout)),
)
async def _fetch_page_soup(client: httpx.AsyncClient, page_slug: str) -> BeautifulSoup:
    """Fetch a wikidot page and return its BeautifulSoup."""
    url = f"{WIKIDOT_BASE_URL}/{page_slug}"
    resp = await client.get(url)
    resp.raise_for_status()
    return BeautifulSoup(resp.text, "html.parser")


def _extract_text(content_div: BeautifulSoup) -> str:
    """Extract clean text from a #page-content div."""
    # Remove show/hide toggle buttons
    for el in content_div.select(".collapsible-block-link"):
        el.decompose()
    # Remove footnote back-links
    for el in content_div.select(".footnote-footer"):
        el.decompose()

    text = content_div.get_text(separator="\n", strip=True)
    return text if text.strip() else ""


def _extract_tags(soup: BeautifulSoup) -> list[str]:
    """Extract page tags from the wiki page."""
    tags: list[str] = []
    tag_container = soup.select_one(".page-tags")
    if tag_container:
        for a in tag_container.select("a"):
            tag = a.text.strip()
            if tag:
                tags.append(tag)
    return tags


def _extract_related_links(
    content_div: BeautifulSoup, scp_id: str
) -> list[RelatedDocument]:
    """Extract links to related documents (tales, interviews, experiment logs)."""
    related: list[RelatedDocument] = []
    seen_urls: set[str] = set()
    scp_slug = scp_id.lower()

    for link in content_div.select("a[href]"):
        href = link.get("href", "")
        if not href or not isinstance(href, str):
            continue

        # Normalize: only internal wiki links
        if href.startswith("/"):
            url = href
        elif WIKIDOT_BASE_URL in href:
            url = "/" + href.split(WIKIDOT_BASE_URL + "/")[-1]
        else:
            continue

        # Skip self-links, navigation, and non-content links
        url_lower = url.lower()
        if url_lower in seen_urls:
            continue
        if url_lower == f"/{scp_slug}":
            continue
        if any(x in url_lower for x in ("/system:", "/forum:", "/nav:", "javascript:")):
            continue

        # Check if it matches a related document pattern
        link_text = link.text.strip()
        combined = f"{url_lower} {link_text.lower()}"
        doc_type = _classify_link(combined, scp_id)
        if doc_type:
            seen_urls.add(url_lower)
            related.append(
                RelatedDocument(
                    url=url,
                    title=link_text or url.strip("/"),
                    doc_type=doc_type,
                )
            )

    return related


def _classify_link(text: str, scp_id: str) -> str | None:
    """Classify a link as a related document type, or None if not related."""
    scp_num = scp_id.lower().replace("scp-", "")

    # Must contain the SCP number to be considered related
    if scp_num not in text:
        return None

    for pattern, doc_type in _RELATED_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return doc_type

    return None
