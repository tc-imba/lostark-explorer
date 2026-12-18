import unittest
import json
import tempfile
from pathlib import Path

from scripts.story_data.story_source_contracts import validate_story_source
from tools.story_generation.corpus import (
    CorpusError,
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
        cls.main_source = load_enriched_source(ENRICHED)
        cls.main_corpus = build_main_corpus(cls.main_source)

    def source_with_promoted_prologue_quest(
        self,
        prologue_quest_id: int,
    ) -> dict:
        demoted_main_quest_id = 202001
        quests = []
        for quest in self.main_source["quests"]:
            if quest["questId"] == prologue_quest_id:
                quest = {
                    **quest,
                    "classification": "main",
                    "isMainStoryInferred": True,
                    "mainGroupIds": [1],
                }
            elif quest["questId"] == demoted_main_quest_id:
                quest = {
                    **quest,
                    "classification": "non-main",
                    "isMainStoryInferred": False,
                    "mainGroupIds": [],
                }
            quests.append(quest)
        return validate_story_source(
            {
                **self.main_source,
                "quests": quests,
            }
        )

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
        corpus = self.main_corpus

        q202001 = next(
            quest for quest in corpus["quests"] if quest["questId"] == 202001
        )
        self.assertEqual(["C1000104"], q202001["cutsceneIds"])
        self.assertEqual(631, len(corpus["quests"]))
        storyline_1 = next(
            storyline
            for storyline in corpus["storylines"]
            if storyline["storylineId"] == "1"
        )
        self.assertEqual(
            [201001, 201002, 201003, 203002, 202007],
            storyline_1["supportingQuestIds"],
        )
        self.assertEqual(
            [201001, 201002, 201003],
            next(
                quest
                for quest in corpus["quests"]
                if quest["questId"] == 201004
            )["dungeonNarrativeQuestIds"],
        )
        self.assertEqual(
            5,
            len(
                [
                    quest
                    for quest in corpus["supportingQuests"]
                    if "1" in quest["supportingStorylineIds"]
                ]
            ),
        )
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

    def test_builds_separate_prologue_without_changing_canonical_coverage(self):
        corpus = self.main_corpus
        prologue = corpus["prologues"][0]
        prologue_quest_ids = [
            101901,
            101902,
            1700001,
            1700401,
            1700402,
            1700403,
            1700404,
        ]

        self.assertEqual(22, len(corpus["storylines"]))
        self.assertEqual(631, len(corpus["quests"]))
        self.assertTrue(
            set(prologue_quest_ids).isdisjoint(
                quest["questId"] for quest in corpus["quests"]
            )
        )
        self.assertEqual("0", prologue["storylineId"])
        self.assertEqual("prologue", prologue["chapterType"])
        self.assertEqual("序幕：遗忘之地", prologue["displayTitle"])
        self.assertEqual(prologue_quest_ids, prologue["questIds"])
        self.assertEqual([], prologue["supportingQuestIds"])
        self.assertIn("Q1700401:dialogue:0001", prologue["evidenceIds"])
        self.assertIn("Q1700404:dialogue:0003", prologue["evidenceIds"])
        self.assertNotIn("Q201001:summary:0001", prologue["evidenceIds"])

    def test_prologue_quest_projections_preserve_full_forgotten_land_chain(self):
        corpus = self.main_corpus
        prologue_quests = {
            quest["questId"]: quest for quest in corpus["prologueQuests"]
        }

        self.assertEqual(
            {
                101901,
                101902,
                1700001,
                1700401,
                1700402,
                1700403,
                1700404,
            },
            set(prologue_quests),
        )
        q101901 = prologue_quests[101901]
        main_projection_keys = {
            "questId",
            "title",
            "inferredMainStory",
            "fullArcCombination",
            "referencedQuestIds",
            "relationships",
            "zones",
            "zoneEvidence",
            "cutsceneIds",
            "cutsceneCandidateIds",
            "characterIds",
            "dungeonNarrativeQuestIds",
            "dungeonNarrativeLinks",
            "evidence",
        }
        self.assertEqual(
            main_projection_keys,
            set(corpus["quests"][0]),
        )
        self.assertEqual(main_projection_keys, set(q101901))
        self.assertEqual("命运的十字路口", q101901["title"])
        self.assertFalse(q101901["inferredMainStory"])
        self.assertEqual([], q101901["fullArcCombination"])
        self.assertEqual([], q101901["dungeonNarrativeQuestIds"])
        self.assertEqual(
            [
                "Q101901:storyNode:0001",
                "Q101901:storyNode:0002",
                "Q101901:storyNode:0003",
                "Q101901:storyNode:0004",
                "Q101901:storyNode:0005",
                "Q101901:summary:0001",
                "Q101901:dialogue:0001",
                "Q101901:dialogue:0002",
                "Q101901:dialogue:0003",
                "Q101901:dialogue:0004",
                "Q101901:dialogue:0005",
                "Q101901:dialogue:0006",
                "Q101901:title:0001",
            ],
            [item["evidenceId"] for item in q101901["evidence"]],
        )

        for quest_id in (101902, 1700001, 1700401, 1700402, 1700403, 1700404):
            with self.subTest(quest_id=quest_id):
                self.assertEqual(main_projection_keys, set(prologue_quests[quest_id]))
                self.assertFalse(prologue_quests[quest_id]["inferredMainStory"])
                self.assertEqual([], prologue_quests[quest_id]["fullArcCombination"])

        self.assertEqual("寻找遗忘之地", prologue_quests[1700401]["title"])
        self.assertEqual("飞入遗迹的鸟", prologue_quests[1700402]["title"])
        self.assertEqual("古老预言的召唤", prologue_quests[1700403]["title"])
        self.assertEqual("被释放的命运之光", prologue_quests[1700404]["title"])
        self.assertEqual(
            [1700402],
            prologue_quests[1700401]["referencedQuestIds"],
        )
        self.assertEqual(
            [1700403],
            prologue_quests[1700402]["referencedQuestIds"],
        )
        self.assertEqual(
            [1700404],
            prologue_quests[1700403]["referencedQuestIds"],
        )

    def test_rejects_prologue_quests_promoted_into_canonical_main_corpus(self):
        for quest_id in (
            101901,
            101902,
            1700001,
            1700401,
            1700402,
            1700403,
            1700404,
        ):
            with self.subTest(quest_id=quest_id):
                source = self.source_with_promoted_prologue_quest(quest_id)
                selected = [
                    quest
                    for quest in source["quests"]
                    if quest["classification"] == "main"
                    and quest["isMainStoryInferred"] is True
                ]
                self.assertEqual(631, len(selected))
                self.assertEqual(
                    22,
                    len(
                        {
                            tuple(sorted(set(quest["mainGroupIds"])))
                            for quest in selected
                        }
                    ),
                )

                with self.assertRaisesRegex(
                    CorpusError,
                    rf"prologue ownership violation: Q{quest_id} must not "
                    "appear in canonical main quests",
                ):
                    build_main_corpus(source)

    def test_q201001_remains_unchanged_in_storyline_one_supporting_quests(self):
        corpus = self.main_corpus
        storyline_1 = next(
            storyline
            for storyline in corpus["storylines"]
            if storyline["storylineId"] == "1"
        )
        q201001 = next(
            quest
            for quest in corpus["supportingQuests"]
            if quest["questId"] == 201001
        )

        self.assertEqual(
            [201001, 201002, 201003, 203002, 202007],
            storyline_1["supportingQuestIds"],
        )
        self.assertEqual(["1"], q201001["supportingStorylineIds"])
        self.assertEqual(
            [
                "Q201001:storyNode:0001",
                "Q201001:storyNode:0002",
                "Q201001:storyNode:0003",
                "Q201001:summary:0001",
                "Q201001:dialogue:0001",
                "Q201001:dialogue:0002",
                "Q201001:dialogue:0003",
                "Q201001:title:0001",
            ],
            [item["evidenceId"] for item in q201001["evidence"]],
        )

    def test_rejects_q201001_removed_from_storyline_one_supporting_quests(self):
        quests = []
        for quest in self.main_source["quests"]:
            if quest["questId"] == 201004:
                quest = {
                    **quest,
                    "dungeonNarrativeQuestIds": [
                        quest_id
                        for quest_id in quest["dungeonNarrativeQuestIds"]
                        if quest_id != 201001
                    ],
                    "dungeonNarrativeLinks": [
                        {
                            **link,
                            "initialQuestIds": [
                                quest_id
                                for quest_id in link["initialQuestIds"]
                                if quest_id != 201001
                            ],
                            "questIds": [
                                quest_id
                                for quest_id in link["questIds"]
                                if quest_id != 201001
                            ],
                        }
                        for link in quest["dungeonNarrativeLinks"]
                    ],
                }
            quests.append(quest)
        source = validate_story_source(
            {
                **self.main_source,
                "quests": quests,
            }
        )

        with self.assertRaisesRegex(
            CorpusError,
            "prologue ownership violation: Q201001 must remain in "
            "storyline 1 supportingQuestIds and supportingQuests",
        ):
            build_main_corpus(source)

    def test_rejects_missing_required_prologue_source_quests(self):
        for quest_id in (
            101901,
            101902,
            1700001,
            1700401,
            1700402,
            1700403,
            1700404,
        ):
            with self.subTest(quest_id=quest_id):
                source = {
                    **self.main_source,
                    "quests": [
                        quest
                        for quest in self.main_source["quests"]
                        if quest["questId"] != quest_id
                    ],
                }

                with self.assertRaisesRegex(
                    CorpusError,
                    rf"required prologue quest Q{quest_id} "
                    "is missing from source",
                ):
                    build_main_corpus(source)

    def test_rejects_prologue_without_q101901_narrative_evidence(self):
        quests = []
        for quest in self.main_source["quests"]:
            if quest["questId"] == 101901:
                quest = {
                    **quest,
                    "texts": [
                        row
                        for row in quest["texts"]
                        if row.get("kind") not in {"summary", "talk"}
                    ],
                }
            quests.append(quest)
        source = validate_story_source(
            {
                **self.main_source,
                "quests": quests,
            }
        )

        with self.assertRaisesRegex(
            CorpusError,
            "required prologue quest Q101901 has no narrative evidence",
        ):
            build_main_corpus(source)

if __name__ == "__main__":
    unittest.main()
