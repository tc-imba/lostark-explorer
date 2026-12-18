from __future__ import annotations

import copy
import json
import math
import os
import tempfile
import unittest
from collections.abc import Iterator, Mapping
from pathlib import Path
from unittest.mock import patch


def minimal_reviewed_observation() -> dict[str, object]:
    return {
        "segmentId": "seg-video-a-0001",
        "startMs": 1000,
        "endMs": 5000,
        "referenceFramePaths": [
            "frames/video-a/seg-video-a-0001/first.jpg",
            "frames/video-a/seg-video-a-0001/mid.jpg",
            "frames/video-a/seg-video-a-0001/final.jpg",
        ],
        "subtitleZh": ["守住这里。"],
        "visibleCharacters": ["阿曼"],
        "actionsZh": ["角色向前移动"],
        "usage": "usable",
        "reviewStatus": "reviewed",
        "confidence": 1.0,
        "method": "human-or-agent-review",
    }


def full_unreviewed_observation() -> dict[str, object]:
    return {
        "segmentId": "seg-video-a-0001",
        "startMs": 1000,
        "endMs": 5000,
        "referenceFramePaths": [
            "frames/video-a/seg-video-a-0001/first.jpg",
            "frames/video-a/seg-video-a-0001/mid.jpg",
            "frames/video-a/seg-video-a-0001/final.jpg",
        ],
        "subtitleZh": [],
        "visibleCharacters": [],
        "actionsZh": [],
        "locationZh": None,
        "lightingZh": None,
        "cameraScaleZh": None,
        "cameraMovementZh": None,
        "hasHud": False,
        "hasCommentary": False,
        "hasWatermark": False,
        "usage": "unresolved",
        "reviewStatus": "unreviewed",
        "confidence": 0,
        "method": None,
        "reviewer": None,
        "reviewedAt": None,
    }


def observation_document() -> dict[str, object]:
    first = full_unreviewed_observation()
    second = copy.deepcopy(first)
    second.update(
        {
            "segmentId": "seg-video-a-0002",
            "startMs": 5000,
            "endMs": 9000,
            "referenceFramePaths": [
                "frames/video-a/seg-video-a-0002/first.jpg",
                "frames/video-a/seg-video-a-0002/mid.jpg",
                "frames/video-a/seg-video-a-0002/final.jpg",
            ],
        }
    )
    return {
        "schemaVersion": 1,
        "videoId": "video-a",
        "observations": [first, second],
    }


def segments_document() -> dict[str, object]:
    return {
        "schemaVersion": 1,
        "videoId": "video-a",
        "durationMs": 9000,
        "segments": [
            {
                "segmentId": "seg-video-a-0001",
                "startMs": 1000,
                "endMs": 5000,
                "usage": "unresolved",
            },
            {
                "segmentId": "seg-video-a-0002",
                "startMs": 5000,
                "endMs": 9000,
                "usage": "unresolved",
            },
        ],
    }


def frame_mapping() -> dict[str, list[str]]:
    return {
        segment_id: [
            f"frames/video-a/{segment_id}/first.jpg",
            f"frames/video-a/{segment_id}/mid.jpg",
            f"frames/video-a/{segment_id}/final.jpg",
        ]
        for segment_id in (
            "seg-video-a-0001",
            "seg-video-a-0002",
        )
    }


class RaisingPathLike:
    def __init__(self, failure: BaseException, fallback: Path):
        self.failure = failure
        self.fallback = fallback
        self.calls = 0

    def __fspath__(self) -> str:
        self.calls += 1
        if self.calls == 1:
            raise self.failure
        return str(self.fallback)


class UnhashableKeyMapping(Mapping[object, object]):
    def __init__(self, values: dict[str, object]):
        self.values = values

    def __getitem__(self, key: object) -> object:
        return self.values[key]

    def __iter__(self) -> Iterator[object]:
        yield ["TOP_SECRET"]
        yield from self.values

    def __len__(self) -> int:
        return len(self.values) + 1


class RaisingIterationMapping(Mapping[object, object]):
    def __init__(self, failure: BaseException):
        self.failure = failure

    def __getitem__(self, key: object) -> object:
        raise KeyError(key)

    def __iter__(self) -> Iterator[object]:
        raise self.failure

    def __len__(self) -> int:
        return 0


class AccessFailureMapping(Mapping[object, object]):
    def __init__(
        self,
        values: dict[str, object],
        *,
        operation: str,
        key: str,
        failure: BaseException,
    ):
        self.values = values
        self.operation = operation
        self.key = key
        self.failure = failure

    def __getitem__(self, key: object) -> object:
        if self.operation == "getitem" and key == self.key:
            raise self.failure
        return self.values[key]

    def __iter__(self) -> Iterator[object]:
        yield from self.values

    def __len__(self) -> int:
        return len(self.values)

    def __contains__(self, key: object) -> bool:
        if self.operation == "contains" and key == self.key:
            raise self.failure
        return key in self.values

    def get(self, key: object, default: object = None) -> object:
        if self.operation == "get" and key == self.key:
            raise self.failure
        return super().get(key, default)


class MappingAbort(BaseException):
    pass


