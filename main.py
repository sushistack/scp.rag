"""CLI entry point for the SCP knowledge base pipeline.

Usage:
  uv run python main.py                  # Run all steps (1-3)
  uv run python main.py --step 1         # ID collection only
  uv run python main.py --step 2         # Page + related doc fetching
  uv run python main.py --step 3         # Fact extraction via Gemini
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
    args = parser.parse_args()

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
