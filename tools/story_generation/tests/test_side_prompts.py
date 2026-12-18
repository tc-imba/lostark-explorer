"""Tests for evidence-bound side-quest summaries."""

from __future__ import annotations

import copy
import unittest

from tools.story_generation.side_prompts import (
    SIDE_SUMMARY_PROMPT_VERSION,
    build_side_quest_summary_prompt,
    side_quest_source_digest,
    validate_side_quest_summary,
)


def quest_fixture() -> dict:
    quest = {
        "questId": 105103,
        "classification": "non-main",
        "alternateGroupIds": [],
        "policy": {},
        "evidence": [
            {
                "evidenceId": "Q105103:summary:0001",
                "kind": "summary",
                "rawChinese": "一名魔法师调查银色港湾的异常魔力。",
            },
            {
                "evidenceId": "Q105103:talk:0001",
                "kind": "talk",
                "rawChinese": "港湾的魔力正在失控。",
            },
            {
                "evidenceId": "Q105103:stageObjective:0001",
                "kind": "stageObjective",
                "rawChinese": "点击位置查看按钮后使用传送点。",
            },
        ],
        "_characterCatalog": [
            {
                "characterId": "CHR1",
                "displayName": "艾伦",
            }
        ],
    }
    return quest


def summary_fixture() -> dict:
    quest = quest_fixture()
    return {
        "questId": 105103,
        "shortSummaryZh": "一名魔法师调查银色港湾的异常魔力。",
        "facts": [
            {
                "textZh": "港湾的魔力正在失控。",
                "evidenceIds": ["Q105103:summary:0001"],
            }
        ],
        "characters": [
            {
                "characterId": "unknown",
                "displayName": "未知角色",
                "status": "unknown",
                "confidence": 0,
                "evidenceIds": ["Q105103:talk:0001"],
                "rationaleZh": "来源未给出可确认的国服角色名。",
            }
        ],
        "sourceDigest": side_quest_source_digest(quest),
    }


class SidePromptTests(unittest.TestCase):
    def test_prompt_contains_exact_version_source_and_summary_boundary(self):
        quest = quest_fixture()

        prompt = build_side_quest_summary_prompt(
            quest,
            quest["_characterCatalog"],
        )

        self.assertIn(SIDE_SUMMARY_PROMPT_VERSION, prompt)
        self.assertIn(side_quest_source_digest(quest), prompt)
        self.assertIn("不得把玩法目标写成剧情事实", prompt)
        self.assertIn("Q105103:summary:0001", prompt)

    def test_accepts_cited_summary_and_unknown_character(self):
        self.assertEqual(
            [],
            validate_side_quest_summary(
                summary_fixture(),
                quest_fixture(),
            ),
        )

    def test_rejects_gameplay_only_and_uncited_facts(self):
        gameplay = summary_fixture()
        gameplay["facts"][0]["evidenceIds"] = [
            "Q105103:stageObjective:0001"
        ]
        uncited = copy.deepcopy(summary_fixture())
        uncited["facts"][0]["evidenceIds"] = []

        gameplay_errors = validate_side_quest_summary(
            gameplay,
            quest_fixture(),
        )
        uncited_errors = validate_side_quest_summary(
            uncited,
            quest_fixture(),
        )

        self.assertTrue(
            any("narrative evidence" in error for error in gameplay_errors),
            gameplay_errors,
        )
        self.assertTrue(
            any("citations" in error for error in uncited_errors),
            uncited_errors,
        )

    def test_rejects_character_name_absent_from_cn_catalog(self):
        summary = summary_fixture()
        summary["characters"][0] = {
            "characterId": "CHR999",
            "displayName": "阿曼",
            "status": "inferred",
            "confidence": 0.8,
            "evidenceIds": [
                "Q105103:summary:0001",
                "Q105103:talk:0001",
            ],
            "rationaleZh": "两个信号。",
        }

        errors = validate_side_quest_summary(
            summary,
            quest_fixture(),
        )

        self.assertTrue(
            any("CN character catalog" in error for error in errors),
            errors,
        )

    def test_rejects_wrong_quest_and_source_digest(self):
        summary = summary_fixture()
        summary["questId"] = 999999
        summary["sourceDigest"] = "wrong"

        errors = validate_side_quest_summary(
            summary,
            quest_fixture(),
        )

        self.assertTrue(any("questId" in error for error in errors), errors)
        self.assertTrue(any("sourceDigest" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
