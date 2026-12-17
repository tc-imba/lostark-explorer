"""Tests for compound quest-cutscene confirmation and dialogue resolution."""

from __future__ import annotations

import unittest

from scripts.story_data.cutscene_resolver import (
    MissingConfirmedCutsceneDialogue,
    resolve_cutscenes,
)
from scripts.story_data.cutscene_structure import (
    TriggerMapDocument,
    TriggerUnit,
)
from scripts.story_data.story_source_tables import (
    GameMessage,
    SceneReplayRow,
)


def quest_fixture(
    quest_id: int,
    *,
    zones: list[int] | None = None,
    trigger_units: list[int] | None = None,
    explicit_cutscenes: list[str] | None = None,
) -> dict:
    return {
        "questId": quest_id,
        "zones": zones or [],
        "triggerUnitIds": trigger_units or [],
        "explicitCutsceneIds": explicit_cutscenes or [],
    }


def scene(
    scene_id: int,
    *,
    quest: int,
    zone: int,
    trigger: int,
) -> SceneReplayRow:
    return SceneReplayRow(
        scene_replay_id=scene_id,
        secondary_key=0,
        name=f"scene {scene_id}",
        zone_id=zone,
        trigger_unit_index=trigger,
        cond_quest_id=quest,
        scene_group_name_key=f"scene.group.{scene_id}",
        scene_name_key=f"scene.name.{scene_id}",
        scene_group_index=1,
        scene_index=1,
        scene_sub_index=0,
        source_row=scene_id,
    )


def trigger_document(
    *,
    unit_id: int,
    quest_ids: list[int],
    matinee_names: list[str],
    dialogue_keys: list[str],
) -> TriggerMapDocument:
    return TriggerMapDocument(
        units={
            unit_id: TriggerUnit(
                unit_id=unit_id,
                pack_id=unit_id // 10_000,
                unit_ordinal=unit_id % 10_000,
                offset=100,
                quest_conditions=quest_ids,
                matinee_names=matinee_names,
                dialogue_keys=dialogue_keys,
            )
        },
        warnings=[],
    )


class CutsceneResolverTests(unittest.TestCase):
    def test_q201004_shared_condition_does_not_confirm_wrong_zone(self):
        dialogue_keys = [
            "scene.10212_01.dialogue_01",
            "scene.10212_01.dialogue_02",
        ]
        result = resolve_cutscenes(
            quest=quest_fixture(
                201004,
                zones=[10212],
                trigger_units=[10001],
            ),
            scene_replays=[
                scene(1000101, quest=201004, zone=10212, trigger=10001),
                scene(9000101, quest=201004, zone=10418, trigger=10001),
            ],
            trigger_maps={
                10212: trigger_document(
                    unit_id=10001,
                    quest_ids=[201004],
                    matinee_names=["10212_01"],
                    dialogue_keys=dialogue_keys,
                )
            },
            messages={
                dialogue_keys[0]: GameMessage("艾伦接住石板。", "armen_01"),
                dialogue_keys[1]: GameMessage("灾祸从边境逼近。", "armen_02"),
            },
        )

        self.assertEqual(
            ["C1000101"],
            [item.cutscene_id for item in result.confirmed],
        )
        self.assertEqual(
            ["C9000101"],
            [item.cutscene_id for item in result.unconfirmed],
        )
        self.assertEqual(
            ["艾伦接住石板。", "灾祸从边境逼近。"],
            [entry.text_zh for entry in result.confirmed[0].entries],
        )
        self.assertEqual(
            [
                "C1000101:dialogue:0001",
                "C1000101:dialogue:0002",
            ],
            [entry.evidence_id for entry in result.confirmed[0].entries],
        )

    def test_cond_quest_id_alone_remains_unconfirmed(self):
        result = resolve_cutscenes(
            quest=quest_fixture(201004),
            scene_replays=[
                scene(1000101, quest=201004, zone=10212, trigger=10001)
            ],
            trigger_maps={},
            messages={},
        )

        self.assertEqual([], result.confirmed)
        self.assertEqual(["C1000101"], [item.cutscene_id for item in result.unconfirmed])

    def test_trigger_unit_with_quest_and_matinee_is_compound_confirmation(self):
        key = "scene.10212_01.dialogue_01"
        result = resolve_cutscenes(
            quest=quest_fixture(201004),
            scene_replays=[
                scene(1000101, quest=201004, zone=10212, trigger=10001)
            ],
            trigger_maps={
                10212: trigger_document(
                    unit_id=10001,
                    quest_ids=[201004],
                    matinee_names=["10212_01"],
                    dialogue_keys=[key],
                )
            },
            messages={key: GameMessage("过场对白", "")},
        )

        self.assertEqual(["C1000101"], [item.cutscene_id for item in result.confirmed])
        self.assertIn("trigger-compound", result.confirmed[0].confirmation_reasons)

    def test_quest_zone_and_scene_index_dialogue_are_compound_confirmation(self):
        key = "cin.10212_01_01"
        result = resolve_cutscenes(
            quest=quest_fixture(201004, zones=[10212]),
            scene_replays=[
                scene(1000101, quest=201004, zone=10212, trigger=10001)
            ],
            trigger_maps={},
            messages={key: GameMessage("艾伦抵达莱恩哈特。", "")},
            scene_dialogue_keys={1000101: [key]},
        )

        self.assertEqual(["C1000101"], [item.cutscene_id for item in result.confirmed])
        self.assertIn("zone-cinematic", result.confirmed[0].confirmation_reasons)
        self.assertEqual("艾伦抵达莱恩哈特。", result.confirmed[0].entries[0].text_zh)

    def test_explicit_cutscene_reference_confirms_without_condquest(self):
        result = resolve_cutscenes(
            quest=quest_fixture(
                201004,
                explicit_cutscenes=["C1000101"],
            ),
            scene_replays=[
                scene(1000101, quest=999999, zone=10212, trigger=10001)
            ],
            trigger_maps={},
            messages={},
        )

        self.assertEqual(["C1000101"], [item.cutscene_id for item in result.confirmed])
        self.assertIn("explicit-reference", result.confirmed[0].confirmation_reasons)

    def test_confirmed_dialogue_requires_exact_chinese_message(self):
        key = "scene.10212_01.dialogue_01"
        with self.assertRaisesRegex(
            MissingConfirmedCutsceneDialogue,
            key,
        ):
            resolve_cutscenes(
                quest=quest_fixture(
                    201004,
                    zones=[10212],
                    trigger_units=[10001],
                ),
                scene_replays=[
                    scene(1000101, quest=201004, zone=10212, trigger=10001)
                ],
                trigger_maps={
                    10212: trigger_document(
                        unit_id=10001,
                        quest_ids=[201004],
                        matinee_names=["10212_01"],
                        dialogue_keys=[key],
                    )
                },
                messages={},
            )


if __name__ == "__main__":
    unittest.main()
