from __future__ import annotations

import copy
import json
import math
import unittest

from tools.video_dataset import contracts as video_contracts
from tools.video_dataset import (
    SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
    VIDEO_CATALOG_SCHEMA_VERSION,
    VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
    VIDEO_SEGMENTS_SCHEMA_VERSION,
)
from tools.video_dataset.contracts import (
    validate_alignments,
    validate_catalog,
    validate_generation_records,
    validate_segments,
)


DIGEST_A = "sha256:" + ("a" * 64)
DIGEST_B = "sha256:" + ("b" * 64)


def catalog_fixture() -> dict[str, object]:
    return {
        "schemaVersion": VIDEO_CATALOG_SCHEMA_VERSION,
        "videos": [
            {
                "videoId": "video-a",
                "contentSha256": DIGEST_A,
                "durationMs": 10_000,
            },
            {
                "videoId": "video-b",
                "contentSha256": DIGEST_B,
                "durationMs": 20_000,
            },
        ],
    }


def segments_fixture() -> dict[str, object]:
    return {
        "schemaVersion": VIDEO_SEGMENTS_SCHEMA_VERSION,
        "videoId": "video-a",
        "durationMs": 10_000,
        "segments": [
            {
                "segmentId": "segment-a",
                "startMs": 0,
                "endMs": 5_000,
                "usage": "usable",
            },
            {
                "segmentId": "segment-b",
                "startMs": 5_000,
                "endMs": 10_000,
                "usage": "gameplay-heavy",
            },
        ],
    }


def video_index_fixture() -> dict[str, dict[str, object]]:
    return {
        "video-a": {"durationMs": 10_000},
        "video-b": {"durationMs": 20_000},
    }


def segment_index_fixture() -> dict[str, dict[str, object]]:
    return {
        "segment-a": {
            "videoId": "video-a",
            "startMs": 0,
            "endMs": 5_000,
            "usage": "usable",
        },
        "segment-b": {
            "videoId": "video-a",
            "startMs": 5_000,
            "endMs": 10_000,
            "usage": "gameplay-heavy",
        },
    }


def alignments_fixture() -> dict[str, object]:
    return {
        "schemaVersion": SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
        "alignments": [
            {
                "alignmentId": "alignment-a",
                "shotId": "shot-a",
                "videoId": "video-a",
                "segmentId": "segment-a",
                "startMs": 1_000,
                "endMs": 5_000,
                "usage": "usable",
                "status": "high-confidence",
                "reviewStatus": "unreviewed",
                "confidence": 0.95,
                "referenceFramePaths": ["frames/video-a/segment-a/mid.jpg"],
            }
        ],
    }


def generation_records_fixture() -> list[dict[str, object]]:
    return [
        {
            "schemaVersion": VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
            "shotId": "shot-a",
            "videoStatus": "available",
            "reviewStatus": "reviewed",
            "videoReferences": [
                {
                    "videoId": "video-a",
                    "segmentId": "segment-a",
                    "startMs": 1_000,
                    "endMs": 5_000,
                    "confidence": 0.95,
                    "status": "high-confidence",
                    "reviewStatus": "reviewed",
                    "usage": "usable",
                    "referenceFramePaths": [
                        "frames/video-a/segment-a/mid.jpg"
                    ],
                }
            ],
        },
        {
            "schemaVersion": VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
            "shotId": "shot-b",
            "videoStatus": "missing",
            "reviewStatus": "unreviewed",
            "videoReferences": [],
        },
    ]


