"""Fail-closed validators for video dataset JSON contracts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TypeAlias, TypedDict

from . import (
    SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
    VIDEO_CATALOG_SCHEMA_VERSION,
    VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
    VIDEO_SEGMENTS_SCHEMA_VERSION,
)
from .paths import canonical_reference_frame_path


USAGE_VALUES = frozenset(
    {
        "usable",
        "gameplay-heavy",
        "duplicate",
        "commentary",
        "unresolved",
    }
)
ALIGNMENT_STATUS_VALUES = frozenset(
    {"high-confidence", "candidate", "unresolved"}
)
REVIEW_STATUS_VALUES = frozenset({"reviewed", "unreviewed"})
VIDEO_STATUS_VALUES = frozenset({"available", "missing"})

_SHA256_PATTERN = re.compile(r"sha256:[0-9a-f]{64}\Z")


class VideoIndexEntry(TypedDict):
    durationMs: int


class SegmentIndexEntry(TypedDict):
    videoId: str
    startMs: int
    endMs: int
    usage: str


KnownIdCollection: TypeAlias = (
    list[str] | tuple[str, ...] | set[str] | frozenset[str]
)
VideoIndex: TypeAlias = Mapping[str, VideoIndexEntry]
SegmentIndex: TypeAlias = Mapping[str, SegmentIndexEntry]


def _is_non_negative_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_confidence(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0 <= value <= 1
    )


def _is_non_empty_string(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def classify_alignment_confidence(confidence: int | float) -> str:
    """Return the only valid alignment status for a confidence value."""
    if not _is_confidence(confidence):
        raise ValueError("confidence must be a number between 0 and 1")
    if confidence < 0.65:
        return "unresolved"
    if confidence < 0.90:
        return "candidate"
    return "high-confidence"


def alignment_can_influence_chronology(
    alignment: Mapping[str, object],
) -> bool:
    """Apply the explicit reviewed/high-confidence chronology gate."""
    if not isinstance(alignment, Mapping):
        return False
    status = alignment.get("status")
    review_status = alignment.get("reviewStatus")
    usage = alignment.get("usage")
    confidence = alignment.get("confidence")
    if (
        status not in ALIGNMENT_STATUS_VALUES
        or review_status not in REVIEW_STATUS_VALUES
        or usage not in USAGE_VALUES
        or not _is_confidence(confidence)
    ):
        return False
    if status != classify_alignment_confidence(confidence):
        return False
    if usage != "usable":
        return False
    return status == "high-confidence" or (
        status == "candidate" and review_status == "reviewed"
    )


def _validate_schema_version(
    document: Mapping[str, object],
    *,
    expected: int,
    path: str,
    issues: list[str],
) -> None:
    value = document.get("schemaVersion")
    if type(value) is not int or value != expected:
        issues.append(
            f"{path} must equal {expected} as an exact integer"
        )


def _known_ids(
    value: object,
    *,
    label: str,
    issues: list[str],
) -> set[str] | None:
    if not isinstance(value, (list, tuple, set, frozenset)):
        issues.append(f"{label} must be a collection of strings")
        return None
    if not all(_is_non_empty_string(item) for item in value):
        issues.append(f"{label} must contain only non-empty strings")
        return None
    return set(value)


def _string_field(
    value: object,
    *,
    path: str,
    issues: list[str],
) -> str | None:
    if not _is_non_empty_string(value):
        issues.append(f"{path} must be a non-empty string")
        return None
    return value


def _enum_field(
    value: object,
    *,
    path: str,
    allowed: frozenset[str],
    issues: list[str],
) -> str | None:
    text = _string_field(value, path=path, issues=issues)
    if text is None:
        return None
    if text not in allowed:
        issues.append(f"{path} must be one of {sorted(allowed)!r}")
        return None
    return text


def _non_negative_integer_field(
    value: object,
    *,
    path: str,
    issues: list[str],
    context: str | None = None,
) -> int | None:
    if not _is_non_negative_integer(value):
        suffix = f" for a valid {context}" if context else ""
        issues.append(f"{path} must be a non-negative integer{suffix}")
        return None
    return value


def _confidence_field(
    value: object,
    *,
    path: str,
    issues: list[str],
) -> int | float | None:
    if not _is_confidence(value):
        issues.append(f"{path} must be a number between 0 and 1")
        return None
    return value


def _validate_time_range_fields(
    value: Mapping[str, object],
    *,
    path: str,
    issues: list[str],
    context: str,
    duration_ms: int | None = None,
    duration_path: str | None = None,
) -> tuple[int, int] | None:
    start_ms = _non_negative_integer_field(
        value.get("startMs"),
        path=f"{path}.startMs",
        issues=issues,
        context=context,
    )
    end_ms = _non_negative_integer_field(
        value.get("endMs"),
        path=f"{path}.endMs",
        issues=issues,
        context=context,
    )
    if start_ms is None or end_ms is None:
        return None
    if start_ms >= end_ms:
        issues.append(
            f"{path}.endMs must be greater than {path}.startMs for a valid {context}"
        )
        return None
    if duration_ms is not None and end_ms > duration_ms:
        limit_path = duration_path or "durationMs"
        issues.append(
            f"{path}.endMs must not exceed {limit_path} for a valid {context}"
        )
        return None
    return start_ms, end_ms


def _known_reference_field(
    value: object,
    *,
    path: str,
    reference_name: str,
    known_values: set[str] | None,
    issues: list[str],
) -> str | None:
    identifier = _string_field(value, path=path, issues=issues)
    if identifier is None:
        return None
    if known_values is not None and identifier not in known_values:
        issues.append(f"{path} references unknown {reference_name}")
    return identifier


def _prepare_video_index(
    value: object,
    *,
    issues: list[str],
) -> dict[str, int] | None:
    if isinstance(value, (str, bytes)) or not isinstance(value, Mapping):
        issues.append("video_index must be a mapping")
        return None

    result: dict[str, int] = {}
    for index, (video_id, entry) in enumerate(value.items()):
        if not _is_non_empty_string(video_id):
            issues.append(
                f"video_index.keys[{index}] must be a non-empty string"
            )
            continue
        path = f"video_index[{video_id}]"
        if not isinstance(entry, Mapping):
            issues.append(f"{path} must be an object")
            continue
        duration_ms = _non_negative_integer_field(
            entry.get("durationMs"),
            path=f"{path}.durationMs",
            issues=issues,
        )
        if duration_ms is not None:
            result[video_id] = duration_ms
    return result


def _prepare_segment_index(
    value: object,
    *,
    issues: list[str],
) -> dict[str, SegmentIndexEntry] | None:
    if isinstance(value, (str, bytes)) or not isinstance(value, Mapping):
        issues.append("segment_index must be a mapping")
        return None

    result: dict[str, SegmentIndexEntry] = {}
    for index, (segment_id, entry) in enumerate(value.items()):
        if not _is_non_empty_string(segment_id):
            issues.append(
                f"segment_index.keys[{index}] must be a non-empty string"
            )
            continue
        path = f"segment_index[{segment_id}]"
        if not isinstance(entry, Mapping):
            issues.append(f"{path} must be an object")
            continue
        video_id = _string_field(
            entry.get("videoId"),
            path=f"{path}.videoId",
            issues=issues,
        )
        time_range = _validate_time_range_fields(
            entry,
            path=path,
            issues=issues,
            context="time range",
        )
        usage = _enum_field(
            entry.get("usage"),
            path=f"{path}.usage",
            allowed=USAGE_VALUES,
            issues=issues,
        )
        if (
            video_id is not None
            and time_range is not None
            and usage is not None
        ):
            result[segment_id] = {
                "videoId": video_id,
                "startMs": time_range[0],
                "endMs": time_range[1],
                "usage": usage,
            }
    return result


def _validate_segment_index_media(
    video_index: dict[str, int] | None,
    segment_index: dict[str, SegmentIndexEntry] | None,
    *,
    issues: list[str],
) -> None:
    if video_index is None or segment_index is None:
        return
    for segment_id, segment in segment_index.items():
        video_id = segment["videoId"]
        if video_id not in video_index:
            issues.append(
                f"segment_index[{segment_id}].videoId references unknown videoId"
            )
            continue
        if segment["endMs"] > video_index[video_id]:
            issues.append(
                f"segment_index[{segment_id}].endMs must not exceed "
                f"video_index[{video_id}].durationMs"
            )


def _validate_media_reference(
    *,
    path: str,
    video_id: str | None,
    segment_id: str | None,
    time_range: tuple[int, int] | None,
    video_index: dict[str, int] | None,
    segment_index: dict[str, SegmentIndexEntry] | None,
    issues: list[str],
    require_usable: bool,
) -> None:
    if video_id is None or segment_id is None:
        return
    if video_index is None or segment_index is None:
        return
    video_duration = video_index.get(video_id)
    segment = segment_index.get(segment_id)
    if video_duration is None or segment is None:
        return

    if segment["videoId"] != video_id:
        issues.append(
            f"{path}.segmentId must belong to {path}.videoId"
        )
    if time_range is not None:
        start_ms, end_ms = time_range
        if end_ms > video_duration:
            issues.append(
                f"{path}.endMs must not exceed "
                f"video_index[{video_id}].durationMs"
            )
        if start_ms < segment["startMs"]:
            issues.append(
                f"{path}.startMs must be >= "
                f"segment_index[{segment_id}].startMs"
            )
        if end_ms > segment["endMs"]:
            issues.append(
                f"{path}.endMs must not exceed "
                f"segment_index[{segment_id}].endMs"
            )
    if require_usable and segment["usage"] != "usable":
        issues.append(f"{path}.segmentId must reference a usable segment")


def _validate_reference_frames(
    value: object,
    *,
    path: str,
    issues: list[str],
) -> bool:
    if not isinstance(value, list):
        issues.append(f"{path}.referenceFramePaths must be a list")
        return False
    valid = True
    for index, item in enumerate(value):
        if canonical_reference_frame_path(item) is None:
            issues.append(
                f"{path}.referenceFramePaths[{index}] must be a canonical POSIX JPEG path below frames"
            )
            valid = False
    return bool(value) and valid


def validate_catalog(document: object) -> list[str]:
    """Validate a video catalog document in deterministic issue order."""
    issues: list[str] = []
    if not isinstance(document, dict):
        return ["catalog must be an object"]
    _validate_schema_version(
        document,
        expected=VIDEO_CATALOG_SCHEMA_VERSION,
        path="catalog.schemaVersion",
        issues=issues,
    )

    videos = document.get("videos")
    if not isinstance(videos, list):
        issues.append("catalog.videos must be a list")
        return issues

    seen_video_ids: set[str] = set()
    for index, video in enumerate(videos):
        path = f"catalog.videos[{index}]"
        if not isinstance(video, dict):
            issues.append(f"{path} must be an object")
            continue

        video_id = _string_field(
            video.get("videoId"),
            path=f"{path}.videoId",
            issues=issues,
        )
        if video_id is not None:
            if video_id in seen_video_ids:
                issues.append(f"{path}.videoId is a duplicate videoId")
            else:
                seen_video_ids.add(video_id)

        digest = video.get("contentSha256")
        if not isinstance(digest, str) or not _SHA256_PATTERN.fullmatch(digest):
            issues.append(
                f"{path}.contentSha256 must be sha256 followed by 64 lowercase hex characters"
            )
        _non_negative_integer_field(
            video.get("durationMs"),
            path=f"{path}.durationMs",
            issues=issues,
        )
    return issues


def validate_segments(document: object) -> list[str]:
    """Validate one video's ordered segment document."""
    issues: list[str] = []
    if not isinstance(document, dict):
        return ["segments document must be an object"]
    _validate_schema_version(
        document,
        expected=VIDEO_SEGMENTS_SCHEMA_VERSION,
        path="segments.schemaVersion",
        issues=issues,
    )
    _string_field(
        document.get("videoId"),
        path="segments.videoId",
        issues=issues,
    )

    duration_ms = _non_negative_integer_field(
        document.get("durationMs"),
        path="segments.durationMs",
        issues=issues,
    )

    segments = document.get("segments")
    if not isinstance(segments, list):
        issues.append("segments.segments must be a list")
        return issues

    seen_segment_ids: set[str] = set()
    previous_end_ms: int | None = None
    for index, segment in enumerate(segments):
        path = f"segments.segments[{index}]"
        if not isinstance(segment, dict):
            issues.append(f"{path} must be an object")
            continue

        segment_id = _string_field(
            segment.get("segmentId"),
            path=f"{path}.segmentId",
            issues=issues,
        )
        if segment_id is not None:
            if segment_id in seen_segment_ids:
                issues.append(
                    f"{path}.segmentId is a duplicate segmentId"
                )
            else:
                seen_segment_ids.add(segment_id)

        time_range = _validate_time_range_fields(
            segment,
            path=path,
            issues=issues,
            context="time range",
            duration_ms=duration_ms,
            duration_path="segments.durationMs",
        )
        if time_range is not None:
            start_ms, end_ms = time_range
            if previous_end_ms is not None and start_ms < previous_end_ms:
                issues.append(
                    f"{path}.startMs must be >= previous segment endMs"
                )
            previous_end_ms = end_ms
        _enum_field(
            segment.get("usage"),
            path=f"{path}.usage",
            allowed=USAGE_VALUES,
            issues=issues,
        )
    return issues


