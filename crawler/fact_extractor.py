"""Step 3: Extract structured facts from raw SCP text + related docs using Gemini.

Produces a comprehensive factual knowledge base per SCP that downstream
multi-LLM pipelines can use as context for scenario/narration/image generation.
"""

from __future__ import annotations

import asyncio
import json
import logging

from google.genai import types
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from tqdm import tqdm

from config import (
    EXTRACTOR_CONCURRENCY,
    GEMINI_MODEL,
    RAW_DIR,
    SCP_ID_LIST_PATH,
    ensure_directories,
    get_genai_client,
)
from models import (
    IncidentRecord,
    PageMeta,
    RelatedDocSummary,
    SCPFactBase,
    SCPIdentifier,
    VisualElements,
    load_json_list,
)

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = """\
You are a researcher building a comprehensive factual database of SCP Foundation entities.
Below is the raw text of an SCP document, plus any related documents (tales, interviews,
experiment logs) that were found linked from the main page.

Your job is to extract ALL factual information into a structured JSON format.
Be thorough and precise — this data will be used as context for downstream AI systems.

GUIDELINES:
- Extract ONLY facts stated or strongly implied in the source text.
- Do NOT invent or speculate beyond what the documents describe.
- For visual_elements, describe what things LOOK like based on textual descriptions.
- For key_visual_moments, identify scenes that would be visually striking or important.
- For incidents, include any notable events, experiments, or breaches mentioned.
- If a field has no information, use an empty string or empty list.
- IGNORE sequential navigation links (e.g. SCP-172/SCP-174 for SCP-173). Only extract SCPs that are meaningfully referenced in the document's content.

Return ONLY valid JSON with no other text.

Output format:
{{
  "scp_id": "{scp_id}",
  "title": "{title}",
  "object_class": "Safe / Euclid / Keter / Thaumiel / etc.",
  "physical_description": "Detailed factual physical description: material, dimensions, color, texture, weight, and any distinguishing marks. Multiple sentences.",
  "anomalous_properties": ["Each distinct anomalous property or behavior as a separate string"],
  "containment_procedures": "Full summary of Special Containment Procedures as described in the document.",
  "behavior_and_nature": "How the entity behaves, its intelligence level, motivations, patterns of activity, and any known triggers or conditions.",
  "origin_and_discovery": "When and where it was discovered, how it was acquired by the Foundation, any known history prior to containment.",
  "incidents": [
    {{
      "title": "Short descriptive title",
      "summary": "Factual summary of what happened",
      "visual_description": "What this incident would look like if photographed — setting, actions, aftermath"
    }}
  ],
  "related_documents": [
    {{
      "title": "Document title",
      "doc_type": "tale / experiment_log / interview / incident_report / addendum",
      "summary": "Factual summary of the document's content",
      "key_facts": ["Notable facts from this document that add to understanding of the SCP"]
    }}
  ],
  "visual_elements": {{
    "appearance": "Detailed visual description as if describing to a concept artist: shape, proportions, surface texture, colors, materials, any markings or features",
    "distinguishing_features": ["Each visually distinctive feature as a separate string"],
    "environment_setting": "What its containment cell or typical environment looks like: room dimensions, materials, lighting conditions, any special equipment",
    "key_visual_moments": ["Each important visual scene or moment from the lore, described as a brief visual snapshot"]
  }},
  "cross_references": ["SCP-XXX mentioned in context Y"]
}}

=== MAIN SCP DOCUMENT ===
{main_text}

{related_section}"""


