"""Tests for TriggerMapData and MatineeLocationSyncInfo parsing."""

from __future__ import annotations

import struct
import unittest

from scripts.story_data.cutscene_structure import (
    parse_matinee_sync_bytes,
    parse_trigger_map_bytes,
)


def _token(text: str) -> bytes:
    encoded = text.encode("ascii") + b"\x00"
    return struct.pack("<I", len(encoded)) + encoded


def trigger_fixture() -> bytes:
    return (
        struct.pack("<fIII", 1.0, 4, 10201, 1)
        + _token("CEFSequenceTriggerPack")
        + struct.pack("<I", 1)
        + _token("CEFSequenceTriggerUnit")
        + _token("CEFSeqTN_Check_QuestState")
        + struct.pack("<I", 202001)
        + _token("CEFSeqTN_Action_SceneEvent")
        + _token("10201_04")
        + _token("scene.10201_04.dialogue_01")
        + _token("scene.10201_04.dialogue_02")
        + _token("CEFSeqTN_Action_UnmappedStoryNode")
        + struct.pack("<I", 77)
    )


def matinee_fixture() -> bytes:
    return (
        struct.pack("<fIII", 1.0, 15, 10201, 1)
        + _token("10201_04")
        + _token("CEFMatineeActor")
        + struct.pack("<II", 20015, 20016)
    )


class CutsceneStructureTests(unittest.TestCase):
    def test_parses_trigger_unit_story_anchors(self):
        trigger = parse_trigger_map_bytes(trigger_fixture())

        self.assertEqual([10001], sorted(trigger.units))
        self.assertEqual(
            [202001],
            trigger.units[10001].quest_conditions,
        )
        self.assertEqual(
            ["10201_04"],
            trigger.units[10001].matinee_names,
        )
        self.assertEqual(
            [
                "scene.10201_04.dialogue_01",
                "scene.10201_04.dialogue_02",
            ],
            trigger.units[10001].dialogue_keys,
        )
        self.assertEqual(
            "CEFSeqTN_Action_UnmappedStoryNode",
            trigger.warnings[0].anchor,
        )

    def test_trigger_quest_ids_use_canonical_set_without_alignment_guessing(self):
        data = (
            struct.pack("<fIII", 1.0, 4, 10212, 1)
            + _token("CEFSequenceTriggerPack")
            + struct.pack("<I", 1)
            + _token("CEFSequenceTriggerUnit")
            + _token("CEFSeqTN_Check_QuestState")
            + b"Yes\x00"
            + b"\x00" * 3
            + struct.pack("<I", 201002)
        )

        trigger = parse_trigger_map_bytes(
            data,
            known_quest_ids={201002},
        )

        self.assertEqual([201002], trigger.units[10001].quest_conditions)

    def test_parses_matinee_names_and_optional_anchored_actors(self):
        matinee = parse_matinee_sync_bytes(matinee_fixture())

        self.assertEqual(10201, matinee.map_id)
        self.assertEqual("10201_04", matinee.entries[0].name)
        self.assertEqual([20015, 20016], matinee.entries[0].actor_candidates)
        self.assertEqual("anchored", matinee.entries[0].actor_confidence)

    def test_matinee_ignores_non_terminated_binary_string_candidates(self):
        data = (
            struct.pack("<fIII", 1.0, 15, 10212, 2)
            + _token("4")
            + struct.pack("<I", 1)
            + b"5"
            + b"\x00" * 11
            + _token("Healing")
        )

        matinee = parse_matinee_sync_bytes(data)

        self.assertEqual(["4", "Healing"], [entry.name for entry in matinee.entries])


if __name__ == "__main__":
    unittest.main()
