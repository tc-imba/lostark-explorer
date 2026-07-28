"""Validation for cinematic main screenplay schema-v2 documents."""

from __future__ import annotations

from typing import Any


MAIN_SCHEMA_VERSION = 2
CHARACTER_ASSESSMENTS = {"identified", "unknown", "none-visible"}
CHARACTER_STATUSES = {"known", "inferred", "unknown"}
DISPOSITION_DESTINATIONS = {
    "screenplay",
    "reference-only",
    "gameplay-only",
    "duplicate",
}


def _list(value: Any, path: str, errors: list[str]) -> list[Any]:
    if not isinstance(value, list):
        errors.append(f"{path} must be a list")
        return []
    return value


def _validate_evidence_ids(
    evidence_ids: list[Any],
    *,
    path: str,
    document: dict[str, Any],
    evidence_index: dict[str, dict[str, Any]],
    errors: list[str],
) -> list[str]:
    valid: list[str] = []
    quest_ids = set(document.get("questIds") or [])
    cutscene_ids = set(document.get("cutsceneIds") or [])
    for value in evidence_ids:
        if not isinstance(value, str) or not value:
            errors.append(f"{path} contains an invalid evidence ID")
            continue
        source = evidence_index.get(value)
        if source is None:
            errors.append(f"{path} references unknown evidence {value}")
            continue
        if source.get("sourceType") == "quest":
            if source.get("questId") not in quest_ids:
                errors.append(f"{path} evidence {value} is outside document questIds")
                continue
        elif source.get("sourceType") == "cutscene":
            if source.get("cutsceneId") not in cutscene_ids:
                errors.append(
                    f"{path} evidence {value} is outside document cutsceneIds"
                )
                continue
        valid.append(value)
    return valid


