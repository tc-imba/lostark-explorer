"""Tests for evidence-level main-story narrative event ordering."""

from __future__ import annotations

import unittest

from tools.story_generation.narrative_timeline import build_narrative_events


def chronology_overrides() -> dict[str, dict[str, object]]:
    return {
        "Q201001:summary:0001": {
            "evidenceId": "Q201001:summary:0001",
            "role": "preamble",
            "destinationChapterId": "0",
            "reasonZh": "序章回顾应移入第零章。",
        },
        "Q201002:result:0001": {
            "evidenceId": "Q201002:result:0001",
            "role": "preamble",
            "destinationChapterId": None,
            "reasonZh": "该结果用于当前任务的开场背景。",
        },
        "Q201002:storyNode:0001": {
            "evidenceId": "Q201002:storyNode:0001",
            "role": "transition",
            "destinationChapterId": None,
            "reasonZh": "该节点连接前后行动。",
        },
        "Q201002:dialogue:0001": {
            "evidenceId": "Q201002:dialogue:0001",
            "role": "conflicting",
            "destinationChapterId": None,
            "reasonZh": "该台词与更强的任务阶段顺序冲突。",
        },
    }


def prologue_definition() -> dict[str, object]:
    return {
        "storylineId": "0",
        "chapterType": "prologue",
        "questIds": [101901],
        "supportingQuestIds": [201001],
    }


def prologue_quests() -> list[dict[str, object]]:
    return [
        {
            "questId": 101901,
            "evidence": [
                {
                    "evidenceId": "Q101901:summary:0001",
                    "kind": "summary",
                },
                {
                    "evidenceId": "Q101901:dialogue:0001",
                    "kind": "dialogue",
                },
            ],
        },
        {
            "questId": 201001,
            "evidence": [
                {
                    "evidenceId": "Q201001:summary:0001",
                    "kind": "summary",
                }
            ],
        },
    ]


def storyline_one_definition() -> dict[str, object]:
    return {
        "storylineId": "1",
        "questIds": [201004, 202009],
        "supportingQuestIds": [201001, 201002, 201003],
    }


def storyline_one_main_quests() -> list[dict[str, object]]:
    return [
        {
            "questId": 201004,
            "dungeonNarrativeQuestIds": [201001, 201002, 201003],
            "dungeonNarrativeLinks": [
                {
                    "zoneId": 10212,
                    "questIds": [201001, 201002, 201003],
                    "confidence": "confirmed",
                    "reasons": [
                        "zone-level-initial-quest",
                        "trigger-quest-condition",
                    ],
                }
            ],
            "evidence": [
                {
                    "evidenceId": "Q201004:summary:0001",
                    "kind": "summary",
                }
            ],
        },
        {
            "questId": 202009,
            "dungeonNarrativeQuestIds": [],
            "dungeonNarrativeLinks": [],
            "evidence": [
                {
                    "evidenceId": "Q202009:dialogue:0001",
                    "kind": "dialogue",
                }
            ],
        },
    ]


def storyline_one_supporting_quests() -> list[dict[str, object]]:
    return [
        {
            "questId": 201001,
            "evidence": [
                {
                    "evidenceId": "Q201001:summary:0001",
                    "kind": "summary",
                },
                {
                    "evidenceId": "Q201001:stageObjective:0001",
                    "kind": "stageObjective",
                },
            ],
        },
        {
            "questId": 201002,
            "evidence": [
                {
                    "evidenceId": "Q201002:dialogue:0001",
                    "kind": "dialogue",
                },
                {
                    "evidenceId": "Q201002:summary:0001",
                    "kind": "summary",
                },
                {
                    "evidenceId": "Q201002:storyNode:0001",
                    "kind": "storyNode",
                },
                {
                    "evidenceId": "Q201002:stageObjective:0001",
                    "kind": "stageObjective",
                },
                {
                    "evidenceId": "Q201002:stageObjective:0002",
                    "kind": "stageObjective",
                },
                {
                    "evidenceId": "Q201002:result:0001",
                    "kind": "result",
                },
            ],
        },
        {
            "questId": 201003,
            "evidence": [
                {
                    "evidenceId": "Q201003:summary:0001",
                    "kind": "summary",
                }
            ],
        },
    ]


