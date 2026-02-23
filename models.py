"""Data types flowing through the pipeline. Plain dataclasses with JSON I/O."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


# ── Step 1 output ──────────────────────────────────────────────────────────
@dataclass
class SCPIdentifier:
    scp_id: str  # "SCP-049"
    title: str  # "The Plague Doctor"
    rating: int  # 2400

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> SCPIdentifier:
        return cls(scp_id=d["scp_id"], title=d["title"], rating=int(d["rating"]))


# ── Step 2 output: page metadata ──────────────────────────────────────────
@dataclass
class RelatedDocument:
    url: str  # "/experiment-log-173"
    title: str  # "Experiment Log 173"
    doc_type: str  # "tale", "experiment_log", "interview", "incident_report"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> RelatedDocument:
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__})


@dataclass
class PageMeta:
    """Metadata extracted from an SCP page's HTML structure."""

    scp_id: str
    tags: list[str] = field(default_factory=list)
    related_docs: list[RelatedDocument] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "scp_id": self.scp_id,
            "tags": self.tags,
            "related_docs": [d.to_dict() for d in self.related_docs],
        }

    @classmethod
    def from_dict(cls, d: dict) -> PageMeta:
        return cls(
            scp_id=d.get("scp_id", ""),
            tags=d.get("tags", []),
            related_docs=[RelatedDocument.from_dict(r) for r in d.get("related_docs", [])],
        )


# ── Step 3 output: Fact-based knowledge base ──────────────────────────────
@dataclass
class VisualElements:
    appearance: str  # detailed physical description
    distinguishing_features: list[str]  # key visual identifiers
    environment_setting: str  # containment facility / typical setting
    key_visual_moments: list[str]  # important visual scenes from lore

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> VisualElements:
        return cls(
            appearance=d.get("appearance", ""),
            distinguishing_features=d.get("distinguishing_features", []),
            environment_setting=d.get("environment_setting", ""),
            key_visual_moments=d.get("key_visual_moments", []),
        )


@dataclass
class IncidentRecord:
    title: str
    summary: str
    visual_description: str  # what this incident would look like

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> IncidentRecord:
        return cls(**{k: d.get(k, "") for k in cls.__dataclass_fields__})


@dataclass
class RelatedDocSummary:
    title: str
    doc_type: str
    summary: str  # factual summary of the document
    key_facts: list[str]  # notable facts from this document

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> RelatedDocSummary:
        return cls(
            title=d.get("title", ""),
            doc_type=d.get("doc_type", ""),
            summary=d.get("summary", ""),
            key_facts=d.get("key_facts", []),
        )


@dataclass
class SCPFactBase:
    """Comprehensive factual knowledge base for a single SCP."""

    scp_id: str
    title: str
    object_class: str  # Safe, Euclid, Keter, Thaumiel, etc.
    rating: int

    # Core factual content
    physical_description: str  # detailed factual physical description
    anomalous_properties: list[str]  # each anomalous behavior/ability
    containment_procedures: str  # summarized containment procedures
    behavior_and_nature: str  # how it behaves, motivations, intelligence
    origin_and_discovery: str  # discovery circumstances, origin if known

    # Events and records
    incidents: list[IncidentRecord] = field(default_factory=list)
    related_documents: list[RelatedDocSummary] = field(default_factory=list)

    # Visual elements (for downstream image generation)
    visual_elements: VisualElements | None = None

    # Cross-references
    cross_references: list[str] = field(default_factory=list)  # meaningful SCP mentions with context
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = {
            "scp_id": self.scp_id,
            "title": self.title,
            "object_class": self.object_class,
            "rating": self.rating,
            "physical_description": self.physical_description,
            "anomalous_properties": self.anomalous_properties,
            "containment_procedures": self.containment_procedures,
            "behavior_and_nature": self.behavior_and_nature,
            "origin_and_discovery": self.origin_and_discovery,
            "incidents": [i.to_dict() for i in self.incidents],
            "related_documents": [r.to_dict() for r in self.related_documents],
            "visual_elements": self.visual_elements.to_dict() if self.visual_elements else None,
            "cross_references": self.cross_references,
            "tags": self.tags,
        }
        return d

    @classmethod
    def from_dict(cls, d: dict) -> SCPFactBase:
        ve = d.get("visual_elements")
        return cls(
            scp_id=d.get("scp_id", ""),
            title=d.get("title", ""),
            object_class=d.get("object_class", ""),
            rating=d.get("rating", 0),
            physical_description=d.get("physical_description", ""),
            anomalous_properties=d.get("anomalous_properties", []),
            containment_procedures=d.get("containment_procedures", ""),
            behavior_and_nature=d.get("behavior_and_nature", ""),
            origin_and_discovery=d.get("origin_and_discovery", ""),
            incidents=[IncidentRecord.from_dict(i) for i in d.get("incidents", [])],
            related_documents=[RelatedDocSummary.from_dict(r) for r in d.get("related_documents", [])],
            visual_elements=VisualElements.from_dict(ve) if ve else None,
            cross_references=d.get("cross_references", []),
            tags=d.get("tags", []),
        )


# ── JSON I/O helpers ───────────────────────────────────────────────────────
def load_json_list(path: Path, cls: type) -> list:
    """Load a JSON array file into a list of dataclass instances."""
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        return [cls.from_dict(item) for item in json.load(f)]


def save_json_list(path: Path, items: list) -> None:
    """Save a list of dataclass instances to a JSON array file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump([item.to_dict() for item in items], f, ensure_ascii=False, indent=2)