async def extract_all_facts(ids: list[SCPIdentifier] | None = None) -> tuple[int, int]:
    """Extract factual data for all SCPs. Returns (success_count, skip_count)."""
    ensure_directories()

    if ids is None:
        ids = load_json_list(SCP_ID_LIST_PATH, SCPIdentifier)
        if not ids:
            raise RuntimeError(f"No SCP IDs found. Run Step 1 first or check {SCP_ID_LIST_PATH}")

    client = get_genai_client()
    semaphore = asyncio.Semaphore(EXTRACTOR_CONCURRENCY)
    skip_count = 0

    work: list[tuple[SCPIdentifier, str, str]] = []  # (ident, main_text, related_text)
    for ident in ids:
        scp_dir = RAW_DIR / ident.scp_id
        facts_path = scp_dir / "facts.json"
        if facts_path.exists():
            skip_count += 1
            continue
        main_path = scp_dir / "main.txt"
        if not main_path.exists():
            logger.warning("Raw text not found for %s — skipping", ident.scp_id)
            skip_count += 1
            continue

        main_text = main_path.read_text(encoding="utf-8")
        related_text = _load_related_texts(scp_dir)
        work.append((ident, main_text, related_text))

    if not work:
        logger.info("Nothing to extract (all %d items already processed)", skip_count)
        return 0, skip_count

    success_count = 0
    pbar = tqdm(total=len(work), desc="Extracting facts", unit="item")

    async def _process(ident: SCPIdentifier, main_text: str, related_text: str) -> None:
        nonlocal success_count
        result = await _extract_single(client, ident, main_text, related_text, semaphore)
        if result:
            facts_path = RAW_DIR / ident.scp_id / "facts.json"
            with open(facts_path, "w", encoding="utf-8") as f:
                json.dump(result.to_dict(), f, ensure_ascii=False, indent=2)
            success_count += 1
        pbar.update(1)

    tasks = [_process(ident, main_text, related_text) for ident, main_text, related_text in work]
    await asyncio.gather(*tasks, return_exceptions=True)
    pbar.close()

    return success_count, skip_count


def _load_related_texts(scp_dir) -> str:
    """Load all related document texts from scp_dir/related/."""
    related_dir = scp_dir / "related"
    if not related_dir.exists():
        return ""

    parts: list[str] = []
    for txt_file in sorted(related_dir.glob("*.txt")):
        doc_name = txt_file.stem.replace("_", "/")
        content = txt_file.read_text(encoding="utf-8")
        if content.strip():
            parts.append(f"=== RELATED DOCUMENT: {doc_name} ===\n{content}")

    return "\n\n".join(parts)


async def _extract_single(
    client,
    ident: SCPIdentifier,
    main_text: str,
    related_text: str,
    semaphore: asyncio.Semaphore,
) -> SCPFactBase | None:
    """Extract factual data for one SCP via Gemini."""
    # Load tags from meta.json if available
    meta_path = RAW_DIR / ident.scp_id / "meta.json"
    tags: list[str] = []
    if meta_path.exists():
        with open(meta_path, encoding="utf-8") as f:
            meta = PageMeta.from_dict(json.load(f))
            tags = meta.tags

    related_section = related_text if related_text else "(No related documents found)"

    prompt = EXTRACTION_PROMPT.format(
        scp_id=ident.scp_id,
        title=ident.title,
        main_text=main_text[:6000],
        related_section=related_section[:4000],
    )

    async with semaphore:
        try:
            data = await asyncio.to_thread(_call_gemini, client, prompt)

            ve_data = data.get("visual_elements")
            visual_elements = VisualElements.from_dict(ve_data) if ve_data else None

            return SCPFactBase(
                scp_id=ident.scp_id,
                title=ident.title,
                object_class=data.get("object_class", ""),
                rating=ident.rating,
                physical_description=data.get("physical_description", ""),
                anomalous_properties=data.get("anomalous_properties", []),
                containment_procedures=data.get("containment_procedures", ""),
                behavior_and_nature=data.get("behavior_and_nature", ""),
                origin_and_discovery=data.get("origin_and_discovery", ""),
                incidents=[
                    IncidentRecord.from_dict(i) for i in data.get("incidents", [])
                ],
                related_documents=[
                    RelatedDocSummary.from_dict(r) for r in data.get("related_documents", [])
                ],
                visual_elements=visual_elements,
                cross_references=data.get("cross_references", []),
                tags=tags,
            )
        except Exception:
            logger.error("Failed to extract facts for %s", ident.scp_id, exc_info=True)
            return None


@retry(
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=10, min=10, max=120),
    retry=retry_if_exception_type(Exception),
)
def _call_gemini(client, prompt: str) -> dict:
    """Synchronous Gemini call with retry on any error (including 429)."""
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
        ),
    )
    result = json.loads(response.text)
    # Gemini sometimes wraps the result in an array
    if isinstance(result, list) and len(result) > 0:
        result = result[0]
    return result
