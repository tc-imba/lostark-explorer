import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from tools.story_generation.chronology_review import (
    GENERATOR_MODULE,
    GENERATOR_VERSION,
    ReviewChecklistError,
    build_review_checklist,
    main,
    verify_review_checklist,
)


def _audit_fixture():
    weak = {
        "id": "review:weak-only-transition:" + "1" * 64,
        "chapterId": "1",
        "sceneId": "scene-1-002",
        "fromSceneId": "scene-1-001",
        "toSceneId": "scene-1-002",
        "evidenceIds": [
            "Q1:summary:0001",
            "Q1:summary:0002",
        ],
        "reasonCode": "weak-only-transition",
        "messageZh": "该转场只有弱时序理由。",
    }
    unresolved = {
        "id": "review:unresolved-location:" + "2" * 64,
        "chapterId": "2",
        "sceneId": None,
        "eventId": "event:2:Q2:summary:0001",
        "evidenceIds": ["Q2:summary:0001"],
        "offendingEvidenceIds": ["Q2:visual:0001"],
        "reasonCode": "unresolved-location",
        "messageZh": "事件地点仍未解析。",
    }
    return {
        "schemaVersion": 1,
        "complete": True,
        "coverage": {
            "chapters": "23 / 23",
            "eventLedgers": "23 / 23",
        },
        "totals": {
            "reviewRequired": 2,
            "weakContinuityTransitions": 0,
            "unexplainedTransitions": 0,
        },
        "weakOnlyTransitionAttempts": [
            {
                "chapterId": "1",
                "fromSceneId": "scene-1-001",
                "toSceneId": "scene-1-002",
                "status": "inferred",
                "reasons": ["main-group-order"],
                "evidenceIds": [
                    "Q1:summary:0001",
                    "Q1:summary:0002",
                ],
            }
        ],
        "reviewRequired": [unresolved, weak],
    }