def validate_alignments(
    document: object,
    *,
    known_shot_ids: KnownIdCollection,
    video_index: VideoIndex,
    segment_index: SegmentIndex,
) -> list[str]:
    """Validate shot/video alignments and promotion rules."""
    issues: list[str] = []
    shots = _known_ids(
        known_shot_ids,
        label="known_shot_ids",
        issues=issues,
    )
    videos = _prepare_video_index(video_index, issues=issues)
    segments = _prepare_segment_index(segment_index, issues=issues)
    _validate_segment_index_media(
        videos,
        segments,
        issues=issues,
    )
    video_ids = set(videos) if videos is not None else None
    segment_ids = set(segments) if segments is not None else None
    if not isinstance(document, dict):
        issues.append("alignments document must be an object")
        return issues
    _validate_schema_version(
        document,
        expected=SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
        path="alignments.schemaVersion",
        issues=issues,
    )

    alignments = document.get("alignments")
    if not isinstance(alignments, list):
        issues.append("alignments.alignments must be a list")
        return issues

    seen_alignment_ids: set[str] = set()
    for index, alignment in enumerate(alignments):
        path = f"alignments[{index}]"
        if not isinstance(alignment, dict):
            issues.append(f"{path} must be an object")
            continue

        alignment_id = _string_field(
            alignment.get("alignmentId"),
            path=f"{path}.alignmentId",
            issues=issues,
        )
        if alignment_id is not None:
            if alignment_id in seen_alignment_ids:
                issues.append(
                    f"{path}.alignmentId is a duplicate alignmentId"
                )
            else:
                seen_alignment_ids.add(alignment_id)

        _known_reference_field(
            alignment.get("shotId"),
            path=f"{path}.shotId",
            reference_name="shotId",
            known_values=shots,
            issues=issues,
        )
        video_id = _known_reference_field(
            alignment.get("videoId"),
            path=f"{path}.videoId",
            reference_name="videoId",
            known_values=video_ids,
            issues=issues,
        )
        segment_id = _known_reference_field(
            alignment.get("segmentId"),
            path=f"{path}.segmentId",
            reference_name="segmentId",
            known_values=segment_ids,
            issues=issues,
        )

        usage = _enum_field(
            alignment.get("usage"),
            path=f"{path}.usage",
            allowed=USAGE_VALUES,
            issues=issues,
        )
        status = _enum_field(
            alignment.get("status"),
            path=f"{path}.status",
            allowed=ALIGNMENT_STATUS_VALUES,
            issues=issues,
        )
        review_status = _enum_field(
            alignment.get("reviewStatus"),
            path=f"{path}.reviewStatus",
            allowed=REVIEW_STATUS_VALUES,
            issues=issues,
        )

        confidence = _confidence_field(
            alignment.get("confidence"),
            path=f"{path}.confidence",
            issues=issues,
        )
        if confidence is not None and status is not None:
            expected_status = classify_alignment_confidence(confidence)
        else:
            expected_status = None
        if (
            status is not None
            and expected_status is not None
            and expected_status != status
        ):
            issues.append(
                f"{path}.status must match confidence classification "
                f"{expected_status!r}"
            )
        if status == "unresolved" and review_status == "reviewed":
            issues.append(
                f"{path}.reviewStatus must be 'unreviewed' "
                "when status is 'unresolved'"
            )

        time_range = _validate_time_range_fields(
            alignment,
            path=path,
            issues=issues,
            context="timecode",
        )
        _validate_media_reference(
            path=path,
            video_id=video_id,
            segment_id=segment_id,
            time_range=time_range,
            video_index=videos,
            segment_index=segments,
            issues=issues,
            require_usable=False,
        )
        if (
            usage is not None
            and segment_id is not None
            and segments is not None
            and segment_id in segments
            and usage != segments[segment_id]["usage"]
        ):
            issues.append(
                f"{path}.usage must match "
                f"segment_index[{segment_id}].usage"
            )
        has_reference_frames = _validate_reference_frames(
            alignment.get("referenceFramePaths"),
            path=path,
            issues=issues,
        )
        promoted_usable = usage == "usable" and (
            review_status == "reviewed" or status == "high-confidence"
        )
        if promoted_usable and not has_reference_frames:
            issues.append(
                f"{path} reviewed/high-confidence usable alignment requires a reference frame"
            )
    return issues


