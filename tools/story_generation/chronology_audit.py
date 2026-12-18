"""Build a compact, deterministic human-review report for main chronology."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from typing import Any

from .cache import canonical_json_bytes
from .chronology import (
    KNOWN_DESTINATION_CHAPTER_IDS,
    STRONG_CONTINUITY_REASONS,
    WEAK_CONTINUITY_REASONS,
)
from .corpus import storyline_sort_key
from .main_contracts import TRANSITION_STATUSES


_EXPECTED_CHAPTER_IDS = tuple(
    sorted(KNOWN_DESTINATION_CHAPTER_IDS, key=storyline_sort_key)
)
_UNRESOLVED_HEADINGS = {"场景未定", "地点未详"}
_REDIRECT_PREFIX = "redirected-to-chapter-"


def _chapter_sort_key(
    value: str,
) -> tuple[int, tuple[int, ...], str]:
    if value in KNOWN_DESTINATION_CHAPTER_IDS:
        return (0, storyline_sort_key(value), "")
    return (1, (), value)


def _mapping(value: object, path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{path} must be an object")
    return dict(value)


def _list(value: object, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise ValueError(f"{path} must be a list")
    return value


def _dict_list(value: object, path: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for index, item in enumerate(_list(value, path)):
        result.append(_mapping(item, f"{path}[{index}]"))
    return result


def _string(value: object, path: str, *, allow_empty: bool = True) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{path} must be a string")
    if not allow_empty and not value:
        raise ValueError(f"{path} must be non-empty")
    return value


def _string_list(value: object, path: str) -> list[str]:
    result: list[str] = []
    for index, item in enumerate(_list(value, path)):
        result.append(
            _string(item, f"{path}[{index}]", allow_empty=False)
        )
    return result


def _dedupe_strings(values: list[str]) -> list[str]:
    result: list[str] = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def _documents_by_chapter(
    documents: Mapping[str, dict[str, Any]]
    | list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    if isinstance(documents, Mapping):
        values = []
        for key, document in documents.items():
            if not isinstance(key, str):
                raise ValueError("documents keys must be strings")
            values.append((key, document, f"documents[{key}]"))
    elif isinstance(documents, list):
        values = [
            ("", document, f"documents[{index}]")
            for index, document in enumerate(documents)
        ]
    else:
        raise ValueError("documents must be an object or list")
    result: dict[str, dict[str, Any]] = {}
    for fallback_id, document_value, path in values:
        document = _mapping(document_value, path)
        storyline = _mapping(
            document.get("storyline"),
            f"{path}.storyline",
        )
        raw_chapter_id = storyline.get("storylineId")
        chapter_id = (
            _string(
                raw_chapter_id,
                f"{path}.storyline.storylineId",
                allow_empty=False,
            )
            if raw_chapter_id is not None
            else fallback_id
        )
        if not chapter_id:
            raise ValueError(
                f"{path}.storyline.storylineId must be non-empty"
            )
        if chapter_id not in KNOWN_DESTINATION_CHAPTER_IDS:
            raise ValueError(
                f"{path}.storyline.storylineId must be a known chapter ID"
            )
        if chapter_id in result:
            raise ValueError(f"duplicate chapter ID: {chapter_id}")
        result[chapter_id] = document
    return {
        chapter_id: result[chapter_id]
        for chapter_id in sorted(result, key=_chapter_sort_key)
    }


def _event_ledgers_by_chapter(
    event_ledgers: Mapping[str, Any] | list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    if isinstance(event_ledgers, Mapping):
        values = []
        for chapter_id, ledger in event_ledgers.items():
            if not isinstance(chapter_id, str):
                raise ValueError("eventLedgers keys must be strings")
            values.append(
                (
                    chapter_id,
                    ledger,
                    f"eventLedgers[{chapter_id}]",
                )
            )
    elif isinstance(event_ledgers, list):
        values = [
            (
                _string(
                    _mapping(
                        ledger,
                        f"eventLedgers[{index}]",
                    ).get("chapterId"),
                    f"eventLedgers[{index}].chapterId",
                    allow_empty=False,
                ),
                ledger,
                f"eventLedgers[{index}]",
            )
            for index, ledger in enumerate(event_ledgers)
        ]
    else:
        raise ValueError("eventLedgers must be an object or list")
    result: dict[str, dict[str, Any]] = {}
    for chapter_id, raw_ledger, path in values:
        if chapter_id not in KNOWN_DESTINATION_CHAPTER_IDS:
            raise ValueError(f"{path}.chapterId must be a known chapter ID")
        if chapter_id in result:
            raise ValueError(
                f"{path}.chapterId duplicates chapter ledger {chapter_id}"
            )
        ledger = _mapping(raw_ledger, path)
        raw_events = ledger.get(
            "events",
            ledger.get("narrativeEvents", []),
        )
        events = _dict_list(raw_events, f"{path}.events")
        normalized_events = []
        event_ids: set[str] = set()
        for index, event in enumerate(events):
            event_path = f"{path}.events[{index}]"
            event_id = _string(
                event.get("eventId"),
                f"{event_path}.eventId",
                allow_empty=False,
            )
            if event_id in event_ids:
                raise ValueError(
                    f"{event_path}.eventId duplicates event {event_id}"
                )
            event_ids.add(event_id)
            event_chapter_id = _string(
                event.get("chapterId"),
                f"{event_path}.chapterId",
                allow_empty=False,
            )
            if event_chapter_id not in KNOWN_DESTINATION_CHAPTER_IDS:
                raise ValueError(
                    f"{event_path}.chapterId must be a known chapter ID"
                )
            evidence_ids = _dedupe_strings(
                _string_list(
                    event.get("evidenceIds"),
                    f"{event_path}.evidenceIds",
                )
            )
            chronology_reasons = _dedupe_strings(
                _string_list(
                    event.get("chronologyReasons", []),
                    f"{event_path}.chronologyReasons",
                )
            )
            zone_id = event.get("zoneId")
            if (
                zone_id is not None
                and (
                    isinstance(zone_id, bool)
                    or not isinstance(zone_id, int)
                )
            ):
                raise ValueError(
                    f"{event_path}.zoneId must be an integer or null"
                )
            normalized_events.append(
                {
                    **event,
                    "eventId": event_id,
                    "chapterId": event_chapter_id,
                    "evidenceIds": evidence_ids,
                    "chronologyReasons": chronology_reasons,
                    "zoneId": zone_id,
                }
            )
        result[chapter_id] = {
            **ledger,
            "events": normalized_events,
        }
    return {
        chapter_id: result[chapter_id]
        for chapter_id in sorted(result, key=_chapter_sort_key)
    }


def _scene_evidence_ids(
    scene: dict[str, Any],
    path: str,
) -> tuple[set[str], list[dict[str, Any]]]:
    evidence_ids: set[str] = set()
    shots = _dict_list(scene.get("shots", []), f"{path}.shots")
    for index, shot in enumerate(shots):
        shot_path = f"{path}.shots[{index}]"
        provenance = _mapping(
            shot.get("provenance", {}),
            f"{shot_path}.provenance",
        )
        evidence_ids.update(
            _string_list(
                provenance.get("questEvidenceIds", []),
                f"{shot_path}.provenance.questEvidenceIds",
            )
        )
        evidence_ids.update(
            _string_list(
                provenance.get("cutsceneEvidenceIds", []),
                f"{shot_path}.provenance.cutsceneEvidenceIds",
            )
        )
    return evidence_ids, shots


def _disposition_items(
    value: object,
    path: str,
) -> list[dict[str, Any]]:
    result = _dict_list(value, path)
    for index, disposition in enumerate(result):
        item_path = f"{path}[{index}]"
        _string(
            disposition.get("evidenceId"),
            f"{item_path}.evidenceId",
            allow_empty=False,
        )
        for field in (
            "destination",
            "reasonZh",
            "chronologyStatus",
        ):
            if field in disposition:
                _string(
                    disposition[field],
                    f"{item_path}.{field}",
                )
    return result


def _location_is_unresolved(heading_zh: str) -> bool:
    heading_parts = {
        part.strip()
        for part in heading_zh.split("·")
    }
    return bool(heading_parts & _UNRESOLVED_HEADINGS)


def _confidence(value: object, path: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
    ):
        raise ValueError(f"{path} must be a number")
    result = float(value)
    if not math.isfinite(result) or not 0.75 <= result <= 1.0:
        raise ValueError(
            f"{path} must be finite and between 0.75 and 1"
        )
    return result


def _confidence_bucket(confidence: float) -> str:
    if confidence < 0.85:
        return "0.75-0.84"
    if confidence < 0.95:
        return "0.85-0.94"
    return "0.95-1.00"


def audit_chronology(
    documents: Mapping[str, dict[str, Any]]
    | list[dict[str, Any]],
    event_ledgers: Mapping[str, Any] | list[dict[str, Any]],
) -> dict[str, Any]:
    """Return the complete chronology review surface without source prose."""
    documents_by_chapter = _documents_by_chapter(documents)
    ledgers_by_chapter = _event_ledgers_by_chapter(event_ledgers)
    transitions: list[dict[str, Any]] = []
    weak_only_attempts: list[dict[str, Any]] = []
    source_conflicts: list[dict[str, Any]] = []
    unresolved_locations: list[dict[str, Any]] = []
    review_required_by_identity: dict[bytes, dict[str, Any]] = {}
    weak_continuity_transitions = 0
    unexplained_transitions = 0
    inferred_attributions: list[dict[str, Any]] = []
    chapter_summaries: list[dict[str, Any]] = []
    visible_evidence_locations: dict[str, list[dict[str, Any]]] = {}
    non_screenplay_evidence_by_chapter: dict[str, set[str]] = {}

    def add_review(
        *,
        reason_code: str,
        message_zh: str,
        chapter_id: str,
        scene_id: str | None = None,
        evidence_ids: list[str] | None = None,
        offending_evidence_ids: list[str] | None = None,
        from_scene_id: str | None = None,
        to_scene_id: str | None = None,
        event_id: str | None = None,
        missing_chapter_ids: list[str] | None = None,
    ) -> None:
        normalized_evidence = sorted(
            _dedupe_strings(evidence_ids or [])
        )
        normalized_offending_evidence = sorted(
            _dedupe_strings(offending_evidence_ids or [])
        )
        value: dict[str, Any] = {
            "chapterId": chapter_id,
            "sceneId": scene_id,
            "evidenceIds": normalized_evidence,
            "reasonCode": reason_code,
            "messageZh": message_zh,
        }
        if normalized_offending_evidence:
            value["offendingEvidenceIds"] = (
                normalized_offending_evidence
            )
        if from_scene_id is not None:
            value["fromSceneId"] = from_scene_id
        if to_scene_id is not None:
            value["toSceneId"] = to_scene_id
        if event_id is not None:
            value["eventId"] = event_id
        if missing_chapter_ids is not None:
            value["missingChapterIds"] = sorted(
                _dedupe_strings(missing_chapter_ids),
                key=_chapter_sort_key,
            )
        identity = canonical_json_bytes(value)
        digest = hashlib.sha256(identity).hexdigest()
        value["id"] = f"review:{reason_code}:{digest}"
        review_required_by_identity.setdefault(identity, value)

    covered_ledger_chapter_ids = [
        chapter_id
        for chapter_id in documents_by_chapter
        if chapter_id in ledgers_by_chapter
    ]
    missing_ledger_chapter_ids = [
        chapter_id
        for chapter_id in documents_by_chapter
        if chapter_id not in ledgers_by_chapter
    ]
    complete = (
        set(documents_by_chapter) == set(_EXPECTED_CHAPTER_IDS)
        and set(ledgers_by_chapter) == set(_EXPECTED_CHAPTER_IDS)
    )
    if missing_ledger_chapter_ids:
        add_review(
            reason_code="missing-event-ledgers",
            message_zh="部分章节缺少事件账本，时间线报告不完整。",
            chapter_id="all",
            missing_chapter_ids=missing_ledger_chapter_ids,
        )

    for chapter_id, document in documents_by_chapter.items():
        document_path = f"documents[{chapter_id}]"
        dispositions = _disposition_items(
            document.get("dispositions", []),
            f"{document_path}.dispositions",
        )
        non_screenplay_evidence_by_chapter[chapter_id] = {
            disposition["evidenceId"]
            for disposition in dispositions
            if disposition.get("destination") != "screenplay"
        }
        scenes = _dict_list(
            document.get("scenes", []),
            f"{document_path}.scenes",
        )
        scene_evidence: list[set[str]] = []
        scene_shots: list[list[dict[str, Any]]] = []
        for scene_index, scene in enumerate(scenes):
            evidence_ids, shots = _scene_evidence_ids(
                scene,
                f"{document_path}.scenes[{scene_index}]",
            )
            scene_evidence.append(evidence_ids)
            scene_shots.append(shots)
        chapter_transition_count = 0
        chapter_unresolved_count = 0
        chapter_inferred_count = 0
        chapter_inferred_characters: set[str] = set()

        for scene_index, (scene, evidence_ids, shots) in enumerate(
            zip(scenes, scene_evidence, scene_shots)
        ):
            scene_path = f"{document_path}.scenes[{scene_index}]"
            scene_id = _string(
                scene.get("sceneId", ""),
                f"{scene_path}.sceneId",
            )
            heading_zh = _string(
                scene.get("headingZh", ""),
                f"{scene_path}.headingZh",
            )
            for evidence_id in sorted(evidence_ids):
                visible_evidence_locations.setdefault(
                    evidence_id,
                    [],
                ).append(
                    {
                        "chapterId": chapter_id,
                        "sceneId": scene_id,
                    }
                )
            if _location_is_unresolved(heading_zh):
                chapter_unresolved_count += 1
                location_record = {
                    "chapterId": chapter_id,
                    "sceneId": scene_id,
                    "headingZh": heading_zh,
                    "evidenceIds": sorted(evidence_ids),
                }
                unresolved_locations.append(location_record)
                add_review(
                    reason_code="unresolved-location",
                    message_zh="场景地点仍未解析，需要人工确认地点标注。",
                    chapter_id=chapter_id,
                    scene_id=scene_id,
                    evidence_ids=sorted(evidence_ids),
                )

            for shot_index, shot in enumerate(shots):
                shot_path = f"{scene_path}.shots[{shot_index}]"
                shot_id = _string(
                    shot.get("shotId", ""),
                    f"{shot_path}.shotId",
                )
                characters = _dict_list(
                    shot.get("characters", []),
                    f"{shot_path}.characters",
                )
                for character_index, character in enumerate(characters):
                    character_path = (
                        f"{shot_path}.characters[{character_index}]"
                    )
                    status = _string(
                        character.get("status", ""),
                        f"{character_path}.status",
                    )
                    if "evidenceIds" in character:
                        _string_list(
                            character["evidenceIds"],
                            f"{character_path}.evidenceIds",
                        )
                    if status != "inferred":
                        continue
                    if "confidence" not in character:
                        raise ValueError(
                            f"{character_path}.confidence is required"
                        )
                    confidence = _confidence(
                        character["confidence"],
                        f"{character_path}.confidence",
                    )
                    character_id = _string(
                        character.get(
                            "characterId",
                            character.get("displayName", "unknown"),
                        ),
                        f"{character_path}.characterId",
                    )
                    display_name = _string(
                        character.get("displayName", ""),
                        f"{character_path}.displayName",
                    )
                    attribution = {
                        "chapterId": chapter_id,
                        "sceneId": scene_id,
                        "shotId": shot_id,
                        "characterId": character_id,
                        "displayName": display_name,
                        "confidence": confidence,
                    }
                    inferred_attributions.append(attribution)
                    chapter_inferred_count += 1
                    chapter_inferred_characters.add(character_id)

        for scene_index in range(1, len(scenes)):
            previous_scene = scenes[scene_index - 1]
            current_scene = scenes[scene_index]
            previous_scene_id = _string(
                previous_scene.get("sceneId", ""),
                (
                    f"{document_path}.scenes[{scene_index - 1}]"
                    ".sceneId"
                ),
            )
            current_scene_id = _string(
                current_scene.get("sceneId", ""),
                f"{document_path}.scenes[{scene_index}].sceneId",
            )
            transition_path = (
                f"{document_path}.scenes[{scene_index}].transition"
            )
            transition = current_scene.get("transition")
            status = ""
            reasons: list[str] = []
            raw_evidence_ids: list[str] = []
            if transition is not None:
                transition = _mapping(transition, transition_path)
                status = _string(
                    transition.get("status", ""),
                    f"{transition_path}.status",
                )
                reasons = _dedupe_strings(
                    _string_list(
                        transition.get("reasons", []),
                        f"{transition_path}.reasons",
                    )
                )
                raw_evidence_ids = _dedupe_strings(
                    _string_list(
                        transition.get("evidenceIds", []),
                        f"{transition_path}.evidenceIds",
                    )
                )
            previous_evidence = scene_evidence[scene_index - 1]
            current_evidence = scene_evidence[scene_index]
            adjacent_evidence = previous_evidence | current_evidence
            evidence_ids = [
                evidence_id
                for evidence_id in raw_evidence_ids
                if evidence_id in adjacent_evidence
            ]
            outside_evidence = sorted(
                set(raw_evidence_ids) - adjacent_evidence
            )
            transition_evidence = set(evidence_ids)
            cites_previous = bool(
                transition_evidence & previous_evidence
            )
            cites_current = bool(
                transition_evidence & current_evidence
            )
            explained = (
                status in TRANSITION_STATUSES
                and bool(reasons)
                and bool(transition_evidence)
                and cites_previous
                and cites_current
            )
            if not explained:
                unexplained_transitions += 1
                add_review(
                    reason_code="unexplained-transition",
                    message_zh=(
                        "相邻场景的转场状态、理由或可定位证据不完整，"
                        "需要人工补充。"
                    ),
                    chapter_id=chapter_id,
                    scene_id=current_scene_id,
                    evidence_ids=evidence_ids,
                    offending_evidence_ids=outside_evidence,
                    from_scene_id=previous_scene_id,
                    to_scene_id=current_scene_id,
                )

            transition_record = {
                "chapterId": chapter_id,
                "fromSceneId": previous_scene_id,
                "toSceneId": current_scene_id,
                "status": status or "unexplained",
                "reasons": reasons,
                "evidenceIds": evidence_ids,
            }
            transitions.append(transition_record)
            chapter_transition_count += 1

            reason_set = set(reasons)
            weak_only = (
                bool(reason_set)
                and reason_set.issubset(WEAK_CONTINUITY_REASONS)
                and not reason_set & STRONG_CONTINUITY_REASONS
            )
            if weak_only:
                weak_only_attempts.append(dict(transition_record))
                if status == "continuous":
                    weak_continuity_transitions += 1
                add_review(
                    reason_code="weak-only-transition",
                    message_zh="该转场只有弱时序理由，需要人工确认场景先后关系。",
                    chapter_id=chapter_id,
                    scene_id=current_scene_id,
                    evidence_ids=evidence_ids,
                    from_scene_id=previous_scene_id,
                    to_scene_id=current_scene_id,
                )

            if outside_evidence:
                add_review(
                    reason_code=(
                        "transition-evidence-outside-adjacent-scenes"
                    ),
                    message_zh="转场引用了不属于相邻两场的证据。",
                    chapter_id=chapter_id,
                    scene_id=current_scene_id,
                    evidence_ids=evidence_ids,
                    offending_evidence_ids=outside_evidence,
                    from_scene_id=previous_scene_id,
                    to_scene_id=current_scene_id,
                )
            if (
                not cites_previous
                or not cites_current
            ):
                add_review(
                    reason_code="transition-evidence-missing-adjacent-scene",
                    message_zh="转场证据没有同时覆盖前后两个相邻场景。",
                    chapter_id=chapter_id,
                    scene_id=current_scene_id,
                    evidence_ids=evidence_ids,
                    from_scene_id=previous_scene_id,
                    to_scene_id=current_scene_id,
                )

        chapter_summaries.append(
            {
                "chapterId": chapter_id,
                "chapterType": _string(
                    _mapping(
                        document.get("storyline"),
                        f"{document_path}.storyline",
                    ).get("chapterType", ""),
                    f"{document_path}.storyline.chapterType",
                ),
                "sceneCount": len(scenes),
                "transitionCount": chapter_transition_count,
                "unresolvedLocationCount": chapter_unresolved_count,
                "inferredCharacterAttributionCount": (
                    chapter_inferred_count
                ),
                "inferredCharacterCount": len(
                    chapter_inferred_characters
                ),
            }
        )

    disposition_sources: list[
        tuple[str, list[dict[str, Any]]]
    ] = []
    for chapter_id, document in documents_by_chapter.items():
        disposition_sources.append(
            (
                chapter_id,
                _disposition_items(
                    document.get("dispositions", []),
                    f"documents[{chapter_id}].dispositions",
                ),
            )
        )

    conflict_keys: set[tuple[str, str]] = set()
    relocations: dict[str, dict[str, Any]] = {}
    for chapter_id, dispositions in disposition_sources:
        for disposition in dispositions:
            evidence_id = _string(
                disposition.get("evidenceId"),
                "disposition.evidenceId",
                allow_empty=False,
            )
            chronology_status = _string(
                disposition.get("chronologyStatus", ""),
                "disposition.chronologyStatus",
            )
            if chronology_status == "source-chronology-conflict":
                conflict_key = (chapter_id, evidence_id)
                if conflict_key not in conflict_keys:
                    conflict_keys.add(conflict_key)
                    conflict_record = {
                        "chapterId": chapter_id,
                        "evidenceId": evidence_id,
                        "reasonZh": _string(
                            disposition.get("reasonZh", ""),
                            "disposition.reasonZh",
                        ),
                    }
                    source_conflicts.append(conflict_record)
                    add_review(
                        reason_code="source-chronology-conflict",
                        message_zh="来源时序与更强证据冲突，需要人工裁定。",
                        chapter_id=chapter_id,
                        evidence_ids=[evidence_id],
                    )
            if chronology_status.startswith(_REDIRECT_PREFIX):
                destination = chronology_status[len(_REDIRECT_PREFIX) :]
                relocation = relocations.setdefault(
                    evidence_id,
                    {
                        "sourceChapterIds": set(),
                        "destinationChapterIds": set(),
                        "reasonZh": set(),
                    },
                )
                relocation["sourceChapterIds"].add(chapter_id)
                relocation["destinationChapterIds"].add(destination)
                reason_zh = _string(
                    disposition.get("reasonZh", ""),
                    "disposition.reasonZh",
                )
                if reason_zh:
                    relocation["reasonZh"].add(reason_zh)

    destination_event_ids: dict[
        tuple[str, str],
        list[str],
    ] = {}
    for ledger_chapter_id, ledger in ledgers_by_chapter.items():
        for event in ledger["events"]:
            event_chapter_id = event["chapterId"]
            event_id = event["eventId"]
            for evidence_id in event["evidenceIds"]:
                key = (event_chapter_id, evidence_id)
                destination_event_ids.setdefault(key, []).append(
                    event_id
                )

    relocated_evidence: list[dict[str, Any]] = []
    for evidence_id in sorted(relocations):
        relocation = relocations[evidence_id]
        source_chapter_ids = sorted(
            relocation["sourceChapterIds"],
            key=_chapter_sort_key,
        )
        destination_chapter_ids = sorted(
            relocation["destinationChapterIds"],
            key=_chapter_sort_key,
        )
        destination_locations = sorted(
            [
                location
                for location in visible_evidence_locations.get(
                    evidence_id,
                    [],
                )
                if location["chapterId"] in destination_chapter_ids
            ],
            key=lambda item: (
                _chapter_sort_key(item["chapterId"]),
                item["sceneId"],
            ),
        )
        matching_event_ids = sorted(
            {
                event_id
                for destination_chapter_id in destination_chapter_ids
                for event_id in destination_event_ids.get(
                    (destination_chapter_id, evidence_id),
                    [],
                )
            }
        )
        if len(destination_chapter_ids) != 1:
            status = "inconsistent-destination"
            add_review(
                reason_code="relocation-inconsistent-destination",
                message_zh="同一证据被重定向到多个章节，需要人工裁定。",
                chapter_id=source_chapter_ids[0] if source_chapter_ids else "",
                evidence_ids=[evidence_id],
            )
        elif not destination_locations and not matching_event_ids:
            status = "missing-destination"
            add_review(
                reason_code="relocation-missing-destination",
                message_zh="迁移证据未在目标章节文档或事件账本中找到。",
                chapter_id=source_chapter_ids[0] if source_chapter_ids else "",
                evidence_ids=[evidence_id],
            )
        else:
            status = "audited"
        relocated_evidence.append(
            {
                "evidenceId": evidence_id,
                "sourceChapterIds": source_chapter_ids,
                "destinationChapterIds": destination_chapter_ids,
                "destinationLocations": destination_locations,
                "destinationEventIds": matching_event_ids,
                "reasonZh": sorted(relocation["reasonZh"]),
                "status": status,
            }
        )

    event_unresolved_keys: set[tuple[str, str]] = set()
    for ledger_chapter_id, ledger in ledgers_by_chapter.items():
        for event in ledger["events"]:
            if event.get("zoneId") is not None:
                continue
            event_id = event["eventId"]
            key = (ledger_chapter_id, event_id)
            if key in event_unresolved_keys:
                continue
            event_unresolved_keys.add(key)
            evidence_ids = sorted(event["evidenceIds"])
            evidence_ids = [
                evidence_id
                for evidence_id in evidence_ids
                if evidence_id
                not in non_screenplay_evidence_by_chapter.get(
                    ledger_chapter_id,
                    set(),
                )
            ]
            if not evidence_ids:
                continue
            scene_locations = [
                location
                for evidence_id in evidence_ids
                for location in visible_evidence_locations.get(
                    evidence_id,
                    [],
                )
                if location["chapterId"] == ledger_chapter_id
            ]
            if scene_locations:
                continue
            unresolved_locations.append(
                {
                    "chapterId": ledger_chapter_id,
                    "sceneId": None,
                    "eventId": event_id,
                    "zoneId": None,
                    "reasonCode": "missing-zone",
                    "evidenceIds": evidence_ids,
                }
            )
            add_review(
                reason_code="unresolved-location",
                message_zh=(
                    "事件账本缺少 zoneId，且证据未定位到已解析场景，"
                    "需要人工确认地点。"
                ),
                chapter_id=ledger_chapter_id,
                evidence_ids=evidence_ids,
                event_id=event_id,
            )

    inferred_attributions.sort(
        key=lambda item: (
            _chapter_sort_key(item["chapterId"]),
            item["sceneId"],
            item["shotId"],
            item["characterId"],
        )
    )
    inferred_unique_characters = {
        item["characterId"] for item in inferred_attributions
    }
    confidence_buckets = {
        "0.75-0.84": 0,
        "0.85-0.94": 0,
        "0.95-1.00": 0,
    }
    for attribution in inferred_attributions:
        confidence_buckets[
            _confidence_bucket(attribution["confidence"])
        ] += 1
    inferred_by_chapter = [
        {
            "chapterId": chapter_id,
            "attributionCount": len(values),
            "uniqueCharacterCount": len(
                {item["characterId"] for item in values}
            ),
        }
        for chapter_id in documents_by_chapter
        if (
            values := [
                item
                for item in inferred_attributions
                if item["chapterId"] == chapter_id
            ]
        )
    ]

    source_conflicts.sort(
        key=lambda item: (
            _chapter_sort_key(item["chapterId"]),
            item["evidenceId"],
        )
    )
    unresolved_locations.sort(
        key=lambda item: (
            _chapter_sort_key(item["chapterId"]),
            item.get("sceneId") or "",
            item.get("eventId") or "",
        )
    )
    review_required = sorted(
        review_required_by_identity.values(),
        key=lambda item: (
            item["reasonCode"],
            _chapter_sort_key(item["chapterId"]),
            item.get("sceneId") or "",
            item["id"],
        ),
    )
    covered_chapter_ids = [
        chapter_id
        for chapter_id in _EXPECTED_CHAPTER_IDS
        if chapter_id in documents_by_chapter
    ]
    return {
        "schemaVersion": 1,
        "complete": complete,
        "coverage": {
            "chapters": (
                f"{len(covered_chapter_ids)} / "
                f"{len(_EXPECTED_CHAPTER_IDS)}"
            ),
            "chapterIds": covered_chapter_ids,
            "missingChapterIds": [
                chapter_id
                for chapter_id in _EXPECTED_CHAPTER_IDS
                if chapter_id not in documents_by_chapter
            ],
            "eventLedgers": (
                f"{len(covered_ledger_chapter_ids)} / "
                f"{len(documents_by_chapter)}"
            ),
        },
        "totals": {
            "transitions": len(transitions),
            "weakContinuityTransitions": weak_continuity_transitions,
            "unexplainedTransitions": unexplained_transitions,
            "relocatedEvidence": len(relocated_evidence),
            "sourceChronologyConflicts": len(source_conflicts),
            "weakOnlyTransitionAttempts": len(weak_only_attempts),
            "unresolvedLocations": len(unresolved_locations),
            "inferredCharacterAttributions": len(
                inferred_attributions
            ),
            "reviewRequired": len(review_required),
        },
        "chapters": chapter_summaries,
        "transitions": transitions,
        "relocatedEvidenceIds": [
            item["evidenceId"] for item in relocated_evidence
        ],
        "relocatedEvidence": relocated_evidence,
        "sourceConflicts": source_conflicts,
        "weakOnlyTransitionAttempts": weak_only_attempts,
        "unresolvedLocations": unresolved_locations,
        "inferredCharacters": {
            "attributionCount": len(inferred_attributions),
            "uniqueCharacterCount": len(inferred_unique_characters),
            "confidenceBuckets": confidence_buckets,
            "byChapter": inferred_by_chapter,
        },
        "reviewRequired": review_required,
    }
