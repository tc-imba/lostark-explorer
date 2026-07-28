"""Tests for explainable side-to-main supplement matching."""

from __future__ import annotations

import copy
import unittest

from tools.story_generation.side_matching import match_side_story


def main_index_fixture() -> list[dict]:
    return [
        {
            "storylineId": "10",
            "sceneId": "scene-10-003",
            "shotId": "shot-10-007",
            "questIds": [105004],
            "zones": [10501],
            "characters": ["艾伦"],
            "entities": ["异常魔力"],
            "textZh": "艾伦调查洛恒戴尔港湾的异常魔力。",
            "chronology": 10,
        },
        {
            "storylineId": "11",
            "sceneId": "scene-11-001",
            "shotId": "shot-11-001",
            "questIds": [110001],
            "zones": [11001],
            "characters": ["巴魂托尔"],
            "entities": ["魔剑"],
            "textZh": "巴魂托尔追查魔剑的下落。",
            "chronology": 20,
        },
    ]


def side_fixture(**overrides) -> dict:
    value = {
        "sideStoryId": "S105103",
        "questRelationships": [],
        "zones": [],
        "characters": [],
        "entities": [],
        "summaryZh": "魔法师调查港湾的异常魔力。",
        "chronology": 11,
        "availability": {
            "classKeys": [],
            "warnings": [],
        },
    }
    value.update(overrides)
    return value


class SideMatchingTests(unittest.TestCase):
    def test_typed_quest_relation_produces_confirmed_specific_match(self):
        side = side_fixture(
            questRelationships=[
                {
                    "type": "precede",
                    "targetQuestId": 105004,
                    "evidenceId": "Q105103:relationship:0001",
                }
            ],
            zones=[10501],
            characters=["艾伦"],
        )

        matches = match_side_story(side, main_index_fixture())

        match = matches[0]
        self.assertEqual("confirmed", match.level)
        self.assertEqual("10", match.target.storyline_id)
        self.assertEqual("shot-10-007", match.target.shot_id)
        self.assertIn(match.placement, {"before", "during", "after"})
        self.assertEqual(
            "typed-quest-relation",
            match.evidence_signals[0]["kind"],
        )
        self.assertTrue(match.default_recommendation)

    def test_two_structural_signals_plus_semantics_produce_high(self):
        side = side_fixture(
            zones=[10501],
            characters=["艾伦"],
            entities=["异常魔力"],
        )

        matches = match_side_story(side, main_index_fixture())

        match = matches[0]
        self.assertEqual("high", match.level)
        self.assertTrue(match.default_recommendation)
        self.assertGreaterEqual(
            len(
                {
                    signal["kind"]
                    for signal in match.evidence_signals
                    if signal["kind"] != "semantic-support"
                }
            ),
            2,
        )

    def test_semantic_similarity_alone_is_thematic_not_default(self):
        side = side_fixture(
            summaryZh="有人继续调查港湾中失控的异常魔力。",
        )

        matches = match_side_story(side, main_index_fixture())

        match = matches[0]
        self.assertEqual("thematic", match.level)
        self.assertFalse(match.default_recommendation)

    def test_chronology_conflict_rejects_match(self):
        side = side_fixture(
            zones=[10501],
            characters=["艾伦"],
            chronology=5,
            chronologyConstraint={"earliest": 30},
        )

        matches = match_side_story(side, main_index_fixture())

        self.assertEqual("rejected", matches[0].level)
        self.assertFalse(matches[0].default_recommendation)

    def test_class_exclusive_variant_carries_availability_warning(self):
        side = side_fixture(
            zones=[10501],
            characters=["艾伦"],
            availability={
                "classKeys": ["mage"],
                "warnings": ["仅法师职业可执行。"],
            },
        )

        matches = match_side_story(side, main_index_fixture())

        self.assertIn("仅法师职业可执行。", matches[0].availability_warnings)
        self.assertIn("mage", matches[0].availability_warnings[0])

    def test_matching_does_not_mutate_main_index(self):
        main_index = main_index_fixture()
        before = copy.deepcopy(main_index)

        match_side_story(
            side_fixture(zones=[10501], characters=["艾伦"]),
            main_index,
        )

        self.assertEqual(before, main_index)


if __name__ == "__main__":
    unittest.main()
