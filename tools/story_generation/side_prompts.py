"""Prompts and validators for evidence-bound side-story generation."""

from __future__ import annotations

import json
from dataclasses import asdict, is_dataclass
from typing import Any

from tools.story_generation.cache import digest_value
from tools.story_generation.side_classification import classify_side_quest


SIDE_SUMMARY_PROMPT_VERSION = "side-summary-v1"
SIDE_SCREENPLAY_PROMPT_VERSION = "side-screenplay-v1"


def side_quest_source_digest(quest: dict[str, Any]) -> str:
    """Digest stable quest source fields without test/runtime helper keys."""
    return digest_value(
        {
            key: value
            for key, value in quest.items()
            if not str(key).startswith("_")
        }
    )


def build_side_quest_summary_prompt(
    quest: dict[str, Any],
    character_catalog: list[dict[str, Any]],
) -> str:
    classification = classify_side_quest(quest)
    payload = {
        "promptVersion": SIDE_SUMMARY_PROMPT_VERSION,
        "sourceDigest": side_quest_source_digest(quest),
        "questId": quest["questId"],
        "classification": {
            "category": classification.category,
            "repeatable": classification.repeatable,
            "historicalEvent": classification.historical_event,
        },
        "evidence": list(quest.get("evidence") or []),
        "rowDispositions": classification.row_dispositions,
        "characterCatalog": character_catalog,
        "outputSchema": {
            "questId": quest["questId"],
            "shortSummaryZh": "string",
            "facts": [
                {
                    "textZh": "string",
                    "evidenceIds": ["Q<questId>:<kind>:<ordinal>"],
                }
            ],
            "characters": [
                {
                    "characterId": "string",
                    "displayName": "国服名称或未知角色",
                    "status": "known|inferred|unknown",
                    "confidence": 0.0,
                    "evidenceIds": ["evidence-id"],
                    "rationaleZh": "string",
                }
            ],
            "sourceDigest": side_quest_source_digest(quest),
        },
    }
    return (
        "你是支线剧情事实编辑。只总结来源中可证明的独立剧情。\n"
        "不得把玩法目标写成剧情事实，不得新增对白、事件或角色身份。\n"
        "每条事实必须引用该任务的叙事证据；角色名只能来自国服目录，"
        "证据不足时使用未知角色。\n\n"
        + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    )


def _ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def validate_side_quest_summary(
    value: Any,
    quest: dict[str, Any],
) -> list[str]:
    """Validate one summary against exact quest rows and CN names."""
    errors: list[str] = []
    if not isinstance(value, dict):
        return ["side quest summary must be an object"]
    quest_id = int(quest["questId"])
    if value.get("questId") != quest_id:
        errors.append(f"questId must equal {quest_id}")
    expected_digest = side_quest_source_digest(quest)
    if value.get("sourceDigest") != expected_digest:
        errors.append(f"sourceDigest must equal {expected_digest}")
    if (
        not isinstance(value.get("shortSummaryZh"), str)
        or not value["shortSummaryZh"].strip()
    ):
        errors.append("shortSummaryZh must be non-empty")

    classification = classify_side_quest(quest)
    all_ids = {
        str(item.get("evidenceId"))
        for item in quest.get("evidence") or []
        if item.get("evidenceId")
    }
    narrative_ids = {
        item["evidenceId"]
        for item in classification.row_dispositions
        if item["destination"] == "narrative"
    }

    facts = value.get("facts")
    if not isinstance(facts, list) or not facts:
        errors.append("facts must not be empty")
        facts = []
    for index, fact in enumerate(facts, 1):
        if not isinstance(fact, dict):
            errors.append(f"fact {index} must be an object")
            continue
        if not isinstance(fact.get("textZh"), str) or not fact["textZh"].strip():
            errors.append(f"fact {index}.textZh must be non-empty")
        evidence_ids = _ids(fact.get("evidenceIds"))
        if not evidence_ids:
            errors.append(f"fact {index} requires citations")
        invented = set(evidence_ids) - all_ids
        if invented:
            errors.append(
                f"fact {index} references unknown evidence "
                + ", ".join(sorted(invented))
            )
        if evidence_ids and not set(evidence_ids).issubset(narrative_ids):
            errors.append(
                f"fact {index} must cite only narrative evidence"
            )

    catalog = quest.get("_characterCatalog") or []
    allowed_names = {
        str(item.get("displayName"))
        for item in catalog
        if item.get("displayName")
    }
    characters = value.get("characters")
    if not isinstance(characters, list):
        errors.append("characters must be a list")
        characters = []
    for index, character in enumerate(characters, 1):
        if not isinstance(character, dict):
            errors.append(f"character {index} must be an object")
            continue
        status = character.get("status")
        display_name = character.get("displayName")
        confidence = character.get("confidence")
        evidence_ids = _ids(character.get("evidenceIds"))
        if not evidence_ids or not set(evidence_ids).issubset(all_ids):
            errors.append(
                f"character {index} evidenceIds must belong to the quest"
            )
        if status == "unknown":
            if display_name != "未知角色" or confidence != 0:
                errors.append(
                    f"character {index} unknown identity must use 未知角色 "
                    "with zero confidence"
                )
        elif status in {"known", "inferred"}:
            if display_name not in allowed_names:
                errors.append(
                    f"character {index} displayName is absent from "
                    "the CN character catalog"
                )
            if (
                not isinstance(confidence, (int, float))
                or confidence < (0.75 if status == "inferred" else 0)
            ):
                errors.append(
                    f"character {index} confidence is below its threshold"
                )
            if status == "inferred" and len(set(evidence_ids)) < 2:
                errors.append(
                    f"character {index} inferred identity requires "
                    "two evidence IDs"
                )
        else:
            errors.append(f"character {index}.status is invalid")
        if (
            not isinstance(character.get("rationaleZh"), str)
            or not character["rationaleZh"].strip()
        ):
            errors.append(f"character {index}.rationaleZh must be non-empty")
    return errors


def build_side_screenplay_prompt(
    definition: Any,
    quests: list[dict[str, Any]],
    summaries: dict[int, dict[str, Any]],
    cutscenes: list[dict[str, Any]],
) -> str:
    """Request assembly while preserving branches and availability."""
    public_definition = (
        asdict(definition) if is_dataclass(definition) else definition
    )
    payload = {
        "promptVersion": SIDE_SCREENPLAY_PROMPT_VERSION,
        "definition": public_definition,
        "quests": quests,
        "summaries": summaries,
        "confirmedCutscenes": cutscenes,
        "outputSchema": {
            "titleZh": "string",
            "synopsisFacts": [
                {"textZh": "string", "evidenceIds": ["evidence-id"]}
            ],
            "scenes": [
                {
                    "sceneId": "scene-<sideStoryId>-<ordinal>",
                    "headingZh": "string",
                    "evidenceIds": ["evidence-id"],
                    "shots": [
                        {
                            "shotId": "shot-<sideStoryId>-<ordinal>",
                            "evidenceIds": ["evidence-id"],
                            "characterProposals": [],
                        }
                    ],
                }
            ],
        },
    }
    return (
        "你是支线电影剧本装配编辑。只按证据组织场景和镜头。\n"
        "不得把互斥分支压平成默认路径；职业、选择、活动限制必须保留。\n"
        "任务目标和玩法说明不得直接进入正文，已确认过场对白不得改写"
        "或重排。\n\n"
        + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    )
