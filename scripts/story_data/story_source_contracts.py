"""Validation for the private enriched cinematic story source document."""

from __future__ import annotations

from typing import Any


SOURCE_SCHEMA_VERSION = 2
SOURCE_KEYS = {
    "schemaVersion",
    "generatedAtUtc",
    "sourceDigest",
    "counts",
    "quests",
    "cutscenes",
    "characters",
    "warnings",
}
COUNT_KEYS = {"quests", "main", "nonMain", "cutscenes", "characters"}


def _require_list(owner: dict[str, Any], key: str) -> list[Any]:
    value = owner.get(key)
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list")
    return value


def _unique_ids(
    rows: list[Any],
    key: str,
    *,
    label: str,
    expected_type: type,
) -> set[Any]:
    values: set[Any] = set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"{label} row {index} must be an object")
        value = row.get(key)
        if not isinstance(value, expected_type) or isinstance(value, bool):
            raise ValueError(f"{label} row {index} has invalid {key}")
        if value in values:
            raise ValueError(f"duplicate {key}: {value}")
        values.add(value)
    return values


def _require_resolved(
    values: Any,
    known: set[Any],
    *,
    label: str,
) -> None:
    if not isinstance(values, list):
        raise ValueError(f"{label} references must be a list")
    missing = [value for value in values if value not in known]
    if missing:
        raise ValueError(f"unresolved {label} reference: {missing[0]}")


