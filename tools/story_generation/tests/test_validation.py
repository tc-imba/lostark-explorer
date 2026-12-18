import copy
import unittest

from tools.story_generation.screenplay import (
    build_storyline_document,
    reconcile_storyline_document,
)
from tools.story_generation.validation import (
    build_full_audit,
    validate_release_attestation,
    validate_storyline,
)


def quest(quest_id=1, groups=None):
    groups = groups or [1]
    return {
        "questId": quest_id,
        "title": f"任务 {quest_id}",
        "inferredMainStory": True,
        "fullArcCombination": groups,
        "referencedQuestIds": [],
        "evidence": [
            {
                "evidenceId": f"Q{quest_id}:summary:0001",
                "questId": quest_id,
                "localizationKey": f"que.{quest_id}.summary",
                "kind": "summary",
                "rawChinese": "村庄受到威胁。",
                "normalizedChinese": "村庄受到威胁。",
                "explicitlyReferenced": True,
                "sourceOrder": 0,
            },
            {
                "evidenceId": f"Q{quest_id}:dialogue:0001",
                "questId": quest_id,
                "localizationKey": f"que.{quest_id}.talk_01",
                "kind": "dialogue",
                "rawChinese": "快去村庄。",
                "normalizedChinese": "快去村庄。",
                "explicitlyReferenced": True,
                "sourceOrder": 1,
            },
        ],
    }


def storyline():
    return {
        "storylineId": "1",
        "groupIds": [1],
        "slug": "1",
        "questIds": [1],
        "orderBasis": "dependency",
        "orderNotes": [],
    }


def metadata():
    return {
        "titleZh": "第一故事线",
        "synopsisFacts": [
            {
                "textZh": "村庄受到威胁",
                "evidenceIds": ["Q1:summary:0001"],
                "questIds": [1],
            }
        ],
        "sceneHeadings": {"1": "外景 · 村庄 · 日"},
        "orderingNotes": [],
        "characterProposals": [
            {
                "displayName": "守卫（推断）",
                "status": "inferred",
                "confidence": 0.8,
                "evidenceIds": ["Q1:dialogue:0001"],
                "rationaleZh": "音频标识与相邻文本支持该归属。",
            }
        ],
        "metadataAudit": {
            "sourceDigest": "source-digest",
            "policyVersion": "adaptation-policy-v2",
            "checks": {
                "synopsisFacts": True,
                "characterProposals": True,
                "adaptationPolicy": True,
            },
            "findings": [],
        },
    }


def passing_fixture():
    source_quest = quest()
    definition = storyline()
    document = build_storyline_document(
        definition,
        {1: source_quest},
        metadata=metadata(),
    )
    return document, {1: source_quest["evidence"]}, definition, {1: source_quest}