class ObservationValidationTests(unittest.TestCase):
    def test_public_schema_contract_is_exact_and_provider_neutral(self):
        from tools.video_dataset import observations

        self.assertEqual(1, observations.VIDEO_OBSERVATIONS_SCHEMA_VERSION)
        self.assertEqual(
            {
                "usable",
                "gameplay-heavy",
                "duplicate",
                "commentary",
                "unresolved",
            },
            set(observations.USAGE_VALUES),
        )
        self.assertEqual(
            {
                "human-or-agent-review",
                "local-ocr",
                "vision-model",
                "hybrid-review",
            },
            set(observations.METHOD_VALUES),
        )
        self.assertEqual(
            ("reviewed", "unreviewed"),
            observations.REVIEW_STATUS_VALUES,
        )
        self.assertEqual(
            (
                "segmentId",
                "startMs",
                "endMs",
                "referenceFramePaths",
                "subtitleZh",
                "visibleCharacters",
                "actionsZh",
                "locationZh",
                "lightingZh",
                "cameraScaleZh",
                "cameraMovementZh",
                "hasHud",
                "hasCommentary",
                "hasWatermark",
                "usage",
                "reviewStatus",
                "confidence",
                "method",
                "reviewer",
                "reviewedAt",
            ),
            observations.OBSERVATION_FIELDS,
        )
        self.assertEqual(
            {
                "METHOD_VALUES",
                "OBSERVATION_FIELDS",
                "REVIEW_STATUS_VALUES",
                "USAGE_VALUES",
                "VIDEO_OBSERVATIONS_SCHEMA_VERSION",
                "VideoObservationError",
                "build_review_worksheet",
                "export_review_worksheet",
                "validate_observation",
                "validate_observation_document",
            },
            set(observations.__all__),
        )

    def test_accepts_exact_minimal_reviewed_plan_example(self):
        from tools.video_dataset.observations import validate_observation

        self.assertEqual(
            [],
            validate_observation(minimal_reviewed_observation()),
        )

    def test_rejects_malformed_core_and_optional_fields(self):
        from tools.video_dataset.observations import validate_observation

        cases = (
            ("record type", [], "observation must be an object"),
            ("empty segment", {"segmentId": " "}, "segmentId"),
            ("bool start", {"startMs": True}, "startMs"),
            ("float end", {"endMs": 5000.0}, "endMs"),
            ("reversed range", {"endMs": 1000}, "endMs"),
            ("frames type", {"referenceFramePaths": "frames/a.jpg"}, "referenceFramePaths"),
            ("empty frames", {"referenceFramePaths": []}, "referenceFramePaths"),
            ("absolute frame", {"referenceFramePaths": ["/frames/a.jpg"]}, "referenceFramePaths[0]"),
            ("backslash frame", {"referenceFramePaths": [r"frames\a.jpg"]}, "referenceFramePaths[0]"),
            ("traversal frame", {"referenceFramePaths": ["frames/a/../secret.jpg"]}, "referenceFramePaths[0]"),
            ("drive frame", {"referenceFramePaths": ["frames/C:/secret.jpg"]}, "referenceFramePaths[0]"),
            (
                "query secret frame",
                {"referenceFramePaths": ["frames/video-a/segment/first.jpg?token=secret"]},
                "referenceFramePaths[0]",
            ),
            (
                "reserved component frame",
                {"referenceFramePaths": ["frames/CON/segment/first.jpg"]},
                "referenceFramePaths[0]",
            ),
            ("outside frames", {"referenceFramePaths": ["review/a.jpg"]}, "referenceFramePaths[0]"),
            ("text list type", {"subtitleZh": "字幕"}, "subtitleZh"),
            ("text item type", {"visibleCharacters": [1]}, "visibleCharacters[0]"),
            ("unsafe unicode", {"actionsZh": ["\ud800"]}, "actionsZh[0]"),
            ("optional description", {"locationZh": 1}, "locationZh"),
            ("optional empty description", {"lightingZh": " "}, "lightingZh"),
            ("flag integer", {"hasHud": 0}, "hasHud"),
            ("unknown usage", {"usage": "maybe"}, "usage"),
            ("unhashable usage", {"usage": []}, "usage"),
            ("unknown review", {"reviewStatus": "pending"}, "reviewStatus"),
            ("bool confidence", {"confidence": False}, "confidence"),
            ("nan confidence", {"confidence": math.nan}, "confidence"),
            ("infinite confidence", {"confidence": math.inf}, "confidence"),
            ("large confidence", {"confidence": 1.1}, "confidence"),
            ("unknown method", {"method": "cloud-specific"}, "method"),
            ("unhashable method", {"method": []}, "method"),
            ("unknown key", {"privateSourcePath": "D:/secret.mp4"}, "unknown fields"),
        )
        for label, changes, expected in cases:
            with self.subTest(label=label):
                if label == "record type":
                    observation = changes
                else:
                    observation = minimal_reviewed_observation()
                    observation.update(changes)
                issues = validate_observation(observation)
                self.assertTrue(issues)
                self.assertTrue(
                    any(expected in issue for issue in issues),
                    issues,
                )

    def test_unknown_keys_are_rejected_without_echo_or_sorting_errors(self):
        from tools.video_dataset.observations import (
            validate_observation,
            validate_observation_document,
        )

        secret = "D:/private/source/video.mp4"
        observation = minimal_reviewed_observation()
        observation[secret] = "hidden"
        observation[7] = "non-string-key"
        document = observation_document()
        document[secret] = "hidden"
        document[7] = "non-string-key"

        observation_issues = validate_observation(observation)
        document_issues = validate_observation_document(document)

        self.assertTrue(
            any("unknown fields" in issue for issue in observation_issues)
        )
        self.assertTrue(
            any("unknown fields" in issue for issue in document_issues)
        )
        self.assertNotIn(secret, repr(observation_issues))
        self.assertNotIn(secret, repr(document_issues))

    def test_huge_integer_confidence_returns_issue_without_overflow(self):
        from tools.video_dataset.observations import validate_observation

        observation = minimal_reviewed_observation()
        observation["confidence"] = 10**10000

        issues = validate_observation(observation)

        self.assertTrue(
            any("confidence" in issue for issue in issues),
            issues,
        )

    def test_unhashable_mapping_keys_return_generic_redacted_issues(self):
        from tools.video_dataset.observations import (
            validate_observation,
            validate_observation_document,
        )

        observation_issues = validate_observation(
            UnhashableKeyMapping(minimal_reviewed_observation())
        )
        document_issues = validate_observation_document(
            UnhashableKeyMapping(observation_document())
        )
        coverage_issues = validate_observation_document(
            observation_document(),
            known_ranges_by_segment=UnhashableKeyMapping(
                {
                    "seg-video-a-0001": (1000, 5000),
                    "seg-video-a-0002": (5000, 9000),
                }
            ),
            known_frame_paths_by_segment=UnhashableKeyMapping(
                frame_mapping()
            ),
        )

        self.assertTrue(
            any("invalid keys" in issue for issue in observation_issues),
            observation_issues,
        )
        self.assertTrue(
            any("invalid keys" in issue for issue in document_issues),
            document_issues,
        )
        self.assertTrue(
            any("invalid keys" in issue for issue in coverage_issues),
            coverage_issues,
        )
        self.assertNotIn("TOP_SECRET", repr(observation_issues))
        self.assertNotIn("TOP_SECRET", repr(document_issues))
        self.assertNotIn("TOP_SECRET", repr(coverage_issues))

    def test_mapping_iteration_base_exceptions_propagate_identically(self):
        from tools.video_dataset.observations import validate_observation

        for original in (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(23),
        ):
            with self.subTest(error_type=type(original).__name__):
                with self.assertRaises(type(original)) as caught:
                    validate_observation(RaisingIterationMapping(original))

                self.assertIs(original, caught.exception)

    def test_standalone_mapping_get_failure_is_generic_and_redacted(self):
        from tools.video_dataset.observations import validate_observation

        secret = "D:/private/observation.mp4?token=TOP_SECRET"
        observation = AccessFailureMapping(
            minimal_reviewed_observation(),
            operation="get",
            key="segmentId",
            failure=RuntimeError(secret),
        )

        issues = validate_observation(observation)

        self.assertEqual(
            ["observation could not be safely read"],
            issues,
        )
        self.assertNotIn(secret, repr(issues))

    def test_mapping_access_base_exceptions_propagate_identically(self):
        from tools.video_dataset.observations import validate_observation

        for operation in ("contains", "getitem", "get"):
            for original in (
                KeyboardInterrupt("stop"),
                MemoryError("memory"),
                SystemExit(23),
                MappingAbort("abort"),
            ):
                with self.subTest(
                    operation=operation,
                    error_type=type(original).__name__,
                ):
                    observation = AccessFailureMapping(
                        minimal_reviewed_observation(),
                        operation=operation,
                        key="segmentId",
                        failure=original,
                    )

                    with self.assertRaises(type(original)) as caught:
                        validate_observation(observation)

                    self.assertIs(original, caught.exception)

    def test_segment_identifier_matches_task4_safe_identifier_contract(self):
        from tools.video_dataset.observations import validate_observation

        invalid_ids = (
            "Video-A",
            "con",
            "a/b",
            r"a\b",
            "a--b",
            "-a",
            "a-",
            "é",
            "e\u0301",
            "ａ",
            "a" * 129,
        )
        for segment_id in invalid_ids:
            with self.subTest(segment_id=segment_id):
                observation = minimal_reviewed_observation()
                observation["segmentId"] = segment_id

                issues = validate_observation(observation)

                self.assertTrue(
                    any(
                        "segmentId" in issue
                        and "safe identifier" in issue
                        for issue in issues
                    ),
                    issues,
                )

    def test_reference_frame_paths_must_be_unique_within_observation(self):
        from tools.video_dataset.observations import validate_observation

        observation = minimal_reviewed_observation()
        duplicate = observation["referenceFramePaths"][0]
        observation["referenceFramePaths"] = [duplicate, duplicate]

        issues = validate_observation(observation)

        self.assertTrue(
            any("referenceFramePaths must be unique" in issue for issue in issues),
            issues,
        )