class ChronologyReviewTests(unittest.TestCase):
    def test_builds_explicit_review_for_every_audit_record(self):
        audit = _audit_fixture()

        checklist = build_review_checklist(
            audit,
            audit_path=(
                "apps/story-explorer/public/story-data/main/"
                "chronology-audit.json"
            ),
            audit_sha256="a" * 64,
        )

        self.assertEqual(1, checklist["schemaVersion"])
        self.assertEqual(GENERATOR_VERSION, checklist["generatorVersion"])
        self.assertEqual(GENERATOR_MODULE, checklist["generatorModule"])
        self.assertEqual("sha256", checklist["hashAlgorithm"])
        self.assertEqual(
            (
                "py -3 -B -m tools.story_generation.chronology_review "
                "--audit <auditPath> --output <outputPath>"
            ),
            checklist["commandTemplate"],
        )
        self.assertEqual("a" * 64, checklist["auditSha256"])
        self.assertEqual(2, checklist["generatedInputFacts"]["reviewCount"])
        self.assertEqual(
            [
                {"reasonCode": "unresolved-location", "count": 1},
                {"reasonCode": "weak-only-transition", "count": 1},
            ],
            checklist["generatedInputFacts"]["reasonCounts"],
        )
        self.assertEqual(
            [
                {"chapterId": "1", "count": 1},
                {"chapterId": "2", "count": 1},
            ],
            checklist["generatedInputFacts"]["chapterCounts"],
        )
        self.assertEqual(2, len(checklist["reviews"]))
        self.assertEqual(
            [
                (
                    item["chapterId"],
                    item["reasonCode"],
                    item["reviewId"],
                )
                for item in checklist["reviews"]
            ],
            sorted(
                (
                    item["chapterId"],
                    item["reasonCode"],
                    item["reviewId"],
                )
                for item in checklist["reviews"]
            ),
        )

        weak = next(
            item
            for item in checklist["reviews"]
            if item["reasonCode"] == "weak-only-transition"
        )
        self.assertEqual(
            "correctly-inferred / acceptable discontinuity",
            weak["disposition"],
        )
        self.assertIn("inferred", weak["rationaleZh"])
        self.assertIn("continuous", weak["rationaleZh"])
        self.assertIn("confirmed", weak["rationaleZh"])
        self.assertFalse(weak["videoEvidenceNeeded"])

        unresolved = next(
            item
            for item in checklist["reviews"]
            if item["reasonCode"] == "unresolved-location"
        )
        self.assertEqual(
            "unresolved due missing source/video",
            unresolved["disposition"],
        )
        self.assertTrue(unresolved["videoEvidenceNeeded"])

    def test_preserves_real_locator_and_evidence_fields_only_when_present(self):
        checklist = build_review_checklist(
            _audit_fixture(),
            audit_path="audit.json",
            audit_sha256="b" * 64,
        )

        weak = next(
            item
            for item in checklist["reviews"]
            if item["reasonCode"] == "weak-only-transition"
        )
        self.assertEqual("scene-1-002", weak["sceneId"])
        self.assertEqual("scene-1-001", weak["fromSceneId"])
        self.assertEqual("scene-1-002", weak["toSceneId"])
        self.assertNotIn("eventId", weak)
        self.assertNotIn("offendingEvidenceIds", weak)

        unresolved = next(
            item
            for item in checklist["reviews"]
            if item["reasonCode"] == "unresolved-location"
        )
        self.assertNotIn("sceneId", unresolved)
        self.assertEqual(
            "event:2:Q2:summary:0001",
            unresolved["eventId"],
        )
        self.assertEqual(
            ["Q2:visual:0001"],
            unresolved["offendingEvidenceIds"],
        )

    def test_input_review_order_does_not_change_generated_output(self):
        audit = _audit_fixture()
        reversed_audit = copy.deepcopy(audit)
        reversed_audit["reviewRequired"].reverse()
        reversed_audit["weakOnlyTransitionAttempts"].reverse()

        first = build_review_checklist(
            audit,
            audit_path="audit.json",
            audit_sha256="c" * 64,
        )
        second = build_review_checklist(
            reversed_audit,
            audit_path="audit.json",
            audit_sha256="c" * 64,
        )

        self.assertEqual(first, second)

    def test_unknown_reason_code_fails_closed(self):
        audit = _audit_fixture()
        audit["reviewRequired"][0]["reasonCode"] = "future-unknown-reason"

        with self.assertRaisesRegex(
            ReviewChecklistError,
            "unknown reasonCode",
        ):
            build_review_checklist(
                audit,
                audit_path="audit.json",
                audit_sha256="d" * 64,
            )

    def test_source_chronology_conflict_is_reviewed_as_intentionally_excluded(self):
        audit = _audit_fixture()
        audit["reviewRequired"].append(
            {
                "id": "review:source-chronology-conflict:" + "3" * 64,
                "chapterId": "0",
                "sceneId": None,
                "evidenceIds": ["Q1700401:summary:0001"],
                "reasonCode": "source-chronology-conflict",
                "messageZh": "该证据与更强时序来源冲突。",
            }
        )
        audit["totals"]["reviewRequired"] = 3

        checklist = build_review_checklist(
            audit,
            audit_path="audit.json",
            audit_sha256="c" * 64,
        )

        review = next(
            item
            for item in checklist["reviews"]
            if item["reasonCode"] == "source-chronology-conflict"
        )
        self.assertEqual(
            "intentionally excluded by stronger chronology",
            review["disposition"],
        )
        self.assertFalse(review["videoEvidenceNeeded"])
        self.assertIn("仅保留为来源参考", review["recommendedAction"])

    def test_weak_only_review_requires_matching_inferred_transition(self):
        audit = _audit_fixture()
        audit["weakOnlyTransitionAttempts"][0]["status"] = "continuous"

        with self.assertRaisesRegex(
            ReviewChecklistError,
            "must remain inferred",
        ):
            build_review_checklist(
                audit,
                audit_path="audit.json",
                audit_sha256="e" * 64,
            )

    def test_verify_rejects_missing_extra_and_duplicate_review_ids(self):
        audit = _audit_fixture()
        checklist = build_review_checklist(
            audit,
            audit_path="audit.json",
            audit_sha256="f" * 64,
        )
        cases = {}

        missing = copy.deepcopy(checklist)
        missing["reviews"].pop()
        cases["missing"] = missing

        extra = copy.deepcopy(checklist)
        extra_review = copy.deepcopy(extra["reviews"][0])
        extra_review["reviewId"] = "review:extra:" + "3" * 64
        extra["reviews"].append(extra_review)
        cases["extra"] = extra

        duplicate = copy.deepcopy(checklist)
        duplicate["reviews"].append(copy.deepcopy(duplicate["reviews"][0]))
        cases["duplicate"] = duplicate

        for name, malformed in cases.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(
                    ReviewChecklistError,
                    name,
                ):
                    verify_review_checklist(
                        audit,
                        malformed,
                        audit_path="audit.json",
                        audit_sha256="f" * 64,
                    )

    def test_verify_rejects_stale_audit_digest(self):
        audit = _audit_fixture()
        checklist = build_review_checklist(
            audit,
            audit_path="audit.json",
            audit_sha256="1" * 64,
        )

        with self.assertRaisesRegex(
            ReviewChecklistError,
            "audit digest is stale",
        ):
            verify_review_checklist(
                audit,
                checklist,
                audit_path="audit.json",
                audit_sha256="2" * 64,
            )

    def test_cli_generates_and_verifies_workspace_relative_checklist(self):
        work_root = Path.cwd() / ".story-work"
        work_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(
            prefix="chronology-review-test-",
            dir=work_root,
        ) as directory:
            root = Path(directory)
            audit_path = root / "audit.json"
            output_path = root / "review.json"
            audit_path.write_text(
                json.dumps(
                    _audit_fixture(),
                    ensure_ascii=False,
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            audit_arg = audit_path.relative_to(Path.cwd()).as_posix()
            output_arg = output_path.relative_to(Path.cwd()).as_posix()

            self.assertEqual(
                0,
                main(
                    [
                        "--audit",
                        audit_arg,
                        "--output",
                        output_arg,
                    ]
                ),
            )
            generated = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(audit_arg, generated["auditPath"])
            self.assertFalse(Path(generated["auditPath"]).is_absolute())
            self.assertEqual(
                hashlib.sha256(audit_path.read_bytes()).hexdigest(),
                generated["auditSha256"],
            )
            self.assertEqual(
                0,
                main(
                    [
                        "--audit",
                        audit_arg,
                        "--output",
                        output_arg,
                        "--verify",
                    ]
                ),
            )

    def test_real_audit_builds_and_verifies_every_review(self):
        audit_path = Path(
            "apps/story-explorer/public/story-data/main/"
            "chronology-audit.json"
        )
        audit_bytes = audit_path.read_bytes()
        audit = json.loads(audit_bytes)

        checklist = build_review_checklist(
            audit,
            audit_path=audit_path.as_posix(),
            audit_sha256=hashlib.sha256(audit_bytes).hexdigest(),
        )
        verify_review_checklist(
            audit,
            checklist,
            audit_path=audit_path.as_posix(),
            audit_sha256=hashlib.sha256(audit_bytes).hexdigest(),
        )

        self.assertEqual(872, len(checklist["reviews"]))
        self.assertEqual(
            {item["id"] for item in audit["reviewRequired"]},
            {item["reviewId"] for item in checklist["reviews"]},
        )
        self.assertEqual(
            {
                "source-chronology-conflict": 21,
                "unresolved-location": 456,
                "weak-only-transition": 395,
            },
            {
                item["reasonCode"]: item["count"]
                for item in checklist["generatedInputFacts"][
                    "reasonCounts"
                ]
            },
        )


if __name__ == "__main__":
    unittest.main()
