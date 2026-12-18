"""Build ordered legacy quest events or explicit evidence-level events."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .chronology import (
    ChronologyOverride,
    classify_temporal_role,
    load_chronology_overrides,
)


ROLE_ORDER = {
    "preamble": 0,
    "present": 1,
    "retrospective": 2,
    "transition": 3,
    "conflicting": 4,
}
_CHRONOLOGY_CONFIDENCE = {"confirmed", "supported", "candidate"}


def _confidence(value: object, *, default: str) -> str:
    normalized = str(value or "")
    return normalized if normalized in _CHRONOLOGY_CONFIDENCE else default


def _zone_id(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _reasons(value: object, *, default: str) -> list[str]:
    if not isinstance(value, list):
        return [default]
    reasons = [str(item) for item in value if str(item)]
    return reasons or [default]


def _validate_quest_inputs(
    storyline: dict[str, Any],
    main_quests: list[dict[str, Any]],
    supporting_quests: list[dict[str, Any]],
) -> tuple[
    dict[int, dict[str, Any]],
    dict[int, dict[str, Any]],
    list[int],
]:
    seen: set[int] = set()
    provided_quest_ids: list[int] = []
    main_by_id: dict[int, dict[str, Any]] = {}
    supporting_by_id: dict[int, dict[str, Any]] = {}

    for quests, destination in (
        (main_quests, main_by_id),
        (supporting_quests, supporting_by_id),
    ):
        for quest in quests:
            quest_id = int(quest["questId"])
            if quest_id in seen:
                raise ValueError(f"duplicate quest ID {quest_id}")
            seen.add(quest_id)
            provided_quest_ids.append(quest_id)
            destination[quest_id] = quest

    for storyline_quest_id_value in storyline.get("questIds") or []:
        storyline_quest_id = int(storyline_quest_id_value)
        if storyline_quest_id not in main_by_id:
            raise ValueError(
                f"storyline quest ID {storyline_quest_id} "
                "is missing from main_quests"
            )

    return main_by_id, supporting_by_id, provided_quest_ids


def _quest_evidence_ids(quest: dict[str, Any]) -> list[str]:
    return [
        str(item["evidenceId"])
        for item in quest.get("evidence") or []
        if item.get("evidenceId")
    ]


def _legacy_cutscene_evidence_by_quest(
    cutscenes: list[dict[str, Any]],
) -> dict[int, list[str]]:
    result: dict[int, list[str]] = {}
    for cutscene in cutscenes:
        evidence_ids = [
            str(entry["evidenceId"])
            for entry in sorted(
                cutscene.get("entries") or [],
                key=lambda item: int(item.get("sequence") or 0),
            )
        ]
        for quest_id_value in cutscene.get("questIds") or []:
            quest_id = int(quest_id_value)
            values = result.setdefault(quest_id, [])
            for evidence_id in evidence_ids:
                if evidence_id not in values:
                    values.append(evidence_id)
    return result


def _build_legacy_narrative_events(
    storyline: dict[str, Any],
    main_by_id: dict[int, dict[str, Any]],
    supporting_by_id: dict[int, dict[str, Any]],
    cutscenes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    cutscene_evidence = _legacy_cutscene_evidence_by_quest(cutscenes)
    events: list[dict[str, Any]] = []

    for main_quest_id_value in storyline.get("questIds") or []:
        main_quest_id = int(main_quest_id_value)
        quest = main_by_id[main_quest_id]
        events.append(
            {
                "eventId": f"main:{main_quest_id}",
                "sequence": len(events) + 1,
                "kind": "main",
                "wrapperQuestId": main_quest_id,
                "questId": main_quest_id,
                "zoneId": None,
                "chronologyConfidence": "confirmed",
                "chronologyReasons": ["main-storyline-order"],
                "evidenceIds": [
                    *_quest_evidence_ids(quest),
                    *cutscene_evidence.get(main_quest_id, []),
                ],
            }
        )

        link_by_quest_id: dict[int, dict[str, Any]] = {}
        for link in quest.get("dungeonNarrativeLinks") or []:
            for supporting_id in link.get("questIds") or []:
                link_by_quest_id[int(supporting_id)] = link

        for supporting_id_value in (
            quest.get("dungeonNarrativeQuestIds") or []
        ):
            supporting_id = int(supporting_id_value)
            supporting = supporting_by_id.get(supporting_id)
            if supporting is None:
                continue
            link = link_by_quest_id.get(supporting_id, {})
            events.append(
                {
                    "eventId": f"dungeon:{supporting_id}",
                    "sequence": len(events) + 1,
                    "kind": "dungeon",
                    "wrapperQuestId": main_quest_id,
                    "questId": supporting_id,
                    "zoneId": link.get("zoneId"),
                    "chronologyConfidence": str(
                        link.get("confidence") or "supported"
                    ),
                    "chronologyReasons": list(
                        link.get("reasons") or ["dungeon-wrapper-order"]
                    ),
                    "evidenceIds": [
                        *_quest_evidence_ids(supporting),
                        *cutscene_evidence.get(supporting_id, []),
                    ],
                }
            )

    return events


def _quest_placements(
    storyline: dict[str, Any],
    quest_by_id: dict[int, dict[str, Any]],
    provided_quest_ids: list[int],
) -> list[dict[str, Any]]:
    placements: list[dict[str, Any]] = []
    placed: set[int] = set()
    is_prologue = storyline.get("chapterType") == "prologue"
    main_kind = "prologue" if is_prologue else "main"
    storyline_quest_ids = [
        int(quest_id) for quest_id in storyline.get("questIds") or []
    ]

    for main_quest_id in storyline_quest_ids:
        quest = quest_by_id[main_quest_id]
        placements.append(
            {
                "quest": quest,
                "kind": main_kind,
                "wrapperQuestId": main_quest_id,
                "zoneId": None,
                "chronologyConfidence": "confirmed",
                "chronologyReasons": [
                    (
                        "prologue-chapter-order"
                        if is_prologue
                        else "main-storyline-order"
                    )
                ],
                "redirectedOnly": False,
            }
        )
        placed.add(main_quest_id)

        link_by_quest_id: dict[int, dict[str, Any]] = {}
        for link in quest.get("dungeonNarrativeLinks") or []:
            for supporting_id in link.get("questIds") or []:
                link_by_quest_id[int(supporting_id)] = link

        for supporting_id_value in (
            quest.get("dungeonNarrativeQuestIds") or []
        ):
            supporting_id = int(supporting_id_value)
            supporting = quest_by_id.get(supporting_id)
            if supporting is None or supporting_id in placed:
                continue
            link = link_by_quest_id.get(supporting_id, {})
            placements.append(
                {
                    "quest": supporting,
                    "kind": "prologue" if is_prologue else "dungeon",
                    "wrapperQuestId": main_quest_id,
                    "zoneId": _zone_id(link.get("zoneId")),
                    "chronologyConfidence": _confidence(
                        link.get("confidence"),
                        default="supported",
                    ),
                    "chronologyReasons": _reasons(
                        link.get("reasons"),
                        default="dungeon-wrapper-order",
                    ),
                    "redirectedOnly": False,
                }
            )
            placed.add(supporting_id)

    default_wrapper = (
        storyline_quest_ids[0] if storyline_quest_ids else None
    )
    for supporting_id_value in (
        storyline.get("supportingQuestIds") or []
    ):
        supporting_id = int(supporting_id_value)
        supporting = quest_by_id.get(supporting_id)
        if supporting is None or supporting_id in placed:
            continue
        placements.append(
            {
                "quest": supporting,
                "kind": "prologue" if is_prologue else "dungeon",
                "wrapperQuestId": (
                    default_wrapper
                    if default_wrapper is not None
                    else supporting_id
                ),
                "zoneId": None,
                "chronologyConfidence": (
                    "confirmed" if is_prologue else "supported"
                ),
                "chronologyReasons": [
                    (
                        "prologue-supporting-order"
                        if is_prologue
                        else "supporting-storyline-order"
                    )
                ],
                "redirectedOnly": is_prologue,
            }
        )
        placed.add(supporting_id)

    for quest_id in provided_quest_ids:
        if quest_id in placed:
            continue
        placements.append(
            {
                "quest": quest_by_id[quest_id],
                "kind": "prologue" if is_prologue else "dungeon",
                "wrapperQuestId": quest_id,
                "zoneId": None,
                "chronologyConfidence": "candidate",
                "chronologyReasons": ["redirected-evidence-order"],
                "redirectedOnly": True,
            }
        )
        placed.add(quest_id)

    return placements


def _cutscene_entries_by_owner(
    cutscenes: list[dict[str, Any]],
    provided_quest_ids: list[int],
) -> dict[int, list[dict[str, Any]]]:
    quest_order = {
        quest_id: index
        for index, quest_id in enumerate(provided_quest_ids)
    }
    result: dict[int, list[dict[str, Any]]] = {}
    for cutscene in cutscenes:
        member_ids = [
            int(quest_id)
            for quest_id in cutscene.get("questIds") or []
            if int(quest_id) in quest_order
        ]
        if not member_ids:
            continue
        owner_id = min(member_ids, key=quest_order.__getitem__)
        result.setdefault(owner_id, []).extend(
            sorted(
                cutscene.get("entries") or [],
                key=lambda item: int(item.get("sequence") or 0),
            )
        )
    return result


def build_narrative_events(
    storyline: dict[str, Any],
    main_quests: list[dict[str, Any]],
    supporting_quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    *,
    destination_chapter_id: str | None = None,
    chronology_overrides: Mapping[str, ChronologyOverride] | None = None,
) -> list[dict[str, Any]]:
    """Build legacy quest events or explicit evidence-level events."""
    main_by_id, supporting_by_id, provided_quest_ids = (
        _validate_quest_inputs(
            storyline,
            main_quests,
            supporting_quests,
        )
    )
    if destination_chapter_id is None:
        return _build_legacy_narrative_events(
            storyline,
            main_by_id,
            supporting_by_id,
            cutscenes,
        )

    chapter_id = str(destination_chapter_id)
    overrides = (
        chronology_overrides
        if chronology_overrides is not None
        else load_chronology_overrides()
    )
    quest_by_id = {**main_by_id, **supporting_by_id}

    placements = _quest_placements(
        storyline,
        quest_by_id,
        provided_quest_ids,
    )
    cutscene_entries = _cutscene_entries_by_owner(
        cutscenes,
        provided_quest_ids,
    )
    events: list[dict[str, Any]] = []
    emitted_evidence_ids: set[str] = set()

    def append_event(
        *,
        evidence_id: str,
        placement: dict[str, Any],
        kind: str,
        temporal_role: str,
        chronology_confidence: str,
        chronology_reasons: list[str],
        visible_in_screenplay: bool,
    ) -> None:
        if evidence_id in emitted_evidence_ids:
            return
        emitted_evidence_ids.add(evidence_id)
        quest_id = int(placement["quest"]["questId"])
        events.append(
            {
                "eventId": f"event:{chapter_id}:{evidence_id}",
                "sequence": len(events) + 1,
                "chapterId": chapter_id,
                "kind": kind,
                "wrapperQuestId": int(placement["wrapperQuestId"]),
                "questId": quest_id,
                "zoneId": placement["zoneId"],
                "temporalRole": temporal_role,
                "chronologyConfidence": chronology_confidence,
                "chronologyReasons": chronology_reasons,
                "evidenceIds": [evidence_id],
                "visibleInScreenplay": visible_in_screenplay,
            }
        )

    for placement in placements:
        quest = placement["quest"]
        classified_evidence: list[tuple[int, int, dict[str, Any], str]] = []
        for source_index, evidence in enumerate(quest.get("evidence") or []):
            classification = classify_temporal_role(
                evidence,
                overrides=overrides,
            )
            destination = classification["destinationChapterId"]
            if destination is not None and destination != chapter_id:
                continue
            if placement["redirectedOnly"] and destination != chapter_id:
                continue
            role = classification["role"]
            classified_evidence.append(
                (
                    ROLE_ORDER[role],
                    source_index,
                    classification,
                    str(evidence["evidenceId"]),
                )
            )

        for _, _, classification, evidence_id in sorted(
            classified_evidence,
            key=lambda item: (item[0], item[1]),
        ):
            role = classification["role"]
            append_event(
                evidence_id=evidence_id,
                placement=placement,
                kind=str(placement["kind"]),
                temporal_role=role,
                chronology_confidence=str(
                    placement["chronologyConfidence"]
                ),
                chronology_reasons=list(
                    placement["chronologyReasons"]
                ),
                visible_in_screenplay=role != "conflicting",
            )

        quest_id = int(quest["questId"])
        for entry in cutscene_entries.get(quest_id, []):
            append_event(
                evidence_id=str(entry["evidenceId"]),
                placement=placement,
                kind="cutscene",
                temporal_role="present",
                chronology_confidence="confirmed",
                chronology_reasons=["confirmed-cutscene-order"],
                visible_in_screenplay=True,
            )

    return events
