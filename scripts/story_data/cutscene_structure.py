"""Anchored parsing for TriggerMapData and Matinee sync LOA files."""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field

from scripts.story_data.loa_tokens import BinaryCursor, scan_length_prefixed_ascii


_TRIGGER_PACK = "CEFSequenceTriggerPack"
_TRIGGER_UNIT = "CEFSequenceTriggerUnit"
_SCENE_EVENT = "CEFSeqTN_Action_SceneEvent"
_ACTOR_ANCHOR = "CEFMatineeActor"
_MATINEE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,}$")
_LOCALIZATION_PREFIXES = ("que.", "scene.", "sys.", "tip.")
_GENERIC_SCENE_VALUES = {
    "Click",
    "Despawn",
    "Enter",
    "Event1",
    "Event2",
    "Event3",
    "Leave",
    "Off",
    "On",
    "Out",
    "SceneServerStart",
    "SceneServerStop",
    "ShipWreck",
    "Signal",
}


@dataclass(frozen=True, slots=True)
class StructureWarning:
    anchor: str
    offset: int
    message: str


@dataclass(frozen=True, slots=True)
class TriggerUnit:
    unit_id: int
    pack_id: int
    unit_ordinal: int
    offset: int
    quest_conditions: list[int] = field(default_factory=list)
    matinee_names: list[str] = field(default_factory=list)
    dialogue_keys: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class TriggerMapDocument:
    units: dict[int, TriggerUnit]
    warnings: list[StructureWarning]


@dataclass(frozen=True, slots=True)
class MatineeEntry:
    name: str
    offset: int
    actor_candidates: list[int] = field(default_factory=list)
    actor_confidence: str = "none"


@dataclass(frozen=True, slots=True)
class MatineeSyncDocument:
    map_id: int
    entries: list[MatineeEntry]
    warnings: list[StructureWarning]


def _printable_tokens(data: bytes, *, min_length: int = 1) -> list[dict]:
    result: list[dict] = []
    for token in scan_length_prefixed_ascii(
        data,
        min_length=min_length,
        max_length=200,
    ):
        text = str(token["text"])
        raw_end = int(token["endOffset"])
        if not text or not all(32 <= ord(character) < 127 for character in text):
            continue
        if raw_end <= 4 or data[raw_end - 1] != 0:
            continue
        result.append(token)
    return result


def _append_unique(values: list, candidate) -> None:
    if candidate not in values:
        values.append(candidate)


def _scan_aligned_ids(
    cursor: BinaryCursor,
    start: int,
    end: int,
    *,
    minimum: int = 100_000,
    maximum: int = 99_999_999,
) -> list[int]:
    values: list[int] = []
    for offset in range(start, end - 3, 4):
        candidate = cursor.read_u32(offset)
        if minimum <= candidate <= maximum:
            _append_unique(values, candidate)
    return values


def _scan_quest_ids(
    cursor: BinaryCursor,
    start: int,
    end: int,
    known_quest_ids: set[int] | None,
) -> list[int]:
    values: list[int] = []
    for offset in range(start, end - 3):
        candidate = cursor.read_u32(offset)
        if known_quest_ids is not None:
            if candidate not in known_quest_ids:
                continue
        elif not 100_000 <= candidate <= 99_999_999:
            continue
        _append_unique(values, candidate)
    return values


def _looks_like_matinee_name(text: str) -> bool:
    return (
        text not in _GENERIC_SCENE_VALUES
        and not text.startswith(_LOCALIZATION_PREFIXES)
        and _MATINEE_NAME.fullmatch(text) is not None
    )


