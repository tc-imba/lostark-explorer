"""Tests for cinematic main screenplay schema-v2 validation."""

from __future__ import annotations

import copy
import unittest

from tools.story_generation.main_contracts import validate_main_document


def character_fixture(
    display_name: str = "艾伦",
    *,
    status: str = "known",
    confidence: float = 1.0,
) -> dict:
    return {
        "characterId": "CHR00010091",
        "displayName": display_name,
        "status": status,
        "confidence": confidence,
        "evidenceIds": [
            "Q202001:dialogue:0001",
            "C1000104:dialogue:0001",
        ],
        "rationaleZh": "任务对白和过场演员信号一致。",
    }


def block_fixture() -> dict:
    return {
        "blockId": "block-1-001",
        "type": "dialogue",
        "textZh": "石板上记载着方舟的线索。",
        "provenance": {
            "mode": "verbatim",
            "evidenceIds": ["C1000104:dialogue:0001"],
        },
    }


def shot_fixture() -> dict:
    return {
        "shotId": "shot-1-001",
        "sequence": 1,
        "characterAssessment": "identified",
        "characters": [character_fixture()],
        "blocks": [block_fixture()],
        "provenance": {
            "questEvidenceIds": ["Q202001:dialogue:0001"],
            "cutsceneEvidenceIds": ["C1000104:dialogue:0001"],
        },
    }


def evidence_index_fixture() -> dict[str, dict]:
    return {
        "Q202001:dialogue:0001": {
            "sourceType": "quest",
            "questId": 202001,
        },
        "C1000104:dialogue:0001": {
            "sourceType": "cutscene",
            "cutsceneId": "C1000104",
            "questId": 202001,
        },
    }


def main_document_fixture() -> dict:
    return {
        "schemaVersion": 2,
        "storyline": {
            "storylineId": "1",
            "groupIds": [1],
            "slug": "1",
            "displayTitle": "钥之石板与边境灾祸",
        },
        "titleZh": "钥之石板与边境灾祸",
        "synopsisZh": "艾伦与主角循着石板寻找方舟线索。",
        "synopsisProvenance": [
            {
                "textZh": "艾伦与主角循着石板寻找方舟线索。",
                "evidenceIds": ["Q202001:dialogue:0001"],
            }
        ],
        "questIds": [202001],
        "cutsceneIds": ["C1000104"],
        "scenes": [
            {
                "sceneId": "scene-1-001",
                "sequence": 1,
                "headingZh": "外景 · 莱恩哈特 · 黄昏",
                "questIds": [202001],
                "cutsceneIds": ["C1000104"],
                "shots": [shot_fixture()],
            }
        ],
        "dispositions": [
            {
                "evidenceId": "Q202001:dialogue:0001",
                "destination": "screenplay",
                "shotIds": ["shot-1-001"],
                "reasonZh": "任务对白用于建立石板目标。",
            },
            {
                "evidenceId": "C1000104:dialogue:0001",
                "destination": "screenplay",
                "shotIds": ["shot-1-001"],
                "reasonZh": "过场对白按原顺序保留。",
            },
        ],
        "metrics": {
            "questCount": 1,
            "cutsceneCount": 1,
            "sceneCount": 1,
            "shotCount": 1,
            "narrativeEvidenceCount": 2,
            "disposedEvidenceCount": 2,
        },
    }


class MainContractTests(unittest.TestCase):
    def test_accepts_valid_cinematic_document(self):
        self.assertEqual(
            [],
            validate_main_document(
                main_document_fixture(),
                evidence_index=evidence_index_fixture(),
            ),
        )

    def test_rejects_empty_shot_provenance_union(self):
        document = main_document_fixture()
        provenance = document["scenes"][0]["shots"][0]["provenance"]
        provenance["questEvidenceIds"] = []
        provenance["cutsceneEvidenceIds"] = []
        errors = validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )
        self.assertTrue(any("non-empty provenance" in error for error in errors))

    def test_rejects_low_confidence_inferred_character(self):
        document = main_document_fixture()
        document["scenes"][0]["shots"][0]["characters"] = [
            character_fixture(status="inferred", confidence=0.74)
        ]
        errors = validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )
        self.assertTrue(any("0.75" in error for error in errors))

    def test_rejects_none_visible_with_characters_and_old_cn_name(self):
        none_visible = main_document_fixture()
        none_visible["scenes"][0]["shots"][0][
            "characterAssessment"
        ] = "none-visible"
        old_name = copy.deepcopy(main_document_fixture())
        old_name["scenes"][0]["shots"][0]["characters"][0][
            "displayName"
        ] = "阿曼"
        none_errors = validate_main_document(
            none_visible,
            evidence_index=evidence_index_fixture(),
        )
        name_errors = validate_main_document(
            old_name,
            evidence_index=evidence_index_fixture(),
        )
        self.assertTrue(any("none-visible" in error for error in none_errors))
        self.assertTrue(any("阿曼" in error for error in name_errors))

    def test_requires_exact_disposition_coverage_and_valid_source_membership(self):
        missing = main_document_fixture()
        missing["dispositions"] = missing["dispositions"][:1]
        foreign = copy.deepcopy(main_document_fixture())
        foreign["scenes"][0]["shots"][0]["provenance"][
            "questEvidenceIds"
        ] = ["Q999999:dialogue:0001"]
        missing_errors = validate_main_document(
            missing,
            evidence_index=evidence_index_fixture(),
        )
        foreign_errors = validate_main_document(
            foreign,
            evidence_index=evidence_index_fixture(),
        )
        self.assertTrue(
            any("disposition coverage" in error for error in missing_errors)
        )
        self.assertTrue(any("unknown evidence" in error for error in foreign_errors))


if __name__ == "__main__":
    unittest.main()
