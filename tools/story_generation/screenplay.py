"""Deterministic screenplay scaffolding over canonical row-level evidence."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from typing import Any


_BLOCK_TYPES = {
    "summary": "fact",
    "storyNode": "action",
    "dialogue": "dialogue",
    "choice": "choice",
    "visual": "visual",
    "result": "result",
    "failure": "result",
}
_APPENDIX_KINDS = {"title", "other"}


def _unknown_character(evidence_id: str) -> dict[str, Any]:
    return {
        "characterId": f"char-unknown-{evidence_id.replace(':', '-')}",
        "displayName": "未知角色",
        "status": "unknown",
        "confidence": 0,
        "evidenceIds": [evidence_id],
        "rationaleZh": "来源不足以确认说话者。",
    }


def _proposal_character(proposal: dict[str, Any]) -> dict[str, Any]:
    identity = hashlib.sha256(
        (
            str(proposal["displayName"])
            + "\0"
            + "\0".join(sorted(proposal["evidenceIds"]))
        ).encode("utf-8")
    ).hexdigest()[:12]
    return {
        "characterId": f"char-inferred-{identity}",
        "displayName": proposal["displayName"],
        "status": "inferred",
        "confidence": proposal["confidence"],
        "evidenceIds": list(proposal["evidenceIds"]),
        "rationaleZh": proposal["rationaleZh"],
    }


def render_block_text(block: dict[str, Any]) -> str:
    """Render source text with visible, deterministic quest citations."""
    text = str(block.get("textZh") or "")
    if block.get("type") == "dialogue":
        character = block.get("character") or _unknown_character("unknown")
        text = f"{character['displayName']}：{text}"
    citations = " ".join(
        f"[Q{quest_id}]"
        for quest_id in sorted(set(block["provenance"].get("questIds") or []))
    )
    return f"{text} {citations}".strip()


def _synopsis_sentences(text: str) -> list[tuple[str, str]]:
    sentences = []
    for match in re.finditer(r"([^。！？]+)([。！？]?)", text):
        sentence = match.group(1).strip()
        if sentence:
            sentences.append((sentence, match.group(2) or "。"))
    return sentences


def _synopsis(metadata: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    facts = []
    rendered = []
    for fact in metadata.get("synopsisFacts") or []:
        quest_ids = sorted(set(fact.get("questIds") or []))
        citations = " ".join(f"[Q{quest_id}]" for quest_id in quest_ids)
        for text, punctuation in _synopsis_sentences(
            str(fact.get("textZh") or "").strip()
        ):
            rendered.append(f"{text} {citations}{punctuation}".strip())
            facts.append(
                {
                    "textZh": text,
                    "evidenceIds": list(fact.get("evidenceIds") or []),
                    "questIds": quest_ids,
                }
            )
    return " ".join(rendered), facts


def _appendix_entry(
    evidence: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    if evidence.get("duplicateOf"):
        reason = "duplicate"
        note = f"该来源行与 {evidence['duplicateOf']} 重复，逐行保留供审计。"
    elif evidence["kind"] == "title":
        reason = "non-narrative"
        note = "任务标题保留在证据附录，不重复改写为剧本动作。"
    else:
        reason = "non-narrative"
        note = "该来源行保留在证据附录，不强制戏剧化。"
    entry_id = f"A-{evidence['evidenceId'].replace(':', '-')}"
    entry = {
        "appendixEntryId": entry_id,
        "evidenceIds": [evidence["evidenceId"]],
        "questIds": [evidence["questId"]],
        "reason": reason,
        "sourceTextZh": [evidence["normalizedChinese"]],
        "noteZh": note,
    }
    disposition = {
        "evidenceId": evidence["evidenceId"],
        "questId": evidence["questId"],
        "destination": "appendix",
        "blockIds": [],
        "appendixEntryId": entry_id,
        "appendixReason": reason,
        "noteZh": note,
    }
    return entry, disposition


def build_storyline_document(
    storyline: dict[str, Any],
    quest_index: dict[int, dict[str, Any]],
    *,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one scene per quest and dispose every canonical evidence row."""
    metadata = metadata or {}
    headings = metadata.get("sceneHeadings") or {}
    proposals = metadata.get("characterProposals") or []
    proposal_by_evidence = {
        evidence_id: proposal
        for proposal in proposals
        for evidence_id in proposal.get("evidenceIds") or []
    }
    scenes = []
    appendix = []
    dispositions = []
    adaptation_counts: Counter[str] = Counter()
    character_counts = {"known": 0, "inferred": 0, "unknown": 0}
    evidence_count = 0

    for sequence, quest_id in enumerate(storyline["questIds"], 1):
        quest = quest_index[quest_id]
        scene_id = f"scene-{storyline['slug']}-{quest_id}"
        blocks = []
        block_ordinal = 0
        for evidence in quest["evidence"]:
            evidence_count += 1
            if (
                evidence["kind"] in _APPENDIX_KINDS
                or evidence.get("duplicateOf")
            ):
                entry, disposition = _appendix_entry(evidence)
                appendix.append(entry)
                dispositions.append(disposition)
                continue
            block_ordinal += 1
            block_id = f"block-{quest_id}-{block_ordinal:04d}"
            provenance = {
                "mode": "normalized",
                "evidenceIds": [evidence["evidenceId"]],
                "questIds": [quest_id],
            }
            block = {
                "blockId": block_id,
                "type": _BLOCK_TYPES[evidence["kind"]],
                "textZh": evidence["normalizedChinese"],
                "provenance": provenance,
            }
            if evidence["kind"] == "dialogue":
                proposal = proposal_by_evidence.get(evidence["evidenceId"])
                if proposal:
                    block["character"] = _proposal_character(proposal)
                    block["provenance"] = {
                        **provenance,
                        "mode": "adapted",
                        "adaptation": {
                            "kinds": ["inferred-character"],
                            "noteZh": "角色名来自经证据约束的模型推断建议。",
                        },
                    }
                    adaptation_counts["inferred-character"] += 1
                    character_counts["inferred"] += 1
                else:
                    block["character"] = _unknown_character(
                        evidence["evidenceId"]
                    )
                    character_counts["unknown"] += 1
            blocks.append(block)
            dispositions.append(
                {
                    "evidenceId": evidence["evidenceId"],
                    "questId": quest_id,
                    "destination": "screenplay",
                    "blockIds": [block_id],
                }
            )
        if not blocks:
            raise ValueError(f"Q{quest_id} has no screenplay-capable evidence")
        scenes.append(
            {
                "sceneId": scene_id,
                "storylineId": storyline["storylineId"],
                "sequence": sequence,
                "headingZh": str(
                    headings.get(str(quest_id))
                    or headings.get(quest_id)
                    or quest["title"]
                    or f"任务 Q{quest_id}"
                ),
                "questIds": [quest_id],
                "blocks": blocks,
            }
        )

    synopsis_zh, synopsis_provenance = _synopsis(metadata)
    public_storyline = {
        key: value
        for key, value in storyline.items()
        if key != "corpusOrderNotes"
    }
    public_storyline["displayTitle"] = str(
        metadata.get("titleZh")
        or storyline.get("displayTitle")
        or f"故事线 {storyline['storylineId']}"
    )
    return {
        "schemaVersion": 1,
        "storyline": public_storyline,
        "synopsisZh": synopsis_zh,
        "synopsisProvenance": synopsis_provenance,
        "questIds": list(storyline["questIds"]),
        "scenes": scenes,
        "appendix": appendix,
        "dispositions": dispositions,
        "metrics": {
            "questCount": len(storyline["questIds"]),
            "sceneCoveredQuestCount": len(
                {
                    quest_id
                    for scene in scenes
                    for quest_id in scene["questIds"]
                }
            ),
            "totalEvidenceItems": evidence_count,
            "disposedEvidenceItems": len(dispositions),
            "adaptationCounts": dict(sorted(adaptation_counts.items())),
            "characterCounts": character_counts,
        },
    }


def reconcile_storyline_document(
    document: dict[str, Any],
    storyline: dict[str, Any],
    quest_index: dict[int, dict[str, Any]],
    metadata: dict[str, Any],
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    """Rebuild deterministic affected content without deleting source evidence."""
    repairable = {
        "INVALID_QUEST_REFERENCE",
        "INVALID_EVIDENCE_REFERENCE",
        "INVALID_EVIDENCE_MEMBERSHIP",
        "INVALID_BLOCK_REFERENCE",
        "UNCITED_BLOCK",
        "UNMARKED_ADAPTATION",
        "OMITTED_EVIDENCE",
        "DUPLICATE_DISPOSITION",
        "QUEST_WITHOUT_SCENE",
        "INVALID_SCENE_MEMBERSHIP",
        "DUPLICATE_SCENE_ID",
        "MISSING_DIALOGUE_CHARACTER",
        "INVALID_CHARACTER_ATTRIBUTION",
        "INVALID_SYNOPSIS_PROVENANCE",
        "INVALID_METRICS",
    }
    if any(issue.get("code") not in repairable for issue in issues):
        return document
    return build_storyline_document(
        storyline,
        quest_index,
        metadata=metadata,
    )
