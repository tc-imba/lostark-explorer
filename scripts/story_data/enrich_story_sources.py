"""Build the private schema-v2 cinematic source document."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import struct
import tempfile
from collections import defaultdict, deque
from dataclasses import asdict, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from scripts.story_data.character_catalog import build_character_catalog
from scripts.story_data.cutscene_resolver import resolve_cutscenes
from scripts.story_data.cutscene_structure import (
    TriggerMapDocument,
    TriggerUnit,
    parse_trigger_map_bytes,
)
from scripts.story_data.loa_structure import scan_quest_directory
from scripts.story_data.story_source_contracts import (
    SOURCE_SCHEMA_VERSION,
    validate_story_source,
)
from scripts.story_data.story_source_tables import (
    GameMessage,
    StoryTableCatalog,
    read_story_tables,
)


_QUEST_RELATIVE_PATH = (
    Path("data1") / "Common_Extra" / "XMLData" / "Quest"
)
_MAP_DATA_RELATIVE_PATH = (
    Path("leveldata1") / "Common_Extra" / "MapData"
)
_CINEMATIC_KEY = re.compile(
    r"^cin\.(?P<group>\d{5}_\d+)_(?P<line>\d+)$",
    re.IGNORECASE,
)
_DIRECT_MATINEE = re.compile(r"^(?P<map>\d{5})_(?P<scene>\d+)$")


def _load_canonical(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8-sig") as source:
        document = json.load(source)
    if not isinstance(document, dict) or not isinstance(document.get("quests"), list):
        raise ValueError("canonical source must contain a quests array")
    quest_ids = [quest.get("questId") for quest in document["quests"]]
    if any(not isinstance(quest_id, int) for quest_id in quest_ids):
        raise ValueError("canonical quest IDs must be integers")
    if len(set(quest_ids)) != len(quest_ids):
        raise ValueError("canonical quest IDs must be unique")
    return document


def _load_trigger_maps(
    efgame_root: Path,
    known_quest_ids: set[int],
    zone_ids: set[int],
) -> dict[int, TriggerMapDocument]:
    map_root = efgame_root / _MAP_DATA_RELATIVE_PATH
    result: dict[int, TriggerMapDocument] = {}
    for zone_id in sorted(zone_ids):
        path = map_root / str(zone_id) / "TriggerMapData.loa"
        if path.is_file():
            result[zone_id] = parse_trigger_map_bytes(
                path.read_bytes(),
                known_quest_ids=known_quest_ids,
            )
    return result


def _cinematic_key_groups(
    messages: Mapping[str, GameMessage],
) -> dict[str, list[str]]:
    groups: dict[str, list[tuple[int, str]]] = {}
    for key in messages:
        match = _CINEMATIC_KEY.fullmatch(key)
        if match is None:
            continue
        groups.setdefault(match.group("group"), []).append(
            (int(match.group("line")), key)
        )
    return {
        group: [key for _, key in sorted(rows)]
        for group, rows in groups.items()
    }


def _matinee_groups(zone_id: int, names: list[str]) -> list[str]:
    groups: list[str] = []
    for name in names:
        direct = _DIRECT_MATINEE.fullmatch(name)
        if direct is not None:
            group = f"{direct.group('map')}_{int(direct.group('scene')):02d}"
        elif name.isdigit():
            group = f"{zone_id}_{int(name):02d}"
        else:
            continue
        if group not in groups:
            groups.append(group)
    return groups


def _attach_cinematic_dialogue(
    trigger_maps: dict[int, TriggerMapDocument],
    by_group: Mapping[str, list[str]],
) -> dict[int, TriggerMapDocument]:
    enriched: dict[int, TriggerMapDocument] = {}
    for zone_id, document in trigger_maps.items():
        units: dict[int, TriggerUnit] = {}
        for unit_id, unit in document.units.items():
            dialogue_keys = list(unit.dialogue_keys)
            for group in _matinee_groups(zone_id, unit.matinee_names):
                for key in by_group.get(group, []):
                    if key not in dialogue_keys:
                        dialogue_keys.append(key)
            units[unit_id] = replace(unit, dialogue_keys=dialogue_keys)
        enriched[zone_id] = TriggerMapDocument(
            units=units,
            warnings=document.warnings,
        )
    return enriched


def _scene_dialogue_keys(
    tables: StoryTableCatalog,
    by_group: Mapping[str, list[str]],
) -> dict[int, list[str]]:
    result: dict[int, list[str]] = {}
    for scene_id, scene in tables.scene_replays.items():
        if scene.zone_id <= 0 or scene.scene_index <= 0:
            continue
        group = f"{scene.zone_id}_{scene.scene_index:02d}"
        keys = list(by_group.get(group, []))
        if keys:
            result[scene_id] = keys
    return result


def _quest_zone_candidates(
    path: Path,
    known_zone_ids: set[int],
) -> list[int]:
    if not path.is_file():
        return []
    data = path.read_bytes()
    return sorted(
        zone_id
        for zone_id in known_zone_ids
        if struct.pack("<I", zone_id) in data
    )


def _quest_evidence(quest: dict[str, Any]) -> list[dict[str, Any]]:
    ordinals: dict[str, int] = {}
    evidence: list[dict[str, Any]] = []
    for source_order, row in enumerate(quest.get("texts") or []):
        chinese = str(row.get("chinese") or "")
        if not chinese.strip():
            continue
        kind = str(row.get("kind") or "other")
        ordinals[kind] = ordinals.get(kind, 0) + 1
        evidence_id = f"Q{quest['questId']}:{kind}:{ordinals[kind]:04d}"
        item = {
            "evidenceId": evidence_id,
            "questId": quest["questId"],
            "localizationKey": str(row.get("key") or ""),
            "kind": kind,
            "rawChinese": chinese,
            "sourceOrder": source_order,
        }
        sound = str(row.get("sound") or "")
        if sound:
            item["sound"] = sound
        evidence.append(item)
    return evidence


def _policy_dict(tables: StoryTableCatalog, quest_id: int) -> dict[str, Any] | None:
    policy = tables.quest_policies.get(quest_id)
    return asdict(policy) if policy is not None else None


def _alternate_groups(tables: StoryTableCatalog, quest_id: int) -> list[int]:
    return sorted(
        group_id
        for group_id, quest_ids in tables.quest_alternates.items()
        if quest_id in quest_ids
    )


def _trigger_unit_ids(loa: dict[str, Any]) -> list[int]:
    values: set[int] = set()
    for stage in loa.get("stages") or []:
        for key in ("triggerUnitIds", "triggerUnits"):
            for value in stage.get(key) or []:
                if isinstance(value, int) and not isinstance(value, bool):
                    values.add(value)
    return sorted(values)


def _zone_evidence(
    *,
    quest_id: int,
    table_zones: set[int],
    binary_zones: set[int],
    scene_candidates: list,
    confirmed_cutscenes: list,
) -> list[dict[str, Any]]:
    sources: dict[int, set[str]] = defaultdict(set)
    confirmed_zones = {
        cutscene.zone_id
        for cutscene in confirmed_cutscenes
        if cutscene.zone_id > 0
    }
    eligible_scene_zones = table_zones | binary_zones | confirmed_zones
    for zone_id in table_zones:
        sources[zone_id].add("quest-zone-table")
    for zone_id in binary_zones:
        sources[zone_id].add("binary-scan")
    for scene in scene_candidates:
        if (
            scene.cond_quest_id == quest_id
            and scene.zone_id in eligible_scene_zones
        ):
            sources[scene.zone_id].add("scene-replay-condition")
    for cutscene in confirmed_cutscenes:
        if cutscene.zone_id > 0:
            sources[cutscene.zone_id].add("confirmed-cutscene")
    return [
        {
            "zoneId": zone_id,
            "sources": sorted(values),
        }
        for zone_id, values in sorted(sources.items())
    ]


def _non_main_quest_chain(
    initial_quest_ids: list[int],
    quests_by_id: Mapping[int, dict[str, Any]],
) -> list[int]:
    result: list[int] = []
    queued = deque(initial_quest_ids)
    seen: set[int] = set()
    while queued:
        quest_id = queued.popleft()
        if quest_id in seen:
            continue
        seen.add(quest_id)
        quest = quests_by_id.get(quest_id)
        if quest is None or quest.get("classification") != "non-main":
            continue
        result.append(quest_id)
        for referenced_id in quest.get("referencedQuestIds") or []:
            if referenced_id not in seen:
                queued.append(referenced_id)
    return result


def _attach_dungeon_narrative_links(
    quests: list[dict[str, Any]],
    tables: StoryTableCatalog,
    trigger_maps: Mapping[int, TriggerMapDocument],
) -> None:
    quests_by_id = {
        int(quest["questId"]): quest
        for quest in quests
    }
    trusted_sources = {
        "quest-zone-table",
        "scene-replay-condition",
        "confirmed-cutscene",
    }
    for quest in quests:
        quest["dungeonNarrativeQuestIds"] = []
        quest["dungeonNarrativeLinks"] = []
        stages = (quest.get("loaStructure") or {}).get("stages") or []
        if (
            quest.get("classification") != "main"
            or not any(
                stage.get("endCondition") == "ClearDungeon"
                for stage in stages
            )
        ):
            continue

        linked_ids: list[int] = []
        for zone_evidence in quest.get("zoneEvidence") or []:
            zone_id = int(zone_evidence["zoneId"])
            zone_sources = set(zone_evidence.get("sources") or [])
            if not zone_sources & trusted_sources:
                continue
            initial_ids = list(
                tables.dungeon_initial_quests.get(zone_id, [])
            )
            chain = _non_main_quest_chain(initial_ids, quests_by_id)
            if not chain:
                continue

            trigger_quest_ids = {
                condition_quest_id
                for unit in (
                    trigger_maps.get(zone_id).units.values()
                    if trigger_maps.get(zone_id) is not None
                    else []
                )
                for condition_quest_id in unit.quest_conditions
            }
            reasons = [
                "zone-level-initial-quest",
                *sorted(zone_sources & trusted_sources),
            ]
            if trigger_quest_ids & set(chain):
                reasons.append("trigger-quest-condition")
            for quest_id in chain:
                if quest_id not in linked_ids:
                    linked_ids.append(quest_id)
            quest["dungeonNarrativeLinks"].append(
                {
                    "zoneId": zone_id,
                    "initialQuestIds": initial_ids,
                    "questIds": chain,
                    "confidence": (
                        "confirmed"
                        if "trigger-quest-condition" in reasons
                        or "confirmed-cutscene" in reasons
                        else "supported"
                    ),
                    "reasons": reasons,
                }
            )
        quest["dungeonNarrativeQuestIds"] = linked_ids


def _resolved_cutscene_dict(item) -> dict[str, Any]:
    return {
        "cutsceneId": item.cutscene_id,
        "status": item.status,
        "questIds": [],
        "characterIds": [],
        "entries": [
            {
                "evidenceId": entry.evidence_id,
                "sequence": entry.sequence,
                "localizationKey": entry.localization_key,
                "textZh": entry.text_zh,
                "sound": entry.sound,
            }
            for entry in item.entries
        ],
        "sceneReplayId": item.scene_replay_id,
        "zoneIds": [item.zone_id],
        "triggerUnitIds": [item.trigger_unit_index],
        "matineeNames": list(item.matinee_names),
        "confirmationReasons": list(item.confirmation_reasons),
    }


def _source_digest(document: dict[str, Any]) -> str:
    payload = {
        key: value
        for key, value in document.items()
        if key not in {"generatedAtUtc", "sourceDigest"}
    }
    encoded = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _atomic_write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temp:
            temp.write(payload)
            temp.flush()
            os.fsync(temp.fileno())
            temp_path = Path(temp.name)
        os.replace(temp_path, path)
    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def enrich_story_sources(
    canonical_path: Path,
    efgame_root: Path,
    output_path: Path,
) -> dict[str, Any]:
    """Combine canonical quests, LOA structure, tables, scenes, and characters."""
    canonical_path = Path(canonical_path)
    efgame_root = Path(efgame_root)
    output_path = Path(output_path)
    canonical = _load_canonical(canonical_path)
    canonical_quests = canonical["quests"]
    known_quest_ids = {int(quest["questId"]) for quest in canonical_quests}

    loa_rows = scan_quest_directory(efgame_root / _QUEST_RELATIVE_PATH)
    loa_by_id = {int(row["questId"]): row for row in loa_rows}
    if set(loa_by_id) != known_quest_ids:
        missing = sorted(known_quest_ids - set(loa_by_id))
        extra = sorted(set(loa_by_id) - known_quest_ids)
        raise ValueError(
            f"LOA quest set mismatch; missing={missing[:5]} extra={extra[:5]}"
        )

    tables = read_story_tables(efgame_root)
    zone_ids = {
        scene.zone_id for scene in tables.scene_replays.values()
        if scene.zone_id > 0
    }
    cinematic_groups = _cinematic_key_groups(tables.chinese_messages)
    trigger_maps = _attach_cinematic_dialogue(
        _load_trigger_maps(efgame_root, known_quest_ids, zone_ids),
        cinematic_groups,
    )
    scene_dialogue_keys = _scene_dialogue_keys(tables, cinematic_groups)
    character_catalog = build_character_catalog(tables)

    cutscenes_by_id: dict[str, dict[str, Any]] = {}
    for scene in sorted(
        tables.scene_replays.values(),
        key=lambda row: row.scene_replay_id,
    ):
        cutscene_id = f"C{scene.scene_replay_id}"
        trigger_document = trigger_maps.get(scene.zone_id)
        trigger_unit = (
            trigger_document.units.get(scene.trigger_unit_index)
            if trigger_document is not None
            else None
        )
        cutscenes_by_id[cutscene_id] = {
            "cutsceneId": cutscene_id,
            "status": "unconfirmed",
            "questIds": [],
            "characterIds": [],
            "entries": [],
            "sceneReplayId": scene.scene_replay_id,
            "zoneIds": [scene.zone_id],
            "triggerUnitIds": [scene.trigger_unit_index],
            "matineeNames": (
                list(trigger_unit.matinee_names)
                if trigger_unit is not None
                else []
            ),
            "confirmationReasons": [],
            "name": scene.name,
            "sceneNameKey": scene.scene_name_key,
            "sceneGroupIndex": scene.scene_group_index,
            "sceneIndex": scene.scene_index,
            "sceneSubIndex": scene.scene_sub_index,
            "sourceRow": scene.source_row,
        }

    scenes_by_cond_quest: dict[int, list] = {}
    for scene in tables.scene_replays.values():
        scenes_by_cond_quest.setdefault(scene.cond_quest_id, []).append(scene)

    quests: list[dict[str, Any]] = []
    for canonical_quest in sorted(
        canonical_quests,
        key=lambda row: int(row["questId"]),
    ):
        quest_id = int(canonical_quest["questId"])
        loa = loa_by_id[quest_id]
        table_zones = set(tables.quest_zones.get(quest_id, []))
        binary_zones = set(
            _quest_zone_candidates(
                efgame_root / _QUEST_RELATIVE_PATH / f"{quest_id}.loa",
                zone_ids,
            )
        )
        zones = sorted(table_zones | binary_zones)
        trigger_unit_ids = _trigger_unit_ids(loa)
        explicit_cutscenes = list(loa.get("explicitCutsceneIds") or [])
        scene_candidates = list(scenes_by_cond_quest.get(quest_id, []))
        for cutscene_id in explicit_cutscenes:
            if (
                isinstance(cutscene_id, str)
                and cutscene_id.startswith("C")
                and cutscene_id[1:].isdigit()
            ):
                scene = tables.scene_replays.get(int(cutscene_id[1:]))
                if scene is not None and scene not in scene_candidates:
                    scene_candidates.append(scene)

        resolution = resolve_cutscenes(
            quest={
                "questId": quest_id,
                "zones": zones,
                "triggerUnitIds": trigger_unit_ids,
                "explicitCutsceneIds": explicit_cutscenes,
            },
            scene_replays=scene_candidates,
            trigger_maps=trigger_maps,
            messages=tables.chinese_messages,
            scene_dialogue_keys=scene_dialogue_keys,
        )
        for resolved in [*resolution.unconfirmed, *resolution.confirmed]:
            row = cutscenes_by_id[resolved.cutscene_id]
            if quest_id not in row["questIds"]:
                row["questIds"].append(quest_id)
            if resolved.status == "confirmed":
                row.update(_resolved_cutscene_dict(resolved))
                row["questIds"] = sorted(
                    set([*row.get("questIds", []), quest_id])
                )

        confirmed_ids = [
            item.cutscene_id for item in resolution.confirmed
        ]
        candidate_ids = [
            item.cutscene_id
            for item in [*resolution.confirmed, *resolution.unconfirmed]
        ]
        quest = dict(canonical_quest)
        quest.update(
            {
                "classification": (
                    "main"
                    if bool(canonical_quest.get("isMainStoryInferred"))
                    else "non-main"
                ),
                "isMainStoryInferred": bool(
                    canonical_quest.get("isMainStoryInferred")
                ),
                "relationships": list(loa.get("relationships") or []),
                "referencedQuestIds": list(
                    canonical_quest.get("referencedQuestIds")
                    or loa.get("referencedQuestIds")
                    or []
                ),
                "zones": zones,
                "zoneEvidence": _zone_evidence(
                    quest_id=quest_id,
                    table_zones=table_zones,
                    binary_zones=binary_zones,
                    scene_candidates=scene_candidates,
                    confirmed_cutscenes=resolution.confirmed,
                ),
                "triggerUnitIds": trigger_unit_ids,
                "cutsceneIds": confirmed_ids,
                "cutsceneCandidateIds": candidate_ids,
                "characterIds": sorted(
                    {
                        character_id
                        for cutscene_id in confirmed_ids
                        for character_id in cutscenes_by_id[cutscene_id][
                            "characterIds"
                        ]
                    }
                ),
                "alternateGroupIds": _alternate_groups(tables, quest_id),
                "policy": _policy_dict(tables, quest_id),
                "evidence": _quest_evidence(canonical_quest),
                "loaStructure": {
                    key: value
                    for key, value in loa.items()
                    if key not in {"questId", "relationships", "referencedQuestIds"}
                },
            }
        )
        quests.append(quest)

    _attach_dungeon_narrative_links(quests, tables, trigger_maps)

    characters = [
        {
            "characterId": entry.character_id,
            "displayName": entry.display_name,
            "aliases": list(entry.aliases),
            "evidenceIds": [],
            "npcIds": list(entry.npc_ids),
            "localizationKeys": list(entry.localization_keys),
        }
        for entry in sorted(
            character_catalog.entries.values(),
            key=lambda item: item.character_id,
        )
    ]
    cutscenes = [
        cutscenes_by_id[cutscene_id]
        for cutscene_id in sorted(
            cutscenes_by_id,
            key=lambda value: int(value[1:]),
        )
    ]
    main_count = sum(quest["classification"] == "main" for quest in quests)
    warnings = [
        {
            "kind": "trigger-structure",
            "zoneId": zone_id,
            "anchor": warning.anchor,
            "offset": warning.offset,
            "message": warning.message,
        }
        for zone_id, document in sorted(trigger_maps.items())
        for warning in document.warnings
    ]
    result: dict[str, Any] = {
        "schemaVersion": SOURCE_SCHEMA_VERSION,
        "generatedAtUtc": datetime.now(timezone.utc)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "sourceDigest": "pending",
        "counts": {
            "quests": len(quests),
            "main": main_count,
            "nonMain": len(quests) - main_count,
            "cutscenes": len(cutscenes),
            "characters": len(characters),
        },
        "quests": quests,
        "cutscenes": cutscenes,
        "characters": characters,
        "warnings": warnings,
    }
    result["sourceDigest"] = _source_digest(result)
    validate_story_source(result)
    _atomic_write_json(output_path, result)
    return result


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export enriched cinematic story sources.",
    )
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--efgame", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return parser


def main() -> int:
    args = _parser().parse_args()
    result = enrich_story_sources(args.input, args.efgame, args.output)
    print(
        json.dumps(
            {
                "output": str(args.output),
                "sourceDigest": result["sourceDigest"],
                "counts": result["counts"],
            },
            ensure_ascii=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