class SchemaVersionContractTests(unittest.TestCase):
    def test_schema_version_requires_exact_current_integer_for_all_documents(self):
        missing = object()
        cases = (
            (
                "catalog",
                catalog_fixture,
                validate_catalog,
                "catalog.schemaVersion",
                VIDEO_CATALOG_SCHEMA_VERSION,
            ),
            (
                "segments",
                segments_fixture,
                validate_segments,
                "segments.schemaVersion",
                VIDEO_SEGMENTS_SCHEMA_VERSION,
            ),
            (
                "alignments",
                alignments_fixture,
                lambda document: validate_alignments(
                    document,
                    known_shot_ids={"shot-a", "shot-b"},
                    video_index=video_index_fixture(),
                    segment_index=segment_index_fixture(),
                ),
                "alignments.schemaVersion",
                SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
            ),
            (
                "generation",
                generation_records_fixture,
                lambda records: validate_generation_records(
                    records,
                    known_shot_ids={"shot-a", "shot-b"},
                    video_index=video_index_fixture(),
                    segment_index=segment_index_fixture(),
                ),
                "generationRecords[0].schemaVersion",
                VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
            ),
        )
        for name, factory, validator, path, expected_version in cases:
            for value in (True, 1.0, math.nan, "1", missing):
                with self.subTest(
                    document=name,
                    value_type=type(value).__name__,
                ):
                    document = factory()
                    target = (
                        document[0]
                        if name == "generation"
                        else document
                    )
                    if value is missing:
                        target.pop("schemaVersion")
                    else:
                        target["schemaVersion"] = value

                    issues = validator(document)

                    self.assertEqual(
                        [
                            f"{path} must equal {expected_version} "
                            "as an exact integer"
                        ],
                        issues,
                    )


class CatalogContractTests(unittest.TestCase):
    def test_accepts_valid_catalog_and_duplicate_content_for_detection(self):
        document = catalog_fixture()
        document["videos"][1]["contentSha256"] = DIGEST_A

        self.assertEqual([], validate_catalog(document))

    def test_rejects_schema_version_duplicate_ids_and_invalid_digest(self):
        document = catalog_fixture()
        document["schemaVersion"] = 99
        document["videos"][1]["videoId"] = "video-a"
        document["videos"][1]["contentSha256"] = "not-a-sha256"

        issues = validate_catalog(document)

        self.assertTrue(any("schemaVersion" in issue for issue in issues))
        self.assertTrue(any("duplicate videoId" in issue for issue in issues))
        self.assertTrue(any("contentSha256" in issue for issue in issues))

    def test_rejects_negative_duration(self):
        document = catalog_fixture()
        document["videos"][0]["durationMs"] = -1

        issues = validate_catalog(document)

        self.assertTrue(any("durationMs" in issue for issue in issues))

    def test_rejects_wrong_collection_type_without_iterating_string(self):
        document = catalog_fixture()
        document["videos"] = "video-a"

        issues = validate_catalog(document)

        self.assertEqual(["catalog.videos must be a list"], issues)
        json.dumps(issues)

    def test_catalog_top_level_wrong_type_matrix_returns_stable_issues(self):
        for value in ([], {}, 7):
            with self.subTest(value_type=type(value).__name__):
                issues = validate_catalog(value)
                self.assertIsInstance(issues, list)
                self.assertTrue(issues)
                self.assertTrue(all(isinstance(issue, str) for issue in issues))
                self.assertTrue(any("catalog" in issue for issue in issues))
                json.dumps(issues)

    def test_catalog_field_wrong_type_matrix_returns_stable_issues(self):
        for field in ("videoId", "contentSha256", "durationMs"):
            int_value = -1 if field == "durationMs" else 7
            for value in (["bad"], {"bad": "value"}, int_value):
                with self.subTest(field=field, value_type=type(value).__name__):
                    document = catalog_fixture()
                    document["videos"][0][field] = value

                    issues = validate_catalog(document)

                    self.assertIsInstance(issues, list)
                    self.assertTrue(issues)
                    self.assertTrue(all(isinstance(issue, str) for issue in issues))
                    self.assertTrue(
                        any(
                            f"catalog.videos[0].{field}" in issue
                            for issue in issues
                        ),
                        issues,
                    )
                    json.dumps(issues)


