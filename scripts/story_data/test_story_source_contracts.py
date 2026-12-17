"""Tests for the private enriched cinematic source contract."""

from __future__ import annotations

import copy
import unittest

from scripts.story_data.story_source_contracts import validate_story_source


def source_fixture() -> dict:
    return {
        "schemaVersion": 2,
        "generatedAtUtc": "2026-07-28T00:00:00Z",
        "sourceDigest": "sha256:fixture",
        "counts": {
            "quests": 2,
            "main": 1,
            "nonMain": 1,
            "cutscenes": 1,
            "characters": 1,
        },
        "quests": [
            {
                "questId": 1,
                "classification": "main",
                "isMainStoryInferred": True,
                "mainGroupIds": [1],
                "referencedQuestIds": [],
                "relationships": [
                    {
                        "type": "precede",
                        "className": "CEFQuestStartCondition_PrecedeQuest",
                        "questIds": [2],
                        "offset": 100,
                        "confidence": "typed",
                    }
                ],
                "cutsceneIds": ["C10"],
                "characterIds": ["CH1"],
                "evidence": [{"evidenceId": "Q1:title:0001"}],
            },
            {
                "questId": 2,
                "classification": "non-main",
                "isMainStoryInferred": False,
                "mainGroupIds": [],
                "referencedQuestIds": [1],
                "relationships": [],
                "cutsceneIds": [],
                "characterIds": [],
                "evidence": [{"evidenceId": "Q2:title:0001"}],
            },
        ],
        "cutscenes": [
            {
                "cutsceneId": "C10",
                "status": "confirmed",
                "questIds": [1],
                "characterIds": ["CH1"],
                "entries": [
                    {
                        "evidenceId": "C10:dialogue:0001",
                        "characterId": "CH1",
                        "duplicateOf": "Q1:title:0001",
                    }
                ],
            }
        ],
        "characters": [
            {
                "characterId": "CH1",
                "displayName": "艾伦",
                "aliases": ["아만", "Armen", "阿曼"],
                "evidenceIds": ["C10:dialogue:0001"],
            }
        ],
        "warnings": [],
    }


class StorySourceContractTests(unittest.TestCase):
    def test_source_contract_accepts_complete_fixture(self):
        source = source_fixture()
        self.assertIs(source, validate_story_source(source))

    def test_source_contract_rejects_unaccounted_quest_counts(self):
        source = source_fixture()
        source["counts"] = {
            "quests": 2,
            "main": 1,
            "nonMain": 0,
            "cutscenes": 1,
            "characters": 1,
        }
        with self.assertRaisesRegex(ValueError, r"main \+ nonMain"):
            validate_story_source(source)

    def test_source_contract_requires_exact_top_level_keys_and_schema(self):
        source = source_fixture()
        source["unexpected"] = True
        with self.assertRaisesRegex(ValueError, "top-level keys"):
            validate_story_source(source)

        source = source_fixture()
        source["schemaVersion"] = 1
        with self.assertRaisesRegex(ValueError, "schemaVersion"):
            validate_story_source(source)

    def test_source_contract_rejects_duplicate_ids(self):
        source = source_fixture()
        source["quests"].append(copy.deepcopy(source["quests"][0]))
        source["counts"]["quests"] = 3
        source["counts"]["main"] = 2
        with self.assertRaisesRegex(ValueError, "duplicate questId"):
            validate_story_source(source)

    def test_source_contract_rejects_missing_classification(self):
        source = source_fixture()
        del source["quests"][0]["classification"]
        with self.assertRaisesRegex(ValueError, "classification"):
            validate_story_source(source)

    def test_source_contract_rejects_unresolved_relationship_and_entity_references(self):
        mutations = (
            ("relationship", lambda source: source["quests"][0]["relationships"][0]["questIds"].append(999)),
            ("cutscene", lambda source: source["quests"][0]["cutsceneIds"].append("C999")),
            ("character", lambda source: source["cutscenes"][0]["characterIds"].append("CH999")),
            ("evidence", lambda source: source["characters"][0]["evidenceIds"].append("missing:evidence")),
        )
        for label, mutate in mutations:
            with self.subTest(label):
                source = source_fixture()
                mutate(source)
                with self.assertRaisesRegex(ValueError, label):
                    validate_story_source(source)


if __name__ == "__main__":
    unittest.main()
