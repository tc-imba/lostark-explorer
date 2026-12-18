"""Tests for deterministic enriched story-source export."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.story_data.cutscene_structure import TriggerMapDocument, TriggerUnit
from scripts.story_data.enrich_story_sources import enrich_story_sources
from scripts.story_data.story_source_tables import (
    GameMessage,
    SceneReplayRow,
    StoryTableCatalog,
)
from tools.story_generation.corpus import load_enriched_source


def canonical_fixture() -> dict:
    quests = []
    for quest_id in (1, 2, 3, 4):
        quests.append(
            {
                "questId": quest_id,
                "sourcePath": f"Quest/{quest_id}.loa",
                "isMainStoryInferred": quest_id == 1,
                "mainGroupIds": [1] if quest_id == 1 else [],
                "referencedQuestIds": (
                    [quest_id + 1] if quest_id in (2, 3) else []
                ),
                "explicitLocalizationKeys": [f"que.{quest_id}.title"],
                "texts": [
                    {
                        "key": f"que.{quest_id}.title",
                        "kind": "title",
                        "chinese": f"任务{quest_id}",
                        "korean": f"quest {quest_id}",
                        "sound": "",
                        "explicitlyReferenced": True,
                    }
                ],
            }
        )
    return {
        "schemaVersion": 1,
        "mainStoryMembershipInferred": True,
        "exportedQuestCount": 4,
        "quests": quests,
    }


def loa_rows_fixture() -> list[dict]:
    return [
        {
            "questId": 1,
            "relationships": [
                {
                    "type": "precede",
                    "className": "CEFQuestStartCondition_PrecedeQuest",
                    "questIds": [2],
                    "offset": 10,
                    "confidence": "typed",
                }
            ],
            "referencedQuestIds": [2],
            "stages": [
                {
                    "index": 1,
                    "endCondition": "ClearDungeon",
                    "locKeys": ["que.1.01_01"],
                }
            ],
        },
        {
            "questId": 2,
            "relationships": [],
            "referencedQuestIds": [3],
            "stages": [],
        },
        {
            "questId": 3,
            "relationships": [],
            "referencedQuestIds": [4],
            "stages": [],
        },
        {
            "questId": 4,
            "relationships": [],
            "referencedQuestIds": [],
            "stages": [],
        },
    ]


def story_tables_fixture() -> StoryTableCatalog:
    return StoryTableCatalog(
        scene_replays={
            1000104: SceneReplayRow(
                scene_replay_id=1000104,
                secondary_key=0,
                name="石板过场",
                zone_id=10201,
                trigger_unit_index=10001,
                cond_quest_id=1,
                scene_group_name_key="scene.group.1",
                scene_name_key="scene.name.1000104",
                scene_group_index=1,
                scene_index=4,
                scene_sub_index=0,
                source_row=1,
            ),
            9000101: SceneReplayRow(
                scene_replay_id=9000101,
                secondary_key=0,
                name="无关职业序章",
                zone_id=99999,
                trigger_unit_index=10001,
                cond_quest_id=1,
                scene_group_name_key="scene.group.prologue",
                scene_name_key="scene.name.9000101",
                scene_group_index=9,
                scene_index=1,
                scene_sub_index=0,
                source_row=2,
            ),
        },
        quest_zones={1: [10201]},
        dungeon_initial_quests={10201: [2]},
        quest_alternates={},
        quest_policies={},
        npc_rows={},
        chinese_messages={
            "cin.10201_04_01": GameMessage("艾伦接住石板。", "armen_01"),
            "cin.10201_04_02": GameMessage("边境传来警报。", "armen_02"),
        },
        korean_messages={},
    )


def trigger_maps_fixture() -> dict[int, TriggerMapDocument]:
    return {
        10201: TriggerMapDocument(
            units={
                10001: TriggerUnit(
                    unit_id=10001,
                    pack_id=1,
                    unit_ordinal=1,
                    offset=10,
                    quest_conditions=[1],
                    matinee_names=["10201_04"],
                    dialogue_keys=[],
                )
            },
            warnings=[],
        )
    }


class EnrichStorySourcesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.input_path = self.root / "canonical.json"
        self.output_path = self.root / "story-sources.json"
        self.input_path.write_text(
            json.dumps(canonical_fixture(), ensure_ascii=False),
            encoding="utf-8",
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_exports_and_loads_enriched_source(self):
        with (
            mock.patch(
                "scripts.story_data.enrich_story_sources.scan_quest_directory",
                return_value=loa_rows_fixture(),
            ),
            mock.patch(
                "scripts.story_data.enrich_story_sources.read_story_tables",
                return_value=story_tables_fixture(),
            ),
            mock.patch(
                "scripts.story_data.enrich_story_sources._load_trigger_maps",
                return_value=trigger_maps_fixture(),
            ),
        ):
            result = enrich_story_sources(
                self.input_path,
                self.root,
                self.output_path,
            )

        self.assertEqual(
            {
                "quests": 4,
                "main": 1,
                "nonMain": 3,
                "cutscenes": 2,
                "characters": 0,
            },
            result["counts"],
        )
        loaded = load_enriched_source(self.output_path)
        self.assertEqual(
            "precede",
            loaded["quests"][0]["relationships"][0]["type"],
        )
        self.assertEqual(["C1000104"], loaded["quests"][0]["cutsceneIds"])
        self.assertEqual(
            [2, 3, 4],
            loaded["quests"][0]["dungeonNarrativeQuestIds"],
        )
        self.assertIn(
            {
                "zoneId": 10201,
                "sources": [
                    "confirmed-cutscene",
                    "quest-zone-table",
                    "scene-replay-condition",
                ],
            },
            loaded["quests"][0]["zoneEvidence"],
        )
        self.assertNotIn(
            99999,
            [
                item["zoneId"]
                for item in loaded["quests"][0]["zoneEvidence"]
            ],
        )
        self.assertEqual("confirmed", loaded["cutscenes"][0]["status"])
        self.assertEqual(
            ["艾伦接住石板。", "边境传来警报。"],
            [entry["textZh"] for entry in loaded["cutscenes"][0]["entries"]],
        )
        self.assertEqual(result["sourceDigest"], loaded["sourceDigest"])

    def test_validation_failure_keeps_previous_output_bytes(self):
        previous = b'{"previous":true}\n'
        self.output_path.write_bytes(previous)

        with (
            mock.patch(
                "scripts.story_data.enrich_story_sources.scan_quest_directory",
                return_value=loa_rows_fixture(),
            ),
            mock.patch(
                "scripts.story_data.enrich_story_sources.read_story_tables",
                return_value=story_tables_fixture(),
            ),
            mock.patch(
                "scripts.story_data.enrich_story_sources._load_trigger_maps",
                return_value=trigger_maps_fixture(),
            ),
            mock.patch(
                "scripts.story_data.enrich_story_sources.validate_story_source",
                side_effect=ValueError("invalid fixture"),
            ),
        ):
            with self.assertRaisesRegex(ValueError, "invalid fixture"):
                enrich_story_sources(
                    self.input_path,
                    self.root,
                    self.output_path,
                )

        self.assertEqual(previous, self.output_path.read_bytes())


if __name__ == "__main__":
    unittest.main()
