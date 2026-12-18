"""Tests for evidence-level chronology classification and overrides."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.story_generation.chronology import (
    assess_transition,
    classify_temporal_role,
    load_chronology_overrides,
)


def override_document(
    overrides: list[dict[str, object]],
) -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "overrides": overrides,
    }


def valid_override(
    *,
    evidence_id: object = "Q201001:summary:0001",
    role: object = "preamble",
    destination_chapter_id: object = "0",
    reason_zh: object = "该摘要发生在当前章节之前。",
) -> dict[str, object]:
    return {
        "evidenceId": evidence_id,
        "role": role,
        "destinationChapterId": destination_chapter_id,
        "reasonZh": reason_zh,
    }


class ChronologyTests(unittest.TestCase):
    def load_document(
        self,
        document: dict[str, object],
    ) -> dict[str, dict[str, object]]:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chronology-overrides.json"
            path.write_text(
                json.dumps(document, ensure_ascii=False),
                encoding="utf-8",
            )
            return load_chronology_overrides(path)

    def test_loads_initial_explicit_override(self):
        overrides = load_chronology_overrides()

        self.assertIn("Q101901:summary:0001", overrides)
        self.assertEqual(
            "该摘要是遗忘之地序幕开场，发生在贝拉对白之前。",
            overrides["Q101901:summary:0001"]["reasonZh"],
        )
        self.assertIn("Q201001:summary:0001", overrides)
        self.assertEqual(
            "该摘要是旧版章节交接文案，与遗忘之地及罗纳道任务链均不连续，只保留为来源参考。",
            overrides["Q201001:summary:0001"]["reasonZh"],
        )

    def test_q101901_summary_opens_the_prologue_before_dialogue(self):
        result = classify_temporal_role(
            {
                "evidenceId": "Q101901:summary:0001",
                "kind": "summary",
                "normalizedChinese": (
                    "你通过光晕来到了一处神秘的空间。"
                    "一个自称贝拉的女人突然出现在你的眼前。"
                ),
            },
            overrides=load_chronology_overrides(),
        )

        self.assertEqual(
            {
                "role": "preamble",
                "destinationChapterId": "0",
                "reasonCode": "explicit-chronology-override",
            },
            result,
        )

    def test_q201001_summary_is_reference_only_instead_of_moving_to_prologue(self):
        result = classify_temporal_role(
            {
                "evidenceId": "Q201001:summary:0001",
                "kind": "summary",
                "normalizedChinese": (
                    "你跟随光晕，最终抵达了不知位于何处的，"
                    "古老的圣疗殿堂内部。"
                ),
            },
            overrides=load_chronology_overrides(),
        )

        self.assertEqual(
            {
                "role": "conflicting",
                "destinationChapterId": None,
                "reasonCode": "explicit-chronology-override",
            },
            result,
        )

    def test_repeated_forgotten_land_summaries_are_reference_only(self):
        overrides = load_chronology_overrides()

        for quest_id in (1700401, 1700402, 1700403, 1700404):
            evidence_id = f"Q{quest_id}:summary:0001"
            with self.subTest(evidence_id=evidence_id):
                result = classify_temporal_role(
                    {
                        "evidenceId": evidence_id,
                        "kind": "summary",
                        "normalizedChinese": "冒险家们到达了遗忘之地。",
                    },
                    overrides=overrides,
                )
                self.assertEqual("conflicting", result["role"])
                self.assertIsNone(result["destinationChapterId"])

    def test_conditional_class_and_skill_tutorial_dialogue_is_reference_only(self):
        overrides = load_chronology_overrides()
        evidence_ids = [
            *[
                f"Q1700401:dialogue:{ordinal:04d}"
                for ordinal in (21, 22, 23, 24, 25, 26, 28)
            ],
            *[
                f"Q1700402:dialogue:{ordinal:04d}"
                for ordinal in range(35, 42)
            ],
            "Q1700401:dialogue:0015",
            "Q1700404:dialogue:0004",
        ]

        for evidence_id in evidence_ids:
            with self.subTest(evidence_id=evidence_id):
                result = classify_temporal_role(
                    {
                        "evidenceId": evidence_id,
                        "kind": "dialogue",
                    },
                    overrides=overrides,
                )
                self.assertEqual("conflicting", result["role"])
                self.assertIsNone(result["destinationChapterId"])

    def test_stage_objective_defaults_to_present(self):
        result = classify_temporal_role(
            {
                "evidenceId": "Q201002:stageObjective:0002",
                "kind": "stageObjective",
                "normalizedChinese": "营救挂在悬崖上的艾伦",
            },
            overrides={},
        )

        self.assertEqual("present", result["role"])
        self.assertIsNone(result["destinationChapterId"])

    def test_summary_result_and_success_default_to_retrospective(self):
        for kind in ("summary", "result", "success"):
            with self.subTest(kind=kind):
                result = classify_temporal_role(
                    {
                        "evidenceId": f"Q1:{kind}:0001",
                        "kind": kind,
                    },
                    overrides={},
                )
                self.assertEqual("retrospective", result["role"])
                self.assertIsNone(result["destinationChapterId"])

    def test_shared_zone_alone_is_inferred_not_continuous(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "questId": 1,
                "zoneId": 10212,
                "chronologyConfidence": "supported",
                "evidenceIds": ["Q1:summary:0001"],
            },
            {
                "eventId": "event:b",
                "questId": 2,
                "zoneId": 10212,
                "chronologyConfidence": "supported",
                "evidenceIds": ["Q2:summary:0001"],
            },
        )

        self.assertEqual("inferred", assessment["status"])
        self.assertEqual(["shared-zone"], assessment["reasons"])

    def test_shared_wrapper_alone_is_inferred_not_continuous(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "questId": 1,
                "wrapperQuestId": 10,
                "chronologyConfidence": "confirmed",
                "evidenceIds": ["Q1:summary:0001"],
            },
            {
                "eventId": "event:b",
                "questId": 2,
                "wrapperQuestId": 10,
                "chronologyConfidence": "confirmed",
                "evidenceIds": ["Q2:summary:0001"],
            },
        )

        self.assertEqual("inferred", assessment["status"])
        self.assertEqual(["shared-wrapper"], assessment["reasons"])

    def test_same_quest_stage_order_is_strong_and_continuous(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "sequence": 1,
                "questId": 1,
                "chronologyConfidence": "confirmed",
                "evidenceIds": ["Q1:stageObjective:0001"],
            },
            {
                "eventId": "event:b",
                "sequence": 2,
                "questId": 1,
                "chronologyConfidence": "confirmed",
                "evidenceIds": ["Q1:summary:0001"],
            },
        )

        self.assertEqual("continuous", assessment["status"])
        self.assertEqual(["quest-stage-order"], assessment["reasons"])
        self.assertEqual(
            ["Q1:stageObjective:0001", "Q1:summary:0001"],
            assessment["evidenceIds"],
        )

    def test_typed_successor_is_strong_and_continuous(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "questId": 1,
                "chronologyConfidence": "confirmed",
                "evidenceIds": ["Q1:summary:0001"],
            },
            {
                "eventId": "event:b",
                "questId": 2,
                "chronologyConfidence": "supported",
                "chronologyReasons": ["typed-successor"],
                "evidenceIds": ["Q2:summary:0001"],
            },
        )

        self.assertEqual("continuous", assessment["status"])
        self.assertEqual(["typed-successor"], assessment["reasons"])

    def test_confirmed_cutscene_order_requires_same_cutscene_identity(self):
        different_cutscenes = assess_transition(
            {
                "eventId": "event:C100:1",
                "sequence": 1,
                "kind": "cutscene",
                "questId": 1,
                "chronologyConfidence": "confirmed",
                "chronologyReasons": ["confirmed-cutscene-order"],
                "evidenceIds": ["C100:dialogue:0001"],
            },
            {
                "eventId": "event:C200:1",
                "sequence": 2,
                "kind": "cutscene",
                "questId": 2,
                "chronologyConfidence": "confirmed",
                "chronologyReasons": ["confirmed-cutscene-order"],
                "evidenceIds": ["C200:dialogue:0001"],
            },
        )
        same_cutscene = assess_transition(
            {
                "eventId": "event:C100:1",
                "sequence": 1,
                "kind": "cutscene",
                "questId": 1,
                "chronologyConfidence": "confirmed",
                "chronologyReasons": ["confirmed-cutscene-order"],
                "evidenceIds": ["C100:dialogue:0001"],
            },
            {
                "eventId": "event:C100:2",
                "sequence": 2,
                "kind": "cutscene",
                "questId": 2,
                "chronologyConfidence": "confirmed",
                "chronologyReasons": ["confirmed-cutscene-order"],
                "evidenceIds": ["C100:dialogue:0002"],
            },
        )

        self.assertNotEqual("continuous", different_cutscenes["status"])
        self.assertNotIn(
            "confirmed-cutscene-order",
            different_cutscenes["reasons"],
        )
        self.assertEqual("continuous", same_cutscene["status"])
        self.assertIn(
            "confirmed-cutscene-order",
            same_cutscene["reasons"],
        )

    def test_cause_effect_text_is_strong_even_without_source_order(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "questId": 1,
                "chronologyConfidence": "candidate",
                "evidenceIds": ["Q1:summary:0001"],
            },
            {
                "eventId": "event:b",
                "questId": 2,
                "chronologyConfidence": "candidate",
                "evidenceIds": ["Q2:summary:0001"],
            },
            previous_text="敌人被击退后，众人继续追赶。",
        )

        self.assertEqual("continuous", assessment["status"])
        self.assertEqual(["cause-effect-text"], assessment["reasons"])

    def test_dialogue_bridge_requires_substantive_supported_destination(self):
        generic_destinations = (
            ("到达这里后就来找我吧。", "这里"),
            ("进入内部后继续调查。", "内部"),
            ("前往森林的。", "森林的"),
            ("前往圣疗殿堂的方法。", "圣疗殿堂的方法"),
        )
        for previous_text, destination in generic_destinations:
            with self.subTest(destination=destination):
                assessment = assess_transition(
                    {
                        "eventId": "event:a",
                        "questId": 1,
                        "chronologyConfidence": "supported",
                        "evidenceIds": ["Q1:dialogue:0001"],
                    },
                    {
                        "eventId": "event:b",
                        "questId": 2,
                        "chronologyConfidence": "supported",
                        "chronologyReasons": ["main-storyline-order"],
                        "evidenceIds": ["Q2:summary:0001"],
                    },
                    previous_text=previous_text,
                    current_text=f"{destination}出现在前方。",
                    context={
                        "previousDialogueSupported": True,
                        "currentTitle": destination,
                        "currentEvidenceText": destination,
                    },
                )

                self.assertEqual("inferred", assessment["status"])
                self.assertNotIn(
                    "explicit-dialogue-bridge",
                    assessment["reasons"],
                )

    def test_boundary_dialogue_bridge_accepts_supported_destination(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "questId": 1,
                "chronologyConfidence": "supported",
                "evidenceIds": ["Q1:dialogue:0001"],
            },
            {
                "eventId": "event:b",
                "questId": 2,
                "chronologyConfidence": "supported",
                "evidenceIds": ["Q2:summary:0001"],
            },
            previous_text="我们现在前往莱恩哈特。",
            current_text="莱恩哈特的城门出现在前方。",
            context={
                "previousDialogueSupported": True,
                "currentTitle": "抵达莱恩哈特",
                "currentEvidenceText": "冒险家抵达莱恩哈特。",
            },
        )

        self.assertEqual("continuous", assessment["status"])
        self.assertIn("explicit-dialogue-bridge", assessment["reasons"])

    def test_weak_candidate_order_is_discontinuous(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "questId": 1,
                "zoneId": 10212,
                "chronologyConfidence": "candidate",
                "evidenceIds": ["Q1:summary:0001"],
            },
            {
                "eventId": "event:b",
                "questId": 2,
                "zoneId": 10212,
                "chronologyConfidence": "candidate",
                "evidenceIds": ["Q2:summary:0001"],
            },
        )

        self.assertEqual("discontinuous", assessment["status"])
        self.assertEqual(["shared-zone"], assessment["reasons"])

    def test_no_supported_order_is_discontinuous_with_known_reason(self):
        assessment = assess_transition(
            {
                "eventId": "event:a",
                "questId": 1,
                "chronologyConfidence": "candidate",
                "evidenceIds": ["Q1:summary:0001"],
            },
            {
                "eventId": "event:b",
                "questId": 2,
                "chronologyConfidence": "candidate",
                "evidenceIds": ["Q2:summary:0001"],
            },
        )

        self.assertEqual("discontinuous", assessment["status"])
        self.assertEqual(["no-supported-order"], assessment["reasons"])

    def test_rejects_duplicate_evidence_ids(self):
        duplicate = valid_override()
        document = override_document([duplicate, dict(duplicate)])

        with self.assertRaisesRegex(ValueError, "duplicate evidenceId"):
            self.load_document(document)

    def test_rejects_invalid_roles(self):
        for role in ("flash-forward", ["preamble"]):
            with self.subTest(role=role):
                document = override_document([valid_override(role=role)])

                with self.assertRaisesRegex(ValueError, "role"):
                    self.load_document(document)

    def test_rejects_blank_reason_zh(self):
        document = override_document([valid_override(reason_zh="  ")])

        with self.assertRaisesRegex(ValueError, "reasonZh"):
            self.load_document(document)

    def test_accepts_known_destination_chapter_ids(self):
        for destination in (None, "0", "10", "4+19"):
            with self.subTest(destination=destination):
                overrides = self.load_document(
                    override_document(
                        [
                            valid_override(
                                destination_chapter_id=destination,
                            )
                        ]
                    )
                )

                self.assertEqual(
                    destination,
                    overrides["Q201001:summary:0001"][
                        "destinationChapterId"
                    ],
                )

    def test_rejects_invalid_destination_chapter_ids(self):
        invalid_destinations: tuple[object, ...] = (
            "",
            "01",
            "-1",
            "1+0",
            "1++2",
            "999999",
            "19+4",
            "１０",
            "١٠",
            "1０",
            1,
        )
        for destination in invalid_destinations:
            with self.subTest(destination=destination):
                document = override_document(
                    [
                        valid_override(
                            destination_chapter_id=destination,
                        )
                    ]
                )
                with self.assertRaisesRegex(
                    ValueError,
                    "destinationChapterId",
                ):
                    self.load_document(document)

    def test_rejects_padded_evidence_ids(self):
        for evidence_id in (
            " Q201001:summary:0001",
            "Q201001:summary:0001 ",
        ):
            with self.subTest(evidence_id=evidence_id):
                document = override_document(
                    [valid_override(evidence_id=evidence_id)]
                )

                with self.assertRaisesRegex(ValueError, "evidenceId"):
                    self.load_document(document)

    def test_classification_rejects_invalid_manual_overrides(self):
        invalid_overrides = (
            valid_override(role=123),
            valid_override(destination_chapter_id=10),
            valid_override(destination_chapter_id="999999"),
        )
        for override in invalid_overrides:
            with self.subTest(override=override):
                with self.assertRaises(ValueError):
                    classify_temporal_role(
                        {
                            "evidenceId": "Q201001:summary:0001",
                            "kind": "summary",
                        },
                        overrides={
                            "Q201001:summary:0001": override,
                        },
                    )


if __name__ == "__main__":
    unittest.main()