class ValidationTests(unittest.TestCase):
    def assert_has_code(self, document, evidence, definition, code):
        result = validate_storyline(
            document,
            evidence,
            expected_storyline=definition,
        )
        self.assertIn(code, {issue["code"] for issue in result["issues"]})
        self.assertFalse(result["candidateContentPassed"])

    def test_rejects_schema_storyline_and_scene_contract_mismatches(self):
        document, evidence, definition, _ = passing_fixture()
        document["schemaVersion"] = 99
        document["storyline"]["groupIds"] = [9]
        document["storyline"]["slug"] = "wrong"
        document["scenes"][0]["storylineId"] = "wrong"
        document["scenes"][0]["questIds"] = [99]
        self.assert_has_code(
            document, evidence, definition, "INVALID_SCHEMA_VERSION"
        )
        self.assert_has_code(
            document, evidence, definition, "INVALID_STORYLINE_DEFINITION"
        )
        self.assert_has_code(
            document, evidence, definition, "INVALID_SCENE_MEMBERSHIP"
        )

    def test_rejects_duplicate_scene_ids_and_missing_scene_coverage(self):
        document, evidence, definition, _ = passing_fixture()
        duplicate = copy.deepcopy(document["scenes"][0])
        duplicate["sequence"] = 2
        duplicate["questIds"] = []
        document["scenes"].append(duplicate)
        document["scenes"][0]["questIds"] = []
        self.assert_has_code(document, evidence, definition, "DUPLICATE_SCENE_ID")
        self.assert_has_code(document, evidence, definition, "QUEST_WITHOUT_SCENE")

    def test_rejects_dialogue_without_character_and_invalid_character_proposal(self):
        document, evidence, definition, _ = passing_fixture()
        dialogue = next(
            block
            for block in document["scenes"][0]["blocks"]
            if block["type"] == "dialogue"
        )
        dialogue.pop("character")
        self.assert_has_code(
            document, evidence, definition, "MISSING_DIALOGUE_CHARACTER"
        )

    def test_rejects_synopsis_without_sentence_citations_or_exact_provenance(self):
        document, evidence, definition, _ = passing_fixture()
        document["synopsisZh"] = "村庄受到威胁。主角出发。"
        document["synopsisProvenance"][0]["evidenceIds"] = [
            "Q1:dialogue:9999"
        ]
        self.assert_has_code(
            document, evidence, definition, "INVALID_SYNOPSIS_PROVENANCE"
        )

    def test_rejects_extra_cited_synopsis_sentence_without_provenance(self):
        document, evidence, definition, _ = passing_fixture()
        document["synopsisZh"] += " 杜撰事实 [Q1]。"
        self.assert_has_code(
            document, evidence, definition, "INVALID_SYNOPSIS_PROVENANCE"
        )

    def test_rejects_non_exact_block_quest_and_evidence_membership(self):
        document, evidence, definition, _ = passing_fixture()
        block = document["scenes"][0]["blocks"][0]
        block["provenance"]["questIds"] = [1, 99]
        self.assert_has_code(
            document, evidence, definition, "INVALID_EVIDENCE_MEMBERSHIP"
        )

    def test_rejects_metrics_that_do_not_match_real_coverage(self):
        document, evidence, definition, _ = passing_fixture()
        document["metrics"]["disposedEvidenceItems"] = 0
        document["metrics"]["characterCounts"]["inferred"] = 0
        self.assert_has_code(document, evidence, definition, "INVALID_METRICS")

    def test_accepts_frontend_compatible_storyline_with_applied_character_proposal(self):
        document, evidence, definition, _ = passing_fixture()
        result = validate_storyline(
            document,
            evidence,
            expected_storyline=definition,
        )
        self.assertEqual([], result["issues"])
        dialogue = next(
            block
            for block in document["scenes"][0]["blocks"]
            if block["type"] == "dialogue"
        )
        self.assertEqual("守卫（推断）", dialogue["character"]["displayName"])
        self.assertEqual("inferred", dialogue["character"]["status"])
        self.assertEqual(
            {"inferred-character": 1},
            document["metrics"]["adaptationCounts"],
        )
        self.assertEqual(
            {"known": 0, "inferred": 1, "unknown": 0},
            document["metrics"]["characterCounts"],
        )

    def test_character_proposal_may_cite_multiple_storyline_dialogue_rows(self):
        source_quest = quest()
        source_quest["evidence"].append(
            {
                "evidenceId": "Q1:dialogue:0002",
                "questId": 1,
                "localizationKey": "que.1.talk_02",
                "kind": "dialogue",
                "rawChinese": "我会守住这里。",
                "normalizedChinese": "我会守住这里。",
                "explicitlyReferenced": True,
                "sourceOrder": 2,
            }
        )
        proposal_metadata = metadata()
        proposal_metadata["characterProposals"][0]["evidenceIds"] = [
            "Q1:dialogue:0001",
            "Q1:dialogue:0002",
        ]
        definition = storyline()
        document = build_storyline_document(
            definition,
            {1: source_quest},
            metadata=proposal_metadata,
        )
        result = validate_storyline(
            document,
            {1: source_quest["evidence"]},
            expected_storyline=definition,
        )
        self.assertEqual([], result["issues"])
        dialogue_blocks = [
            block
            for block in document["scenes"][0]["blocks"]
            if block["type"] == "dialogue"
        ]
        self.assertEqual(2, len(dialogue_blocks))
        self.assertTrue(
            all(
                block["character"]["evidenceIds"]
                == ["Q1:dialogue:0001", "Q1:dialogue:0002"]
                for block in dialogue_blocks
            )
        )

    def test_multi_sentence_synopsis_fact_splits_into_cited_provenance_records(self):
        source_quest = quest()
        definition = storyline()
        synopsis_metadata = metadata()
        synopsis_metadata["synopsisFacts"][0]["textZh"] = (
            "村庄受到威胁。守卫请求立即支援！"
        )
        document = build_storyline_document(
            definition,
            {1: source_quest},
            metadata=synopsis_metadata,
        )
        self.assertEqual(
            "村庄受到威胁 [Q1]。 守卫请求立即支援 [Q1]！",
            document["synopsisZh"],
        )
        self.assertEqual(
            [
                {
                    "textZh": "村庄受到威胁",
                    "evidenceIds": ["Q1:summary:0001"],
                    "questIds": [1],
                },
                {
                    "textZh": "守卫请求立即支援",
                    "evidenceIds": ["Q1:summary:0001"],
                    "questIds": [1],
                },
            ],
            document["synopsisProvenance"],
        )
        result = validate_storyline(
            document,
            {1: source_quest["evidence"]},
            expected_storyline=definition,
        )
        self.assertEqual([], result["issues"])

    def test_targeted_reconciliation_restores_scene_disposition_citation_and_character(self):
        document, evidence, definition, quest_index = passing_fixture()
        original_evidence_ids = {
            item["evidenceId"] for item in quest_index[1]["evidence"]
        }
        dialogue = next(
            block
            for block in document["scenes"][0]["blocks"]
            if block["type"] == "dialogue"
        )
        dialogue["provenance"]["evidenceIds"] = []
        dialogue["character"]["displayName"] = "无依据名称"
        document["dispositions"] = []
        document["scenes"][0]["questIds"] = []
        issues = validate_storyline(
            document, evidence, expected_storyline=definition
        )["issues"]

        repaired = reconcile_storyline_document(
            document,
            definition,
            quest_index,
            metadata(),
            issues,
        )
        result = validate_storyline(
            repaired,
            evidence,
            expected_storyline=definition,
        )
        self.assertEqual([], result["issues"])
        self.assertEqual(
            original_evidence_ids,
            {item["evidenceId"] for item in quest_index[1]["evidence"]},
        )
        self.assertEqual(len(original_evidence_ids), len(repaired["dispositions"]))