class SegmentContractTests(unittest.TestCase):
    def assert_invalid_range(self, start_ms: object, end_ms: object) -> None:
        document = segments_fixture()
        document["segments"][0]["startMs"] = start_ms
        document["segments"][0]["endMs"] = end_ms

        issues = validate_segments(document)

        self.assertTrue(any("time range" in issue for issue in issues), issues)

    def test_accepts_valid_segments(self):
        self.assertEqual([], validate_segments(segments_fixture()))

    def test_rejects_duplicate_segment_ids(self):
        document = segments_fixture()
        document["segments"][1]["segmentId"] = "segment-a"

        issues = validate_segments(document)

        self.assertTrue(any("duplicate segmentId" in issue for issue in issues))

    def test_rejects_negative_zero_length_and_out_of_bounds_ranges(self):
        for start_ms, end_ms in (
            (-1, 1),
            (1_000, 1_000),
            (5_000, 4_999),
            (0, 10_001),
        ):
            with self.subTest(start_ms=start_ms, end_ms=end_ms):
                self.assert_invalid_range(start_ms, end_ms)

    def test_rejects_unknown_usage(self):
        document = segments_fixture()
        document["segments"][0]["usage"] = "cinematic"

        issues = validate_segments(document)

        self.assertTrue(any("usage" in issue for issue in issues))

    def test_rejects_out_of_order_or_overlapping_source_segments(self):
        cases = (
            (4_000, 9_000),
            (1_000, 2_000),
        )
        for start_ms, end_ms in cases:
            with self.subTest(start_ms=start_ms, end_ms=end_ms):
                document = segments_fixture()
                document["segments"][1]["startMs"] = start_ms
                document["segments"][1]["endMs"] = end_ms

                issues = validate_segments(document)

                self.assertEqual(
                    [
                        "segments.segments[1].startMs must be >= "
                        "previous segment endMs"
                    ],
                    issues,
                )

    def test_segment_field_wrong_type_matrix_returns_stable_issues(self):
        field_locations = {
            "videoId": ("document", "segments.videoId"),
            "durationMs": ("document", "segments.durationMs"),
            "segmentId": ("segment", "segments.segments[0].segmentId"),
            "usage": ("segment", "segments.segments[0].usage"),
            "startMs": ("segment", "segments.segments[0].startMs"),
            "endMs": ("segment", "segments.segments[0].endMs"),
        }
        for field, (location, expected_path) in field_locations.items():
            int_values = {
                "durationMs": -1,
                "startMs": -1,
                "endMs": 10_001,
            }
            int_value = int_values.get(field, 7)
            for value in (["bad"], {"bad": "value"}, int_value):
                with self.subTest(field=field, value_type=type(value).__name__):
                    document = segments_fixture()
                    target = (
                        document
                        if location == "document"
                        else document["segments"][0]
                    )
                    target[field] = value

                    issues = validate_segments(document)

                    self.assertIsInstance(issues, list)
                    self.assertTrue(issues)
                    self.assertTrue(all(isinstance(issue, str) for issue in issues))
                    self.assertTrue(
                        any(expected_path in issue for issue in issues),
                        issues,
                    )
                    json.dumps(issues)


