"""Tests for authoritative side-story graph construction."""

from __future__ import annotations

import unittest

from tools.story_generation.side_graph import build_side_story_graph


def rel(kind: str, *quest_ids: int) -> dict:
    return {
        "type": kind,
        "questIds": list(quest_ids),
        "confidence": "typed",
        "className": f"Condition_{kind}",
        "offset": 0,
    }


def quest(
    quest_id: int,
    *,
    relationships: list[dict] | None = None,
    untyped_refs: list[int] | None = None,
    class_keys: list[str] | None = None,
    title: str = "",
) -> dict:
    return {
        "questId": quest_id,
        "relationships": relationships or [],
        "referencedQuestIds": untyped_refs or [],
        "policy": {"classKeys": class_keys or []},
        "evidence": (
            [
                {
                    "evidenceId": f"Q{quest_id}:title:0001",
                    "kind": "title",
                    "rawChinese": title,
                }
            ]
            if title
            else []
        ),
    }


class SideGraphTests(unittest.TestCase):
    def test_builds_precede_chain_and_choice_branch(self):
        graph = build_side_story_graph(
            [
                quest(100),
                quest(101, relationships=[rel("precede", 100)]),
                quest(
                    102,
                    relationships=[rel("choice-precede", 101)],
                ),
            ],
            alternates={},
        )

        self.assertEqual(1, len(graph.stories))
        story = graph.stories[0]
        self.assertEqual([100], story.root_quest_ids)
        self.assertEqual([100, 101, 102], story.ordered_quest_ids)
        self.assertEqual("choice", story.branches[0].kind)
        self.assertEqual([101], story.branches[0].from_quest_ids)
        self.assertEqual([102], story.branches[0].to_quest_ids)

    def test_untyped_reference_does_not_merge_stories(self):
        graph = build_side_story_graph(
            [
                quest(200, untyped_refs=[300]),
                quest(300),
            ],
            alternates={},
        )

        self.assertEqual(2, len(graph.stories))
        self.assertEqual(
            [[200], [300]],
            [story.ordered_quest_ids for story in graph.stories],
        )

    def test_exclusive_condition_alone_does_not_merge_unrelated_stories(self):
        graph = build_side_story_graph(
            [
                quest(350, relationships=[rel("exclusive", 351)]),
                quest(351),
            ],
            alternates={},
        )

        self.assertEqual(2, len(graph.stories))
        self.assertEqual(
            [[350], [351]],
            [story.ordered_quest_ids for story in graph.stories],
        )

    def test_preserves_multiple_roots_with_shared_continuation(self):
        graph = build_side_story_graph(
            [
                quest(400),
                quest(401),
                quest(
                    402,
                    relationships=[
                        rel("precede", 400),
                        rel("precede", 401),
                    ],
                ),
            ],
            alternates={},
        )

        story = graph.stories[0]
        self.assertEqual([400, 401], story.root_quest_ids)
        self.assertEqual([400, 401, 402], story.ordered_quest_ids)
        self.assertIn("multi-root", story.warnings)

    def test_repeated_global_prerequisites_do_not_merge_story_chains(self):
        graph = build_side_story_graph(
            [
                quest(900),
                quest(901),
                quest(902),
                quest(
                    1000,
                    relationships=[
                        rel("precede", 900),
                        rel("precede", 901),
                        rel("precede", 902),
                    ],
                ),
                quest(
                    1001,
                    relationships=[
                        rel("precede", 1000),
                        rel("precede", 900),
                        rel("precede", 901),
                        rel("precede", 902),
                    ],
                ),
            ],
            alternates={},
        )

        self.assertEqual(
            [[900], [901], [902], [1000, 1001]],
            [story.ordered_quest_ids for story in graph.stories],
        )

    def test_two_cross_family_unlocks_do_not_create_a_story_component(self):
        graph = build_side_story_graph(
            [
                quest(1201),
                quest(3401),
                quest(
                    5601,
                    relationships=[rel("precede", 1201, 3401)],
                ),
            ],
            alternates={},
        )

        self.assertEqual(
            [[1201], [3401], [5601]],
            [story.ordered_quest_ids for story in graph.stories],
        )

    def test_alternates_become_class_variants_in_one_story(self):
        graph = build_side_story_graph(
            [
                quest(500, class_keys=["warrior"]),
                quest(501, class_keys=["mage"]),
            ],
            alternates={9000: [500, 501]},
        )

        self.assertEqual(1, len(graph.stories))
        story = graph.stories[0]
        self.assertEqual("S500", story.side_story_id)
        self.assertEqual(
            [("mage", [501]), ("warrior", [500])],
            [
                (variant.class_key, variant.quest_ids)
                for variant in story.class_variants
            ],
        )

    def test_alternate_group_with_distinct_titles_does_not_merge_chapters(self):
        graph = build_side_story_graph(
            [
                quest(550, title="旅程的开端"),
                quest(551, title="旅程的终点"),
            ],
            alternates={9001: [550, 551]},
        )

        self.assertEqual(2, len(graph.stories))
        self.assertEqual(
            [[550], [551]],
            [story.ordered_quest_ids for story in graph.stories],
        )
        self.assertEqual(
            [[], []],
            [story.class_variants for story in graph.stories],
        )

    def test_same_title_choice_targets_become_stable_variants(self):
        graph = build_side_story_graph(
            [
                quest(570, title="新的希望之光"),
                quest(571, title="新的希望之光"),
                quest(
                    572,
                    title="旅程的记忆",
                    relationships=[rel("choice-precede", 570, 571)],
                ),
            ],
            alternates={},
        )

        story = graph.stories[0]
        self.assertEqual(
            [("choice-570", [570]), ("choice-571", [571])],
            [
                (variant.class_key, variant.quest_ids)
                for variant in story.class_variants
            ],
        )

    def test_choice_variant_is_not_duplicated_by_multiple_destinations(self):
        graph = build_side_story_graph(
            [
                quest(580, title="新的希望之光"),
                quest(581, title="新的希望之光"),
                quest(
                    582,
                    title="旅程的记忆",
                    relationships=[rel("choice-precede", 580, 581)],
                ),
                quest(
                    583,
                    title="奇异的邮件",
                    relationships=[rel("choice-precede", 580, 581)],
                ),
            ],
            alternates={},
        )

        self.assertEqual(
            [("choice-580", [580]), ("choice-581", [581])],
            [
                (variant.class_key, variant.quest_ids)
                for variant in graph.stories[0].class_variants
            ],
        )

    def test_cycle_is_preserved_with_warning_and_stable_order(self):
        graph = build_side_story_graph(
            [
                quest(600, relationships=[rel("precede", 601)]),
                quest(601, relationships=[rel("precede", 600)]),
            ],
            alternates={},
        )

        story = graph.stories[0]
        self.assertEqual("S600", story.side_story_id)
        self.assertEqual([600], story.root_quest_ids)
        self.assertEqual([600, 601], story.ordered_quest_ids)
        self.assertIn("cycle", story.warnings)
        self.assertIn("root-unresolved", story.warnings)

    def test_standalone_narrative_quest_is_its_own_story(self):
        graph = build_side_story_graph(
            [quest(700)],
            alternates={},
        )

        self.assertEqual(1, len(graph.stories))
        self.assertEqual("S700", graph.stories[0].side_story_id)
        self.assertEqual([700], graph.stories[0].root_quest_ids)
        self.assertEqual([700], graph.stories[0].ordered_quest_ids)


if __name__ == "__main__":
    unittest.main()