class ObservationReviewInvariantTests(unittest.TestCase):
    def test_reviewed_usable_row_rejects_hud_contamination(self):
        from tools.video_dataset.observations import validate_observation

        observation = minimal_reviewed_observation()
        observation["hasHud"] = True

        issues = validate_observation(observation)

        self.assertTrue(
            any(
                "usage 'usable'" in issue and "hasHud" in issue
                for issue in issues
            ),
            issues,
        )

    def test_reviewed_usable_row_rejects_watermark_contamination(self):
        from tools.video_dataset.observations import validate_observation

        observation = minimal_reviewed_observation()
        observation["hasWatermark"] = True

        issues = validate_observation(observation)

        self.assertTrue(
            any(
                "usage 'usable'" in issue and "hasWatermark" in issue
                for issue in issues
            ),
            issues,
        )

    def test_reviewed_rows_fail_closed_on_promotion_invariants(self):
        from tools.video_dataset.observations import validate_observation

        cases = (
            ({"confidence": 0}, "confidence must be greater than 0"),
            ({"method": None}, "method must identify"),
            (
                {"hasCommentary": True, "usage": "usable"},
                "hasCommentary requires usage 'commentary'",
            ),
            ({"reviewer": None}, "reviewer must be a non-empty"),
            ({"reviewedAt": None}, "reviewedAt must be canonical"),
            (
                {"reviewedAt": "2026-07-31T12:00:00+00:00"},
                "reviewedAt must be canonical",
            ),
            (
                {"reviewedAt": "2026-99-99T99:99:99Z"},
                "reviewedAt must be canonical",
            ),
        )
        for changes, expected in cases:
            with self.subTest(changes=changes):
                observation = minimal_reviewed_observation()
                observation.update(changes)
                issues = validate_observation(observation)
                self.assertTrue(
                    any(expected in issue for issue in issues),
                    issues,
                )

        complete = minimal_reviewed_observation()
        complete.update(
            {
                "locationZh": "港口",
                "lightingZh": "夜间",
                "cameraScaleZh": "中景",
                "cameraMovementZh": "跟随",
                "hasHud": False,
                "hasCommentary": False,
                "hasWatermark": False,
                "reviewer": "reviewer-a",
                "reviewedAt": "2026-07-31T12:00:00Z",
            }
        )
        self.assertEqual([], validate_observation(complete))

    def test_unreviewed_rows_require_pristine_empty_defaults(self):
        from tools.video_dataset.observations import validate_observation

        self.assertEqual(
            [],
            validate_observation(full_unreviewed_observation()),
        )
        cases = (
            ({"subtitleZh": ["待识别"]}, "subtitleZh must be empty"),
            (
                {"visibleCharacters": ["未知角色"]},
                "visibleCharacters must be empty",
            ),
            ({"actionsZh": ["移动"]}, "actionsZh must be empty"),
            ({"locationZh": "港口"}, "locationZh must be null"),
            ({"lightingZh": "夜间"}, "lightingZh must be null"),
            ({"cameraScaleZh": "中景"}, "cameraScaleZh must be null"),
            (
                {"cameraMovementZh": "跟随"},
                "cameraMovementZh must be null",
            ),
            ({"hasHud": True}, "hasHud must be false"),
            ({"hasCommentary": True}, "hasCommentary must be false"),
            ({"hasWatermark": True}, "hasWatermark must be false"),
            ({"usage": "usable"}, "usage must be 'unresolved'"),
            ({"confidence": 0.1}, "confidence must be 0"),
            ({"method": "local-ocr"}, "method must be null"),
            ({"reviewer": "reviewer-a"}, "reviewer must be null"),
            (
                {"reviewedAt": "2026-07-31T12:00:00Z"},
                "reviewedAt must be null",
            ),
        )
        for changes, expected in cases:
            with self.subTest(changes=changes):
                observation = full_unreviewed_observation()
                observation.update(changes)
                issues = validate_observation(observation)
                self.assertTrue(
                    any(expected in issue for issue in issues),
                    issues,
                )