def full_audit_fixture():
    quests = [
        {
            "questId": quest_id,
            "classification": "main" if quest_id <= 631 else "non-main",
        }
        for quest_id in range(1, 4007)
    ]
    source = {
        "schemaVersion": 2,
        "sourceDigest": "sha256:full-source",
        "counts": {
            "quests": 4006,
            "main": 631,
            "nonMain": 3375,
            "cutscenes": 1459,
            "characters": 100,
        },
        "quests": quests,
    }
    main_audit = {
        "coverage": {
            "prologueChapters": "1 / 1",
            "mainQuests": "631 / 631",
            "mainStorylines": "22 / 22",
        },
        "issues": [],
        "candidateContentPassed": True,
    }
    side_audit = {
        "coverage": {
            "classifiedNonMainQuests": "3375 / 3375",
            "summarizedNarrativeQuests": "3325 / 3325",
            "assignedNarrativeQuests": "3325 / 3325",
            "sideStories": 1905,
            "sideScreenplays": "1905 / 1905",
        },
        "categoryCounts": {"narrative-world": 3172},
        "matchLevelCounts": {
            "confirmed": 602,
            "high": 23592,
            "thematic": 9525,
        },
        "issues": [],
        "candidateContentPassed": True,
    }
    cutscene_audit = {
        "coverage": {
            "confirmedCutscenes": "1459 / 1459",
            "disposedCutscenes": "1459 / 1459",
        },
        "issues": [],
        "candidateContentPassed": True,
    }
    frontend_contract = {
        "sourceDispositionCoverage": {
            "disposed": 4006,
            "total": 4006,
        },
        "defaultMatchEvidenceCoverage": {
            "covered": 24194,
            "total": 24194,
        },
        "mainDocumentDigestsUnchanged": True,
        "sideTextInjectedIntoMainProvenance": False,
        "issues": [],
        "candidateContentPassed": True,
    }
    return (
        source,
        main_audit,
        side_audit,
        cutscene_audit,
        frontend_contract,
    )