def validate_generation_records(
    records: object,
    *,
    known_shot_ids: KnownIdCollection,
    video_index: VideoIndex,
    segment_index: SegmentIndex,
) -> list[str]:
    """Validate generation JSONL records and shot/video status consistency."""
    issues: list[str] = []
    shots = _known_ids(
        known_shot_ids,
        label="known_shot_ids",
        issues=issues,
    )
    videos = _prepare_video_index(video_index, issues=issues)
    segments = _prepare_segment_index(segment_index, issues=issues)
    _validate_segment_index_media(
        videos,
        segments,
        issues=issues,
    )
    video_ids = set(videos) if videos is not None else None
    segment_ids = set(segments) if segments is not None else None
    if not isinstance(records, list):
        issues.append("generation records must be a list")
        return issues

    seen_shot_ids: set[str] = set()
    for index, record in enumerate(records):
        path = f"generationRecords[{index}]"
        if not isinstance(record, dict):
            issues.append(f"{path} must be an object")
            continue
        _validate_schema_version(
            record,
            expected=VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
            path=f"{path}.schemaVersion",
            issues=issues,
        )

        shot_id = _known_reference_field(
            record.get("shotId"),
            path=f"{path}.shotId",
            reference_name="shotId",
            known_values=shots,
            issues=issues,
        )
        if shot_id is not None:
            if shot_id in seen_shot_ids:
                issues.append(f"{path}.shotId is a duplicate shotId")
            else:
                seen_shot_ids.add(shot_id)

        video_status = _enum_field(
            record.get("videoStatus"),
            path=f"{path}.videoStatus",
            allowed=VIDEO_STATUS_VALUES,
            issues=issues,
        )
        review_status = _enum_field(
            record.get("reviewStatus"),
            path=f"{path}.reviewStatus",
            allowed=REVIEW_STATUS_VALUES,
            issues=issues,
        )

        references = record.get("videoReferences")
        if not isinstance(references, list):
            issues.append(f"{path}.videoReferences must be a list")
            continue
        if video_status == "missing":
            if references:
                issues.append(
                    f"{path} missing videoStatus requires empty videoReferences"
                )
            if review_status != "unreviewed":
                issues.append(f"{path} missing record must be unreviewed")
        elif video_status == "available" and not references:
            issues.append(
                f"{path} available videoStatus requires videoReferences"
            )

        reference_review_statuses: list[str | None] = []
        for reference_index, reference in enumerate(references):
            reference_path = f"{path}.videoReferences[{reference_index}]"
            if not isinstance(reference, dict):
                issues.append(f"{reference_path} must be an object")
                reference_review_statuses.append(None)
                continue
            confidence = _confidence_field(
                reference.get("confidence"),
                path=f"{reference_path}.confidence",
                issues=issues,
            )
            status = _enum_field(
                reference.get("status"),
                path=f"{reference_path}.status",
                allowed=ALIGNMENT_STATUS_VALUES,
                issues=issues,
            )
            reference_review_status = _enum_field(
                reference.get("reviewStatus"),
                path=f"{reference_path}.reviewStatus",
                allowed=REVIEW_STATUS_VALUES,
                issues=issues,
            )
            reference_review_statuses.append(
                reference_review_status
            )
            usage = _enum_field(
                reference.get("usage"),
                path=f"{reference_path}.usage",
                allowed=USAGE_VALUES,
                issues=issues,
            )
            if confidence is not None and status is not None:
                expected_status = classify_alignment_confidence(
                    confidence
                )
                if status != expected_status:
                    issues.append(
                        f"{reference_path}.status must match "
                        "confidence classification "
                        f"{expected_status!r}"
                    )
            if usage is not None and usage != "usable":
                issues.append(
                    f"{reference_path}.usage must be 'usable'"
                )
            video_id = _known_reference_field(
                reference.get("videoId"),
                path=f"{reference_path}.videoId",
                reference_name="videoId",
                known_values=video_ids,
                issues=issues,
            )
            segment_id = _known_reference_field(
                reference.get("segmentId"),
                path=f"{reference_path}.segmentId",
                reference_name="segmentId",
                known_values=segment_ids,
                issues=issues,
            )
            time_range = _validate_time_range_fields(
                reference,
                path=reference_path,
                issues=issues,
                context="timecode",
            )
            _validate_media_reference(
                path=reference_path,
                video_id=video_id,
                segment_id=segment_id,
                time_range=time_range,
                video_index=videos,
                segment_index=segments,
                issues=issues,
                require_usable=True,
            )
            if (
                usage is not None
                and segment_id is not None
                and segments is not None
                and segment_id in segments
                and usage != segments[segment_id]["usage"]
            ):
                issues.append(
                    f"{reference_path}.usage must match "
                    f"segment_index[{segment_id}].usage"
                )
            has_reference_frames = _validate_reference_frames(
                reference.get("referenceFramePaths"),
                path=reference_path,
                issues=issues,
            )
            if not has_reference_frames:
                issues.append(
                    f"{reference_path} requires a reference frame"
                )
        if (
            video_status == "available"
            and references
            and review_status is not None
        ):
            expected_review_status = (
                "reviewed"
                if all(
                    value == "reviewed"
                    for value in reference_review_statuses
                )
                else "unreviewed"
            )
            if review_status != expected_review_status:
                issues.append(
                    f"{path}.reviewStatus must reflect "
                    "videoReferences"
                )
    if shots is not None:
        for shot_id in sorted(shots - seen_shot_ids):
            issues.append(
                f"generationRecords is missing shotId {shot_id!r}"
            )
    return issues


__all__ = [
    "ALIGNMENT_STATUS_VALUES",
    "KnownIdCollection",
    "REVIEW_STATUS_VALUES",
    "SegmentIndex",
    "SegmentIndexEntry",
    "USAGE_VALUES",
    "VideoIndex",
    "VideoIndexEntry",
    "VIDEO_STATUS_VALUES",
    "alignment_can_influence_chronology",
    "classify_alignment_confidence",
    "validate_alignments",
    "validate_catalog",
    "validate_generation_records",
    "validate_segments",
]
