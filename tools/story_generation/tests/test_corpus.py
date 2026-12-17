import unittest
import json
import tempfile
from pathlib import Path

from tools.story_generation.corpus import (
    PILOT_CHAIN,
    build_main_corpus,
    build_corpus,
    load_canonical,
    load_compact_aid,
    load_enriched_source,
    storyline_sort_key,
)


CANONICAL = Path(
    r"C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp"
    r"\lostark-quests-verified.json"
)
COMPACT = Path(
    r"C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp"
    r"\lostark-story-main.zh.jsonl"
)
ENRICHED = Path(r".story-work\story-sources.json")


class CorpusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document = load_canonical(CANONICAL)
        cls.aid = load_compact_aid(COMPACT)
        cls.corpus = build_corpus(cls.document, cls.aid)

    def test_loads_verified_canonical_export_and_selects_exact_main_corpus(self):
        self.assertTrue(self.document["mainStoryMembershipInferred"])
        self.assertEqual(4006, self.document["exportedQuestCount"])
        self.assertEqual(631, len(self.corpus["quests"]))
        self.assertEqual(
            631, len({quest["questId"] for quest in self.corpus["quests"]})
        )
        self.assertTrue(
            all(quest["inferredMainStory"] for quest in self.corpus["quests"])
        )

    def test_groups_by_complete_sorted_combinations_and_locks_pilot_chain(self):
        storylines = self.corpus["storylines"]
        self.assertEqual(22, len(storylines))
        self.assertEqual(
            22, len({storyline["storylineId"] for storyline in storylines})
        )
        for storyline in storylines:
            self.assertEqual(
                storyline["groupIds"], sorted(set(storyline["groupIds"]))
            )
            self.assertEqual(
                storyline["storylineId"],
                "+".join(str(value) for value in storyline["groupIds"]),
            )

        pilot = next(
            storyline
            for storyline in storylines
            if storyline["storylineId"] == "4+19"
        )
        self.assertEqual(16, len(pilot["questIds"]))
        self.assertEqual(list(PILOT_CHAIN), pilot["questIds"])
        self.assertEqual(
            [
                817001,
                818001,
                818002,
                818003,
                818004,
                819001,
                819002,
                819003,
                819004,
                819005,
                819006,
                819007,
                819008,
                819009,
                818005,
                818006,
            ],
            pilot["questIds"],
        )

    def test_evidence_preserves_every_nonempty_canonical_row_with_frontend_kinds(self):
        expected_counts = {
            "title": 631,
            "summary": 631,
            "storyNode": 5505,
            "dialogue": 8741,
            "choice": 695,
            "visual": 863,
            "result": 310,
            "failure": 2,
            "other": 19,
        }
        evidence = [
            item
            for quest in self.corpus["quests"]
            for item in quest["evidence"]
        ]
        actual_counts = {
            kind: sum(item["kind"] == kind for item in evidence)
            for kind in expected_counts
        }
        self.assertEqual(expected_counts, actual_counts)
        self.assertEqual(17397, len(evidence))
        self.assertEqual(len(evidence), len({item["evidenceId"] for item in evidence}))
        self.assertTrue(all(item["localizationKey"] for item in evidence))
        self.assertTrue(all(item["questId"] for item in evidence))
        self.assertEqual(
            {
                "title",
                "summary",
                "storyNode",
                "dialogue",
                "choice",
                "visual",
                "result",
                "failure",
                "other",
            },
            {item["kind"] for item in evidence},
        )

        rebuilt = build_corpus(self.document, self.aid)
        self.assertEqual(
            [item["evidenceId"] for item in evidence],
            [
                item["evidenceId"]
                for quest in rebuilt["quests"]
                for item in quest["evidence"]
            ],
        )

    def test_duplicate_and_failure_rows_each_have_individual_dispositions_ids(self):
        evidence = [
            item
            for quest in self.corpus["quests"]
            for item in quest["evidence"]
        ]
        duplicates = [item for item in evidence if item.get("duplicateOf")]
        self.assertEqual(831, len(duplicates))
        evidence_ids = {item["evidenceId"] for item in evidence}
        self.assertTrue(
            all(item["duplicateOf"] in evidence_ids for item in duplicates)
        )
        failures = [
            item
            for item in evidence
            if item["questId"] == 802005 and item["kind"] == "failure"
        ]
        self.assertEqual(2, len(failures))
        self.assertEqual(2, len({item["evidenceId"] for item in failures}))
        self.assertEqual(
            {"que.802005.fail_ui", "que.802005.stagefail_ui"},
            {item["localizationKey"] for item in failures},
        )

    def test_unique_dependency_chain_uses_numeric_fallback_for_ambiguous_nodes(self):
        pilot = next(
            storyline
            for storyline in self.corpus["storylines"]
            if storyline["storylineId"] == "4+19"
        )
        self.assertEqual("dependency", pilot["orderBasis"])
        self.assertEqual([], pilot["orderNotes"])

        numeric_or_mixed = [
            storyline
            for storyline in self.corpus["storylines"]
            if storyline["orderBasis"] != "dependency"
        ]
        self.assertTrue(numeric_or_mixed)
        self.assertTrue(
            all(storyline["questIds"] for storyline in numeric_or_mixed)
        )

    def test_storyline_order_prefers_cross_combination_dependencies(self):
        self.assertEqual(
            [
                "10",
                "1",
                "7",
                "9",
                "2",
                "6",
                "3",
                "4",
                "12",
                "5",
                "14",
                "8",
                "13",
                "11",
                "17",
                "19",
                "4+19",
                "19+20",
                "20",
                "18",
                "15",
                "16",
            ],
            [
                storyline["storylineId"]
                for storyline in self.corpus["storylines"]
            ],
        )

    def test_loads_validated_enriched_source(self):
        from scripts.story_data.test_story_source_contracts import source_fixture

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "story-sources.json"
            source = source_fixture()
            path.write_text(
                json.dumps(source, ensure_ascii=False),
                encoding="utf-8",
            )

            loaded = load_enriched_source(path)

        self.assertEqual(2, loaded["schemaVersion"])
        self.assertEqual("sha256:fixture", loaded["sourceDigest"])

    def test_storyline_ids_use_integer_tuple_order(self):
        ids = ["10", "4+19", "2", "1", "20", "19+20", "19", "4"]
        self.assertEqual(
            ["1", "2", "4", "4+19", "10", "19", "19+20", "20"],
            sorted(ids, key=storyline_sort_key),
        )

    def test_main_corpus_reads_confirmed_cutscenes_from_enriched_source(self):
        source = load_enriched_source(ENRICHED)
        corpus = build_main_corpus(source)

        q202001 = next(
            quest for quest in corpus["quests"] if quest["questId"] == 202001
        )
        self.assertEqual(["C1000104"], q202001["cutsceneIds"])
        self.assertEqual(631, len(corpus["quests"]))
        self.assertEqual(22, len(corpus["storylines"]))
        self.assertEqual(
            sorted(
                [
                    storyline["storylineId"]
                    for storyline in corpus["storylines"]
                ],
                key=storyline_sort_key,
            ),
            [
                storyline["storylineId"]
                for storyline in corpus["storylines"]
            ],
        )


if __name__ == "__main__":
    unittest.main()