def validate_main_document(
    document: dict[str, Any],
    *,
    evidence_index: dict[str, dict[str, Any]],
) -> list[str]:
    """Return every blocking schema or provenance error."""
    errors: list[str] = []
    if not isinstance(document, dict):
        return ["main document must be an object"]
    if document.get("schemaVersion") != MAIN_SCHEMA_VERSION:
        errors.append(f"schemaVersion must be {MAIN_SCHEMA_VERSION}")

    quest_ids = _list(document.get("questIds"), "questIds", errors)
    cutscene_ids = _list(document.get("cutsceneIds"), "cutsceneIds", errors)
    if len(set(quest_ids)) != len(quest_ids):
        errors.append("questIds must be unique")
    if len(set(cutscene_ids)) != len(cutscene_ids):
        errors.append("cutsceneIds must be unique")

    synopsis_provenance = _list(
        document.get("synopsisProvenance"),
        "synopsisProvenance",
        errors,
    )
    for index, fact in enumerate(synopsis_provenance, 1):
        if not isinstance(fact, dict):
            errors.append(f"synopsisProvenance[{index}] must be an object")
            continue
        _validate_evidence_ids(
            _list(
                fact.get("evidenceIds"),
                f"synopsisProvenance[{index}].evidenceIds",
                errors,
            ),
            path=f"synopsisProvenance[{index}]",
            document=document,
            evidence_index=evidence_index,
            errors=errors,
        )

    scene_ids: set[str] = set()
    shot_ids: set[str] = set()
    block_ids: set[str] = set()
    scenes = _list(document.get("scenes"), "scenes", errors)
    if not scenes:
        errors.append("scenes must contain at least one scene")
    for scene_index, scene in enumerate(scenes, 1):
        path = f"scenes[{scene_index}]"
        if not isinstance(scene, dict):
            errors.append(f"{path} must be an object")
            continue
        scene_id = scene.get("sceneId")
        if not isinstance(scene_id, str) or not scene_id:
            errors.append(f"{path}.sceneId must be non-empty")
        elif scene_id in scene_ids:
            errors.append(f"duplicate sceneId {scene_id}")
        else:
            scene_ids.add(scene_id)
        if scene.get("sequence") != scene_index:
            errors.append(f"{path}.sequence must equal {scene_index}")
        if not set(scene.get("questIds") or []).issubset(set(quest_ids)):
            errors.append(f"{path}.questIds must belong to document questIds")
        if not set(scene.get("cutsceneIds") or []).issubset(set(cutscene_ids)):
            errors.append(
                f"{path}.cutsceneIds must belong to document cutsceneIds"
            )

        shots = _list(scene.get("shots"), f"{path}.shots", errors)
        if not shots:
            errors.append(f"{path}.shots must not be empty")
        for shot_index, shot in enumerate(shots, 1):
            shot_path = f"{path}.shots[{shot_index}]"
            if not isinstance(shot, dict):
                errors.append(f"{shot_path} must be an object")
                continue
            shot_id = shot.get("shotId")
            if not isinstance(shot_id, str) or not shot_id:
                errors.append(f"{shot_path}.shotId must be non-empty")
            elif shot_id in shot_ids:
                errors.append(f"duplicate shotId {shot_id}")
            else:
                shot_ids.add(shot_id)
            if shot.get("sequence") != shot_index:
                errors.append(f"{shot_path}.sequence must equal {shot_index}")

            provenance = shot.get("provenance")
            if not isinstance(provenance, dict):
                errors.append(f"{shot_path}.provenance must be an object")
                provenance = {}
            quest_evidence = _list(
                provenance.get("questEvidenceIds"),
                f"{shot_path}.provenance.questEvidenceIds",
                errors,
            )
            cutscene_evidence = _list(
                provenance.get("cutsceneEvidenceIds"),
                f"{shot_path}.provenance.cutsceneEvidenceIds",
                errors,
            )
            provenance_union = [*quest_evidence, *cutscene_evidence]
            if not provenance_union:
                errors.append(f"{shot_path} requires a non-empty provenance union")
            valid_union = set(
                _validate_evidence_ids(
                    provenance_union,
                    path=shot_path,
                    document=document,
                    evidence_index=evidence_index,
                    errors=errors,
                )
            )

            assessment = shot.get("characterAssessment")
            if assessment not in CHARACTER_ASSESSMENTS:
                errors.append(f"{shot_path}.characterAssessment is invalid")
            characters = _list(
                shot.get("characters"),
                f"{shot_path}.characters",
                errors,
            )
            if assessment == "none-visible" and characters:
                errors.append(
                    f"{shot_path} none-visible assessment requires no characters"
                )
            if assessment == "identified" and not characters:
                errors.append(
                    f"{shot_path} identified assessment requires characters"
                )
            for character_index, character in enumerate(characters, 1):
                character_path = (
                    f"{shot_path}.characters[{character_index}]"
                )
                if not isinstance(character, dict):
                    errors.append(f"{character_path} must be an object")
                    continue
                display_name = character.get("displayName")
                if not isinstance(display_name, str) or not display_name:
                    errors.append(f"{character_path}.displayName must be non-empty")
                if display_name == "阿曼":
                    errors.append(
                        f"{character_path} displays forbidden old CN name 阿曼"
                    )
                status = character.get("status")
                if status not in CHARACTER_STATUSES:
                    errors.append(f"{character_path}.status is invalid")
                confidence = character.get("confidence")
                if not isinstance(confidence, (int, float)):
                    errors.append(f"{character_path}.confidence must be numeric")
                elif status == "inferred" and confidence < 0.75:
                    errors.append(
                        f"{character_path} inferred confidence must be >= 0.75"
                    )
                character_evidence = _list(
                    character.get("evidenceIds"),
                    f"{character_path}.evidenceIds",
                    errors,
                )
                valid_character_evidence = set(
                    _validate_evidence_ids(
                        character_evidence,
                        path=character_path,
                        document=document,
                        evidence_index=evidence_index,
                        errors=errors,
                    )
                )
                if not valid_character_evidence.issubset(valid_union):
                    errors.append(
                        f"{character_path}.evidenceIds must belong to shot provenance"
                    )
                if status == "inferred" and len(valid_character_evidence) < 2:
                    errors.append(
                        f"{character_path} inferred identity requires two evidence IDs"
                    )

            blocks = _list(shot.get("blocks"), f"{shot_path}.blocks", errors)
            if not blocks:
                errors.append(f"{shot_path}.blocks must not be empty")
            for block_index, block in enumerate(blocks, 1):
                block_path = f"{shot_path}.blocks[{block_index}]"
                if not isinstance(block, dict):
                    errors.append(f"{block_path} must be an object")
                    continue
                block_id = block.get("blockId")
                if not isinstance(block_id, str) or not block_id:
                    errors.append(f"{block_path}.blockId must be non-empty")
                elif block_id in block_ids:
                    errors.append(f"duplicate blockId {block_id}")
                else:
                    block_ids.add(block_id)
                if not isinstance(block.get("textZh"), str) or not block["textZh"]:
                    errors.append(f"{block_path}.textZh must be non-empty")
                block_provenance = block.get("provenance")
                if not isinstance(block_provenance, dict):
                    errors.append(f"{block_path}.provenance must be an object")
                    continue
                block_evidence = set(
                    _validate_evidence_ids(
                        _list(
                            block_provenance.get("evidenceIds"),
                            f"{block_path}.provenance.evidenceIds",
                            errors,
                        ),
                        path=block_path,
                        document=document,
                        evidence_index=evidence_index,
                        errors=errors,
                    )
                )
                if not block_evidence or not block_evidence.issubset(valid_union):
                    errors.append(
                        f"{block_path} evidence must be a non-empty subset "
                        "of shot provenance"
                    )
                mode = block_provenance.get("mode")
                if mode not in {"verbatim", "normalized", "adapted"}:
                    errors.append(f"{block_path}.provenance.mode is invalid")
                if mode == "adapted":
                    adaptation = block_provenance.get("adaptation")
                    if (
                        not isinstance(adaptation, dict)
                        or not adaptation.get("kinds")
                        or not adaptation.get("noteZh")
                    ):
                        errors.append(
                            f"{block_path} adapted provenance requires adaptation"
                        )

    dispositions = _list(
        document.get("dispositions"),
        "dispositions",
        errors,
    )
    disposition_ids: list[str] = []
    for index, disposition in enumerate(dispositions, 1):
        path = f"dispositions[{index}]"
        if not isinstance(disposition, dict):
            errors.append(f"{path} must be an object")
            continue
        evidence_id = disposition.get("evidenceId")
        if not isinstance(evidence_id, str):
            errors.append(f"{path}.evidenceId is invalid")
            continue
        disposition_ids.append(evidence_id)
        if evidence_id not in evidence_index:
            errors.append(f"{path} references unknown evidence {evidence_id}")
        destination = disposition.get("destination")
        if destination not in DISPOSITION_DESTINATIONS:
            errors.append(f"{path}.destination is invalid")
        linked_shots = _list(
            disposition.get("shotIds"),
            f"{path}.shotIds",
            errors,
        )
        if not set(linked_shots).issubset(shot_ids):
            errors.append(f"{path}.shotIds contain an unknown shot")
        if destination == "screenplay" and not linked_shots:
            errors.append(f"{path} screenplay destination requires shotIds")
        if destination != "screenplay" and linked_shots:
            errors.append(f"{path} non-screenplay destination forbids shotIds")
    if (
        len(set(disposition_ids)) != len(disposition_ids)
        or set(disposition_ids) != set(evidence_index)
    ):
        errors.append("disposition coverage must equal the evidence index exactly")

    metrics = document.get("metrics")
    if not isinstance(metrics, dict):
        errors.append("metrics must be an object")
    else:
        expected_metrics = {
            "questCount": len(quest_ids),
            "cutsceneCount": len(cutscene_ids),
            "sceneCount": len(scenes),
            "shotCount": len(shot_ids),
            "narrativeEvidenceCount": len(evidence_index),
            "disposedEvidenceCount": len(set(disposition_ids)),
        }
        for key, expected in expected_metrics.items():
            if metrics.get(key) != expected:
                errors.append(f"metrics.{key} must equal {expected}")
    return errors