def storyline_one_cutscenes() -> list[dict[str, object]]:
    return [
        {
            "cutsceneId": "C1021201",
            "status": "confirmed",
            "questIds": [201003, 201001],
            "entries": [
                {
                    "evidenceId": "C1021201:dialogue:0002",
                    "sequence": 2,
                },
                {
                    "evidenceId": "C1021201:dialogue:0001",
                    "sequence": 1,
                },
                {
                    "evidenceId": "C1021201:dialogue:0001",
                    "sequence": 3,
                },
            ],
        }
    ]


class NarrativeTimelineTests(unittest.TestCase):
    def setUp(self):
        self.overrides = chronology_overrides()

    def test_redirects_evidence_and_preserves_quest_and_role_order(self):
        chapter_zero = build_narrative_events(
            prologue_definition(),
            prologue_quests(),
            [],
            [],
            destination_chapter_id="0",
            chronology_overrides=self.overrides,
        )
        storyline_one = build_narrative_events(
            storyline_one_definition(),
            storyline_one_main_quests(),
            storyline_one_supporting_quests(),
            storyline_one_cutscenes(),
            destination_chapter_id="1",
            chronology_overrides=self.overrides,
        )

        chapter_zero_evidence = [
            event["evidenceIds"][0] for event in chapter_zero
        ]
        self.assertIn("Q101901:dialogue:0001", chapter_zero_evidence)
        self.assertIn("Q101901:summary:0001", chapter_zero_evidence)
        self.assertIn("Q201001:summary:0001", chapter_zero_evidence)
        self.assertTrue(
            all(event["kind"] == "prologue" for event in chapter_zero)
        )

        storyline_one_evidence = [
            event["evidenceIds"][0] for event in storyline_one
        ]
        self.assertNotIn("Q201001:summary:0001", storyline_one_evidence)
        self.assertIn(
            "Q201001:stageObjective:0001",
            storyline_one_evidence,
        )

        first_occurrence_order = []
        for event in storyline_one:
            if event["questId"] not in first_occurrence_order:
                first_occurrence_order.append(event["questId"])
        self.assertEqual(
            [201004, 201001, 201002, 201003, 202009],
            first_occurrence_order,
        )

        q201002_events = [
            event
            for event in storyline_one
            if event["questId"] == 201002
            and event["kind"] != "cutscene"
        ]
        self.assertEqual(
            [
                "preamble",
                "present",
                "present",
                "retrospective",
                "transition",
                "conflicting",
            ],
            [event["temporalRole"] for event in q201002_events],
        )
        self.assertEqual(
            [
                "Q201002:stageObjective:0001",
                "Q201002:stageObjective:0002",
            ],
            [
                event["evidenceIds"][0]
                for event in q201002_events
                if event["temporalRole"] == "present"
            ],
        )
        conflicting = q201002_events[-1]
        self.assertEqual(
            ["Q201002:dialogue:0001"],
            conflicting["evidenceIds"],
        )
        self.assertFalse(conflicting["visibleInScreenplay"])
        self.assertTrue(
            all(
                event["visibleInScreenplay"]
                for event in storyline_one
                if event is not conflicting
            )
        )

        for chapter_id, events in (
            ("0", chapter_zero),
            ("1", storyline_one),
        ):
            self.assertEqual(
                list(range(1, len(events) + 1)),
                [event["sequence"] for event in events],
            )
            self.assertEqual(
                len(events),
                len({event["eventId"] for event in events}),
            )
            for event in events:
                self.assertEqual(
                    {
                        "eventId",
                        "sequence",
                        "chapterId",
                        "kind",
                        "wrapperQuestId",
                        "questId",
                        "zoneId",
                        "temporalRole",
                        "chronologyConfidence",
                        "chronologyReasons",
                        "evidenceIds",
                        "visibleInScreenplay",
                    },
                    set(event),
                )
                self.assertEqual(chapter_id, event["chapterId"])
                self.assertEqual(1, len(event["evidenceIds"]))
                self.assertEqual(
                    f"event:{chapter_id}:{event['evidenceIds'][0]}",
                    event["eventId"],
                )
                self.assertGreater(event["sequence"], 0)
                self.assertIn(
                    event["kind"],
                    {"main", "dungeon", "prologue", "cutscene"},
                )
                self.assertIn(
                    event["temporalRole"],
                    {
                        "preamble",
                        "present",
                        "retrospective",
                        "transition",
                        "conflicting",
                    },
                )
                self.assertIn(
                    event["chronologyConfidence"],
                    {"confirmed", "supported", "candidate"},
                )
                self.assertTrue(event["chronologyReasons"])

    def test_emits_cutscene_entries_once_at_stable_owner_in_entry_order(self):
        events = build_narrative_events(
            storyline_one_definition(),
            storyline_one_main_quests(),
            storyline_one_supporting_quests(),
            storyline_one_cutscenes(),
            destination_chapter_id="1",
            chronology_overrides=self.overrides,
        )

        cutscene_events = [
            event for event in events if event["kind"] == "cutscene"
        ]
        self.assertEqual(
            [
                "C1021201:dialogue:0001",
                "C1021201:dialogue:0002",
            ],
            [event["evidenceIds"][0] for event in cutscene_events],
        )
        self.assertEqual(2, len(cutscene_events))
        self.assertTrue(
            all(event["questId"] == 201001 for event in cutscene_events)
        )
        self.assertTrue(
            all(
                event["wrapperQuestId"] == 201004
                for event in cutscene_events
            )
        )
        self.assertTrue(
            all(event["zoneId"] == 10212 for event in cutscene_events)
        )
        self.assertTrue(
            all(event["temporalRole"] == "present" for event in cutscene_events)
        )
        self.assertTrue(
            all(
                event["chronologyConfidence"] == "confirmed"
                for event in cutscene_events
            )
        )
        self.assertTrue(
            all(
                event["chronologyReasons"] == ["confirmed-cutscene-order"]
                for event in cutscene_events
            )
        )
        all_evidence = [
            event["evidenceIds"][0] for event in events
        ]
        for evidence_id in (
            "C1021201:dialogue:0001",
            "C1021201:dialogue:0002",
        ):
            self.assertEqual(1, all_evidence.count(evidence_id))
        self.assertLess(
            all_evidence.index("Q201001:stageObjective:0001"),
            all_evidence.index("C1021201:dialogue:0001"),
        )
        self.assertLess(
            all_evidence.index("C1021201:dialogue:0002"),
            all_evidence.index("Q201002:result:0001"),
        )

    def test_cutscene_owner_uses_caller_quest_list_order(self):
        events = build_narrative_events(
            storyline_one_definition(),
            storyline_one_main_quests(),
            storyline_one_supporting_quests(),
            [
                {
                    "cutsceneId": "C1021202",
                    "status": "confirmed",
                    "questIds": [201001, 202009],
                    "entries": [
                        {
                            "evidenceId": "C1021202:dialogue:0001",
                            "sequence": 1,
                        }
                    ],
                }
            ],
            destination_chapter_id="1",
            chronology_overrides=self.overrides,
        )

        cutscene_event = next(
            event for event in events if event["kind"] == "cutscene"
        )
        self.assertEqual(202009, cutscene_event["questId"])
        self.assertEqual(202009, cutscene_event["wrapperQuestId"])

        quest_events = [
            event for event in events if event["kind"] != "cutscene"
        ]
        first_occurrence_order = []
        for event in quest_events:
            if event["questId"] not in first_occurrence_order:
                first_occurrence_order.append(event["questId"])
        self.assertEqual(
            [201004, 201001, 201002, 201003, 202009],
            first_occurrence_order,
        )
        q201001_event = next(
            event for event in quest_events if event["questId"] == 201001
        )
        self.assertEqual(201004, q201001_event["wrapperQuestId"])
        self.assertEqual(10212, q201001_event["zoneId"])

    def test_old_caller_returns_quest_level_events_with_aggregated_evidence(
        self,
    ):
        events = build_narrative_events(
            storyline_one_definition(),
            storyline_one_main_quests(),
            storyline_one_supporting_quests(),
            storyline_one_cutscenes(),
        )
        explicit_none_events = build_narrative_events(
            storyline_one_definition(),
            storyline_one_main_quests(),
            storyline_one_supporting_quests(),
            storyline_one_cutscenes(),
            destination_chapter_id=None,
        )

        self.assertEqual(events, explicit_none_events)
        self.assertEqual(
            [
                "main:201004",
                "dungeon:201001",
                "dungeon:201002",
                "dungeon:201003",
                "main:202009",
            ],
            [event["eventId"] for event in events],
        )
        q201001_event = events[1]
        self.assertEqual(
            [
                "Q201001:summary:0001",
                "Q201001:stageObjective:0001",
                "C1021201:dialogue:0001",
                "C1021201:dialogue:0002",
            ],
            q201001_event["evidenceIds"],
        )
        self.assertEqual(10212, q201001_event["zoneId"])
        self.assertEqual("confirmed", q201001_event["chronologyConfidence"])
        self.assertEqual(
            [
                "zone-level-initial-quest",
                "trigger-quest-condition",
            ],
            q201001_event["chronologyReasons"],
        )
        self.assertEqual(
            {
                "eventId",
                "sequence",
                "kind",
                "wrapperQuestId",
                "questId",
                "zoneId",
                "chronologyConfidence",
                "chronologyReasons",
                "evidenceIds",
            },
            set(q201001_event),
        )

    def test_rejects_duplicate_quest_ids_across_inputs(self):
        duplicate_main = {
            "questId": 900001,
            "evidence": [],
        }
        duplicate_supporting = {
            "questId": 900001,
            "evidence": [],
        }

        for destination_chapter_id in (None, "9"):
            with self.subTest(
                destination_chapter_id=destination_chapter_id,
            ):
                kwargs = (
                    {}
                    if destination_chapter_id is None
                    else {
                        "destination_chapter_id": destination_chapter_id,
                        "chronology_overrides": {},
                    }
                )
                with self.assertRaisesRegex(
                    ValueError,
                    "duplicate quest ID 900001",
                ):
                    build_narrative_events(
                        {"storylineId": "9", "questIds": [900001]},
                        [duplicate_main],
                        [duplicate_supporting],
                        [],
                        **kwargs,
                    )

    def test_rejects_storyline_quest_missing_from_main_inputs(self):
        supporting_only_storyline_quest = {
            "questId": 900002,
            "evidence": [],
        }

        for destination_chapter_id in (None, "9"):
            with self.subTest(
                destination_chapter_id=destination_chapter_id,
            ):
                kwargs = (
                    {}
                    if destination_chapter_id is None
                    else {
                        "destination_chapter_id": destination_chapter_id,
                        "chronology_overrides": {},
                    }
                )
                with self.assertRaisesRegex(
                    ValueError,
                    (
                        "storyline quest ID 900002 is missing "
                        "from main_quests"
                    ),
                ):
                    build_narrative_events(
                        {"storylineId": "9", "questIds": [900002]},
                        [],
                        [supporting_only_storyline_quest],
                        [],
                        **kwargs,
                    )


if __name__ == "__main__":
    unittest.main()