def parse_trigger_map_bytes(
    data: bytes,
    known_quest_ids: set[int] | None = None,
) -> TriggerMapDocument:
    """Extract unit-owned quest, scene, and localization anchors."""
    tokens = _printable_tokens(data, min_length=4)
    cef_tokens = [
        token for token in tokens if str(token["text"]).startswith("CEF")
    ]
    cursor = BinaryCursor(data)
    warnings: list[StructureWarning] = []
    units: dict[int, TriggerUnit] = {}

    pack_id = 0
    unit_ordinal = 0
    for cef_index, token in enumerate(cef_tokens):
        anchor = str(token["text"])
        offset = int(token["offset"])
        end_offset = int(token["endOffset"])
        if anchor == _TRIGGER_PACK:
            if end_offset + 4 <= len(data):
                pack_id = cursor.read_u32(end_offset)
            else:
                pack_id += 1
                warnings.append(
                    StructureWarning(
                        anchor=anchor,
                        offset=offset,
                        message="trigger pack ID is truncated",
                    )
                )
            unit_ordinal = 0
            continue
        if anchor != _TRIGGER_UNIT:
            continue

        unit_ordinal += 1
        effective_pack_id = pack_id if pack_id > 0 else 1
        unit_id = effective_pack_id * 10_000 + unit_ordinal
        block_end = len(data)
        for following in cef_tokens[cef_index + 1 :]:
            following_anchor = str(following["text"])
            if following_anchor in {_TRIGGER_PACK, _TRIGGER_UNIT}:
                block_end = int(following["offset"])
                break

        unit_cef_tokens = [
            candidate
            for candidate in cef_tokens[cef_index + 1 :]
            if int(candidate["offset"]) < block_end
        ]
        unit_tokens = [
            candidate
            for candidate in tokens
            if end_offset <= int(candidate["offset"]) < block_end
        ]
        quest_conditions: list[int] = []
        matinee_names: list[str] = []
        dialogue_keys: list[str] = []

        for node_index, node in enumerate(unit_cef_tokens):
            node_anchor = str(node["text"])
            node_offset = int(node["offset"])
            node_end = int(node["endOffset"])
            next_node_offset = (
                int(unit_cef_tokens[node_index + 1]["offset"])
                if node_index + 1 < len(unit_cef_tokens)
                else block_end
            )

            if "Quest" in node_anchor:
                for quest_id in _scan_quest_ids(
                    cursor,
                    node_end,
                    next_node_offset,
                    known_quest_ids,
                ):
                    _append_unique(quest_conditions, quest_id)
            elif node_anchor == _SCENE_EVENT:
                for candidate in unit_tokens:
                    candidate_offset = int(candidate["offset"])
                    if not node_end <= candidate_offset < next_node_offset:
                        continue
                    text = str(candidate["text"])
                    if _looks_like_matinee_name(text):
                        _append_unique(matinee_names, text)
            elif node_anchor.startswith("CEFSeqTN_"):
                warnings.append(
                    StructureWarning(
                        anchor=node_anchor,
                        offset=node_offset,
                        message="unmapped trigger node retained as reference",
                    )
                )

        for candidate in unit_tokens:
            text = str(candidate["text"])
            if text.startswith(_LOCALIZATION_PREFIXES):
                _append_unique(dialogue_keys, text)

        units[unit_id] = TriggerUnit(
            unit_id=unit_id,
            pack_id=effective_pack_id,
            unit_ordinal=unit_ordinal,
            offset=offset,
            quest_conditions=quest_conditions,
            matinee_names=matinee_names,
            dialogue_keys=dialogue_keys,
        )

    if not units:
        warnings.append(
            StructureWarning(
                anchor=_TRIGGER_UNIT,
                offset=0,
                message="no trigger units found",
            )
        )
    return TriggerMapDocument(units=units, warnings=warnings)


def parse_matinee_sync_bytes(data: bytes) -> MatineeSyncDocument:
    """Parse stable entry names and optional explicitly anchored actor IDs."""
    if len(data) < 16:
        raise ValueError("Matinee sync payload too short")
    version = struct.unpack_from("<f", data, 0)[0]
    if abs(version - 1.0) > 1e-3:
        raise ValueError(f"unexpected Matinee sync version: {version}")

    cursor = BinaryCursor(data)
    map_id = cursor.read_u32(8)
    entry_count = cursor.read_u32(12)
    tokens = _printable_tokens(data, min_length=1)
    name_tokens = [
        token
        for token in tokens
        if int(token["offset"]) >= 16
        and not str(token["text"]).startswith("CEF")
    ][:entry_count]

    warnings: list[StructureWarning] = []
    if len(name_tokens) != entry_count:
        warnings.append(
            StructureWarning(
                anchor="MatineeEntry",
                offset=16,
                message=(
                    f"expected {entry_count} entry names, "
                    f"found {len(name_tokens)}"
                ),
            )
        )

    entries: list[MatineeEntry] = []
    for index, token in enumerate(name_tokens):
        entry_start = int(token["offset"])
        entry_end = (
            int(name_tokens[index + 1]["offset"])
            if index + 1 < len(name_tokens)
            else len(data)
        )
        actor_candidates: list[int] = []
        for anchor in tokens:
            if str(anchor["text"]) != _ACTOR_ANCHOR:
                continue
            anchor_offset = int(anchor["offset"])
            if not entry_start <= anchor_offset < entry_end:
                continue
            actor_candidates.extend(
                value
                for value in _scan_aligned_ids(
                    cursor,
                    int(anchor["endOffset"]),
                    entry_end,
                    minimum=10_000,
                )
                if value not in actor_candidates
            )

        entries.append(
            MatineeEntry(
                name=str(token["text"]),
                offset=entry_start,
                actor_candidates=actor_candidates,
                actor_confidence="anchored" if actor_candidates else "none",
            )
        )

    return MatineeSyncDocument(
        map_id=map_id,
        entries=entries,
        warnings=warnings,
    )