class ObservationDocumentValidationTests(unittest.TestCase):
    def test_document_header_and_row_access_failures_are_generic_and_redacted(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        secret = "D:/private/document.json?token=TOP_SECRET"
        header = AccessFailureMapping(
            observation_document(),
            operation="getitem",
            key="schemaVersion",
            failure=RuntimeError(secret),
        )
        self.assertEqual(
            ["observation document could not be safely read"],
            validate_observation_document(header),
        )

        row = AccessFailureMapping(
            full_unreviewed_observation(),
            operation="contains",
            key="locationZh",
            failure=RuntimeError(secret),
        )
        document = {
            "schemaVersion": 1,
            "videoId": "video-a",
            "observations": [row],
        }
        issues = validate_observation_document(document)

        self.assertEqual(
            ["observations[0]: observation could not be safely read"],
            issues,
        )
        self.assertNotIn(secret, repr(issues))

    def test_document_and_known_ids_match_task4_safe_identifier_contract(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        document = observation_document()
        document["videoId"] = "Video-A"
        issues = validate_observation_document(
            document,
            known_segment_ids=["seg-video-a-0001", "CON"],
        )

        self.assertTrue(
            any("videoId" in issue and "safe identifier" in issue for issue in issues),
            issues,
        )
        self.assertTrue(
            any(
                "known_segment_ids" in issue
                and "safe identifiers" in issue
                for issue in issues
            ),
            issues,
        )

    def test_rejects_ambiguous_video_identifier_binding_a_slash_b_plus_c(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        observation = minimal_reviewed_observation()
        observation["segmentId"] = "c"
        observation["referenceFramePaths"] = [
            "frames/a/b/c/first.jpg",
            "frames/a/b/c/mid.jpg",
            "frames/a/b/c/final.jpg",
        ]
        document = {
            "schemaVersion": 1,
            "videoId": "a/b",
            "observations": [observation],
        }

        issues = validate_observation_document(document)

        self.assertTrue(
            any("videoId" in issue and "safe identifier" in issue for issue in issues),
            issues,
        )

    def test_rejects_ambiguous_segment_identifier_binding_a_plus_b_slash_c(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        observation = minimal_reviewed_observation()
        observation["segmentId"] = "b/c"
        observation["referenceFramePaths"] = [
            "frames/a/b/c/first.jpg",
            "frames/a/b/c/mid.jpg",
            "frames/a/b/c/final.jpg",
        ]
        document = {
            "schemaVersion": 1,
            "videoId": "a",
            "observations": [observation],
        }

        issues = validate_observation_document(document)

        self.assertTrue(
            any(
                "segmentId" in issue and "safe identifier" in issue
                for issue in issues
            ),
            issues,
        )

    def test_validates_ordered_document_with_exact_optional_coverage(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        document = observation_document()
        self.assertEqual(
            [],
            validate_observation_document(
                document,
                known_segment_ids=[
                    "seg-video-a-0001",
                    "seg-video-a-0002",
                ],
                known_ranges_by_segment={
                    "seg-video-a-0001": (1000, 5000),
                    "seg-video-a-0002": (5000, 9000),
                },
                known_frame_paths_by_segment={
                    row["segmentId"]: row["referenceFramePaths"]
                    for row in document["observations"]
                },
            ),
        )

        reviewed = minimal_reviewed_observation()
        strict_document = {
            "schemaVersion": 1,
            "videoId": "video-a",
            "observations": [reviewed],
        }
        issues = validate_observation_document(
            strict_document,
            strict_review_audit=True,
        )
        self.assertTrue(any("reviewer is required" in issue for issue in issues))
        self.assertTrue(
            any("reviewedAt is required" in issue for issue in issues)
        )

    def test_rejects_frame_paths_for_another_video_or_segment(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        document = observation_document()
        document["observations"][0]["referenceFramePaths"][0] = (
            "frames/private-video/private-segment/first.jpg"
        )

        issues = validate_observation_document(document)

        self.assertTrue(
            any("must belong to document videoId and segmentId" in issue for issue in issues),
            issues,
        )

    def test_rejects_document_types_duplicates_order_and_coverage_drift(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        duplicate = observation_document()
        duplicate["observations"][1]["segmentId"] = (
            "seg-video-a-0001"
        )
        duplicate["observations"][1]["referenceFramePaths"] = (
            frame_mapping()["seg-video-a-0001"]
        )

        out_of_order = observation_document()
        out_of_order["observations"].reverse()

        wrong_schema = observation_document()
        wrong_schema["schemaVersion"] = True

        unknown_key = observation_document()
        unknown_key["sourcePath"] = "D:/private/video.mp4"

        cases = (
            ([], {}, "must be an object"),
            (wrong_schema, {}, "schemaVersion"),
            (unknown_key, {}, "unknown fields"),
            (
                {"schemaVersion": 1, "videoId": " ", "observations": []},
                {},
                "videoId",
            ),
            (
                {"schemaVersion": 1, "videoId": "video-a", "observations": {}},
                {},
                "observations must be a list",
            ),
            (duplicate, {}, "duplicate segmentId"),
            (out_of_order, {}, "previous observation endMs"),
            (
                observation_document(),
                {"known_segment_ids": ["seg-video-a-0002", "seg-video-a-0001"]},
                "source order",
            ),
            (
                observation_document(),
                {"known_segment_ids": ["seg-video-a-0001"] * 2},
                "ordered unique",
            ),
            (
                observation_document(),
                {
                    "known_ranges_by_segment": {
                        "seg-video-a-0001": (1000, 4999),
                        "seg-video-a-0002": (5000, 9000),
                    }
                },
                "exactly match known range",
            ),
            (
                observation_document(),
                {
                    "known_frame_paths_by_segment": {
                        "seg-video-a-0001": frame_mapping()[
                            "seg-video-a-0001"
                        ]
                    }
                },
                "exactly cover segment IDs",
            ),
            (
                observation_document(),
                {"strict_review_audit": 1},
                "exact boolean",
            ),
        )
        for document, options, expected in cases:
            with self.subTest(expected=expected):
                issues = validate_observation_document(
                    document,
                    **options,
                )
                self.assertTrue(
                    any(expected in issue for issue in issues),
                    issues,
                )

    def test_unhashable_segment_id_returns_coverage_issues_without_crash(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        document = observation_document()
        document["observations"][0]["segmentId"] = ["not-hashable"]

        issues = validate_observation_document(
            document,
            known_segment_ids=[
                "seg-video-a-0001",
                "seg-video-a-0002",
            ],
            known_ranges_by_segment={
                "seg-video-a-0001": (1000, 5000),
                "seg-video-a-0002": (5000, 9000),
            },
            known_frame_paths_by_segment=frame_mapping(),
        )

        self.assertTrue(
            any("segmentId" in issue for issue in issues),
            issues,
        )
        self.assertTrue(
            any("known_segment_ids" in issue for issue in issues),
            issues,
        )

    def test_known_frame_coverage_paths_must_be_unique(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        duplicate = frame_mapping()["seg-video-a-0001"][0]
        known_frames = frame_mapping()
        known_frames["seg-video-a-0001"] = [
            duplicate,
            duplicate,
            duplicate,
        ]

        issues = validate_observation_document(
            observation_document(),
            known_frame_paths_by_segment=known_frames,
        )

        self.assertTrue(
            any("known frame paths must be unique" in issue for issue in issues),
            issues,
        )

    def test_known_range_mapping_access_failure_is_generic_and_redacted(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        secret = "D:/private/ranges.json?token=TOP_SECRET"
        known_ranges = AccessFailureMapping(
            {
                "seg-video-a-0001": (1000, 5000),
                "seg-video-a-0002": (5000, 9000),
            },
            operation="get",
            key="seg-video-a-0001",
            failure=RuntimeError(secret),
        )

        issues = validate_observation_document(
            observation_document(),
            known_ranges_by_segment=known_ranges,
        )

        self.assertEqual(
            ["known_ranges_by_segment could not be safely read"],
            issues,
        )
        self.assertNotIn(secret, repr(issues))

    def test_known_frame_mapping_access_failure_is_generic_and_redacted(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        secret = "D:/private/frames.json?token=TOP_SECRET"
        known_frames = AccessFailureMapping(
            frame_mapping(),
            operation="get",
            key="seg-video-a-0001",
            failure=RuntimeError(secret),
        )

        issues = validate_observation_document(
            observation_document(),
            known_frame_paths_by_segment=known_frames,
        )

        self.assertEqual(
            ["known_frame_paths_by_segment could not be safely read"],
            issues,
        )
        self.assertNotIn(secret, repr(issues))

    def test_document_rejects_frame_evidence_reused_across_observations(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        document = observation_document()
        duplicate = document["observations"][0]["referenceFramePaths"][0]
        document["observations"][1]["referenceFramePaths"][0] = duplicate

        issues = validate_observation_document(document)

        self.assertTrue(
            any(
                "reference frame evidence is duplicated across observations"
                in issue
                for issue in issues
            ),
            issues,
        )

    def test_coverage_diagnostics_never_echo_segment_identifiers(self):
        from tools.video_dataset.observations import (
            validate_observation_document,
        )

        secret_id = "top-secret-token"
        document = {
            "schemaVersion": 1,
            "videoId": "video-a",
            "observations": [],
        }

        issues = validate_observation_document(
            document,
            known_segment_ids=[secret_id],
            known_ranges_by_segment={secret_id: ("invalid", 1)},
            known_frame_paths_by_segment={secret_id: []},
        )

        self.assertTrue(issues)
        self.assertNotIn(secret_id, repr(issues))


class ReviewWorksheetBuildTests(unittest.TestCase):
    def test_builder_rejects_ambiguous_unsafe_identifiers(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            build_review_worksheet,
        )

        segment_input = {
            "schemaVersion": 1,
            "videoId": "a/b",
            "durationMs": 1000,
            "segments": [
                {
                    "segmentId": "c",
                    "startMs": 0,
                    "endMs": 1000,
                    "usage": "unresolved",
                }
            ],
        }
        frames = {
            "c": [
                "frames/a/b/c/first.jpg",
                "frames/a/b/c/mid.jpg",
                "frames/a/b/c/final.jpg",
            ]
        }

        with self.assertRaises(VideoObservationError) as caught:
            build_review_worksheet("a/b", segment_input, frames)

        self.assertEqual(
            "review worksheet inputs are invalid",
            str(caught.exception),
        )

    def test_builds_complete_unreviewed_rows_in_segment_source_order(self):
        from tools.video_dataset.observations import build_review_worksheet

        document = build_review_worksheet(
            "video-a",
            segments_document(),
            frame_mapping(),
        )

        self.assertEqual(
            {
                "schemaVersion": 1,
                "videoId": "video-a",
                "observations": [
                    full_unreviewed_observation(),
                    {
                        **full_unreviewed_observation(),
                        "segmentId": "seg-video-a-0002",
                        "startMs": 5000,
                        "endMs": 9000,
                        "referenceFramePaths": frame_mapping()[
                            "seg-video-a-0002"
                        ],
                    },
                ],
            },
            document,
        )
        self.assertEqual(
            [
                "seg-video-a-0001",
                "seg-video-a-0002",
            ],
            [row["segmentId"] for row in document["observations"]],
        )

    def test_rejects_invalid_segment_or_frame_coverage_with_safe_error(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            build_review_worksheet,
        )

        secret = "D:/private/source/video.mp4"
        cases = []

        wrong_schema = segments_document()
        wrong_schema["schemaVersion"] = True
        cases.append(("invalid segments", "video-a", wrong_schema, frame_mapping()))

        cases.extend(
            (
                (
                    "video mismatch",
                    "video-b",
                    segments_document(),
                    frame_mapping(),
                ),
                (
                    "mapping type",
                    "video-a",
                    segments_document(),
                    [],
                ),
                (
                    "missing mapping",
                    "video-a",
                    segments_document(),
                    {
                        "seg-video-a-0001": frame_mapping()[
                            "seg-video-a-0001"
                        ]
                    },
                ),
                (
                    "extra mapping",
                    "video-a",
                    segments_document(),
                    {**frame_mapping(), "secret-segment": [secret]},
                ),
                (
                    "wrong count",
                    "video-a",
                    segments_document(),
                    {
                        **frame_mapping(),
                        "seg-video-a-0001": [
                            "frames/video-a/seg-video-a-0001/first.jpg"
                        ],
                    },
                ),
                (
                    "duplicate paths",
                    "video-a",
                    segments_document(),
                    {
                        **frame_mapping(),
                        "seg-video-a-0001": [
                            "frames/video-a/seg-video-a-0001/first.jpg"
                        ]
                        * 3,
                    },
                ),
                (
                    "unsafe path",
                    "video-a",
                    segments_document(),
                    {
                        **frame_mapping(),
                        "seg-video-a-0001": [
                            secret,
                            "frames/video-a/seg-video-a-0001/mid.jpg",
                            "frames/video-a/seg-video-a-0001/final.jpg",
                        ],
                    },
                ),
                (
                    "mismatched segment",
                    "video-a",
                    segments_document(),
                    {
                        **frame_mapping(),
                        "seg-video-a-0001": frame_mapping()[
                            "seg-video-a-0002"
                        ],
                    },
                ),
                (
                    "mismatched labels",
                    "video-a",
                    segments_document(),
                    {
                        **frame_mapping(),
                        "seg-video-a-0001": [
                            "frames/video-a/seg-video-a-0001/mid.jpg",
                            "frames/video-a/seg-video-a-0001/first.jpg",
                            "frames/video-a/seg-video-a-0001/final.jpg",
                        ],
                    },
                ),
            )
        )
        for label, video_id, segment_input, frame_input in cases:
            with self.subTest(label=label):
                with self.assertRaises(VideoObservationError) as caught:
                    build_review_worksheet(
                        video_id,
                        segment_input,
                        frame_input,
                    )
                self.assertEqual(
                    "review worksheet inputs are invalid",
                    str(caught.exception),
                )
                self.assertNotIn(secret, str(caught.exception))


@unittest.skipUnless(os.name == "nt", "Windows handle publication")
class ReviewWorksheetExportTests(unittest.TestCase):
    def test_artifact_close_failure_after_commit_reports_committed_state(self):
        from tools.video_dataset import publication
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        real_close = publication.WindowsArtifactHandle.close

        def close_committed_then_fail(handle):
            committed = handle.name == "video-a.json"
            real_close(handle)
            if committed:
                raise RuntimeError("D:/private/artifact-close-secret")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with (
                patch.object(
                    publication.WindowsArtifactHandle,
                    "close",
                    new=close_committed_then_fail,
                ),
                self.assertRaises(VideoObservationError) as caught,
            ):
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet committed; cleanup failed",
                str(caught.exception),
            )
            self.assertNotIn("private", str(caught.exception))
            target = output / "review" / "video-a.json"
            self.assertTrue(target.is_file())

            with self.assertRaises(VideoObservationError) as retry:
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )
            self.assertEqual(
                "review worksheet already exists",
                str(retry.exception),
            )

    def test_output_close_failure_after_commit_reports_committed_state(self):
        from tools.video_dataset import publication
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        real_close = publication.OutputDirectory.close

        def close_output_then_fail(output_directory):
            real_close(output_directory)
            raise RuntimeError("D:/private/output-close-secret")

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with (
                patch.object(
                    publication.OutputDirectory,
                    "close",
                    new=close_output_then_fail,
                ),
                self.assertRaises(VideoObservationError) as caught,
            ):
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet committed; cleanup failed",
                str(caught.exception),
            )
            self.assertNotIn("private", str(caught.exception))
            target = output / "review" / "video-a.json"
            self.assertTrue(target.is_file())

            with self.assertRaises(VideoObservationError) as retry:
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )
            self.assertEqual(
                "review worksheet already exists",
                str(retry.exception),
            )

    def test_output_path_runtime_error_is_generic_and_redacted(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            secret = f"{root}/private/video.mp4?token=TOP_SECRET"
            output = RaisingPathLike(RuntimeError(secret), root / "output")

            with self.assertRaises(VideoObservationError) as caught:
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet export inputs are invalid",
                str(caught.exception),
            )
            self.assertNotIn(secret, str(caught.exception))
            self.assertEqual(1, output.calls)
            self.assertEqual([], list(root.iterdir()))

    def test_output_path_base_exceptions_propagate_without_writes(self):
        from tools.video_dataset.observations import export_review_worksheet

        for original in (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(23),
        ):
            with self.subTest(error_type=type(original).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    output = RaisingPathLike(original, root / "output")

                    with self.assertRaises(type(original)) as caught:
                        export_review_worksheet(
                            output,
                            "video-a",
                            segments_document(),
                            frame_mapping(),
                        )

                    self.assertIs(original, caught.exception)
                    self.assertEqual(1, output.calls)
                    self.assertEqual([], list(root.iterdir()))

    def test_exports_deterministic_utf8_json_with_trailing_newline(self):
        from tools.video_dataset.observations import export_review_worksheet

        reviewed = minimal_reviewed_observation()
        reviewed.update(
            {
                "locationZh": "港口",
                "lightingZh": "夜间",
                "cameraScaleZh": "中景",
                "cameraMovementZh": "跟随",
                "hasHud": False,
                "hasCommentary": False,
                "hasWatermark": False,
                "reviewer": "reviewer-a",
                "reviewedAt": "2026-07-31T12:00:00Z",
            }
        )
        unicode_document = {
            "schemaVersion": 1,
            "videoId": "video-a",
            "observations": [reviewed],
        }
        payloads = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as directory:
                output = Path(directory) / ".story-work" / "video-dataset"
                with patch(
                    "tools.video_dataset.observations.build_review_worksheet",
                    return_value=copy.deepcopy(unicode_document),
                ):
                    relative_path = export_review_worksheet(
                        output,
                        "video-a",
                        segments_document(),
                        frame_mapping(),
                    )
                target = output / "review" / "video-a.json"
                payload = target.read_bytes()
                payloads.append(payload)
                self.assertEqual("review/video-a.json", relative_path)
                self.assertTrue(payload.endswith(b"\n"))
                for text in ("守住这里。", "阿曼", "角色向前移动", "港口"):
                    self.assertIn(text.encode("utf-8"), payload)
                document = json.loads(payload.decode("utf-8"))
                expected = (
                    json.dumps(
                        document,
                        ensure_ascii=False,
                        allow_nan=False,
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                    + "\n"
                ).encode("utf-8")
                self.assertEqual(expected, payload)
        self.assertEqual(payloads[0], payloads[1])

    def test_existing_worksheet_is_preserved_without_overwrite(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / ".story-work" / "video-dataset"
            review = output / "review"
            review.mkdir(parents=True)
            target = review / "video-a.json"
            precious = "人工批注，禁止覆盖。\n".encode("utf-8")
            target.write_bytes(precious)

            with self.assertRaises(VideoObservationError) as caught:
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet already exists",
                str(caught.exception),
            )
            self.assertEqual(precious, target.read_bytes())
            self.assertEqual(
                ["video-a.json"],
                sorted(path.name for path in review.iterdir()),
            )

    def test_output_path_traversal_is_rejected_before_writes(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "safe" / ".." / "escaped"

            with self.assertRaises(VideoObservationError) as caught:
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet export inputs are invalid",
                str(caught.exception),
            )
            self.assertFalse((root / "escaped").exists())
            self.assertNotIn(str(root), str(caught.exception))

    def test_unsafe_video_id_filename_aliases_are_rejected_before_writes(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        for video_id in ("../escape", r"dir\escape", ".", "CON", "name."):
            with self.subTest(video_id=video_id):
                with tempfile.TemporaryDirectory() as directory:
                    output = Path(directory) / "output"
                    segment_input = segments_document()
                    segment_input["videoId"] = video_id
                    segment_input["segments"] = []
                    segment_input["durationMs"] = 0

                    with self.assertRaises(VideoObservationError) as caught:
                        export_review_worksheet(
                            output,
                            video_id,
                            segment_input,
                            {},
                        )

                    self.assertEqual(
                        "review worksheet export inputs are invalid",
                        str(caught.exception),
                    )
                    self.assertFalse(output.exists())

    def test_all_task4_invalid_export_ids_fail_before_path_coercion(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        invalid_ids = (
            "a<b",
            "a>b",
            'a"b',
            "a|b",
            "a?b",
            "a*b",
            "Video-A",
            "a--b",
            "con",
            "é",
            "a" * 129,
        )
        for video_id in invalid_ids:
            with self.subTest(video_id=video_id):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    output = RaisingPathLike(
                        RuntimeError("path coercion must not run"),
                        root / "output",
                    )
                    segment_input = {
                        "schemaVersion": 1,
                        "videoId": video_id,
                        "durationMs": 0,
                        "segments": [],
                    }

                    with self.assertRaises(VideoObservationError) as caught:
                        export_review_worksheet(
                            output,
                            video_id,
                            segment_input,
                            {},
                        )

                    self.assertEqual(
                        "review worksheet export inputs are invalid",
                        str(caught.exception),
                    )
                    self.assertEqual(0, output.calls)
                    self.assertEqual([], list(root.iterdir()))

    def test_base_exceptions_survive_cleanup_failures_and_io_is_redacted(self):
        from tools.video_dataset import publication
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        real_delete = publication.WindowsArtifactHandle.delete_on_close
        real_close = publication.WindowsArtifactHandle.close
        real_output_close = publication.OutputDirectory.close

        def delete_then_fail(handle):
            real_delete(handle)
            raise RuntimeError("D:/private/delete-secret")

        def close_then_fail(handle):
            real_close(handle)
            raise RuntimeError("D:/private/close-secret")

        def close_output_then_fail(output_directory):
            real_output_close(output_directory)
            raise RuntimeError("D:/private/output-close-secret")

        for original in (
            KeyboardInterrupt("stop"),
            MemoryError("memory"),
            SystemExit(23),
        ):
            with self.subTest(error_type=type(original).__name__):
                with tempfile.TemporaryDirectory() as directory:
                    output = Path(directory) / "output"

                    def raise_original(handle, payload):
                        raise original

                    with (
                        patch.object(
                            publication.WindowsArtifactHandle,
                            "write_durable",
                            new=raise_original,
                        ),
                        patch.object(
                            publication.WindowsArtifactHandle,
                            "delete_on_close",
                            new=delete_then_fail,
                        ),
                        patch.object(
                            publication.WindowsArtifactHandle,
                            "close",
                            new=close_then_fail,
                        ),
                        patch.object(
                            publication.OutputDirectory,
                            "close",
                            new=close_output_then_fail,
                        ),
                        self.assertRaises(type(original)) as caught,
                    ):
                        export_review_worksheet(
                            output,
                            "video-a",
                            segments_document(),
                            frame_mapping(),
                        )

                    self.assertIs(original, caught.exception)

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"

            def raise_secret(handle, payload):
                raise OSError("D:/private/source/video.mp4")

            with (
                patch.object(
                    publication.WindowsArtifactHandle,
                    "write_durable",
                    new=raise_secret,
                ),
                self.assertRaises(VideoObservationError) as caught,
            ):
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet export failed",
                str(caught.exception),
            )
            self.assertNotIn("private", str(caught.exception))
            self.assertEqual([], list((output / "review").iterdir()))

    def test_unsupported_platform_fails_before_any_write(self):
        from tools.video_dataset import observations

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            with (
                patch.object(observations.os, "name", "posix"),
                self.assertRaises(
                    observations.VideoObservationError
                ) as caught,
            ):
                observations.export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet export requires Windows",
                str(caught.exception),
            )
            self.assertFalse(output.exists())

    def test_review_directory_and_target_reparse_aliases_are_contained(self):
        from tools.video_dataset.observations import (
            VideoObservationError,
            export_review_worksheet,
        )

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "output"
            output.mkdir()
            foreign_directory = root / "foreign-directory"
            foreign_directory.mkdir()
            try:
                os.symlink(
                    foreign_directory,
                    output / "review",
                    target_is_directory=True,
                )
            except OSError:
                self.skipTest(
                    "directory symlink/reparse creation unavailable"
                )

            with self.assertRaises(VideoObservationError) as caught:
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet export failed",
                str(caught.exception),
            )
            self.assertEqual([], list(foreign_directory.iterdir()))

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "output"
            review = output / "review"
            review.mkdir(parents=True)
            foreign = root / "foreign.json"
            foreign.write_bytes(b"precious")
            try:
                os.symlink(foreign, review / "video-a.json")
            except OSError:
                self.skipTest("file symlink/reparse creation unavailable")

            with self.assertRaises(VideoObservationError) as caught:
                export_review_worksheet(
                    output,
                    "video-a",
                    segments_document(),
                    frame_mapping(),
                )

            self.assertEqual(
                "review worksheet export failed",
                str(caught.exception),
            )
            self.assertEqual(b"precious", foreign.read_bytes())

if __name__ == "__main__":
    unittest.main()
