import unittest
from pathlib import Path

from tools.story_generation.corpus import (
    build_corpus,
    load_canonical,
    load_compact_aid,
)
from tools.story_generation.screenplay import (
    build_storyline_document,
    render_block_text,
)
from tools.story_generation.validation import validate_storyline


CANONICAL = Path(
    r"C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp"
    r"\lostark-quests-verified.json"
)
COMPACT = Path(
    r"C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp"
    r"\lostark-story-main.zh.jsonl"
)


class ScreenplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        corpus = build_corpus(
            load_canonical(CANONICAL),
            load_compact_aid(COMPACT),
        )
        cls.quest_index = {
            quest["questId"]: quest for quest in corpus["quests"]
        }
        cls.pilot = next(
            storyline
            for storyline in corpus["storylines"]
            if storyline["storylineId"] == "4+19"
        )
        cls.document = build_storyline_document(
            cls.pilot,
            cls.quest_index,
            metadata={
                "titleZh": "试播故事线",
                "synopsisFacts": [
                    {
                        "textZh": "试播故事线从任务证据开始",
                        "evidenceIds": [
                            cls.quest_index[cls.pilot["questIds"][0]]["evidence"][0][
                                "evidenceId"
                            ]
                        ],
                        "questIds": [cls.pilot["questIds"][0]],
                    }
                ],
                "sceneHeadings": {
                    str(cls.pilot["questIds"][0]): "序幕：异变开始"
                },
                "characterProposals": [],
                "metadataAudit": {
                    "sourceDigest": "pilot-source",
                    "policyVersion": "adaptation-policy-v2",
                    "checks": {
                        "synopsisFacts": True,
                        "characterProposals": True,
                        "adaptationPolicy": True,
                    },
                    "findings": [],
                },
            },
        )

    def test_creates_exactly_one_nonempty_scene_per_quest_in_storyline_order(self):
        scenes = self.document["scenes"]
        self.assertEqual(16, len(scenes))
        self.assertEqual(
            self.pilot["questIds"],
            [scene["questIds"][0] for scene in scenes],
        )
        self.assertTrue(all(len(scene["questIds"]) == 1 for scene in scenes))
        self.assertTrue(all(scene["blocks"] for scene in scenes))
        self.assertEqual("序幕：异变开始", scenes[0]["headingZh"])

    def test_maps_every_evidence_item_to_a_block_or_appendix_disposition(self):
        evidence = [
            item
            for quest_id in self.pilot["questIds"]
            for item in self.quest_index[quest_id]["evidence"]
        ]
        blocks = [
            block
            for scene in self.document["scenes"]
            for block in scene["blocks"]
        ]
        dispositions = self.document["dispositions"]
        self.assertEqual(len(evidence), len(dispositions))
        self.assertEqual(
            {item["evidenceId"] for item in evidence},
            {item["evidenceId"] for item in dispositions},
        )
        expected_types = {
            "summary": "fact",
            "storyNode": "action",
            "dialogue": "dialogue",
            "choice": "choice",
            "visual": "visual",
            "result": "result",
            "failure": "result",
        }
        evidence_index = {item["evidenceId"]: item for item in evidence}
        for block in blocks:
            evidence_item = evidence_index[block["provenance"]["evidenceIds"][0]]
            self.assertEqual(expected_types[evidence_item["kind"]], block["type"])
            self.assertEqual(evidence_item["normalizedChinese"], block["textZh"])
        appendix_evidence = {
            evidence_id
            for entry in self.document["appendix"]
            for evidence_id in entry["evidenceIds"]
        }
        self.assertTrue(
            {
                item["evidenceId"]
                for item in evidence
                if item["kind"] in {"title", "other"} or item.get("duplicateOf")
            }.issubset(appendix_evidence)
        )

    def test_dialogue_without_supported_identity_uses_unknown_speaker(self):
        dialogue = next(
            block
            for scene in self.document["scenes"]
            for block in scene["blocks"]
            if block["type"] == "dialogue"
        )
        self.assertEqual("未知角色", dialogue["character"]["displayName"])
        self.assertEqual("unknown", dialogue["character"]["status"])
        self.assertEqual(0, dialogue["character"]["confidence"])
        self.assertEqual(
            dialogue["provenance"]["evidenceIds"],
            dialogue["character"]["evidenceIds"],
        )

    def test_rendered_block_text_has_visible_quest_references(self):
        block = self.document["scenes"][0]["blocks"][0]
        rendered = render_block_text(block)
        self.assertTrue(rendered.endswith("[Q817001]"))
        self.assertIn(block["textZh"], rendered)

    def test_scaffold_passes_deterministic_validation_with_full_coverage(self):
        evidence_by_quest = {
            quest_id: self.quest_index[quest_id]["evidence"]
            for quest_id in self.pilot["questIds"]
        }
        result = validate_storyline(
            self.document,
            evidence_by_quest,
            expected_storyline=self.pilot,
        )
        self.assertEqual([], result["issues"])
        self.assertTrue(result["candidateContentPassed"])
        self.assertEqual(
            result["coverage"]["totalEvidenceItems"],
            result["coverage"]["disposedEvidenceItems"],
        )
        self.assertEqual(16, result["coverage"]["coveredMainQuests"])
        self.assertEqual(
            {
                "questCount",
                "sceneCoveredQuestCount",
                "totalEvidenceItems",
                "disposedEvidenceItems",
                "adaptationCounts",
                "characterCounts",
            },
            set(self.document["metrics"]),
        )


if __name__ == "__main__":
    unittest.main()
