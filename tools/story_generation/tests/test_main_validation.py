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
                                    "type": "fact",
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


class MainValidationTests(unittest.TestCase):
    def test_aggregate_requires_22_storylines_and_631_quests(self):
        documents, corpus = aggregate_fixture()

        report = validate_all_main(documents=documents, corpus=corpus)

        self.assertEqual("631 / 631", report["coverage"]["mainQuests"])
        self.assertEqual("22 / 22", report["coverage"]["mainStorylines"])
        self.assertTrue(report["candidateContentPassed"])
        self.assertEqual([], report["issues"])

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


if __name__ == "__main__":
    unittest.main()
