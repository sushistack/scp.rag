"""CLI entry point for the SCP knowledge base pipeline.

Usage:
  uv run python main.py                  # Run all steps (1-3)
  uv run python main.py --step 1         # ID collection only
  uv run python main.py --step 2         # Page + related doc fetching
  uv run python main.py --step 3         # Fact extraction via Gemini
  uv run python main.py --pipeline       # Pipeline mode: fetch+extract per ID (parallel)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys


def _setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )


async def step1() -> None:
    """Step 1: Collect top-rated SCP IDs."""
    from crawler.id_collector import collect_scp_ids

    ids = await collect_scp_ids()
    print(f"\n✓ Step 1 complete: {len(ids)} SCP IDs collected")


async def step2() -> None:
    """Step 2: Fetch pages + related documents."""
    from crawler.page_fetcher import fetch_all_pages

    success, failed = await fetch_all_pages()
    print(f"\n✓ Step 2 complete: {success} fetched, {failed} failed")


async def step3() -> None:
    """Step 3: Extract structured facts via Gemini."""
    from crawler.fact_extractor import extract_all_facts

    success, skipped = await extract_all_facts()
    print(f"\n✓ Step 3 complete: {success} extracted, {skipped} skipped")


async def pipeline() -> None:
    """Pipeline mode: For each ID, fetch page then extract facts (skips completed)."""
    from crawler.fact_extractor import _extract_single, _load_related_texts
    from crawler.page_fetcher import _fetch_scp_with_related
    from config import RAW_DIR, SCP_ID_LIST_PATH, ensure_directories, get_genai_client
    from models import SCPIdentifier, load_json_list

    ensure_directories()
    ids = load_json_list(SCP_ID_LIST_PATH, SCPIdentifier)
    if not ids:
        raise RuntimeError("No SCP IDs found. Run Step 1 first.")

    client = get_genai_client()
    total = len(ids)
    processed = 0
    skipped = 0
    failed = 0

    print(f"\nStarting pipeline: {total} SCPs to process")
    print("Each ID: fetch page → extract facts → next ID\n")

    for ident in ids:
        scp_dir = RAW_DIR / ident.scp_id
        facts_path = scp_dir / "facts.json"
        main_path = scp_dir / "main.txt"

        # Skip if already fully processed
        if facts_path.exists():
            skipped += 1
            continue

        try:
            # Step 2: Fetch page (skip if exists)
            if not main_path.exists():
                async with asyncio.timeout(60):
                    async with __import__("httpx").AsyncClient(
                        timeout=30.0,
                        headers={"User-Agent": "SCP-RAG-Crawler/1.0"},
                        follow_redirects=True,
                    ) as http_client:
                        await _fetch_scp_with_related(http_client, ident, scp_dir)
                print(f"  [{ident.scp_id}] ✓ Fetched")
            else:
                print(f"  [{ident.scp_id}] · (already fetched)")

            # Step 3: Extract facts
            main_text = main_path.read_text(encoding="utf-8")
            related_text = _load_related_texts(scp_dir)
            result = await _extract_single(client, ident, main_text, related_text, asyncio.Semaphore(1))
            if result:
                with open(facts_path, "w", encoding="utf-8") as f:
                    import json
                    json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)
                print(f"  [{ident.scp_id}] ✓ Extracted")
                processed += 1
            else:
                print(f"  [{ident.scp_id}] ✗ Extraction failed")
                failed += 1

        except Exception as e:
            print(f"  [{ident.scp_id}] ✗ Error: {e}")
            failed += 1
            logging.getLogger(__name__).debug("Pipeline error for %s", ident.scp_id, exc_info=True)

    print(f"\n✓ Pipeline complete: {processed} processed, {skipped} skipped, {failed} failed")


STEPS = {
    1: ("ID Collection", step1),
    2: ("Page + Related Doc Fetching", step2),
    3: ("Fact Extraction", step3),
}


def main() -> None:
    _setup_logging()

    parser = argparse.ArgumentParser(description="SCP Knowledge Base Pipeline")
    parser.add_argument(
        "--step",
        type=int,
        choices=list(STEPS.keys()),
        help="Run a specific step (1-3). Omit to run all.",
    )
    parser.add_argument(
        "--pipeline",
        action="store_true",
        help="Pipeline mode: fetch+extract per ID sequentially (skips completed)",
    )
    args = parser.parse_args()

    if args.pipeline:
        try:
            asyncio.run(pipeline())
        except Exception:
            logging.getLogger(__name__).error("Pipeline failed", exc_info=True)
            sys.exit(1)
        print(f"\n{'='*60}")
        print("  All done!")
        print(f"{'='*60}")
        return

    steps_to_run = [args.step] if args.step else list(STEPS.keys())

    for step_num in steps_to_run:
        name, func = STEPS[step_num]
        print(f"\n{'='*60}")
        print(f"  Step {step_num}: {name}")
        print(f"{'='*60}")

        try:
            asyncio.run(func())
        except Exception:
            logging.getLogger(__name__).error("Step %d failed", step_num, exc_info=True)
            sys.exit(1)

    print(f"\n{'='*60}")
    print("  All done!")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
