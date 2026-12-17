"""Tests for evidence-bound cinematic main assembly prompts."""

from __future__ import annotations

import copy
import unittest

from tools.story_generation.main_prompts import (
    MAIN_POLICY_VERSION,
    MAIN_PROMPT_VERSION,
    build_main_prompt,
    validate_main_assembly,
)


def source_fixture() -> dict:
    evidence = {
        "Q202001:summary:0001": {
            "evidenceId": "Q202001:summary:0001",
            "sourceType": "quest",
            "questId": 202001,
            "kind": "summary",
            "textZh": "艾伦与主角循着石板寻找方舟线索。",
        },
        "Q202001:dialogue:0001": {
            "evidenceId": "Q202001:dialogue:0001",
            "sourceType": "quest",
            "questId": 202001,
            "kind": "dialogue",
            "textZh": "我们一起确认石板上的文字。",
        },
        "C1000104:dialogue:0001": {
            "evidenceId": "C1000104:dialogue:0001",
            "sourceType": "cutscene",
            "cutsceneId": "C1000104",
            "questId": 202001,
            "kind": "dialogue",
            "textZh": "石板上记载着方舟的线索。",
            "sequence": 1,
        },
        "C1000104:dialogue:0002": {
            "evidenceId": "C1000104:dialogue:0002",
            "sourceType": "cutscene",
            "cutsceneId": "C1000104",
            "questId": 202001,
            "kind": "dialogue",
            "textZh": "我们必须赶往边境。",
            "sequence": 2,
        },
    }
    return {
        "sourceDigest": "sha256:source-fixture",
        "evidenceIndex": evidence,
        "narrativeEvidenceIds": list(evidence),
        "cutsceneDialogueOrder": {
            "C1000104": [
                "C1000104:dialogue:0001",
                "C1000104:dialogue:0002",
            ]
        },
    }


def assembly_fixture() -> dict:
    return {
        "titleZh": "钥之石板与边境灾祸",
        "synopsisFacts": [
            {
                "textZh": "艾伦与主角循着石板寻找方舟线索。",
                "evidenceIds": ["Q202001:summary:0001"],
            }
        ],
        "scenes": [
            {
                "sceneId": "scene-1-001",
                "headingZh": "外景 · 莱恩哈特 · 黄昏",
                "evidenceIds": ["Q202001:summary:0001"],
                "shots": [
                    {
                        "shotId": "shot-1-001",
                        "evidenceIds": [
                            "Q202001:dialogue:0001",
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
                                "rationaleZh": "两种独立信号一致。",
                            }
                        ],
                        "adaptation": {
                            "kinds": ["compression"],
                            "noteZh": "压缩普通任务对白，保留过场原文。",
                        },
                    }
                ],
            }
        ],
        "metadataAudit": {
            "sourceDigest": "sha256:source-fixture",
            "promptVersion": MAIN_PROMPT_VERSION,
            "policyVersion": MAIN_POLICY_VERSION,
        },
    }


class MainPromptTests(unittest.TestCase):
    def test_prompt_contains_exact_policy_source_and_output_boundary(self):
        prompt = build_main_prompt(
            storyline={"storylineId": "1", "questIds": [202001]},
            quests=[{"questId": 202001}],
            cutscenes=[{"cutsceneId": "C1000104"}],
            source=source_fixture(),
        )

        self.assertIn(MAIN_PROMPT_VERSION, prompt)
        self.assertIn(MAIN_POLICY_VERSION, prompt)
        self.assertIn("sha256:source-fixture", prompt)
        self.assertIn("不得改写或重排过场对白", prompt)
        self.assertIn("只返回场景与镜头装配计划", prompt)

    def test_accepts_evidence_bound_assembly(self):
        self.assertEqual(
            [],
            validate_main_assembly(
                assembly_fixture(),
                source_fixture(),
            ),
        )

    def test_rejects_reordered_cutscene_dialogue(self):
        response = assembly_fixture()
        response["scenes"][0]["shots"][0]["evidenceIds"] = [
            "Q202001:dialogue:0001",
            "C1000104:dialogue:0002",
            "C1000104:dialogue:0001",
        ]

        errors = validate_main_assembly(response, source_fixture())

        self.assertTrue(any("cutscene dialogue order" in error for error in errors))

    def test_rejects_uncited_fact_and_invented_evidence(self):
        uncited = assembly_fixture()
        uncited["synopsisFacts"][0]["evidenceIds"] = []
        invented = copy.deepcopy(assembly_fixture())
        invented["scenes"][0]["shots"][0]["evidenceIds"].append(
            "Q999999:dialogue:0001"
        )

        uncited_errors = validate_main_assembly(uncited, source_fixture())
        invented_errors = validate_main_assembly(invented, source_fixture())

        self.assertTrue(any("synopsis fact" in error for error in uncited_errors))
        self.assertTrue(any("invented evidence" in error for error in invented_errors))

    def test_rejects_inferred_character_with_only_one_signal(self):
        response = assembly_fixture()
        proposal = response["scenes"][0]["shots"][0]["characterProposals"][0]
        proposal["signalKinds"] = ["sound-token"]
        proposal["evidenceIds"] = ["Q202001:dialogue:0001"]

        errors = validate_main_assembly(response, source_fixture())

        self.assertTrue(any("two independent signals" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
