"""Tests for deterministic side-story movie screenplays."""

from __future__ import annotations

import unittest

from tools.story_generation.main_contracts import validate_main_document
from tools.story_generation.main_screenplay import index_main_evidence
from tools.story_generation.side_graph import (
    SideStoryBranch,
    SideStoryDefinition,
    SideStoryVariant,
)
from tools.story_generation.side_prompts import (
    SIDE_SCREENPLAY_PROMPT_VERSION,
    build_side_screenplay_prompt,
)
from tools.story_generation.side_screenplay import (
    build_side_document,
    normalize_side_quests,
)


def quest_fixture(quest_id: int = 105103) -> dict:
    return {
        "questId": quest_id,
        "classification": "non-main",
        "alternateGroupIds": [],
        "policy": {},
        "cutsceneIds": [],
        "characterIds": [],
        "evidence": [
            {
                "evidenceId": f"Q{quest_id}:title:0001",
                "kind": "title",
                "rawChinese": "银色港湾的异动",
            },
            {
                "evidenceId": f"Q{quest_id}:summary:0001",
                "kind": "summary",
                "rawChinese": "魔法师发现港湾的魔力正在失控。",
            },
            {
                "evidenceId": f"Q{quest_id}:talk:0001",
                "kind": "talk",
                "rawChinese": "再这样下去，整个港湾都会陷入危险。",
            },
            {
                "evidenceId": f"Q{quest_id}:stageObjective:0001",
                "kind": "stageObjective",
                "rawChinese": "点击位置查看按钮后使用传送点。",
            },
        ],
    }


def summary_fixture(quest_id: int = 105103) -> dict:
    return {
        "questId": quest_id,
        "shortSummaryZh": "一名魔法师调查银色港湾的异常魔力。",
        "facts": [
            {
                "textZh": "港湾的魔力正在失控。",
                "evidenceIds": [f"Q{quest_id}:summary:0001"],
            }
        ],
        "characters": [
            {
                "characterId": "unknown",
                "displayName": "未知角色",
                "status": "unknown",
                "confidence": 0,
                "evidenceIds": [f"Q{quest_id}:talk:0001"],
                "rationaleZh": "来源没有确认说话者。",
            }
        ],
        "sourceDigest": "fixture",
    }


def definition_fixture(*, variant: bool = False) -> SideStoryDefinition:
    return SideStoryDefinition(
        side_story_id="S105103",
        root_quest_ids=[105103],
        ordered_quest_ids=[105103],
        branches=(
            [
                SideStoryBranch(
                    kind="choice",
                    from_quest_ids=[105103],
                    to_quest_ids=[105104],
                    relationship_type="choice-precede",
                )
            ]
            if variant
            else []
        ),
        class_variants=(
            [
                SideStoryVariant(
                    class_key="mage",
                    quest_ids=[105103],
                    alternate_group_id=9000,
                )
            ]
            if variant
            else []
        ),
        ordering_basis="standalone",
        warnings=[],
    )


def assembly_fixture() -> dict:
    return {
        "titleZh": "银色港湾的异动",
        "synopsisFacts": [
            {
                "textZh": "魔法师发现港湾的魔力正在失控。",
                "evidenceIds": ["Q105103:summary:0001"],
            }
        ],
        "scenes": [
            {
                "sceneId": "scene-S105103-001",
                "headingZh": "外景 · 银色港湾 · 黄昏",
                "evidenceIds": ["Q105103:summary:0001"],
                "shots": [
                    {
                        "shotId": "shot-S105103-001",
                        "evidenceIds": [
                            "Q105103:summary:0001",
                            "Q105103:talk:0001",
                        ],
                        "characterProposals": [],
                    }
                ],
            }
        ],
    }


