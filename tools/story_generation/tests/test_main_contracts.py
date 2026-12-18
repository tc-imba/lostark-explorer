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
        "type": "action",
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


def append_second_scene(
    document: dict,
    *,
    transition: dict | None,
    block_type: str = "action",
) -> None:
    scene = {
        "sceneId": "scene-1-002",
        "sequence": 2,
        "headingZh": "内景 · 莱恩哈特大殿堂 · 夜",
        "questIds": [202001],
        "cutsceneIds": ["C1000104"],
        "shots": [
            {
                "shotId": "shot-1-002",
                "sequence": 1,
                "characterAssessment": "identified",
                "characters": [character_fixture()],
                "blocks": [
                    {
                        "blockId": "block-1-002",
                        "type": block_type,
                        "textZh": "两人进入大殿堂。",
                        "provenance": {
                            "mode": "adapted",
                            "evidenceIds": ["Q202001:dialogue:0001"],
                            "adaptation": {
                                "kinds": ["connective-prose"],
                                "noteZh": "根据前后地点关系补足克制转场。",
                            },
                        },
                    }
                ],
                "provenance": {
                    "questEvidenceIds": ["Q202001:dialogue:0001"],
                    "cutsceneEvidenceIds": [],
                },
            }
        ],
    }
    if transition is not None:
        scene["transition"] = transition
    document["scenes"].append(scene)
    document["metrics"]["sceneCount"] = 2
    document["metrics"]["shotCount"] = 2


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

    def test_accepts_valid_source_chronology_conflict_disposition(self):
        document = main_document_fixture()
        conflict_id = "Q202001:summary:9999"
        document["dispositions"].append(
            {
                "evidenceId": conflict_id,
                "destination": "reference-only",
                "shotIds": [],
                "reasonZh": "来源时序与更强证据冲突。",
                "chronologyStatus": "source-chronology-conflict",
            }
        )
        document["metrics"]["narrativeEvidenceCount"] = 3
        document["metrics"]["disposedEvidenceCount"] = 3
        source_index = evidence_index_fixture()
        source_index[conflict_id] = {
            "sourceType": "quest",
            "questId": 202001,
        }

        errors = validate_main_document(
            document,
            evidence_index=source_index,
        )

        self.assertEqual([], errors)

    def test_rejects_unknown_or_misapplied_chronology_status(self):
        unknown = main_document_fixture()
        unknown["dispositions"][0]["chronologyStatus"] = "chronology-maybe"
        misapplied = main_document_fixture()
        misapplied["dispositions"][0][
            "chronologyStatus"
        ] = "source-chronology-conflict"

        unknown_errors = validate_main_document(
            unknown,
            evidence_index=evidence_index_fixture(),
        )
        misapplied_errors = validate_main_document(
            misapplied,
            evidence_index=evidence_index_fixture(),
        )

        self.assertTrue(
            any("chronologyStatus is invalid" in error for error in unknown_errors),
            unknown_errors,
        )
        self.assertTrue(
            any(
                "source-chronology-conflict requires reference-only"
                in error
                for error in misapplied_errors
            ),
            misapplied_errors,
        )

    def test_rejects_visible_screenplay_redirect_dispositions(self):
        for chapter_id in ("0", "10"):
            with self.subTest(chapter_id=chapter_id):
                document = main_document_fixture()
                document["dispositions"][0]["chronologyStatus"] = (
                    f"redirected-to-chapter-{chapter_id}"
                )

                errors = validate_main_document(
                    document,
                    evidence_index=evidence_index_fixture(),
                )

                self.assertTrue(
                    any(
                        "redirected-to-chapter" in error
                        and "reference-only" in error
                        for error in errors
                    ),
                    errors,
                )

    def test_rejects_redirect_to_unknown_destination_chapter(self):
        document = main_document_fixture()
        document["dispositions"][0]["chronologyStatus"] = (
            "redirected-to-chapter-999"
        )

        errors = validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )

        self.assertTrue(
            any("chronologyStatus is invalid" in error for error in errors),
            errors,
        )

    def test_requires_transition_for_every_scene_after_the_first(self):
        document = main_document_fixture()
        append_second_scene(document, transition=None)

        errors = validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )

        self.assertTrue(any("transition" in error for error in errors))

    def test_discontinuous_transition_requires_visible_discontinuity_block(self):
        document = main_document_fixture()
        append_second_scene(
            document,
            transition={
                "status": "discontinuous",
                "textZh": "现有来源无法说明两地之间发生了什么。",
                "evidenceIds": ["Q202001:dialogue:0001"],
                "reasons": ["no-supported-order"],
            },
        )

        errors = validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )

        self.assertTrue(any("discontinuity block" in error for error in errors))

    def test_rejects_missing_empty_unknown_and_weak_only_continuous_reasons(
        self,
    ):
        invalid_transitions = {
            "missing": {
                "status": "continuous",
                "textZh": "两场直接相连。",
                "evidenceIds": ["Q202001:dialogue:0001"],
            },
            "empty": {
                "status": "continuous",
                "textZh": "两场直接相连。",
                "evidenceIds": ["Q202001:dialogue:0001"],
                "reasons": [],
            },
            "unknown": {
                "status": "continuous",
                "textZh": "两场直接相连。",
                "evidenceIds": ["Q202001:dialogue:0001"],
                "reasons": ["same-place"],
            },
            "weak-only": {
                "status": "continuous",
                "textZh": "两场位于同一区域。",
                "evidenceIds": ["Q202001:dialogue:0001"],
                "reasons": ["shared-zone"],
            },
        }
        for case, transition in invalid_transitions.items():
            with self.subTest(case=case):
                document = main_document_fixture()
                append_second_scene(document, transition=transition)

                errors = validate_main_document(
                    document,
                    evidence_index=evidence_index_fixture(),
                )

                self.assertTrue(
                    any(
                        "reasons" in error
                        or "strong continuity reason" in error
                        for error in errors
                    ),
                    errors,
                )

    def test_continuous_transition_requires_nonempty_evidence(self):
        document = main_document_fixture()
        append_second_scene(
            document,
            transition={
                "status": "continuous",
                "textZh": "任务阶段直接延续。",
                "evidenceIds": [],
                "reasons": ["quest-stage-order"],
            },
        )

        errors = validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )

        self.assertTrue(
            any("continuous transition requires evidence" in error for error in errors),
            errors,
        )

    def test_rejects_transition_evidence_outside_adjacent_scenes(self):
        document = main_document_fixture()
        source_index = evidence_index_fixture()
        for ordinal in (2, 3):
            evidence_id = f"Q202001:summary:{ordinal:04d}"
            source_index[evidence_id] = {
                "sourceType": "quest",
                "questId": 202001,
            }
            document["dispositions"].append(
                {
                    "evidenceId": evidence_id,
                    "destination": "screenplay",
                    "shotIds": [f"shot-1-00{ordinal}"],
                    "reasonZh": "用于相邻场景。",
                }
            )
            document["scenes"].append(
                {
                    "sceneId": f"scene-1-00{ordinal}",
                    "sequence": ordinal,
                    "headingZh": f"外景 · 地点{ordinal} · 日",
                    "questIds": [202001],
                    "cutsceneIds": [],
                    "transition": {
                        "status": "continuous",
                        "textZh": "任务阶段直接延续。",
                        "evidenceIds": (
                            [
                                "Q202001:dialogue:0001",
                                "Q202001:summary:0002",
                            ]
                            if ordinal == 2
                            else ["Q202001:dialogue:0001"]
                        ),
                        "reasons": ["quest-stage-order"],
                    },
                    "shots": [
                        {
                            "shotId": f"shot-1-00{ordinal}",
                            "sequence": 1,
                            "characterAssessment": "none-visible",
                            "characters": [],
                            "blocks": [
                                {
                                    "blockId": f"block-1-00{ordinal}",
                                    "type": "action",
                                    "textZh": f"众人抵达地点{ordinal}。",
                                    "provenance": {
                                        "mode": "verbatim",
                                        "evidenceIds": [evidence_id],
                                    },
                                }
                            ],
                            "provenance": {
                                "questEvidenceIds": [evidence_id],
                                "cutsceneEvidenceIds": [],
                            },
                        }
                    ],
                }
            )
        document["metrics"]["sceneCount"] = 3
        document["metrics"]["shotCount"] = 3
        document["metrics"]["narrativeEvidenceCount"] = 4
        document["metrics"]["disposedEvidenceCount"] = 4

        errors = validate_main_document(
            document,
            evidence_index=source_index,
        )

        self.assertTrue(
            any("adjacent scenes" in error for error in errors),
            errors,
        )

    def test_rejects_dialogue_only_scene_without_action(self):
        document = main_document_fixture()
        document["scenes"][0]["shots"][0]["blocks"][0]["type"] = "dialogue"

        errors = validate_main_document(
            document,
            evidence_index=evidence_index_fixture(),
        )

        self.assertTrue(any("action" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