class AlignmentContractTests(unittest.TestCase):
    def validate(
        self,
        document,
        *,
        video_index=None,
        segment_index=None,
    ):
        return validate_alignments(
            document,
            known_shot_ids={"shot-a", "shot-b"},
            video_index=(
                video_index_fixture()
                if video_index is None
                else video_index
            ),
            segment_index=(
                segment_index_fixture()
                if segment_index is None
                else segment_index
            ),
        )

    def test_accepts_valid_high_confidence_alignment(self):
        self.assertEqual([], self.validate(alignments_fixture()))

    def test_rejects_unknown_shot_video_and_segment_references(self):
        document = alignments_fixture()
        alignment = document["alignments"][0]
        alignment["shotId"] = "shot-unknown"
        alignment["videoId"] = "video-unknown"
        alignment["segmentId"] = "segment-unknown"

        issues = self.validate(document)

        self.assertTrue(any("unknown shotId" in issue for issue in issues))
        self.assertTrue(any("unknown videoId" in issue for issue in issues))
        self.assertTrue(any("unknown segmentId" in issue for issue in issues))

    def test_reviewed_usable_alignment_requires_timecode_and_reference(self):
        document = alignments_fixture()
        alignment = document["alignments"][0]
        alignment["status"] = "candidate"
        alignment["reviewStatus"] = "reviewed"
        alignment["confidence"] = 0.8
        alignment["endMs"] = alignment["startMs"]
        alignment["referenceFramePaths"] = []

        issues = self.validate(document)

        self.assertTrue(any("valid timecode" in issue for issue in issues))
        self.assertTrue(any("reference frame" in issue for issue in issues))

    def test_rejects_noncanonical_alignment_reference_frame_paths(self):
        cases = (
            r"frames\video-a\segment-a\mid.jpg",
            "frames/video-a//segment-a/mid.jpg",
            "frames/video-a/segment-a/C:/mid.jpg",
            "frames/video-a/segment-a/../mid.jpg",
        )
        for value in cases:
            with self.subTest(value=value):
                document = alignments_fixture()
                document["alignments"][0]["referenceFramePaths"] = [value]

                issues = self.validate(document)

                self.assertTrue(
                    any("referenceFramePaths[0]" in issue for issue in issues),
                    issues,
                )

    def test_high_confidence_must_match_classifier_and_complete_reference(self):
        document = alignments_fixture()
        alignment = document["alignments"][0]
        alignment["confidence"] = 0.89
        alignment["referenceFramePaths"] = "frame.jpg"

        issues = self.validate(document)

        self.assertTrue(
            any("confidence classification" in issue for issue in issues)
        )
        self.assertTrue(any("referenceFramePaths must be a list" in issue for issue in issues))

    def test_low_confidence_unresolved_alignment_must_be_unreviewed(self):
        document = alignments_fixture()
        alignment = document["alignments"][0]
        alignment["status"] = "unresolved"
        alignment["reviewStatus"] = "reviewed"
        alignment["confidence"] = 0.2

        issues = self.validate(document)

        self.assertEqual(
            [
                "alignments[0].reviewStatus must be 'unreviewed' "
                "when status is 'unresolved'"
            ],
            issues,
        )

    def test_candidate_and_high_confidence_allow_either_review_status(self):
        cases = (
            (0.65, "candidate"),
            (0.90, "high-confidence"),
        )
        for confidence, status in cases:
            for review_status in ("reviewed", "unreviewed"):
                with self.subTest(
                    confidence=confidence,
                    review_status=review_status,
                ):
                    document = alignments_fixture()
                    alignment = document["alignments"][0]
                    alignment["confidence"] = confidence
                    alignment["status"] = status
                    alignment["reviewStatus"] = review_status

                    self.assertEqual([], self.validate(document))

    def test_confidence_classifier_boundaries_match_validator_status(self):
        cases = (
            (0, "unresolved"),
            (0.6499, "unresolved"),
            (0.65, "candidate"),
            (0.8999, "candidate"),
            (0.90, "high-confidence"),
            (1, "high-confidence"),
        )
        for confidence, expected_status in cases:
            with self.subTest(confidence=confidence):
                self.assertEqual(
                    expected_status,
                    video_contracts.classify_alignment_confidence(confidence),
                )
                document = alignments_fixture()
                alignment = document["alignments"][0]
                alignment["confidence"] = confidence
                alignment["status"] = expected_status

                self.assertEqual([], self.validate(document))

    def test_rejects_status_that_contradicts_confidence_classifier(self):
        cases = (
            (0.2, "candidate", "unresolved"),
            (0.7, "unresolved", "candidate"),
            (0.95, "candidate", "high-confidence"),
        )
        for confidence, status, expected_status in cases:
            with self.subTest(confidence=confidence, status=status):
                document = alignments_fixture()
                alignment = document["alignments"][0]
                alignment["confidence"] = confidence
                alignment["status"] = status

                issues = self.validate(document)

                self.assertEqual(
                    [
                        "alignments[0].status must match confidence "
                        f"classification {expected_status!r}"
                    ],
                    issues,
                )

    def test_invalid_confidence_has_one_stable_field_issue(self):
        document = alignments_fixture()
        document["alignments"][0]["confidence"] = ["bad"]

        issues = self.validate(document)

        self.assertEqual(
            [
                "alignments[0].confidence must be a number between 0 and 1"
            ],
            issues,
        )

    def test_rejects_segment_video_mismatch_and_time_bounds(self):
        mismatch_segments = segment_index_fixture()
        mismatch_segments["segment-a"]["videoId"] = "video-b"
        self.assertEqual(
            [
                "alignments[0].segmentId must belong to "
                "alignments[0].videoId"
            ],
            self.validate(
                alignments_fixture(),
                segment_index=mismatch_segments,
            ),
        )

        short_videos = video_index_fixture()
        short_videos["video-a"]["durationMs"] = 4_000
        short_segments = segment_index_fixture()
        short_segments.pop("segment-b")
        short_segments["segment-a"]["endMs"] = 4_000
        self.assertEqual(
            [
                "alignments[0].endMs must not exceed "
                "video_index[video-a].durationMs",
                "alignments[0].endMs must not exceed "
                "segment_index[segment-a].endMs",
            ],
            self.validate(
                alignments_fixture(),
                video_index=short_videos,
                segment_index=short_segments,
            ),
        )

        late_segment = segment_index_fixture()
        late_segment["segment-a"]["startMs"] = 2_000
        self.assertEqual(
            [
                "alignments[0].startMs must be >= "
                "segment_index[segment-a].startMs"
            ],
            self.validate(
                alignments_fixture(),
                segment_index=late_segment,
            ),
        )

    def test_alignment_usage_must_match_segment_truth(self):
        non_usable_values = (
            "commentary",
            "gameplay-heavy",
            "duplicate",
            "unresolved",
        )
        for usage in non_usable_values:
            with self.subTest(usage=usage, declared="usable"):
                segments = segment_index_fixture()
                segments["segment-a"]["usage"] = usage

                self.assertEqual(
                    [
                        "alignments[0].usage must match "
                        "segment_index[segment-a].usage"
                    ],
                    self.validate(
                        alignments_fixture(),
                        segment_index=segments,
                    ),
                )

            with self.subTest(usage=usage, declared=usage):
                segments = segment_index_fixture()
                segments["segment-a"]["usage"] = usage
                document = alignments_fixture()
                document["alignments"][0]["usage"] = usage

                self.assertEqual(
                    [],
                    self.validate(document, segment_index=segments),
                )

        document = alignments_fixture()
        document["alignments"][0]["usage"] = "commentary"
        self.assertEqual(
            [
                "alignments[0].usage must match "
                "segment_index[segment-a].usage"
            ],
            self.validate(document),
        )

    def test_chronology_acceptance_rule_is_explicit_and_fail_closed(self):
        cases = (
            (
                {
                    "status": "high-confidence",
                    "reviewStatus": "unreviewed",
                    "usage": "usable",
                    "confidence": 0.95,
                },
                True,
            ),
            (
                {
                    "status": "candidate",
                    "reviewStatus": "reviewed",
                    "usage": "usable",
                    "confidence": 0.7,
                },
                True,
            ),
            (
                {
                    "status": "unresolved",
                    "reviewStatus": "unreviewed",
                    "usage": "usable",
                    "confidence": 0.2,
                },
                False,
            ),
            (
                {
                    "status": "candidate",
                    "reviewStatus": "unreviewed",
                    "usage": "usable",
                    "confidence": 0.7,
                },
                False,
            ),
            (
                {
                    "status": "high-confidence",
                    "reviewStatus": "unreviewed",
                    "usage": "usable",
                    "confidence": 0.7,
                },
                False,
            ),
            (
                {
                    "status": "candidate",
                    "reviewStatus": "reviewed",
                    "usage": "usable",
                },
                False,
            ),
        )
        for alignment, expected in cases:
            with self.subTest(alignment=alignment):
                self.assertIs(
                    expected,
                    video_contracts.alignment_can_influence_chronology(
                        alignment
                    ),
                )

        for usage in (
            "commentary",
            "gameplay-heavy",
            "duplicate",
            "unresolved",
        ):
            with self.subTest(polluted_usage=usage):
                self.assertFalse(
                    video_contracts.alignment_can_influence_chronology(
                        {
                            "status": "high-confidence",
                            "reviewStatus": "reviewed",
                            "usage": usage,
                            "confidence": 0.95,
                        }
                    )
                )

    def test_rejects_unknown_usage(self):
        document = alignments_fixture()
        document["alignments"][0]["usage"] = "unknown-value"

        issues = self.validate(document)

        self.assertTrue(any("usage" in issue for issue in issues))

    def test_rejects_unknown_alignment_enum_values(self):
        for field in ("status", "reviewStatus", "usage"):
            with self.subTest(field=field):
                document = alignments_fixture()
                document["alignments"][0][field] = "unknown-value"

                issues = self.validate(document)

                self.assertTrue(
                    any(f"alignments[0].{field}" in issue for issue in issues),
                    issues,
                )

    def test_alignment_field_wrong_type_matrix_returns_stable_issues(self):
        fields = (
            "shotId",
            "videoId",
            "segmentId",
            "status",
            "reviewStatus",
            "usage",
            "confidence",
            "referenceFramePaths",
            "startMs",
            "endMs",
        )
        for field in fields:
            int_values = {
                "confidence": 7,
                "startMs": -1,
                "endMs": 0,
            }
            int_value = int_values.get(field, 7)
            values = (
                ([{}], {"bad": "value"}, int_value)
                if field == "referenceFramePaths"
                else (["bad"], {"bad": "value"}, int_value)
            )
            for value in values:
                with self.subTest(field=field, value_type=type(value).__name__):
                    document = alignments_fixture()
                    document["alignments"][0][field] = value

                    issues = self.validate(document)

                    self.assertIsInstance(issues, list)
                    self.assertTrue(issues)
                    self.assertTrue(all(isinstance(issue, str) for issue in issues))
                    self.assertTrue(
                        any(f"alignments[0].{field}" in issue for issue in issues),
                        issues,
                    )
                    json.dumps(issues)