class SideScreenplayTests(unittest.TestCase):
    def test_builds_complete_single_quest_movie_screenplay(self):
        quest = quest_fixture()
        document = build_side_document(
            definition=definition_fixture(),
            quests=[quest],
            summaries={105103: summary_fixture()},
            cutscenes=[],
            assembly=assembly_fixture(),
        )

        self.assertTrue(document["shortSummaryZh"])
        self.assertTrue(document["fullSummaryZh"])
        self.assertEqual([105103], document["questIds"])
        self.assertTrue(document["scenes"][0]["shots"])
        self.assertTrue(
            all(
                "点击" not in block["textZh"]
                and "传送点" not in block["textZh"]
                for scene in document["scenes"]
                for shot in scene["shots"]
                for block in shot["blocks"]
            )
        )

    def test_excludes_menu_instructions_from_side_screenplay_blocks(self):
        quest = quest_fixture()
        quest["evidence"].append(
            {
                "evidenceId": "Q105103:talk:0002",
                "kind": "talk",
                "rawChinese": (
                    "点击可以打开公会菜单。\n"
                    "申请加入适合你的公会吧！"
                ),
            }
        )
        assembly = assembly_fixture()
        assembly["scenes"][0]["shots"][0]["evidenceIds"].append(
            "Q105103:talk:0002"
        )

        document = build_side_document(
            definition=definition_fixture(),
            quests=[quest],
            summaries={105103: summary_fixture()},
            cutscenes=[],
            assembly=assembly,
        )

        block_evidence = {
            evidence_id
            for scene in document["scenes"]
            for shot in scene["shots"]
            for block in shot["blocks"]
            for evidence_id in block["provenance"]["evidenceIds"]
        }
        dispositions = {
            item["evidenceId"]: item["destination"]
            for item in document["dispositions"]
        }
        self.assertNotIn("Q105103:talk:0002", block_evidence)
        self.assertEqual(
            "gameplay-only",
            dispositions["Q105103:talk:0002"],
        )

    def test_side_document_reuses_cinematic_provenance_contract(self):
        quest = quest_fixture()
        document = build_side_document(
            definition=definition_fixture(),
            quests=[quest],
            summaries={105103: summary_fixture()},
            cutscenes=[],
            assembly=assembly_fixture(),
        )
        main_projection = {
            "schemaVersion": 2,
            "storyline": {
                "storylineId": "S105103",
                "groupIds": [],
                "slug": "S105103",
                "displayTitle": document["titleZh"],
            },
            "titleZh": document["titleZh"],
            "synopsisZh": document["fullSummaryZh"],
            "synopsisProvenance": document["fullSummaryProvenance"],
            "questIds": document["questIds"],
            "cutsceneIds": document["cutsceneIds"],
            "scenes": document["scenes"],
            "dispositions": document["dispositions"],
            "metrics": document["metrics"],
        }

        self.assertEqual(
            [],
            validate_main_document(
                main_projection,
                evidence_index=index_main_evidence(
                    normalize_side_quests([quest]),
                    [],
                ),
            ),
        )

    def test_class_variant_is_preserved_in_availability_and_definition(self):
        document = build_side_document(
            definition=definition_fixture(variant=True),
            quests=[quest_fixture()],
            summaries={105103: summary_fixture()},
            cutscenes=[],
            assembly=assembly_fixture(),
        )

        self.assertEqual(["mage"], document["availability"]["classKeys"])
        self.assertEqual(
            "choice",
            document["sideStory"]["branches"][0]["kind"],
        )
        self.assertEqual(
            "mage",
            document["sideStory"]["classVariants"][0]["classKey"],
        )

    def test_side_screenplay_prompt_preserves_branch_boundary(self):
        prompt = build_side_screenplay_prompt(
            definition_fixture(variant=True),
            [quest_fixture()],
            {105103: summary_fixture()},
            [],
        )

        self.assertIn(SIDE_SCREENPLAY_PROMPT_VERSION, prompt)
        self.assertIn("不得把互斥分支压平成默认路径", prompt)
        self.assertIn("S105103", prompt)


if __name__ == "__main__":
    unittest.main()
