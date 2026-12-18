"""Explainable, read-only side-story to main-scene matching."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


MATCH_LEVELS = {"confirmed", "high", "thematic", "rejected"}
SUPPLEMENT_TYPES = {
    "character-background",
    "worldbuilding",
    "foreshadowing",
    "concurrent-event",
    "aftermath",
    "resolution",
    "alternate-perspective",
}


@dataclass(frozen=True, slots=True)
class SideMainTarget:
    storyline_id: str
    scene_id: str | None
    shot_id: str | None


@dataclass(frozen=True, slots=True)
class SideMainMatch:
    side_story_id: str
    level: str
    target: SideMainTarget
    placement: str
    supplement_type: str
    explanation_zh: str
    evidence_signals: list[dict[str, Any]]
    availability_warnings: list[str]
    default_recommendation: bool


def _tokens(text: str) -> set[str]:
    normalized = re.sub(r"\s+", "", text.casefold())
    words = set(re.findall(r"[a-z0-9]{3,}", normalized))
    chinese = "".join(
        character
        for character in normalized
        if "\u3400" <= character <= "\u9fff"
    )
    words.update(
        chinese[index : index + 2]
        for index in range(max(0, len(chinese) - 1))
    )
    return words


def _semantic_support(side_text: str, main_text: str) -> tuple[bool, int]:
    shared = _tokens(side_text) & _tokens(main_text)
    return bool(shared), len(shared)


def _availability_warnings(side: dict[str, Any]) -> list[str]:
    availability = side.get("availability") or {}
    class_keys = [
        str(value) for value in availability.get("classKeys") or []
    ]
    warnings = [
        str(value) for value in availability.get("warnings") or []
    ]
    if class_keys:
        return ["职业限制：" + "、".join(class_keys), *warnings]
    return warnings


def _placement(side: dict[str, Any], main: dict[str, Any]) -> str:
    side_time = side.get("chronology")
    main_time = main.get("chronology")
    if isinstance(side_time, (int, float)) and isinstance(
        main_time, (int, float)
    ):
        if side_time < main_time:
            return "before"
        if side_time > main_time:
            return "after"
    return "during"


def _chronology_conflict(
    side: dict[str, Any],
    main: dict[str, Any],
) -> bool:
    constraint = side.get("chronologyConstraint") or {}
    main_time = main.get("chronology")
    if not isinstance(main_time, (int, float)):
        return False
    earliest = constraint.get("earliest")
    latest = constraint.get("latest")
    if isinstance(earliest, (int, float)) and main_time < earliest:
        return True
    return isinstance(latest, (int, float)) and main_time > latest


def _supplement_type(
    signal_kinds: set[str],
    placement: str,
) -> str:
    if "shared-character" in signal_kinds:
        return "character-background"
    if placement == "after":
        return "aftermath"
    if placement == "before":
        return "foreshadowing"
    if "shared-zone" in signal_kinds:
        return "worldbuilding"
    return "alternate-perspective"


def match_side_story(
    side: dict[str, Any],
    main_index: list[dict[str, Any]],
) -> list[SideMainMatch]:
    """Match without mutating either side or main screenplay inputs."""
    side_story_id = str(side["sideStoryId"])
    relationship_targets: dict[int, dict[str, Any]] = {}
    for relationship in side.get("questRelationships") or []:
        target = relationship.get("targetQuestId")
        if isinstance(target, int):
            relationship_targets[target] = relationship
    side_zones = set(side.get("zones") or [])
    side_characters = set(side.get("characters") or [])
    side_entities = set(side.get("entities") or [])
    side_text = str(side.get("summaryZh") or "")
    warnings = _availability_warnings(side)
    results: list[tuple[int, SideMainMatch]] = []

    for main in main_index:
        signals: list[dict[str, Any]] = []
        matched_relation = next(
            (
                relationship_targets[quest_id]
                for quest_id in main.get("questIds") or []
                if quest_id in relationship_targets
            ),
            None,
        )
        if matched_relation is not None:
            signals.append(
                {
                    "kind": "typed-quest-relation",
                    "value": str(matched_relation.get("type") or ""),
                    "evidenceId": matched_relation.get("evidenceId"),
                }
            )
        shared_zones = sorted(side_zones & set(main.get("zones") or []))
        if shared_zones:
            signals.append({"kind": "shared-zone", "values": shared_zones})
        shared_characters = sorted(
            side_characters & set(main.get("characters") or [])
        )
        if shared_characters:
            signals.append(
                {"kind": "shared-character", "values": shared_characters}
            )
        shared_entities = sorted(
            side_entities & set(main.get("entities") or [])
        )
        if shared_entities:
            signals.append(
                {"kind": "shared-entity", "values": shared_entities}
            )
        semantic, semantic_score = _semantic_support(
            side_text,
            str(main.get("textZh") or ""),
        )
        if semantic:
            signals.append(
                {
                    "kind": "semantic-support",
                    "sharedTokenCount": semantic_score,
                }
            )
        if not signals:
            continue

        placement = _placement(side, main)
        structural_kinds = {
            signal["kind"]
            for signal in signals
            if signal["kind"]
            in {
                "typed-quest-relation",
                "shared-zone",
                "shared-character",
                "shared-entity",
            }
        }
        conflict = _chronology_conflict(side, main)
        if conflict:
            level = "rejected"
            rank = 0
        elif matched_relation is not None:
            level = "confirmed"
            rank = 4
        elif len(structural_kinds) >= 2 and semantic:
            level = "high"
            rank = 3
        else:
            level = "thematic"
            rank = 2
        supplement_type = _supplement_type(
            structural_kinds,
            placement,
        )
        explanation = (
            f"支线通过{len(structural_kinds)}类结构信号"
            f"{'及语义支持' if semantic else ''}关联到主线，"
            f"建议放在目标镜头{placement}。"
        )
        match = SideMainMatch(
            side_story_id=side_story_id,
            level=level,
            target=SideMainTarget(
                storyline_id=str(main["storylineId"]),
                scene_id=(
                    str(main["sceneId"]) if main.get("sceneId") else None
                ),
                shot_id=(
                    str(main["shotId"]) if main.get("shotId") else None
                ),
            ),
            placement=placement,
            supplement_type=supplement_type,
            explanation_zh=explanation,
            evidence_signals=signals,
            availability_warnings=warnings,
            default_recommendation=level in {"confirmed", "high"},
        )
        specificity = 2 if main.get("shotId") else 1 if main.get("sceneId") else 0
        results.append((rank * 100 + specificity * 10 + len(signals), match))

    results.sort(
        key=lambda item: (
            -item[0],
            item[1].target.storyline_id,
            item[1].target.scene_id or "",
            item[1].target.shot_id or "",
        )
    )
    return [item[1] for item in results]
