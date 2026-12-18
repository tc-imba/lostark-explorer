"""Tests for per-story and aggregate cinematic main audits."""

from __future__ import annotations

import copy
import unittest

from tools.story_generation.corpus import storyline_sort_key
from tools.story_generation.main_validation import (
    validate_all_main,
    validate_main_story,
)
from tools.story_generation.tests.test_main_contracts import (
    append_second_scene,
    evidence_index_fixture,
    main_document_fixture,
)


def aggregate_fixture() -> tuple[list[dict], dict]:
    storyline_ids = sorted(
        [str(value) for value in range(1, 21)] + ["4+19", "19+20"],
        key=storyline_sort_key,
    )
    quest_ids = list(range(1, 632))
    chunks: list[list[int]] = []
    cursor = 0
    for index in range(len(storyline_ids)):
        remaining_groups = len(storyline_ids) - index
        size = (len(quest_ids) - cursor + remaining_groups - 1) // remaining_groups
        chunks.append(quest_ids[cursor : cursor + size])
        cursor += size

    documents: list[dict] = []
    source_indexes: dict[str, dict[str, dict]] = {}
    storylines: list[dict] = []
    for storyline_id, members in zip(storyline_ids, chunks):
        evidence_id = f"Q{members[0]}:summary:0001"
        shot_id = f"shot-{storyline_id.replace('+', '-')}-001"
        document = {
            "schemaVersion": 2,
            "storyline": {
                "storylineId": storyline_id,
                "groupIds": [int(part) for part in storyline_id.split("+")],
                "slug": storyline_id.replace("+", "-"),
                "displayTitle": f"故事线 {storyline_id}",
            },
            "titleZh": f"故事线 {storyline_id}",
            "synopsisZh": "剧情摘要。",
            "synopsisProvenance": [
                {"textZh": "剧情摘要。", "evidenceIds": [evidence_id]}
            ],
            "questIds": members,
            "cutsceneIds": [],
            "scenes": [
                {
                    "sceneId": f"scene-{storyline_id.replace('+', '-')}-001",
                    "sequence": 1,
                    "headingZh": "外景 · 未知地点 · 日",
                    "questIds": members,
                    "cutsceneIds": [],
                    "shots": [
                        {
                            "shotId": shot_id,
                            "sequence": 1,
                            "characterAssessment": "unknown",
                            "characters": [
                                {
                                    "characterId": "unknown",
                                    "displayName": "未知角色",
                                    "status": "unknown",
                                    "confidence": 0.0,
                                    "evidenceIds": [evidence_id],
                                    "rationaleZh": "来源没有角色身份。",
                                }
                            ],
                            "blocks": [
                                {
                                    "blockId": (
                                        f"block-{storyline_id.replace('+', '-')}-001"
                                    ),
                                    "type": "action",
                                    "textZh": "剧情事实。",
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
            ],
            "dispositions": [
                {
                    "evidenceId": evidence_id,
                    "destination": "screenplay",
                    "shotIds": [shot_id],
                    "reasonZh": "进入剧本。",
                }
            ],
            "metrics": {
                "questCount": len(members),
                "cutsceneCount": 0,
                "sceneCount": 1,
                "shotCount": 1,
                "narrativeEvidenceCount": 1,
                "disposedEvidenceCount": 1,
            },
        }
        documents.append(document)
        source_indexes[storyline_id] = {
            evidence_id: {
                "sourceType": "quest",
                "questId": members[0],
            }
        }
        storylines.append(
            {
                "storylineId": storyline_id,
                "questIds": members,
            }
        )
    return documents, {
        "quests": [{"questId": quest_id} for quest_id in quest_ids],
        "storylines": storylines,
        "sourceIndexes": source_indexes,
    }


def aggregate_fixture_with_prologue() -> tuple[list[dict], dict]:
    documents, corpus = aggregate_fixture()
    for document in documents:
        document["storyline"]["chapterType"] = "main"
    prologue = copy.deepcopy(documents[0])
    prologue["storyline"] = {
        "storylineId": "0",
        "chapterType": "prologue",
        "groupIds": [],
        "slug": "0",
        "displayTitle": "序幕：遗忘之地",
    }
    prologue["titleZh"] = "序幕：遗忘之地"
    corpus["prologues"] = [
        {
            **prologue["storyline"],
            "questIds": list(prologue["questIds"]),
        }
    ]
    first_storyline_id = documents[0]["storyline"]["storylineId"]
    corpus["sourceIndexes"]["0"] = copy.deepcopy(
        corpus["sourceIndexes"][first_storyline_id]
    )
    return [prologue, *documents], corpus


class MainValidationTests(unittest.TestCase):
    def test_legacy_aggregate_without_declared_prologue_remains_valid(self):
        documents, corpus = aggregate_fixture()

        report = validate_all_main(documents=documents, corpus=corpus)

        self.assertTrue(report["candidateContentPassed"])
        self.assertEqual("0 / 0", report["coverage"]["prologueChapters"])

    def test_aggregate_requires_one_prologue_22_storylines_and_631_quests(self):
        documents, corpus = aggregate_fixture_with_prologue()

        report = validate_all_main(documents=documents, corpus=corpus)

        self.assertEqual(
            "1 / 1",
            report["coverage"]["prologueChapters"],
        )
        self.assertEqual("631 / 631", report["coverage"]["mainQuests"])
        self.assertEqual("22 / 22", report["coverage"]["mainStorylines"])
        self.assertEqual(
            "22 / 22",
            report["coverage"]["continuousStorylines"],
        )
        self.assertEqual(0, report["totals"]["unexplainedTransitions"])
        self.assertEqual(0, report["totals"]["weakContinuityTransitions"])
        self.assertEqual(0, report["totals"]["sourceChronologyConflicts"])
        self.assertTrue(report["candidateContentPassed"])
        self.assertEqual([], report["issues"])

    def test_aggregate_rejects_missing_or_invalid_prologue(self):
        documents, corpus = aggregate_fixture_with_prologue()

        missing = validate_all_main(
            documents=documents[1:],
            corpus=corpus,
        )
        invalid_documents = copy.deepcopy(documents)
        invalid_documents[0]["scenes"][0]["shots"][0]["provenance"][
            "questEvidenceIds"
        ] = []
        invalid = validate_all_main(
            documents=invalid_documents,
            corpus=corpus,
        )

        self.assertEqual(
            "0 / 1",
            missing["coverage"]["prologueChapters"],
        )
        self.assertFalse(missing["candidateContentPassed"])
        self.assertIn(
            "main-chapter-count",
            {issue["code"] for issue in missing["issues"]},
        )
        self.assertEqual(
            "1 / 1",
            invalid["coverage"]["prologueChapters"],
        )
        self.assertFalse(invalid["candidateContentPassed"])
        self.assertIn(
            "main-contract",
            {issue["code"] for issue in invalid["issues"]},
        )

    def test_declared_prologue_must_be_exactly_id_zero_and_typed_prologue(self):
        documents, corpus = aggregate_fixture_with_prologue()

        missing_declaration = copy.deepcopy(corpus)
        missing_declaration["prologues"] = []
        duplicate_declaration = copy.deepcopy(corpus)
        duplicate_declaration["prologues"].append(
            copy.deepcopy(duplicate_declaration["prologues"][0])
        )
        wrong_definition_id = copy.deepcopy(corpus)
        wrong_definition_id["prologues"][0]["storylineId"] = "00"
        missing_definition_id = copy.deepcopy(corpus)
        missing_definition_id["prologues"][0].pop("storylineId")
        wrong_definition_type = copy.deepcopy(corpus)
        wrong_definition_type["prologues"][0]["chapterType"] = "main"
        wrong_document_type = copy.deepcopy(documents)
        wrong_document_type[0]["storyline"]["chapterType"] = "main"

        reports = [
            validate_all_main(
                documents=documents[1:],
                corpus=missing_declaration,
            ),
            validate_all_main(
                documents=[copy.deepcopy(documents[0]), *documents],
                corpus=duplicate_declaration,
            ),
            validate_all_main(
                documents=documents,
                corpus=wrong_definition_id,
            ),
            validate_all_main(
                documents=documents,
                corpus=missing_definition_id,
            ),
            validate_all_main(
                documents=documents,
                corpus=wrong_definition_type,
            ),
            validate_all_main(
                documents=wrong_document_type,
                corpus=corpus,
            ),
        ]

        for report in reports:
            self.assertFalse(report["candidateContentPassed"])
            self.assertIn(
                "main-prologue-declaration",
                {issue["code"] for issue in report["issues"]},
            )

    def test_declared_canonical_documents_must_be_typed_main(self):
        documents, corpus = aggregate_fixture_with_prologue()
        documents[1]["storyline"]["chapterType"] = "prologue"

        report = validate_all_main(documents=documents, corpus=corpus)

        self.assertFalse(report["candidateContentPassed"])
        self.assertIn(
            "main-chapter-type",
            {issue["code"] for issue in report["issues"]},
        )

    def test_story_audit_rejects_gameplay_unconfirmed_cutscene_and_bad_name(self):
        gameplay = main_document_fixture()
        gameplay["scenes"][0]["shots"][0]["blocks"][0][
            "textZh"
        ] = "保持按住状态，可继续向光标所指方向移动。"
        unconfirmed = copy.deepcopy(main_document_fixture())
        bad_name = copy.deepcopy(main_document_fixture())
        bad_name["scenes"][0]["shots"][0]["characters"][0][
            "displayName"
        ] = "阿曼"
        unconfirmed_source = evidence_index_fixture()
        unconfirmed_source["C1000104:dialogue:0001"][
            "cutsceneStatus"
        ] = "unconfirmed"

        gameplay_report = validate_main_story(
            gameplay,
            evidence_index_fixture(),
        )
        unconfirmed_report = validate_main_story(
            unconfirmed,
            unconfirmed_source,
        )
        name_report = validate_main_story(
            bad_name,
            evidence_index_fixture(),
        )

        self.assertIn(
            "gameplay-in-screenplay",
            {issue["code"] for issue in gameplay_report["issues"]},
        )
        self.assertIn(
            "unconfirmed-cutscene",
            {issue["code"] for issue in unconfirmed_report["issues"]},
        )
        self.assertIn(
            "main-contract",
            {issue["code"] for issue in name_report["issues"]},
        )

    def test_aggregate_counts_source_chronology_conflicts(self):
        documents, corpus = aggregate_fixture()
        document = documents[0]
        storyline_id = document["storyline"]["storylineId"]
        quest_id = document["questIds"][0]
        conflict_id = f"Q{quest_id}:summary:9999"
        document["dispositions"].append(
            {
                "evidenceId": conflict_id,
                "destination": "reference-only",
                "shotIds": [],
                "reasonZh": "来源时序与更强证据冲突。",
                "chronologyStatus": "source-chronology-conflict",
            }
        )
        document["metrics"]["narrativeEvidenceCount"] = 2
        document["metrics"]["disposedEvidenceCount"] = 2
        corpus["sourceIndexes"][storyline_id][conflict_id] = {
            "sourceType": "quest",
            "questId": quest_id,
        }

        report = validate_all_main(documents=documents, corpus=corpus)

        self.assertTrue(report["candidateContentPassed"])
        self.assertEqual(1, report["totals"]["sourceChronologyConflicts"])
        self.assertEqual(0, report["totals"]["weakContinuityTransitions"])

    def test_story_audit_rejects_missing_shot_source(self):
        document = main_document_fixture()
        provenance = document["scenes"][0]["shots"][0]["provenance"]
        provenance["questEvidenceIds"] = []
        provenance["cutsceneEvidenceIds"] = []

        report = validate_main_story(document, evidence_index_fixture())

        self.assertFalse(report["candidateContentPassed"])
        self.assertIn(
            "main-contract",
            {issue["code"] for issue in report["issues"]},
        )

    def test_story_audit_counts_unexplained_transitions(self):
        document = main_document_fixture()
        second_scene = copy.deepcopy(document["scenes"][0])
        second_scene["sceneId"] = "scene-1-002"
        second_scene["sequence"] = 2
        second_scene["shots"][0]["shotId"] = "shot-1-002"
        second_scene["shots"][0]["blocks"][0]["blockId"] = "block-1-002"
        second_scene["transition"] = {
            "status": "discontinuous",
            "textZh": "现有来源无法说明这段转折。",
            "evidenceIds": ["Q202001:dialogue:0001"],
            "reasons": ["no-supported-order"],
        }
        second_scene["shots"][0]["blocks"].insert(
            0,
            {
                "blockId": "block-1-gap",
                "type": "discontinuity",
                "textZh": "【剧情断点：现有来源无法说明这段转折。】",
                "provenance": {
                    "mode": "adapted",
                    "evidenceIds": ["Q202001:dialogue:0001"],
                    "adaptation": {
                        "kinds": ["discontinuity-marker"],
                        "noteZh": "明确标注来源断点。",
                    },
                },
            },
        )
        document["scenes"].append(second_scene)
        document["metrics"]["sceneCount"] = 2
        document["metrics"]["shotCount"] = 2

        report = validate_main_story(document, evidence_index_fixture())

        self.assertEqual(1, report["coverage"]["discontinuousTransitions"])
        self.assertEqual(0, report["coverage"]["unexplainedTransitions"])
        self.assertEqual(0, report["coverage"]["weakContinuityTransitions"])

    def test_story_audit_counts_source_conflicts_without_weak_continuity(self):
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

        report = validate_main_story(document, source_index)

        self.assertTrue(report["candidateContentPassed"])
        self.assertEqual(1, report["coverage"]["sourceChronologyConflicts"])
        self.assertEqual(0, report["coverage"]["weakContinuityTransitions"])

    def test_story_audit_does_not_count_invalid_conflict_disposition(self):
        document = main_document_fixture()
        document["dispositions"][0][
            "chronologyStatus"
        ] = "source-chronology-conflict"

        report = validate_main_story(
            document,
            evidence_index_fixture(),
        )

        self.assertFalse(report["candidateContentPassed"])
        self.assertEqual(0, report["coverage"]["sourceChronologyConflicts"])

    def test_story_audit_does_not_count_unknown_conflict_evidence(self):
        document = main_document_fixture()
        document["dispositions"].append(
            {
                "evidenceId": "Q999999:summary:0001",
                "destination": "reference-only",
                "shotIds": [],
                "reasonZh": "未知来源。",
                "chronologyStatus": "source-chronology-conflict",
            }
        )
        document["metrics"]["disposedEvidenceCount"] = 3

        report = validate_main_story(
            document,
            evidence_index_fixture(),
        )

        self.assertFalse(report["candidateContentPassed"])
        self.assertEqual(0, report["coverage"]["sourceChronologyConflicts"])

    def test_story_audit_rejects_continuous_weak_only_transition(self):
        document = main_document_fixture()
        append_second_scene(
            document,
            transition={
                "status": "continuous",
                "textZh": "两场位于同一区域。",
                "evidenceIds": ["Q202001:dialogue:0001"],
                "reasons": ["shared-zone"],
            },
        )

        report = validate_main_story(document, evidence_index_fixture())

        self.assertFalse(report["candidateContentPassed"])
        self.assertEqual(1, report["coverage"]["weakContinuityTransitions"])


if __name__ == "__main__":
    unittest.main()
