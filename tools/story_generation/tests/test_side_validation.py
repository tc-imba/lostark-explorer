"""Tests for complete non-main and side-story audits."""

from __future__ import annotations

import copy
import unittest

from tools.story_generation.side_validation import validate_all_side


def audit_fixture() -> tuple[dict, dict, dict, list, dict]:
    quests = [
        {
            "questId": quest_id,
            "classification": "non-main",
        }
        for quest_id in range(1, 3376)
    ]
    classifications = {
        quest_id: {
            "questId": quest_id,
            "category": (
                "narrative-world" if quest_id in {1, 2} else "system-only"
            ),
            "narrative": quest_id in {1, 2},
        }
        for quest_id in range(1, 3376)
    }
    summaries = {
        quest_id: {
            "questId": quest_id,
            "shortSummaryZh": f"任务 {quest_id} 的剧情摘要。",
            "facts": [
                {
                    "textZh": "剧情事实。",
                    "evidenceIds": [f"Q{quest_id}:summary:0001"],
                }
            ],
        }
        for quest_id in (1, 2)
    }
    stories = [
        {
            "sideStory": {
                "sideStoryId": "S1",
                "orderedQuestIds": [1, 2],
                "classVariants": [],
            },
            "questIds": [1, 2],
            "shortSummaryZh": "短摘要。",
            "fullSummaryZh": "完整摘要。",
            "scenes": [
                {
                    "sceneId": "scene-S1-001",
                    "shots": [
                        {
                            "shotId": "shot-S1-001",
                            "characterAssessment": "unknown",
                            "characters": [
                                {
                                    "displayName": "未知角色",
                                    "status": "unknown",
                                }
                            ],
                            "provenance": {
                                "questEvidenceIds": [
                                    "Q1:summary:0001"
                                ],
                                "cutsceneEvidenceIds": [],
                            },
                            "blocks": [
                                {
                                    "blockId": "block-S1-001",
                                    "type": "fact",
                                    "textZh": "剧情事实。",
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    ]
    matches = {
        "S1": [
            {
                "level": "confirmed",
                "defaultRecommendation": True,
                "evidenceSignals": [
                    {"kind": "typed-quest-relation"}
                ],
            }
        ]
    }
    return (
        {"quests": quests},
        classifications,
        summaries,
        stories,
        matches,
    )


class SideValidationTests(unittest.TestCase):
    def test_audit_accepts_complete_3375_non_main_coverage(self):
        source, classifications, summaries, stories, matches = audit_fixture()

        report = validate_all_side(
            source=source,
            classifications=classifications,
            summaries=summaries,
            stories=stories,
            matches=matches,
        )

        self.assertEqual(
            "3375 / 3375",
            report["coverage"]["classifiedNonMainQuests"],
        )
        self.assertEqual(
            "2 / 2",
            report["coverage"]["summarizedNarrativeQuests"],
        )
        self.assertTrue(report["candidateContentPassed"])
        self.assertEqual([], report["issues"])

    def test_missing_narrative_summary_is_blocking(self):
        source, classifications, summaries, stories, matches = audit_fixture()
        del summaries[2]

        report = validate_all_side(
            source, classifications, summaries, stories, matches
        )

        self.assertIn(
            "missing-side-summary",
            {issue["code"] for issue in report["issues"]},
        )

    def test_unassigned_narrative_quest_is_blocking(self):
        source, classifications, summaries, stories, matches = audit_fixture()
        stories[0]["questIds"] = [1]
        stories[0]["sideStory"]["orderedQuestIds"] = [1]

        report = validate_all_side(
            source, classifications, summaries, stories, matches
        )

        self.assertIn(
            "unassigned-side-quest",
            {issue["code"] for issue in report["issues"]},
        )

    def test_story_without_shots_is_blocking(self):
        source, classifications, summaries, stories, matches = audit_fixture()
        stories[0]["scenes"][0]["shots"] = []

        report = validate_all_side(
            source, classifications, summaries, stories, matches
        )

        self.assertIn(
            "side-story-without-shots",
            {issue["code"] for issue in report["issues"]},
        )

    def test_empty_or_gameplay_side_shot_is_blocking(self):
        source, classifications, summaries, stories, matches = audit_fixture()
        empty = copy.deepcopy(stories)
        empty[0]["scenes"][0]["shots"][0]["blocks"] = []

        empty_report = validate_all_side(
            source, classifications, summaries, empty, matches
        )
        self.assertIn(
            "side-shot-without-blocks",
            {issue["code"] for issue in empty_report["issues"]},
        )

        gameplay = copy.deepcopy(stories)
        gameplay[0]["scenes"][0]["shots"][0]["blocks"][0][
            "textZh"
        ] = "点击可以打开公会菜单。"
        gameplay_report = validate_all_side(
            source, classifications, summaries, gameplay, matches
        )
        self.assertIn(
            "gameplay-in-side-screenplay",
            {issue["code"] for issue in gameplay_report["issues"]},
        )

    def test_default_match_without_structural_signal_is_blocking(self):
        source, classifications, summaries, stories, matches = audit_fixture()
        invalid = copy.deepcopy(matches)
        invalid["S1"][0]["level"] = "high"
        invalid["S1"][0]["evidenceSignals"] = [
            {"kind": "semantic-support"}
        ]

        report = validate_all_side(
            source, classifications, summaries, stories, invalid
        )

        self.assertIn(
            "unexplained-default-match",
            {issue["code"] for issue in report["issues"]},
        )


if __name__ == "__main__":
    unittest.main()
