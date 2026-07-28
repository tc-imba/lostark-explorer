import unittest

from tools.story_generation import contracts


class PublicContractTests(unittest.TestCase):
    def test_storyline_contract_requires_frontend_metrics_and_synopsis(self):
        self.assertTrue(
            {
                "questCount",
                "sceneCoveredQuestCount",
                "totalEvidenceItems",
                "disposedEvidenceItems",
                "adaptationCounts",
                "characterCounts",
            }.issubset(contracts.StorylineMetrics.__required_keys__)
        )
        self.assertTrue(
            {
                "schemaVersion",
                "storyline",
                "synopsisZh",
                "questIds",
                "scenes",
                "appendix",
                "dispositions",
                "metrics",
            }.issubset(contracts.StorylineDocument.__required_keys__)
        )
        self.assertIn(
            "displayTitle",
            contracts.StorylineDefinition.__required_keys__,
        )

    def test_manifest_search_audit_and_attestation_contracts_are_typed(self):
        self.assertTrue(
            {
                "schemaVersion",
                "generatedAtUtc",
                "sourceDigest",
                "model",
                "totals",
                "artifacts",
                "storylines",
            }.issubset(contracts.Manifest.__required_keys__)
        )
        self.assertEqual(
            frozenset({"schemaVersion", "results"}),
            contracts.SearchIndex.__required_keys__,
        )
        self.assertTrue(
            {
                "schemaVersion",
                "generatedAtUtc",
                "sourceDigest",
                "candidateArtifactDigest",
                "model",
                "pilot",
                "coverage",
                "errorCounts",
                "warningCounts",
                "issues",
                "candidateContentPassed",
                "publishable",
            }.issubset(contracts.AuditReport.__required_keys__)
        )
        self.assertIn(
            "attestedAtUtc",
            contracts.ReleaseAttestation.__required_keys__,
        )

    def test_enriched_source_contracts_are_typed(self):
        self.assertEqual(
            frozenset(
                {
                    "type",
                    "className",
                    "questIds",
                    "offset",
                    "confidence",
                }
            ),
            contracts.QuestRelationship.__required_keys__,
        )
        self.assertTrue(
            {
                "questId",
                "classification",
                "isMainStoryInferred",
                "relationships",
                "cutsceneIds",
                "characterIds",
            }.issubset(contracts.StorySourceQuest.__required_keys__)
        )
        self.assertTrue(
            {
                "schemaVersion",
                "generatedAtUtc",
                "sourceDigest",
                "counts",
                "quests",
                "cutscenes",
                "characters",
                "warnings",
            }.issubset(contracts.StorySourceDocument.__required_keys__)
        )

    def test_cinematic_main_contracts_are_typed(self):
        self.assertTrue(
            {
                "shotId",
                "sequence",
                "characterAssessment",
                "characters",
                "blocks",
                "provenance",
            }.issubset(contracts.MainShot.__required_keys__)
        )
        self.assertTrue(
            {
                "schemaVersion",
                "storyline",
                "titleZh",
                "synopsisZh",
                "synopsisProvenance",
                "questIds",
                "cutsceneIds",
                "scenes",
                "dispositions",
                "metrics",
            }.issubset(contracts.MainStoryDocument.__required_keys__)
        )

    def test_side_story_contracts_are_typed(self):
        self.assertTrue(
            {
                "classKeys",
                "repeatable",
                "historicalEvent",
                "warnings",
            }.issubset(contracts.SideAvailability.__required_keys__)
        )
        self.assertTrue(
            {
                "sideStoryId",
                "rootQuestIds",
                "orderedQuestIds",
                "branches",
                "classVariants",
                "orderingBasis",
                "warnings",
            }.issubset(contracts.SideStoryDefinition.__required_keys__)
        )
        self.assertTrue(
            {
                "schemaVersion",
                "sideStory",
                "availability",
                "titleZh",
                "shortSummaryZh",
                "fullSummaryZh",
                "fullSummaryProvenance",
                "questIds",
                "cutsceneIds",
                "scenes",
                "dispositions",
                "metrics",
            }.issubset(contracts.SideStoryDocument.__required_keys__)
        )

    def test_full_schema_v2_manifest_and_audit_are_typed(self):
        self.assertEqual(2, contracts.FULL_SCHEMA_VERSION)
        self.assertTrue(
            {
                "schemaVersion",
                "generatedAtUtc",
                "sourceDigest",
                "counts",
                "main",
                "side",
                "artifacts",
            }.issubset(contracts.FullManifest.__required_keys__)
        )
        self.assertTrue(
            {
                "schemaVersion",
                "generatedAtUtc",
                "sourceDigest",
                "coverage",
                "issues",
                "candidateContentPassed",
                "publishable",
            }.issubset(contracts.FullAuditReport.__required_keys__)
        )


if __name__ == "__main__":
    unittest.main()