def validate_story_source(value: Any) -> dict[str, Any]:
    """Validate and return one schema-v2 enriched source document."""
    if not isinstance(value, dict):
        raise ValueError("story source must be an object")
    if set(value) != SOURCE_KEYS:
        raise ValueError(
            "story source top-level keys must be exactly "
            f"{sorted(SOURCE_KEYS)}"
        )
    if value.get("schemaVersion") != SOURCE_SCHEMA_VERSION:
        raise ValueError(
            f"schemaVersion must be {SOURCE_SCHEMA_VERSION}, "
            f"got {value.get('schemaVersion')!r}"
        )
    if not isinstance(value.get("generatedAtUtc"), str) or not value["generatedAtUtc"]:
        raise ValueError("generatedAtUtc must be a non-empty string")
    if not isinstance(value.get("sourceDigest"), str) or not value["sourceDigest"]:
        raise ValueError("sourceDigest must be a non-empty string")

    counts = value.get("counts")
    if not isinstance(counts, dict) or set(counts) != COUNT_KEYS:
        raise ValueError(f"counts keys must be exactly {sorted(COUNT_KEYS)}")
    for key in COUNT_KEYS:
        count = counts[key]
        if not isinstance(count, int) or isinstance(count, bool) or count < 0:
            raise ValueError(f"counts.{key} must be a non-negative integer")

    quests = _require_list(value, "quests")
    cutscenes = _require_list(value, "cutscenes")
    characters = _require_list(value, "characters")
    _require_list(value, "warnings")

    quest_ids = _unique_ids(
        quests,
        "questId",
        label="quest",
        expected_type=int,
    )
    cutscene_ids = _unique_ids(
        cutscenes,
        "cutsceneId",
        label="cutscene",
        expected_type=str,
    )
    character_ids = _unique_ids(
        characters,
        "characterId",
        label="character",
        expected_type=str,
    )

    if counts["quests"] != len(quests):
        raise ValueError("counts.quests must equal len(quests)")
    if counts["cutscenes"] != len(cutscenes):
        raise ValueError("counts.cutscenes must equal len(cutscenes)")
    if counts["characters"] != len(characters):
        raise ValueError("counts.characters must equal len(characters)")
    if counts["main"] + counts["nonMain"] != counts["quests"]:
        raise ValueError("counts.main + nonMain must equal counts.quests")

    classifications = {"main": 0, "non-main": 0}
    evidence_ids: set[str] = set()
    for quest in quests:
        classification = quest.get("classification")
        if classification not in classifications:
            raise ValueError(
                f"quest {quest['questId']} classification must be main or non-main"
            )
        classifications[classification] += 1
        inferred = quest.get("isMainStoryInferred")
        if not isinstance(inferred, bool):
            raise ValueError(
                f"quest {quest['questId']} isMainStoryInferred must be boolean"
            )
        if inferred != (classification == "main"):
            raise ValueError(
                f"quest {quest['questId']} classification conflicts with "
                "isMainStoryInferred"
            )

        relationships = _require_list(quest, "relationships")
        for relationship in relationships:
            if not isinstance(relationship, dict):
                raise ValueError("relationship must be an object")
            _require_resolved(
                relationship.get("questIds"),
                quest_ids,
                label="relationship",
            )
        _require_resolved(
            quest.get("referencedQuestIds", []),
            quest_ids,
            label="relationship",
        )
        _require_resolved(
            quest.get("cutsceneIds"),
            cutscene_ids,
            label="cutscene",
        )
        _require_resolved(
            quest.get("characterIds"),
            character_ids,
            label="character",
        )
        zone_evidence = quest.get("zoneEvidence", [])
        if not isinstance(zone_evidence, list):
            raise ValueError("zoneEvidence must be a list")
        trusted_zone_ids: set[int] = set()
        for item in zone_evidence:
            if not isinstance(item, dict):
                raise ValueError("zoneEvidence item must be an object")
            zone_id = item.get("zoneId")
            sources = item.get("sources")
            if (
                not isinstance(zone_id, int)
                or isinstance(zone_id, bool)
                or zone_id <= 0
            ):
                raise ValueError("zoneEvidence zoneId must be positive")
            if (
                not isinstance(sources, list)
                or not sources
                or any(
                    not isinstance(source, str) or not source
                    for source in sources
                )
            ):
                raise ValueError("zoneEvidence sources must be non-empty")
            if set(sources) & {
                "quest-zone-table",
                "scene-replay-condition",
                "confirmed-cutscene",
            }:
                trusted_zone_ids.add(zone_id)

        _require_resolved(
            quest.get("dungeonNarrativeQuestIds", []),
            quest_ids,
            label="dungeon narrative quest",
        )
        dungeon_links = quest.get("dungeonNarrativeLinks", [])
        if not isinstance(dungeon_links, list):
            raise ValueError("dungeonNarrativeLinks must be a list")
        for link in dungeon_links:
            if not isinstance(link, dict):
                raise ValueError("dungeon narrative link must be an object")
            if link.get("zoneId") not in trusted_zone_ids:
                raise ValueError(
                    "dungeon narrative link requires trusted zone provenance"
                )
            if link.get("confidence") not in {
                "confirmed",
                "supported",
                "candidate",
            }:
                raise ValueError("invalid dungeon narrative confidence")
            reasons = link.get("reasons")
            if (
                not isinstance(reasons, list)
                or not reasons
                or any(
                    not isinstance(reason, str) or not reason
                    for reason in reasons
                )
            ):
                raise ValueError(
                    "dungeon narrative link reasons must be non-empty"
                )
            _require_resolved(
                link.get("initialQuestIds", []),
                quest_ids,
                label="dungeon initial quest",
            )
            _require_resolved(
                link.get("questIds", []),
                quest_ids,
                label="dungeon narrative quest",
            )
        for evidence in quest.get("evidence", []):
            if not isinstance(evidence, dict):
                raise ValueError("quest evidence must be an object")
            evidence_id = evidence.get("evidenceId")
            if not isinstance(evidence_id, str) or not evidence_id:
                raise ValueError("quest evidenceId must be a non-empty string")
            if evidence_id in evidence_ids:
                raise ValueError(f"duplicate evidenceId: {evidence_id}")
            evidence_ids.add(evidence_id)

    if classifications["main"] != counts["main"]:
        raise ValueError("counts.main does not match quest classification")
    if classifications["non-main"] != counts["nonMain"]:
        raise ValueError("counts.nonMain does not match quest classification")

    deferred_evidence_references: list[tuple[str, str]] = []
    for cutscene in cutscenes:
        _require_resolved(
            cutscene.get("questIds"),
            quest_ids,
            label="cutscene quest",
        )
        _require_resolved(
            cutscene.get("characterIds"),
            character_ids,
            label="character",
        )
        for entry in _require_list(cutscene, "entries"):
            if not isinstance(entry, dict):
                raise ValueError("cutscene entry must be an object")
            evidence_id = entry.get("evidenceId")
            if not isinstance(evidence_id, str) or not evidence_id:
                raise ValueError("cutscene evidenceId must be a non-empty string")
            if evidence_id in evidence_ids:
                raise ValueError(f"duplicate evidenceId: {evidence_id}")
            evidence_ids.add(evidence_id)
            character_id = entry.get("characterId")
            if character_id is not None and character_id not in character_ids:
                raise ValueError(
                    f"unresolved character reference: {character_id}"
                )
            duplicate_of = entry.get("duplicateOf")
            if duplicate_of is not None:
                deferred_evidence_references.append(("evidence", duplicate_of))

    for character in characters:
        display_name = character.get("displayName")
        if not isinstance(display_name, str) or not display_name:
            raise ValueError("character displayName must be a non-empty string")
        for evidence_id in character.get("evidenceIds", []):
            deferred_evidence_references.append(("evidence", evidence_id))

    for label, evidence_id in deferred_evidence_references:
        if evidence_id not in evidence_ids:
            raise ValueError(f"unresolved {label} reference: {evidence_id}")

    return value
