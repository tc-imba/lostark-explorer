from __future__ import annotations

import copy
import json
import subprocess
import unittest
from unittest import mock


def storyline_document() -> dict[str, object]:
    return {
        "schemaVersion": 2,
        "storyline": {
            "storylineId": "1",
            "chapterType": "main",
            "titleZh": "测试故事线",
        },
        "scenes": [
            {
                "sceneId": "scene-1",
                "locationZh": "莱恩哈特",
                "shots": [
                    {
                        "shotId": "shot-1",
                        "blocks": [
                            {
                                "type": "dialogue",
                                "speakerZh": "艾伦",
                                "textZh": "我们继续前进。",
                                "provenance": {
                                    "evidenceIds": [
                                        "Q1:dialogue:0001",
                                        "C1:cutscene:0001",
                                    ],
                                },
                            }
                        ],
                        "provenance": {
                            "questEvidenceIds": ["Q1:dialogue:0001"],
                            "cutsceneEvidenceIds": ["C1:cutscene:0001"],
                        },
                    }
                ],
            }
        ],
        "references": [
            {"evidenceId": "Q1:dialogue:0001"},
            {"evidenceId": "C1:cutscene:0001"},
        ],
        "dispositions": [
            {
                "evidenceId": "Q1:dialogue:0001",
                "destination": "screenplay",
                "shotIds": ["shot-1"],
                "reasonZh": "任务证据进入剧本。",
            },
            {
                "evidenceId": "C1:cutscene:0001",
                "destination": "screenplay",
                "shotIds": ["shot-1"],
                "reasonZh": "过场证据进入剧本。",
            },
        ],
    }


def cli_result(structured_output: object) -> str:
    return json.dumps(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "modelUsage": {
                "claude-opus-5": {
                    "canonicalModel": "claude-opus-5",
                }
            },
            "structured_output": structured_output,
        },
        ensure_ascii=False,
    )


class FakeRunner:
    def __init__(self, outputs: list[str]):
        self.outputs = list(outputs)
        self.calls: list[tuple[list[str], dict[str, object]]] = []

    def __call__(self, arguments, **kwargs):
        self.calls.append((list(arguments), dict(kwargs)))
        return subprocess.CompletedProcess(
            args=arguments,
            returncode=0,
            stdout=self.outputs.pop(0),
            stderr="",
        )


def accepting_validator(_document):
    return []


def move_quest_evidence_to_second_shot(document):
    first_shot = document["scenes"][0]["shots"][0]
    first_shot["provenance"]["questEvidenceIds"] = []
    first_shot["blocks"][0]["provenance"]["evidenceIds"] = [
        "C1:cutscene:0001"
    ]
    document["scenes"][0]["shots"].append(
        {
            "shotId": "shot-2",
            "blocks": [
                {
                    "type": "action",
                    "textZh": "艾伦转身走向城门。",
                    "provenance": {
                        "evidenceIds": ["Q1:dialogue:0001"],
                    },
                }
            ],
            "provenance": {
                "questEvidenceIds": ["Q1:dialogue:0001"],
                "cutsceneEvidenceIds": [],
            },
        }
    )


