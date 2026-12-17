"""Deterministic side-story movie screenplay construction."""

from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from tools.story_generation.corpus import clean_text
from tools.story_generation.main_screenplay import build_main_document
from tools.story_generation.side_classification import classify_side_quest


_KIND_MAP = {
    "title": "title",
    "summary": "summary",
    "stageObjective": "storyNode",
    "talk": "dialogue",
    "balloon": "dialogue",
    "choice": "choice",
    "popup": "visual",
    "success": "result",
    "failure": "failure",
    "other": "other",
}


def normalize_side_quests(
    quests: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Convert enriched-source row kinds to the cinematic ledger kinds."""
    result = []
    for quest in quests:
        evidence = []
        title = ""
        for item in quest.get("evidence") or []:
            normalized_text = clean_text(
                str(
                    item.get("normalizedChinese")
                    or item.get("rawChinese")
                    or ""
                )
            )
            kind = _KIND_MAP.get(
                str(item.get("kind") or ""),
                "other",
            )
            normalized = {
                **item,
                "kind": kind,
                "normalizedChinese": normalized_text,
            }
            if kind == "title" and not title:
                title = normalized_text
            evidence.append(normalized)
        result.append(
            {
                **quest,
                "title": title or f"任务 {quest['questId']}",
                "evidence": evidence,
            }
        )
    return result


def _definition_dict(definition: Any) -> dict[str, Any]:
    if is_dataclass(definition):
        return asdict(definition)
    return dict(definition)


def _public_definition(definition: dict[str, Any]) -> dict[str, Any]:
    branches = definition.get("branches") or []
    variants = definition.get("class_variants")
    if variants is None:
        variants = definition.get("classVariants") or []
    return {
        "sideStoryId": str(
            definition.get("side_story_id")
            or definition.get("sideStoryId")
        ),
        "rootQuestIds": list(
            definition.get("root_quest_ids")
            or definition.get("rootQuestIds")
            or []
        ),
        "orderedQuestIds": list(
            definition.get("ordered_quest_ids")
            or definition.get("orderedQuestIds")
            or []
        ),
        "branches": [
            {
                "kind": str(item.get("kind") or ""),
                "fromQuestIds": list(
                    item.get("from_quest_ids")
                    or item.get("fromQuestIds")
                    or []
                ),
                "toQuestIds": list(
                    item.get("to_quest_ids")
                    or item.get("toQuestIds")
                    or []
                ),
                "relationshipType": str(
                    item.get("relationship_type")
                    or item.get("relationshipType")
                    or ""
                ),
            }
            for item in branches
        ],
        "classVariants": [
            {
                "classKey": str(
                    item.get("class_key")
                    or item.get("classKey")
                    or ""
                ),
                "questIds": list(item.get("quest_ids") or item.get("questIds") or []),
                "alternateGroupId": int(
                    item.get("alternate_group_id")
                    or item.get("alternateGroupId")
                    or 0
                ),
            }
            for item in variants
        ],
        "orderingBasis": str(
            definition.get("ordering_basis")
            or definition.get("orderingBasis")
            or "standalone"
        ),
        "warnings": list(definition.get("warnings") or []),
    }


def build_side_document(
    *,
    definition: Any,
    quests: list[dict[str, Any]],
    summaries: dict[int, dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    assembly: dict[str, Any],
) -> dict[str, Any]:
    """Build a side screenplay with the same evidence rules as main-v2."""
    definition_value = _definition_dict(definition)
    public_definition = _public_definition(definition_value)
    normalized_quests = normalize_side_quests(quests)
    quest_ids = list(public_definition["orderedQuestIds"])
    ordered_summaries = [
        summaries[quest_id]
        for quest_id in quest_ids
        if quest_id in summaries
    ]
    summary_facts = [
        fact
        for summary in ordered_summaries
        for fact in summary.get("facts") or []
    ]
    cinematic_assembly = {
        **assembly,
        "titleZh": str(
            assembly.get("titleZh")
            or (
                normalized_quests[0]["title"]
                if normalized_quests
                else public_definition["sideStoryId"]
            )
        ),
        "synopsisFacts": list(
            assembly.get("synopsisFacts") or summary_facts
        ),
    }
    main_document = build_main_document(
        storyline={
            "storylineId": public_definition["sideStoryId"],
            "groupIds": [],
            "slug": public_definition["sideStoryId"],
            "displayTitle": cinematic_assembly["titleZh"],
            "questIds": quest_ids,
        },
        quests=normalized_quests,
        cutscenes=cutscenes,
        assembly=cinematic_assembly,
    )
    short_summary = "；".join(
        str(item.get("shortSummaryZh") or "")
        for item in ordered_summaries
        if item.get("shortSummaryZh")
    )
    classifications = [
        classify_side_quest(quest)
        for quest in quests
    ]
    class_keys = sorted(
        {
            item["classKey"]
            for item in public_definition["classVariants"]
            if item["classKey"]
        }
    )
    return {
        "schemaVersion": 2,
        "sideStory": public_definition,
        "availability": {
            "classKeys": class_keys,
            "repeatable": any(item.repeatable for item in classifications),
            "historicalEvent": any(
                item.historical_event for item in classifications
            ),
            "warnings": list(public_definition["warnings"]),
        },
        "titleZh": main_document["titleZh"],
        "shortSummaryZh": short_summary or main_document["synopsisZh"],
        "fullSummaryZh": main_document["synopsisZh"],
        "fullSummaryProvenance": main_document["synopsisProvenance"],
        "questIds": main_document["questIds"],
        "cutsceneIds": main_document["cutsceneIds"],
        "scenes": main_document["scenes"],
        "dispositions": main_document["dispositions"],
        "metrics": main_document["metrics"],
    }