class FullAuditTests(unittest.TestCase):
    def build(self, mutate=None):
        values = list(full_audit_fixture())
        if mutate is not None:
            mutate(*values)
        return build_full_audit(
            source=values[0],
            main_audit=values[1],
            side_audit=values[2],
            cutscene_audit=values[3],
            frontend_contract=values[4],
        )

    def test_accepts_complete_schema_v2_corpus(self):
        report = self.build()

        self.assertEqual(2, report["schemaVersion"])
        self.assertEqual("sha256:full-source", report["sourceDigest"])
        self.assertEqual(
            {
                "quests": "4006 / 4006",
                "prologueChapters": "1 / 1",
                "mainQuests": "631 / 631",
                "mainStorylines": "22 / 22",
                "classifiedNonMainQuests": "3375 / 3375",
                "narrativeSideSummaries": "all / all",
                "sideScreenplays": "all / all",
            },
            report["coverage"],
        )
        self.assertEqual([], report["issues"])
        self.assertTrue(report["candidateContentPassed"])
        self.assertFalse(report["publishable"])

    def test_missing_prologue_coverage_is_blocking(self):
        def mutate(_, main_audit, *__):
            main_audit["coverage"].pop("prologueChapters")

        report = self.build(mutate)

        self.assertIn(
            "full-main-coverage",
            {issue["code"] for issue in report["issues"]},
        )
        self.assertFalse(report["candidateContentPassed"])

    def test_accepts_changed_narrative_counts_when_coverage_is_complete(self):
        def mutate(_, __, side_audit, *___):
            side_audit["coverage"].update(
                {
                    "summarizedNarrativeQuests": "3242 / 3242",
                    "assignedNarrativeQuests": "3242 / 3242",
                    "sideStories": 1840,
                    "sideScreenplays": "1840 / 1840",
                }
            )

        report = self.build(mutate)

        self.assertEqual([], report["issues"])
        self.assertTrue(report["candidateContentPassed"])

    def test_unclassified_quest_is_blocking(self):
        def mutate(source, *_):
            source["quests"][-1].pop("classification")

        report = self.build(mutate)

        self.assertIn(
            "full-unclassified-quest",
            {issue["code"] for issue in report["issues"]},
        )

    def test_narrative_side_without_screenplay_is_blocking(self):
        def mutate(_, __, side_audit, *___):
            side_audit["coverage"]["assignedNarrativeQuests"] = "3324 / 3325"

        report = self.build(mutate)

        self.assertIn(
            "full-side-screenplay-coverage",
            {issue["code"] for issue in report["issues"]},
        )

    def test_source_without_disposition_is_blocking(self):
        def mutate(_, __, ___, ____, frontend_contract):
            frontend_contract["sourceDispositionCoverage"]["disposed"] = 4005

        report = self.build(mutate)

        self.assertIn(
            "full-source-disposition-coverage",
            {issue["code"] for issue in report["issues"]},
        )

    def test_default_match_without_evidence_is_blocking(self):
        def mutate(_, __, ___, ____, frontend_contract):
            frontend_contract["defaultMatchEvidenceCoverage"]["covered"] = 24193

        report = self.build(mutate)

        self.assertIn(
            "full-default-match-evidence",
            {issue["code"] for issue in report["issues"]},
        )

    def test_side_text_injected_into_main_provenance_is_blocking(self):
        def mutate(_, __, ___, ____, frontend_contract):
            frontend_contract["mainDocumentDigestsUnchanged"] = False
            frontend_contract["sideTextInjectedIntoMainProvenance"] = True

        report = self.build(mutate)

        self.assertIn(
            "full-main-document-integrity",
            {issue["code"] for issue in report["issues"]},
        )


class ReleaseAttestationValidationTests(unittest.TestCase):
    def test_accepts_schema_v2_when_full_release_requires_it(self):
        attestation = {
            "schemaVersion": 2,
            "candidateArtifactDigest": "candidate",
            "auditReportDigest": "audit",
            "productionBuildDigest": "build",
            "checks": {
                "candidateContentGate": True,
                "unitTests": True,
                "componentTests": True,
                "endToEndTests": True,
                "productionBuild": True,
                "secretScan": True,
            },
            "publishable": True,
        }

        errors = validate_release_attestation(
            attestation,
            candidate_digest="candidate",
            audit_digest="audit",
            build_digest="build",
            expected_schema_version=2,
        )

        self.assertEqual([], errors)


if __name__ == "__main__":
    unittest.main()