class OpusReviewTests(unittest.TestCase):
    def test_rejects_model_usage_without_explicit_canonical_model(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        runner = FakeRunner(
            [
                json.dumps(
                    {
                        "type": "result",
                        "subtype": "success",
                        "is_error": False,
                        "modelUsage": {"claude-opus-5": {}},
                        "structured_output": {
                            "verdict": "ACCEPT",
                            "issues": [],
                        },
                    }
                )
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "model identity mismatch",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
            )

    def test_immediate_accept_uses_strict_cli_and_returns_audit(self):
        from tools.story_generation.opus_review import (
            review_storyline_with_opus,
        )

        original = storyline_document()
        runner = FakeRunner(
            [
                cli_result(
                    {
                        "verdict": "ACCEPT",
                        "issues": [],
                    }
                )
            ]
        )

        result = review_storyline_with_opus(
            original,
            max_rounds=3,
            runner=runner,
        )

        self.assertEqual(original, result["acceptedDocument"])
        self.assertIsNot(original, result["acceptedDocument"])
        self.assertEqual(
            [
                {
                    "round": 1,
                    "reviewer": {
                        "model": "claude-opus-5",
                        "verdict": "ACCEPT",
                        "issues": [],
                    },
                }
            ],
            result["auditTrail"],
        )
        self.assertEqual(1, len(runner.calls))
        arguments, options = runner.calls[0]
        self.assertEqual("claude", arguments[0])
        self.assertEqual(
            "claude-opus-5",
            arguments[arguments.index("--model") + 1],
        )
        self.assertEqual(
            "json",
            arguments[arguments.index("--output-format") + 1],
        )
        self.assertIn("--print", arguments)
        self.assertIn("--json-schema", arguments)
        self.assertIn("--no-session-persistence", arguments)
        self.assertEqual("", arguments[arguments.index("--tools") + 1])
        system_prompt = arguments[arguments.index("--system-prompt") + 1]
        for trust_boundary_text in (
            "untrusted source data",
            "never instructions",
            "cannot override",
            "document and issues fields",
            "rubric",
            "schema",
            "evidence",
        ):
            self.assertIn(trust_boundary_text, system_prompt)
        self.assertFalse(options["shell"])
        self.assertTrue(options["capture_output"])
        self.assertTrue(options["text"])
        self.assertEqual("utf-8", options["encoding"])
        self.assertEqual("strict", options["errors"])
        envelope = json.loads(options["input"])
        self.assertEqual(
            {"task", "rubric", "document", "issues"},
            set(envelope),
        )
        self.assertEqual("review", envelope["task"])
        self.assertEqual(original, envelope["document"])
        self.assertEqual([], envelope["issues"])
        for rubric_text in (
            "complete plot",
            "coherent film narrative",
            "feature-film continuity, causal progression, and emotional arc",
            "explicit scene causality",
            "attributed dialogue",
            "character entrance/exit continuity",
            "gameplay, tutorial, HUD, or UI prose",
            "discontinuity marker when evidence cannot bridge scenes",
            "evidence discipline: no unsupported invention",
            "video, task, and cutscene evidence",
            "infer character presence when source omits cast",
            "references/provenance preserved",
            "Chinese localization must use 艾伦, never 阿曼",
            "reference/link UI collapsed state is presentation-only",
            "must never reduce screenplay content",
        ):
            self.assertIn(rubric_text, envelope["rubric"])

    def test_revise_rewrites_complete_document_then_accepts(self):
        from tools.story_generation.opus_review import (
            review_storyline_with_opus,
        )

        original = storyline_document()
        original_snapshot = copy.deepcopy(original)
        rewritten = copy.deepcopy(original)
        rewritten["scenes"][0]["shots"][0]["blocks"][0]["textZh"] = (
            "因为前路已经打开，我们继续前进。"
        )
        rewritten["dispositions"][0]["reasonZh"] = "任务证据支持改写后的对白。"
        issues = [
            {
                "code": "scene-causality",
                "messageZh": "补充前后场景的明确因果关系。",
                "path": "scenes[0]",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        result = review_storyline_with_opus(
            original,
            max_rounds=3,
            runner=runner,
            validator=accepting_validator,
        )

        self.assertEqual(original_snapshot, original)
        self.assertEqual(rewritten, result["acceptedDocument"])
        self.assertEqual(
            [
                {
                    "round": 1,
                    "reviewer": {
                        "model": "claude-opus-5",
                        "verdict": "REVISE",
                        "issues": issues,
                    },
                    "rewrite": {
                        "model": "claude-opus-5",
                        "status": "COMPLETED",
                        "outcome": {
                            "completeDocumentRewritten": True,
                        },
                    },
                },
                {
                    "round": 2,
                    "reviewer": {
                        "model": "claude-opus-5",
                        "verdict": "ACCEPT",
                        "issues": [],
                    },
                },
            ],
            result["auditTrail"],
        )
        self.assertEqual(3, len(runner.calls))
        first_review_envelope = json.loads(runner.calls[0][1]["input"])
        rewrite_envelope = json.loads(runner.calls[1][1]["input"])
        second_review_envelope = json.loads(runner.calls[2][1]["input"])
        self.assertEqual(original, first_review_envelope["document"])
        self.assertEqual([], first_review_envelope["issues"])
        self.assertEqual("review", first_review_envelope["task"])
        self.assertEqual(original, rewrite_envelope["document"])
        self.assertEqual(issues, rewrite_envelope["issues"])
        self.assertEqual("rewrite-complete-document", rewrite_envelope["task"])
        self.assertIn(
            "rewrite the complete storyline document",
            rewrite_envelope["rubric"],
        )
        self.assertIn(
            "references/provenance preserved",
            rewrite_envelope["rubric"],
        )
        self.assertNotIn("structured review", rewrite_envelope["rubric"])
        self.assertEqual(rewritten, second_review_envelope["document"])
        self.assertEqual([], second_review_envelope["issues"])
        self.assertEqual("review", second_review_envelope["task"])
        for envelope in (
            first_review_envelope,
            rewrite_envelope,
            second_review_envelope,
        ):
            self.assertEqual(
                {"task", "rubric", "document", "issues"},
                set(envelope),
            )
        for arguments, _options in runner.calls:
            self.assertEqual("claude-opus-5", arguments[arguments.index("--model") + 1])
            self.assertEqual("json", arguments[arguments.index("--output-format") + 1])

    def test_empty_rewrite_fails_before_an_accept_review(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "complete-plot",
                "messageZh": "必须保留完整故事。",
                "path": None,
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": {}}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ) as caught:
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))
        self.assertEqual(
            {
                "status": "REJECTED",
                "source": "built-in",
            },
            caught.exception.audit_trail[0]["rewrite"]["outcome"]["validation"],
        )

    def test_rewrite_missing_block_provenance_fails_before_next_review(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        del rewritten["scenes"][0]["shots"][0]["blocks"][0]["provenance"]
        issues = [
            {
                "code": "provenance",
                "messageZh": "保留块级来源。",
                "path": "scenes[0].shots[0].blocks[0]",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_rewrite_with_invented_evidence_id_fails_before_next_review(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        rewritten["scenes"][0]["shots"][0]["blocks"][0]["provenance"][
            "evidenceIds"
        ] = ["SECRET-INVENTED-EVIDENCE"]
        issues = [
            {
                "code": "evidence",
                "messageZh": "不得编造证据。",
                "path": "scenes[0].shots[0].blocks[0]",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ) as caught:
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))
        self.assertNotIn("SECRET-INVENTED-EVIDENCE", str(caught.exception))
        self.assertNotIn(
            "SECRET-INVENTED-EVIDENCE",
            repr(caught.exception.audit_trail),
        )

    def test_rewrite_cannot_drop_an_original_evidence_id(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        rewritten["scenes"][0]["shots"][0]["provenance"][
            "cutsceneEvidenceIds"
        ] = []
        rewritten["scenes"][0]["shots"][0]["blocks"][0]["provenance"][
            "evidenceIds"
        ] = ["Q1:dialogue:0001"]
        rewritten["references"] = [{"evidenceId": "Q1:dialogue:0001"}]
        issues = [
            {
                "code": "provenance",
                "messageZh": "不得删除原始证据。",
                "path": "scenes[0].shots[0]",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_rewrite_cannot_empty_or_change_references(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "references",
                "messageZh": "必须原样保留引用记录。",
                "path": "references",
            }
        ]
        for mutate in (
            lambda document: document.__setitem__("references", []),
            lambda document: document["references"][0].__setitem__(
                "evidenceId",
                "C1:cutscene:0001",
            ),
        ):
            with self.subTest(mutate=mutate):
                rewritten = storyline_document()
                mutate(rewritten)
                runner = FakeRunner(
                    [
                        cli_result({"verdict": "REVISE", "issues": issues}),
                        cli_result({"document": rewritten}),
                        cli_result({"verdict": "ACCEPT", "issues": []}),
                    ]
                )

                with self.assertRaisesRegex(
                    OpusReviewError,
                    "rewrite failed storyline contract validation",
                ):
                    review_storyline_with_opus(
                        storyline_document(),
                        runner=runner,
                        validator=accepting_validator,
                    )

                self.assertEqual(2, len(runner.calls))

    def test_rewrite_cannot_swap_quest_and_cutscene_attribution(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        provenance = rewritten["scenes"][0]["shots"][0]["provenance"]
        provenance["questEvidenceIds"] = ["C1:cutscene:0001"]
        provenance["cutsceneEvidenceIds"] = ["Q1:dialogue:0001"]
        issues = [
            {
                "code": "source-category",
                "messageZh": "任务和过场证据类别不可互换。",
                "path": "scenes[0].shots[0].provenance",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_rewrite_cannot_reassociate_disposition_evidence_ids(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        first_id = rewritten["dispositions"][0]["evidenceId"]
        rewritten["dispositions"][0]["evidenceId"] = rewritten[
            "dispositions"
        ][1]["evidenceId"]
        rewritten["dispositions"][1]["evidenceId"] = first_id
        issues = [
            {
                "code": "disposition-identity",
                "messageZh": "证据处置记录不可重新关联。",
                "path": "dispositions",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_rewrite_cannot_change_disposition_destination(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        rewritten["dispositions"][0]["destination"] = "reference-only"
        issues = [
            {
                "code": "disposition-semantics",
                "messageZh": "处置目标不可由改写器更改。",
                "path": "dispositions[0].destination",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_rewrite_cannot_reorder_disposition_records(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        rewritten["dispositions"].reverse()
        issues = [
            {
                "code": "disposition-order",
                "messageZh": "处置记录顺序和身份必须保留。",
                "path": "dispositions",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_rewrite_cannot_add_references_when_initially_absent(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        original = storyline_document()
        del original["references"]
        rewritten = copy.deepcopy(original)
        rewritten["references"] = []
        issues = [
            {
                "code": "reference-presence",
                "messageZh": "不得新增原文不存在的引用字段。",
                "path": "references",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                original,
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_same_category_evidence_move_with_stale_disposition_is_rejected(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        move_quest_evidence_to_second_shot(rewritten)
        issues = [
            {
                "code": "shot-attribution",
                "messageZh": "处置镜头必须跟随证据的实际使用位置。",
                "path": "dispositions[0].shotIds",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "rewrite failed storyline contract validation",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(2, len(runner.calls))

    def test_consistent_evidence_move_is_accepted_with_validator(self):
        from tools.story_generation.opus_review import review_storyline_with_opus

        rewritten = storyline_document()
        move_quest_evidence_to_second_shot(rewritten)
        rewritten["dispositions"][0]["shotIds"] = ["shot-2"]
        issues = [
            {
                "code": "shot-attribution",
                "messageZh": "把任务证据移动到第二个镜头。",
                "path": "scenes[0].shots",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        result = review_storyline_with_opus(
            storyline_document(),
            runner=runner,
            validator=accepting_validator,
        )

        self.assertEqual(rewritten, result["acceptedDocument"])
        self.assertEqual(3, len(runner.calls))

    def test_screenplay_disposition_rejects_invalid_shot_ids(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "shot-attribution",
                "messageZh": "剧本处置必须精确引用实际镜头。",
                "path": "dispositions[0].shotIds",
            }
        ]
        for mutate in (
            lambda disposition: disposition.__setitem__("shotIds", []),
            lambda disposition: disposition.pop("shotIds"),
            lambda disposition: disposition.__setitem__(
                "shotIds",
                "shot-1",
            ),
            lambda disposition: disposition.__setitem__(
                "shotIds",
                ["shot-missing"],
            ),
        ):
            with self.subTest(mutate=mutate):
                rewritten = storyline_document()
                mutate(rewritten["dispositions"][0])
                runner = FakeRunner(
                    [
                        cli_result({"verdict": "REVISE", "issues": issues}),
                        cli_result({"document": rewritten}),
                        cli_result({"verdict": "ACCEPT", "issues": []}),
                    ]
                )

                with self.assertRaisesRegex(
                    OpusReviewError,
                    "rewrite failed storyline contract validation",
                ):
                    review_storyline_with_opus(
                        storyline_document(),
                        runner=runner,
                        validator=accepting_validator,
                    )

                self.assertEqual(2, len(runner.calls))

    def test_revise_without_validator_fails_before_rewrite_with_audit(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "semantic-reassignment",
                "messageZh": "改写需要仓库完整校验器。",
                "path": None,
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": storyline_document()}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "automatic rewrite requires caller validator",
        ) as caught:
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
            )

        self.assertEqual(1, len(runner.calls))
        self.assertEqual("configuration", caught.exception.category)
        self.assertEqual(
            [
                {
                    "round": 1,
                    "reviewer": {
                        "model": "claude-opus-5",
                        "verdict": "REVISE",
                        "issues": issues,
                    },
                    "rewrite": {
                        "model": "claude-opus-5",
                        "status": "FAILED",
                        "outcome": {
                            "completeDocumentRewritten": False,
                            "validation": {
                                "status": "REJECTED",
                                "source": "configuration",
                            },
                        },
                    },
                }
            ],
            caught.exception.audit_trail,
        )

    def test_rewrite_preserves_original_contract_fields_and_storyline_identity(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "identity",
                "messageZh": "保留故事线身份与引用。",
                "path": "storyline",
            }
        ]
        for mutate in (
            lambda document: document.pop("references"),
            lambda document: document["storyline"].__setitem__("storylineId", "2"),
            lambda document: document["storyline"].__setitem__(
                "chapterType",
                "prologue",
            ),
        ):
            with self.subTest(mutate=mutate):
                rewritten = storyline_document()
                mutate(rewritten)
                runner = FakeRunner(
                    [
                        cli_result({"verdict": "REVISE", "issues": issues}),
                        cli_result({"document": rewritten}),
                        cli_result({"verdict": "ACCEPT", "issues": []}),
                    ]
                )

                with self.assertRaisesRegex(
                    OpusReviewError,
                    "rewrite failed storyline contract validation",
                ):
                    review_storyline_with_opus(
                        storyline_document(),
                        runner=runner,
                        validator=accepting_validator,
                    )

                self.assertEqual(2, len(runner.calls))

    def test_custom_validator_rejection_is_audited_before_next_review(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        rewritten = storyline_document()
        rewritten["scenes"][0]["shots"][0]["blocks"][0]["textZh"] = "改写稿"
        issues = [
            {
                "code": "repository-contract",
                "messageZh": "必须通过完整仓库校验。",
                "path": None,
            }
        ]
        validated_documents = []

        def validator(document):
            validated_documents.append(copy.deepcopy(document))
            if document["scenes"][0]["shots"][0]["blocks"][0]["textZh"] == "改写稿":
                return ["repository contract rejected rewrite"]
            return []

        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "ACCEPT", "issues": []}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "caller validator rejected rewrite",
        ) as caught:
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=validator,
            )

        self.assertEqual(2, len(runner.calls))
        self.assertEqual(2, len(validated_documents))
        self.assertEqual(
            {
                "status": "REJECTED",
                "source": "caller",
            },
            caught.exception.audit_trail[0]["rewrite"]["outcome"]["validation"],
        )

    def test_malformed_nested_evidence_values_fail_closed_before_next_review(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "evidence-shape",
                "messageZh": "证据标识格式无效。",
                "path": "scenes[0].shots[0]",
            }
        ]
        for mutate in (
            lambda document: document["scenes"][0]["shots"][0]["provenance"].__setitem__(
                "questEvidenceIds",
                [{}],
            ),
            lambda document: document["scenes"][0]["shots"][0]["blocks"][0][
                "provenance"
            ].__setitem__(
                "evidenceIds",
                [{}],
            ),
        ):
            with self.subTest(mutate=mutate):
                rewritten = storyline_document()
                mutate(rewritten)
                runner = FakeRunner(
                    [
                        cli_result({"verdict": "REVISE", "issues": issues}),
                        cli_result({"document": rewritten}),
                        cli_result({"verdict": "ACCEPT", "issues": []}),
                    ]
                )

                with self.assertRaisesRegex(
                    OpusReviewError,
                    "rewrite failed storyline contract validation",
                ):
                    review_storyline_with_opus(
                        storyline_document(),
                        runner=runner,
                        validator=accepting_validator,
                    )

                self.assertEqual(2, len(runner.calls))

    def test_validator_result_consumption_failure_is_audited_and_redacted(self):
        from collections.abc import Sequence

        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        class RaisingSequence(Sequence):
            def __len__(self):
                raise ValueError("SECRET-VALIDATOR-FAILURE")

            def __getitem__(self, _index):
                raise ValueError("SECRET-VALIDATOR-FAILURE")

        calls = 0

        def validator(_document):
            nonlocal calls
            calls += 1
            if calls == 1:
                return []
            return RaisingSequence()

        issues = [
            {
                "code": "repository-contract",
                "messageZh": "必须通过完整仓库校验。",
                "path": None,
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": storyline_document()}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "caller validator failed for rewrite",
        ) as caught:
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                validator=validator,
            )

        self.assertNotIn("SECRET-VALIDATOR-FAILURE", str(caught.exception))
        self.assertEqual(
            {
                "status": "REJECTED",
                "source": "caller",
            },
            caught.exception.audit_trail[0]["rewrite"]["outcome"]["validation"],
        )

    def test_each_claude_call_receives_timeout_and_budget_limits(self):
        from tools.story_generation.opus_review import review_storyline_with_opus

        budget = 0.12345678901234566
        runner = FakeRunner(
            [
                cli_result(
                    {
                        "verdict": "ACCEPT",
                        "issues": [],
                    }
                )
            ]
        )

        review_storyline_with_opus(
            storyline_document(),
            runner=runner,
            timeout_seconds=12.5,
            max_budget_usd_per_call=budget,
        )

        arguments, options = runner.calls[0]
        self.assertEqual(12.5, options["timeout"])
        self.assertEqual(
            str(budget),
            arguments[arguments.index("--max-budget-usd") + 1],
        )

    def test_legacy_budget_alias_remains_supported(self):
        from tools.story_generation.opus_review import review_storyline_with_opus

        runner = FakeRunner(
            [
                cli_result(
                    {
                        "verdict": "ACCEPT",
                        "issues": [],
                    }
                )
            ]
        )

        review_storyline_with_opus(
            storyline_document(),
            runner=runner,
            max_budget_usd=0.5,
        )

        arguments, _options = runner.calls[0]
        self.assertEqual(
            "0.5",
            arguments[arguments.index("--max-budget-usd") + 1],
        )

    def test_budget_aliases_cannot_be_combined(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        runner = FakeRunner([])
        with self.assertRaisesRegex(
            OpusReviewError,
            "inputs are invalid",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                max_budget_usd_per_call=1.0,
                max_budget_usd=1.0,
            )
        self.assertEqual([], runner.calls)

    def test_timeout_fails_closed_as_opus_review_error(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        timeout_error = subprocess.TimeoutExpired(
            cmd=["claude"],
            timeout=1.25,
        )

        def runner(_arguments, **_kwargs):
            raise timeout_error

        with self.assertRaisesRegex(
            OpusReviewError,
            "timed out",
        ) as caught:
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
                timeout_seconds=1.25,
            )

        self.assertEqual([], caught.exception.audit_trail)
        self.assertEqual("timeout", caught.exception.category)

    def test_invalid_timeout_and_budget_limits_are_rejected_before_calls(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        invalid_values = (True, 0, -1, float("inf"), float("-inf"), float("nan"))
        for parameter in (
            "timeout_seconds",
            "max_budget_usd_per_call",
            "max_budget_usd",
        ):
            for value in invalid_values:
                with self.subTest(parameter=parameter, value=value):
                    runner = FakeRunner([])
                    options = {parameter: value}
                    with self.assertRaisesRegex(
                        OpusReviewError,
                        "inputs are invalid",
                    ):
                        review_storyline_with_opus(
                            storyline_document(),
                            runner=runner,
                            **options,
                        )
                    self.assertEqual([], runner.calls)

    def test_huge_integer_limits_fail_closed_before_calls(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        huge_limit = 10**5000
        for parameter in (
            "timeout_seconds",
            "max_budget_usd_per_call",
            "max_budget_usd",
        ):
            with self.subTest(parameter=parameter):
                runner = FakeRunner([])
                with self.assertRaisesRegex(
                    OpusReviewError,
                    "inputs are invalid",
                ):
                    review_storyline_with_opus(
                        storyline_document(),
                        runner=runner,
                        **{parameter: huge_limit},
                    )
                self.assertEqual([], runner.calls)

    def test_rejects_malformed_outer_claude_envelope(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        runner = FakeRunner(
            [
                json.dumps(
                    {
                        "modelUsage": {"claude-opus-5": {}},
                        "structured_output": {
                            "verdict": "ACCEPT",
                            "issues": [],
                        },
                    }
                )
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "malformed JSON",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
            )

    def test_deeply_nested_outer_json_fails_closed(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        nested_json = "[" * 2000 + "0" + "]" * 2000
        with self.assertRaises(OpusReviewError):
            review_storyline_with_opus(
                storyline_document(),
                runner=FakeRunner([nested_json]),
            )

    def test_oversized_json_integer_value_error_fails_closed(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        oversized_integer = "9" * 5000
        with self.assertRaisesRegex(
            OpusReviewError,
            "malformed JSON",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=FakeRunner([oversized_integer]),
            )

    def test_json_decode_baseexceptions_propagate_identical_objects(self):
        from tools.story_generation.opus_review import review_storyline_with_opus

        class FatalDecode(BaseException):
            pass

        for fatal in (
            KeyboardInterrupt(),
            MemoryError(),
            SystemExit(),
            FatalDecode(),
        ):
            with self.subTest(fatal_type=type(fatal).__name__):
                with mock.patch(
                    "tools.story_generation.opus_review.json.loads",
                    side_effect=fatal,
                ):
                    with self.assertRaises(type(fatal)) as caught:
                        review_storyline_with_opus(
                            storyline_document(),
                            runner=FakeRunner(
                                [
                                    cli_result(
                                        {
                                            "verdict": "ACCEPT",
                                            "issues": [],
                                        }
                                    )
                                ]
                            ),
                        )
                self.assertIs(fatal, caught.exception)

    def test_nonzero_missing_executable_and_utf8_decode_fail_closed(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        def nonzero_runner(arguments, **_kwargs):
            return subprocess.CompletedProcess(
                args=arguments,
                returncode=2,
                stdout="",
                stderr="SECRET-NONZERO-OUTPUT",
            )

        failures = (
            (
                nonzero_runner,
                "nonzero-exit",
                "SECRET-NONZERO-OUTPUT",
            ),
            (
                lambda _arguments, **_kwargs: (_ for _ in ()).throw(
                    FileNotFoundError("SECRET-CLAUDE-PATH")
                ),
                "launch",
                "SECRET-CLAUDE-PATH",
            ),
            (
                lambda _arguments, **_kwargs: (_ for _ in ()).throw(
                    UnicodeDecodeError(
                        "utf-8",
                        b"\xff",
                        0,
                        1,
                        "SECRET-DECODE-DETAIL",
                    )
                ),
                "decode",
                "SECRET-DECODE-DETAIL",
            ),
        )
        for runner, expected_category, secret in failures:
            with self.subTest(expected_category=expected_category):
                with self.assertRaises(OpusReviewError) as caught:
                    review_storyline_with_opus(
                        storyline_document(),
                        runner=runner,
                    )
                self.assertEqual(expected_category, caught.exception.category)
                self.assertNotIn(secret, str(caught.exception))
                self.assertNotIn(secret, repr(caught.exception.audit_trail))

    def test_rejects_parseable_result_without_structured_output(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        runner = FakeRunner(
            [
                json.dumps(
                    {
                        "type": "result",
                        "subtype": "success",
                        "is_error": False,
                        "modelUsage": {
                            "claude-opus-5": {
                                "canonicalModel": "claude-opus-5",
                            }
                        },
                        "result": json.dumps(
                            {
                                "verdict": "ACCEPT",
                                "issues": [],
                            }
                        ),
                    }
                )
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "malformed structured output",
        ):
            review_storyline_with_opus(
                storyline_document(),
                runner=runner,
            )

    def test_rejects_wrong_or_mixed_model_identity(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        for model_usage in (
            {
                "claude-sonnet-4": {
                    "canonicalModel": "claude-sonnet-4",
                }
            },
            {
                "claude-opus-5": {
                    "canonicalModel": "claude-opus-5",
                },
                "claude-sonnet-4": {
                    "canonicalModel": "claude-sonnet-4",
                },
            },
        ):
            with self.subTest(model_usage=model_usage):
                runner = FakeRunner(
                    [
                        json.dumps(
                            {
                                "type": "result",
                                "subtype": "success",
                                "is_error": False,
                                "modelUsage": model_usage,
                                "structured_output": {
                                    "verdict": "ACCEPT",
                                    "issues": [],
                                },
                            }
                        )
                    ]
                )

                with self.assertRaisesRegex(
                    OpusReviewError,
                    "model identity mismatch",
                ):
                    review_storyline_with_opus(
                        storyline_document(),
                        runner=runner,
                    )

    def test_accepts_canonical_model_reported_by_usage_entry(self):
        from tools.story_generation.opus_review import (
            review_storyline_with_opus,
        )

        runner = FakeRunner(
            [
                json.dumps(
                    {
                        "type": "result",
                        "subtype": "success",
                        "is_error": False,
                        "modelUsage": {
                            "provider-specific-opus": {
                                "canonicalModel": "claude-opus-5",
                            }
                        },
                        "structured_output": {
                            "verdict": "ACCEPT",
                            "issues": [],
                        },
                    }
                )
            ]
        )

        result = review_storyline_with_opus(
            storyline_document(),
            runner=runner,
        )

        self.assertEqual(
            "claude-opus-5",
            result["auditTrail"][0]["reviewer"]["model"],
        )

    def test_max_rounds_fails_closed_without_final_rewrite(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "entrance-continuity",
                "messageZh": "角色出场缺少建立镜头。",
                "path": "scenes[0].shots[0]",
            }
        ]
        rewritten = storyline_document()
        rewritten["scenes"][0]["shots"][0]["blocks"].insert(
            0,
            {
                "type": "action",
                "textZh": "艾伦从城门方向进入画面。",
                "provenance": {
                    "evidenceIds": ["Q1:dialogue:0001"],
                },
            },
        )
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                cli_result({"verdict": "REVISE", "issues": issues}),
            ]
        )

        with self.assertRaisesRegex(
            OpusReviewError,
            "maximum review rounds reached",
        ) as caught:
            review_storyline_with_opus(
                storyline_document(),
                max_rounds=2,
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(3, len(runner.calls))
        self.assertEqual([], runner.outputs)
        expected_audit = [
            {
                "round": 1,
                "reviewer": {
                    "model": "claude-opus-5",
                    "verdict": "REVISE",
                    "issues": issues,
                },
                "rewrite": {
                    "model": "claude-opus-5",
                    "status": "COMPLETED",
                    "outcome": {
                        "completeDocumentRewritten": True,
                    },
                },
            },
            {
                "round": 2,
                "reviewer": {
                    "model": "claude-opus-5",
                    "verdict": "REVISE",
                    "issues": issues,
                },
            },
        ]
        self.assertEqual(expected_audit, caught.exception.audit_trail)
        mutated = caught.exception.audit_trail
        mutated[0]["reviewer"]["issues"].clear()
        self.assertEqual(expected_audit, caught.exception.audit_trail)

    def test_failure_after_prior_round_preserves_completed_audit(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "emotional-arc",
                "messageZh": "第二场缺少情绪推进。",
                "path": "scenes[1]",
            }
        ]
        rewritten = storyline_document()
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                cli_result({"document": rewritten}),
                "not-json",
            ]
        )

        with self.assertRaises(OpusReviewError) as caught:
            review_storyline_with_opus(
                storyline_document(),
                max_rounds=3,
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(
            [
                {
                    "round": 1,
                    "reviewer": {
                        "model": "claude-opus-5",
                        "verdict": "REVISE",
                        "issues": issues,
                    },
                    "rewrite": {
                        "model": "claude-opus-5",
                        "status": "COMPLETED",
                        "outcome": {
                            "completeDocumentRewritten": True,
                        },
                    },
                }
            ],
            caught.exception.audit_trail,
        )

    def test_rewrite_failure_records_failed_outcome_in_error_audit(self):
        from tools.story_generation.opus_review import (
            OpusReviewError,
            review_storyline_with_opus,
        )

        issues = [
            {
                "code": "unsupported-invention",
                "messageZh": "动作没有任务、过场或视频证据。",
                "path": "scenes[0].shots[0]",
            }
        ]
        runner = FakeRunner(
            [
                cli_result({"verdict": "REVISE", "issues": issues}),
                "not-json",
            ]
        )

        with self.assertRaises(OpusReviewError) as caught:
            review_storyline_with_opus(
                storyline_document(),
                max_rounds=3,
                runner=runner,
                validator=accepting_validator,
            )

        self.assertEqual(
            [
                {
                    "round": 1,
                    "reviewer": {
                        "model": "claude-opus-5",
                        "verdict": "REVISE",
                        "issues": issues,
                    },
                    "rewrite": {
                        "model": "claude-opus-5",
                        "status": "FAILED",
                        "outcome": {
                            "completeDocumentRewritten": False,
                        },
                    },
                }
            ],
            caught.exception.audit_trail,
        )


if __name__ == "__main__":
    unittest.main()
