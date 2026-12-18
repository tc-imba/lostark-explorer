"""Resolve quest-cutscene candidates with compound structural evidence."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from scripts.story_data.cutscene_structure import TriggerMapDocument
from scripts.story_data.story_source_tables import GameMessage, SceneReplayRow


class MissingConfirmedCutsceneDialogue(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class CutsceneDialogueEntry:
    evidence_id: str
    sequence: int
    localization_key: str
    text_zh: str
    sound: str


@dataclass(frozen=True, slots=True)
class ResolvedCutscene:
    cutscene_id: str
    scene_replay_id: int
    status: str
    cond_quest_id: int
    zone_id: int
    trigger_unit_index: int
    confirmation_reasons: list[str]
    matinee_names: list[str]
    entries: list[CutsceneDialogueEntry]


@dataclass(frozen=True, slots=True)
class CutsceneResolution:
    confirmed: list[ResolvedCutscene] = field(default_factory=list)
    unconfirmed: list[ResolvedCutscene] = field(default_factory=list)
    conflicting: list[ResolvedCutscene] = field(default_factory=list)


def _quest_list(quest: Mapping[str, Any], key: str) -> list[Any]:
    value = quest.get(key, [])
    if not isinstance(value, list):
        raise ValueError(f"quest.{key} must be a list")
    return value


def _message_parts(value: GameMessage | Mapping[str, Any] | str) -> tuple[str, str]:
    if isinstance(value, GameMessage):
        return value.message, value.sound
    if isinstance(value, str):
        return value, ""
    if isinstance(value, Mapping):
        text = value.get("message", value.get("textZh", value.get("MSG", "")))
        sound = value.get("sound", value.get("SOUND", ""))
        return str(text or ""), str(sound or "")
    return "", ""


def _dialogue_entries(
    cutscene_id: str,
    dialogue_keys: list[str],
    messages: Mapping[str, GameMessage | Mapping[str, Any] | str],
    *,
    required: bool,
) -> list[CutsceneDialogueEntry]:
    entries: list[CutsceneDialogueEntry] = []
    for sequence, key in enumerate(dialogue_keys, 1):
        value = messages.get(key)
        text_zh, sound = _message_parts(value) if value is not None else ("", "")
        if not text_zh:
            if required:
                raise MissingConfirmedCutsceneDialogue(
                    f"confirmed cutscene dialogue is missing Chinese text: {key}"
                )
            continue
        entries.append(
            CutsceneDialogueEntry(
                evidence_id=f"{cutscene_id}:dialogue:{sequence:04d}",
                sequence=sequence,
                localization_key=key,
                text_zh=text_zh,
                sound=sound,
            )
        )
    return entries


def resolve_cutscenes(
    *,
    quest: Mapping[str, Any],
    scene_replays: Sequence[SceneReplayRow],
    trigger_maps: Mapping[int, TriggerMapDocument],
    messages: Mapping[str, GameMessage | Mapping[str, Any] | str],
    scene_dialogue_keys: Mapping[int, list[str]] | None = None,
) -> CutsceneResolution:
    """Confirm only candidates supported by compound or explicit evidence."""
    quest_id = quest.get("questId")
    if not isinstance(quest_id, int) or isinstance(quest_id, bool):
        raise ValueError("quest.questId must be an integer")

    quest_zones = {
        int(value) for value in _quest_list(quest, "zones")
        if isinstance(value, int) and not isinstance(value, bool)
    }
    quest_trigger_units = {
        int(value) for value in _quest_list(quest, "triggerUnitIds")
        if isinstance(value, int) and not isinstance(value, bool)
    }
    explicit_cutscenes = {
        str(value) for value in _quest_list(quest, "explicitCutsceneIds")
        if isinstance(value, str)
    }
    scene_dialogue_keys = scene_dialogue_keys or {}

    confirmed: list[ResolvedCutscene] = []
    unconfirmed: list[ResolvedCutscene] = []
    for scene in sorted(
        scene_replays,
        key=lambda row: (row.scene_replay_id, row.secondary_key),
    ):
        cutscene_id = f"C{scene.scene_replay_id}"
        cond_candidate = scene.cond_quest_id == quest_id
        explicit_candidate = cutscene_id in explicit_cutscenes
        if not cond_candidate and not explicit_candidate:
            continue

        trigger_document = trigger_maps.get(scene.zone_id)
        trigger_unit = (
            trigger_document.units.get(scene.trigger_unit_index)
            if trigger_document is not None
            else None
        )
        reasons: list[str] = []
        if (
            scene.zone_id in quest_zones
            and scene.trigger_unit_index in quest_trigger_units
        ):
            reasons.append("zone-trigger")
        if (
            trigger_unit is not None
            and quest_id in trigger_unit.quest_conditions
            and bool(trigger_unit.matinee_names)
        ):
            reasons.append("trigger-compound")
        indexed_dialogue_keys = list(
            scene_dialogue_keys.get(scene.scene_replay_id, [])
        )
        if scene.zone_id in quest_zones and indexed_dialogue_keys:
            reasons.append("zone-cinematic")
        if explicit_candidate:
            reasons.append("explicit-reference")

        is_confirmed = bool(reasons)
        dialogue_keys = (
            list(trigger_unit.dialogue_keys)
            if trigger_unit is not None
            else []
        )
        for key in indexed_dialogue_keys:
            if key not in dialogue_keys:
                dialogue_keys.append(key)
        entries = _dialogue_entries(
            cutscene_id,
            dialogue_keys,
            messages,
            required=is_confirmed,
        )
        resolved = ResolvedCutscene(
            cutscene_id=cutscene_id,
            scene_replay_id=scene.scene_replay_id,
            status="confirmed" if is_confirmed else "unconfirmed",
            cond_quest_id=scene.cond_quest_id,
            zone_id=scene.zone_id,
            trigger_unit_index=scene.trigger_unit_index,
            confirmation_reasons=reasons,
            matinee_names=(
                list(trigger_unit.matinee_names)
                if trigger_unit is not None
                else []
            ),
            entries=entries,
        )
        if is_confirmed:
            confirmed.append(resolved)
        else:
            unconfirmed.append(resolved)

    return CutsceneResolution(
        confirmed=confirmed,
        unconfirmed=unconfirmed,
        conflicting=[],
    )