class GenerationRecordContractTests(unittest.TestCase):
    def validate(
        self,
        records,
        *,
        known_shot_ids=None,
        video_index=None,
        segment_index=None,
    ):
        return validate_generation_records(
            records,
            known_shot_ids=(
                {"shot-a", "shot-b"}
                if known_shot_ids is None
                else known_shot_ids
            ),
            video_index=(
                video_index_fixture()
                if video_index is None
                else video_index
            ),
            segment_index=(
                segment_index_fixture()
                if segment_index is None
                else segment_index
            ),
        )

    def test_accepts_valid_available_and_missing_records(self):
        issues = self.validate(generation_records_fixture())

        self.assertEqual([], issues)
        json.dumps(issues)

    def test_missing_video_cannot_have_references_or_reviewed_status(self):
        records = generation_records_fixture()
        missing = records[1]
        missing["reviewStatus"] = "reviewed"
        missing["videoReferences"] = [
            {
                "videoId": "video-a",
                "segmentId": "segment-a",
                "startMs": 0,
                "endMs": 1,
            }
        ]

        issues = self.validate(records)

        self.assertTrue(any("missing videoStatus" in issue for issue in issues))
        self.assertTrue(any("missing record must be unreviewed" in issue for issue in issues))

    def test_available_video_requires_reference(self):
        records = generation_records_fixture()
        records[0]["videoReferences"] = []

        issues = self.validate(records)

        self.assertTrue(any("available videoStatus" in issue for issue in issues))

    def test_rejects_noncanonical_generation_reference_frame_paths(self):
        records = generation_records_fixture()
        reference = records[0]["videoReferences"][0]
        reference["referenceFramePaths"] = [
            "frames/video-a//segment-a/mid.jpg"
        ]

        issues = self.validate(records)

        self.assertTrue(
            any("referenceFramePaths[0]" in issue for issue in issues),
            issues,
        )

    def test_rejects_duplicate_shot_records_and_unknown_video_reference(self):
        records = generation_records_fixture()
        duplicate = copy.deepcopy(records[0])
        duplicate["videoReferences"][0]["videoId"] = "video-unknown"
        records.append(duplicate)

        issues = self.validate(records)

        self.assertTrue(any("duplicate shotId" in issue for issue in issues))
        self.assertTrue(any("unknown videoId" in issue for issue in issues))

    def test_rejects_reference_segment_video_time_and_usage_mismatches(self):
        mismatch_segments = segment_index_fixture()
        mismatch_segments["segment-a"]["videoId"] = "video-b"
        self.assertEqual(
            [
                "generationRecords[0].videoReferences[0].segmentId "
                "must belong to "
                "generationRecords[0].videoReferences[0].videoId"
            ],
            self.validate(
                generation_records_fixture(),
                segment_index=mismatch_segments,
            ),
        )

        short_videos = video_index_fixture()
        short_videos["video-a"]["durationMs"] = 4_000
        short_segments = segment_index_fixture()
        short_segments.pop("segment-b")
        short_segments["segment-a"]["endMs"] = 4_000
        self.assertEqual(
            [
                "generationRecords[0].videoReferences[0].endMs "
                "must not exceed video_index[video-a].durationMs",
                "generationRecords[0].videoReferences[0].endMs "
                "must not exceed segment_index[segment-a].endMs",
            ],
            self.validate(
                generation_records_fixture(),
                video_index=short_videos,
                segment_index=short_segments,
            ),
        )

        for usage in (
            "gameplay-heavy",
            "duplicate",
            "commentary",
            "unresolved",
        ):
            with self.subTest(usage=usage):
                unusable_segments = segment_index_fixture()
                unusable_segments["segment-a"]["usage"] = usage
                self.assertEqual(
                    [
                        "generationRecords[0].videoReferences[0].segmentId "
                        "must reference a usable segment",
                        "generationRecords[0].videoReferences[0].usage "
                        "must match segment_index[segment-a].usage",
                    ],
                    self.validate(
                        generation_records_fixture(),
                        segment_index=unusable_segments,
                    ),
                )

    def test_generation_reference_alignment_fields_require_parity(self):
        cases = (
            (
                "missing-confidence",
                lambda record, reference: reference.pop("confidence"),
                ".confidence",
            ),
            (
                "status-classification",
                lambda record, reference: reference.update(
                    {"status": "candidate"}
                ),
                ".status must match confidence classification",
            ),
            (
                "record-review-status",
                lambda record, reference: reference.update(
                    {"reviewStatus": "unreviewed"}
                ),
                ".reviewStatus must reflect videoReferences",
            ),
            (
                "reference-usage",
                lambda record, reference: reference.update(
                    {"usage": "gameplay-heavy"}
                ),
                ".usage must match",
            ),
        )
        for name, corrupt, expected in cases:
            with self.subTest(case=name):
                records = generation_records_fixture()
                reference = records[0]["videoReferences"][0]
                corrupt(records[0], reference)

                issues = self.validate(records)

                self.assertTrue(
                    any(expected in issue for issue in issues),
                    issues,
                )

    def test_requires_exactly_one_generation_record_per_known_shot(self):
        def missing_record(shot_id):
            return {
                "schemaVersion": VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
                "shotId": shot_id,
                "videoStatus": "missing",
                "reviewStatus": "unreviewed",
                "videoReferences": [],
            }

        records = [
            missing_record("shot-a"),
            missing_record("shot-a"),
            missing_record("shot-z"),
        ]

        issues = self.validate(
            records,
            known_shot_ids={"shot-c", "shot-a", "shot-b"},
        )

        self.assertEqual(
            [
                "generationRecords[1].shotId is a duplicate shotId",
                "generationRecords[2].shotId references unknown shotId",
                "generationRecords is missing shotId 'shot-b'",
                "generationRecords is missing shotId 'shot-c'",
            ],
            issues,
        )

    def test_rejects_string_instead_of_record_list(self):
        issues = self.validate("shot-a")

        self.assertEqual(["generation records must be a list"], issues)

    def test_rejects_unknown_generation_enum_values(self):
        for field in ("videoStatus", "reviewStatus"):
            with self.subTest(field=field):
                records = generation_records_fixture()
                records[0][field] = "unknown-value"

                issues = self.validate(records)

                self.assertTrue(
                    any(
                        f"generationRecords[0].{field}" in issue
                        for issue in issues
                    ),
                    issues,
                )

    def test_generation_field_wrong_type_matrix_returns_stable_issues(self):
        fields = ("shotId", "videoStatus", "reviewStatus", "videoReferences")
        for field in fields:
            values = (
                ([[]], {"bad": "value"}, 7)
                if field == "videoReferences"
                else (["bad"], {"bad": "value"}, 7)
            )
            for value in values:
                with self.subTest(field=field, value_type=type(value).__name__):
                    records = generation_records_fixture()
                    records[0][field] = value

                    issues = self.validate(records)

                    self.assertIsInstance(issues, list)
                    self.assertTrue(issues)
                    self.assertTrue(all(isinstance(issue, str) for issue in issues))
                    self.assertTrue(
                        any(
                            f"generationRecords[0].{field}" in issue
                            for issue in issues
                        ),
                        issues,
                    )
                    json.dumps(issues)

    def test_generation_reference_wrong_type_matrix_returns_stable_issues(self):
        fields = ("videoId", "segmentId", "startMs", "endMs")
        for field in fields:
            int_values = {"startMs": -1, "endMs": 0}
            int_value = int_values.get(field, 7)
            for value in (["bad"], {"bad": "value"}, int_value):
                with self.subTest(field=field, value_type=type(value).__name__):
                    records = generation_records_fixture()
                    records[0]["videoReferences"][0][field] = value

                    issues = self.validate(records)

                    self.assertIsInstance(issues, list)
                    self.assertTrue(issues)
                    self.assertTrue(all(isinstance(issue, str) for issue in issues))
                    self.assertTrue(
                        any(
                            f"generationRecords[0].videoReferences[0].{field}"
                            in issue
                            for issue in issues
                        ),
                        issues,
                    )
                    json.dumps(issues)


if __name__ == "__main__":
    unittest.main()
