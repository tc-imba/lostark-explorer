"""Tests for deterministic gameplay/narrative evidence classification."""

from __future__ import annotations

import unittest

from tools.story_generation.narrative_filter import classify_evidence


def evidence(
    kind: str,
    text: str,
    *,
    source_type: str = "quest",
    duplicate_of: str | None = None,
) -> dict:
    value = {
        "evidenceId": "Q1:test:0001",
        "kind": kind,
        "normalizedChinese": text,
        "sourceType": source_type,
    }
    if duplicate_of is not None:
        value["duplicateOf"] = duplicate_of
    return value


class NarrativeFilterTests(unittest.TestCase):
    def test_ui_and_transport_objectives_are_gameplay_only(self):
        for text in (
            "通过位置查看按钮，确认任务执行位置后点击传送点移动",
            "按Z键使用特性技能",
            "道具等级达到635级",
        ):
            with self.subTest(text):
                result = classify_evidence(evidence("storyNode", text))
                self.assertEqual("gameplay-only", result.destination)
                self.assertEqual("", result.retained_text_zh)

    def test_plot_battle_result_becomes_narrative_candidate(self):
        result = classify_evidence(
            evidence(
                "summary",
                "主角击退青爪团，并从库高身上取得命令书。",
            )
        )

        self.assertEqual("narrative", result.destination)
        self.assertEqual("plot-action", result.narrative_role)
        self.assertEqual(
            "主角击退青爪团，并从库高身上取得命令书。",
            result.retained_text_zh,
        )

    def test_mixed_summary_keeps_plot_and_removes_ui_line(self):
        result = classify_evidence(
            evidence(
                "summary",
                "艾伦带着石板赶往边境。\n"
                "点击位置查看按钮后使用传送点移动。",
            )
        )

        self.assertEqual("narrative", result.destination)
        self.assertEqual("艾伦带着石板赶往边境。", result.retained_text_zh)

    def test_cutscene_dialogue_is_narrative(self):
        result = classify_evidence(
            evidence(
                "dialogue",
                "艾伦：石板上记载着方舟的线索。",
                source_type="cutscene",
            )
        )

        self.assertEqual("narrative", result.destination)
        self.assertEqual("dialogue", result.narrative_role)

    def test_title_duplicate_and_plain_objective_have_non_screenplay_destinations(self):
        title = classify_evidence(evidence("title", "钥之石板"))
        duplicate = classify_evidence(
            evidence(
                "dialogue",
                "重复对白",
                duplicate_of="C1:dialogue:0001",
            )
        )
        objective = classify_evidence(
            evidence("storyNode", "与守卫交谈并前往边境")
        )

        self.assertEqual("reference-only", title.destination)
        self.assertEqual("duplicate", duplicate.destination)
        self.assertEqual("reference-only", objective.destination)


if __name__ == "__main__":
    unittest.main()
