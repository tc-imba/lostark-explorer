"""Tests for deterministic cinematic main document construction."""

from __future__ import annotations

import unittest

from tools.story_generation.main_contracts import validate_main_document
from tools.story_generation.main_screenplay import (
    build_main_document,
    index_main_evidence,
)


def quest_fixtures() -> list[dict]:
    return [
        {
            "questId": 202001,
            "title": "石板的线索",
            "evidence": [
                {
                    "evidenceId": "Q202001:summary:0001",
                    "kind": "summary",
                    "normalizedChinese": "艾伦与主角找到刻有方舟线索的石板。",
                },
                {
                    "evidenceId": "Q202001:dialogue:0001",
                    "kind": "dialogue",
                    "normalizedChinese": "这块石板也许能指引我们。",
                },
                {
                    "evidenceId": "Q202001:storyNode:0001",
                    "kind": "storyNode",
                    "normalizedChinese": "点击位置查看按钮后使用传送点移动。",
                },
            ],
        },
        {
            "questId": 202002,
            "title": "边境警报",
            "evidence": [
                {
                    "evidenceId": "Q202002:dialogue:0001",
                    "kind": "dialogue",
                    "normalizedChinese": "边境的灾祸正在逼近。",
                }
            ],
        },
    ]


def cutscene_fixtures() -> list[dict]:
    return [
        {
            "cutsceneId": "C1000104",
            "status": "confirmed",
            "questIds": [202001],
            "entries": [
                {
                    "evidenceId": "C1000104:dialogue:0001",
                    "sequence": 1,
                    "localizationKey": "cin.10201_03_01",
                    "textZh": "<FONT>石板上写着。</FONT>",
                    "sound": "armen_01",
                },
                {
                    "evidenceId": "C1000104:dialogue:0002",
                    "sequence": 2,
                    "localizationKey": "cin.10201_03_02",
                    "textZh": "方舟就在前方。",
                    "sound": "armen_02",
                },
            ],
        }
    ]


def assembly_fixture() -> dict:
    return {
        "titleZh": "钥之石板与边境灾祸",
        "synopsisFacts": [
            {
                "textZh": "艾伦和主角从石板得知方舟线索。",
                "evidenceIds": ["Q202001:summary:0001"],
            }
        ],
        "scenes": [
            {
                "sceneId": "scene-1-001",
                "headingZh": "内景 · 石板密室 · 夜",
                "evidenceIds": ["Q202001:summary:0001"],
                "shots": [
                    {
                        "shotId": "shot-1-001",
                        "evidenceIds": [
                            "Q202001:summary:0001",
                            "Q202001:dialogue:0001",
                            "Q202002:dialogue:0001",
                            "C1000104:dialogue:0001",
                            "C1000104:dialogue:0002",
                        ],
                        "characterProposals": [
                            {
                                "characterId": "CHR00010091",
                                "displayName": "艾伦",
                                "status": "inferred",
                                "confidence": 0.82,
                                "evidenceIds": [
                                    "Q202001:dialogue:0001",
                                    "C1000104:dialogue:0001",
                                ],
                                "signalKinds": [
                                    "sound-token",
                                    "scene-actor",
                                ],
                                "rationaleZh": "任务与过场信号一致。",
                            }
                        ],
                        "adaptation": {
                            "kinds": ["compression"],
                            "noteZh": "合并两条普通任务对白。",
                        },
                    }
                ],
            }
        ],
    }


class MainScreenplayTests(unittest.TestCase):
    def test_builds_merged_scene_with_cn_character_and_no_gameplay_text(self):
        quests = quest_fixtures()
        cutscenes = cutscene_fixtures()
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "钥之石板与边境灾祸",
                "questIds": [202001, 202002],
            },
            quests=quests,
            cutscenes=cutscenes,
            assembly=assembly_fixture(),
        )

        self.assertLess(len(document["scenes"]), len(document["questIds"]))
        shot = document["scenes"][0]["shots"][0]
        self.assertEqual("艾伦", shot["characters"][0]["displayName"])
        self.assertTrue(
            all(
                "点击" not in block["textZh"]
                and "传送点" not in block["textZh"]
                for block in shot["blocks"]
            )
        )

    def test_preserves_cutscene_order_and_marks_quest_compression(self):
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "钥之石板与边境灾祸",
                "questIds": [202001, 202002],
            },
            quests=quest_fixtures(),
            cutscenes=cutscene_fixtures(),
            assembly=assembly_fixture(),
        )
        blocks = document["scenes"][0]["shots"][0]["blocks"]
        cutscene_blocks = [
            block
            for block in blocks
            if block["provenance"]["evidenceIds"][0].startswith("C")
        ]
        compressed = next(
            block
            for block in blocks
            if set(block["provenance"]["evidenceIds"])
            == {
                "Q202001:dialogue:0001",
                "Q202002:dialogue:0001",
            }
        )

        self.assertEqual(
            ["石板上写着。", "方舟就在前方。"],
            [block["textZh"] for block in cutscene_blocks],
        )
        self.assertEqual("adapted", compressed["provenance"]["mode"])
        self.assertEqual(
            ["compression"],
            compressed["provenance"]["adaptation"]["kinds"],
        )

    def test_document_passes_main_contract_with_full_dispositions(self):
        quests = quest_fixtures()
        cutscenes = cutscene_fixtures()
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "钥之石板与边境灾祸",
                "questIds": [202001, 202002],
            },
            quests=quests,
            cutscenes=cutscenes,
            assembly=assembly_fixture(),
        )
        evidence_index = index_main_evidence(quests, cutscenes)

        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=evidence_index,
            ),
        )


if __name__ == "__main__":
    unittest.main()
