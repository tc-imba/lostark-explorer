"""Provider-neutral observation records and review worksheet helpers."""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import sys
from collections.abc import Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Iterator

from .contracts import validate_segments
from .paths import canonical_reference_frame_path
from .publication import open_output_directory


VIDEO_OBSERVATIONS_SCHEMA_VERSION = 1
USAGE_VALUES = frozenset(
    {
        "usable",
        "gameplay-heavy",
        "duplicate",
        "commentary",
        "unresolved",
    }
)
METHOD_VALUES = frozenset(
    {
        "human-or-agent-review",
        "local-ocr",
        "vision-model",
        "hybrid-review",
    }
)
REVIEW_STATUS_VALUES = ("reviewed", "unreviewed")
OBSERVATION_FIELDS = (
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
)
_REQUIRED_OBSERVATION_FIELDS = frozenset(
    {
        "segmentId",
        "startMs",
        "endMs",
        "referenceFramePaths",
        "subtitleZh",
        "visibleCharacters",
        "actionsZh",
        "usage",
        "reviewStatus",
        "confidence",
        "method",
    }
)
_TEXT_LIST_FIELDS = ("subtitleZh", "visibleCharacters", "actionsZh")
_DESCRIPTION_FIELDS = (
    "locationZh",
    "lightingZh",
    "cameraScaleZh",
    "cameraMovementZh",
)
_FLAG_FIELDS = ("hasHud", "hasCommentary", "hasWatermark")
_CANONICAL_UTC_PATTERN = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z\Z"
)
_SAFE_IDENTIFIER_PATTERN = re.compile(
    r"[a-z0-9]+(?:-[a-z0-9]+)*\Z"
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {
        "con",
        "prn",
        "aux",
        "nul",
        *(f"com{index}" for index in range(1, 10)),
        *(f"lpt{index}" for index in range(1, 10)),
    }
)


class VideoObservationError(RuntimeError):
    """A safe public failure for observation and worksheet operations."""


def _json_text(value: object, *, non_empty: bool = False) -> bool:
    if not isinstance(value, str):
        return False
    if non_empty and not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def _safe_frame_path(value: object) -> bool:
    return canonical_reference_frame_path(value) is not None


def _valid_identifier(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= 128
        and _SAFE_IDENTIFIER_PATTERN.fullmatch(value) is not None
        and value not in _WINDOWS_RESERVED_NAMES
    )


def _canonical_utc_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not _CANONICAL_UTC_PATTERN.fullmatch(
        value
    ):
        return False
    try:
        datetime.fromisoformat(f"{value[:-1]}+00:00")
    except ValueError:
        return False
    return True


def _valid_confidence(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float) and not math.isfinite(value):
        return False
    return 0 <= value <= 1


def _snapshot_mapping(
    value: Mapping[object, object],
) -> tuple[dict[str, object] | None, str | None]:
    try:
        raw_keys = list(value)
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        return None, "access"
    keys: list[str] = []
    seen_keys: set[str] = set()
    for key in raw_keys:
        if type(key) is not str:
            return None, "invalid-keys"
        if key in seen_keys:
            return None, "invalid-keys"
        seen_keys.add(key)
        keys.append(key)
    snapshot: dict[str, object] = {}
    missing = object()
    try:
        for key in keys:
            if key not in value:
                return None, "access"
            item_value = value[key]
            if value.get(key, missing) is missing:
                return None, "access"
            snapshot[key] = item_value
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        return None, "access"
    return snapshot, None


def _close_export_handle(handle: object, *, delete: bool) -> None:
    active_error = sys.exception()
    cleanup_error: BaseException | None = None
    if delete:
        try:
            handle.delete_on_close()
        except BaseException as error:
            cleanup_error = error
    try:
        handle.close()
    except BaseException as error:
        if cleanup_error is None:
            cleanup_error = error
    if active_error is not None:
        if cleanup_error is not None:
            try:
                active_error.add_note(
                    "review worksheet artifact cleanup failed"
                )
            except BaseException:
                pass
        return
    if cleanup_error is not None:
        raise cleanup_error


@contextmanager
def _preserving_context(
    manager: AbstractContextManager[object],
) -> Iterator[object]:
    stack = ExitStack()
    try:
        yield stack.enter_context(manager)
    finally:
        active_error = sys.exception()
        try:
            stack.close()
        except BaseException:
            if active_error is None:
                raise
            try:
                active_error.add_note(
                    "review worksheet output cleanup failed"
                )
            except BaseException:
                pass


def _validate_observation_snapshot(
    observation: dict[str, object],
) -> list[str]:
    issues: list[str] = []
    keys = set(observation)
    unknown = keys - set(OBSERVATION_FIELDS)
    if unknown:
        issues.append("observation has unknown fields or invalid keys")
    for field in OBSERVATION_FIELDS:
        if field in _REQUIRED_OBSERVATION_FIELDS and field not in keys:
            issues.append(f"observation.{field} is required")

    segment_id = observation.get("segmentId")
    if not _valid_identifier(segment_id):
        issues.append(
            "observation.segmentId must be a Task4 safe identifier"
        )

    start_ms = observation.get("startMs")
    end_ms = observation.get("endMs")
    if type(start_ms) is not int or start_ms < 0:
        issues.append(
            "observation.startMs must be a non-negative exact integer"
        )
    if type(end_ms) is not int or end_ms < 0:
        issues.append(
            "observation.endMs must be a non-negative exact integer"
        )
    if (
        type(start_ms) is int
        and type(end_ms) is int
        and start_ms >= end_ms
    ):
        issues.append(
            "observation.endMs must be greater than observation.startMs"
        )

    frame_paths = observation.get("referenceFramePaths")
    if not isinstance(frame_paths, list):
        issues.append("observation.referenceFramePaths must be a list")
    else:
        if not frame_paths:
            issues.append(
                "observation.referenceFramePaths must not be empty"
            )
        seen_frame_paths: set[str] = set()
        duplicate_frame_path = False
        for index, frame_path in enumerate(frame_paths):
            if not _safe_frame_path(frame_path):
                issues.append(
                    "observation.referenceFramePaths"
                    f"[{index}] must be a safe relative POSIX path "
                    "under frames/"
                )
            if isinstance(frame_path, str):
                if frame_path in seen_frame_paths:
                    duplicate_frame_path = True
                else:
                    seen_frame_paths.add(frame_path)
        if duplicate_frame_path:
            issues.append(
                "observation.referenceFramePaths must be unique"
            )

    for field in _TEXT_LIST_FIELDS:
        value = observation.get(field)
        if not isinstance(value, list):
            issues.append(f"observation.{field} must be a list")
            continue
        for index, item in enumerate(value):
            if not _json_text(item):
                issues.append(
                    f"observation.{field}[{index}] must be a JSON-safe string"
                )

    for field in _DESCRIPTION_FIELDS:
        if field not in observation:
            continue
        value = observation[field]
        if value is not None and not _json_text(value, non_empty=True):
            issues.append(
                f"observation.{field} must be a non-empty string or null"
            )

    for field in _FLAG_FIELDS:
        if field in observation and type(observation[field]) is not bool:
            issues.append(f"observation.{field} must be an exact boolean")

    usage = observation.get("usage")
    if not isinstance(usage, str) or usage not in USAGE_VALUES:
        issues.append(
            f"observation.usage must be one of {sorted(USAGE_VALUES)!r}"
        )
    review_status = observation.get("reviewStatus")
    if review_status not in REVIEW_STATUS_VALUES:
        issues.append(
            "observation.reviewStatus must be one of "
            f"{list(REVIEW_STATUS_VALUES)!r}"
        )
    confidence = observation.get("confidence")
    confidence_is_valid = _valid_confidence(confidence)
    if not confidence_is_valid:
        issues.append(
            "observation.confidence must be a finite number between 0 and 1"
        )
    method = observation.get("method")
    if method is not None and (
        not isinstance(method, str) or method not in METHOD_VALUES
    ):
        issues.append(
            f"observation.method must be null or one of "
            f"{sorted(METHOD_VALUES)!r}"
        )

    if "reviewer" in observation:
        reviewer = observation["reviewer"]
        if reviewer is not None and not _json_text(
            reviewer,
            non_empty=True,
        ):
            issues.append(
                "observation.reviewer must be a non-empty string or null"
            )
    if "reviewedAt" in observation:
        reviewed_at = observation["reviewedAt"]
        if reviewed_at is not None and not _canonical_utc_timestamp(
            reviewed_at
        ):
            issues.append(
                "observation.reviewedAt must be canonical UTC ISO-8601 "
                "ending in Z or null"
            )
    if review_status == "reviewed":
        if confidence_is_valid and confidence == 0:
            issues.append(
                "reviewed observation confidence must be greater than 0"
            )
        if not isinstance(method, str) or method not in METHOD_VALUES:
            issues.append(
                "reviewed observation method must identify a supported "
                "review adapter"
            )
        if observation.get("hasCommentary") is True and usage != "commentary":
            issues.append(
                "observation.hasCommentary requires usage 'commentary'"
            )
        if usage == "usable":
            for field in _FLAG_FIELDS:
                if observation.get(field) is True:
                    issues.append(
                        "reviewed observation usage 'usable' requires "
                        f"{field} to be false or absent"
                    )
        if "reviewer" in observation and not _json_text(
            observation["reviewer"],
            non_empty=True,
        ):
            issues.append(
                "reviewed observation reviewer must be a non-empty string "
                "when present"
            )
        if "reviewedAt" in observation and (
            not _canonical_utc_timestamp(observation["reviewedAt"])
        ):
            issues.append(
                "reviewed observation reviewedAt must be canonical UTC "
                "ISO-8601 ending in Z when present"
            )
    if review_status == "unreviewed":
        for field in _TEXT_LIST_FIELDS:
            if observation.get(field) != []:
                issues.append(
                    f"unreviewed observation {field} must be empty"
                )
        for field in _DESCRIPTION_FIELDS:
            if field in observation and observation[field] is not None:
                issues.append(
                    f"unreviewed observation {field} must be null"
                )
        for field in _FLAG_FIELDS:
            if field in observation and observation[field] is not False:
                issues.append(
                    f"unreviewed observation {field} must be false"
                )
        if usage != "unresolved":
            issues.append(
                "unreviewed observation usage must be 'unresolved'"
            )
        if confidence != 0 or isinstance(confidence, bool):
            issues.append("unreviewed observation confidence must be 0")
        if method is not None:
            issues.append("unreviewed observation method must be null")
        if (
            "reviewer" in observation
            and observation["reviewer"] is not None
        ):
            issues.append("unreviewed observation reviewer must be null")
        if (
            "reviewedAt" in observation
            and observation["reviewedAt"] is not None
        ):
            issues.append("unreviewed observation reviewedAt must be null")
    return issues


def validate_observation(observation: object) -> list[str]:
    """Validate one provider-neutral observation record."""
    if not isinstance(observation, Mapping):
        return ["observation must be an object"]
    snapshot, failure = _snapshot_mapping(observation)
    if failure == "invalid-keys":
        return ["observation has unknown fields or invalid keys"]
    if snapshot is None:
        return ["observation could not be safely read"]
    return _validate_observation_snapshot(snapshot)


def validate_observation_document(
    document: object,
    *,
    known_segment_ids: object = None,
    known_ranges_by_segment: object = None,
    known_frame_paths_by_segment: object = None,
    strict_review_audit: bool = False,
) -> list[str]:
    """Validate an ordered observation document and optional exact coverage."""
    if not isinstance(document, Mapping):
        return ["observation document must be an object"]
    document_snapshot, document_failure = _snapshot_mapping(document)
    if document_failure == "invalid-keys":
        return [
            "observation document has unknown fields or invalid keys"
        ]
    if document_snapshot is None:
        return ["observation document could not be safely read"]
    document = document_snapshot
    issues: list[str] = []
    document_keys = set(document)
    unknown = document_keys - {
        "schemaVersion",
        "videoId",
        "observations",
    }
    if unknown:
        issues.append(
            "observation document has unknown fields or invalid keys"
        )
    if (
        type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion")
        != VIDEO_OBSERVATIONS_SCHEMA_VERSION
    ):
        issues.append(
            "observation document schemaVersion must equal "
            f"{VIDEO_OBSERVATIONS_SCHEMA_VERSION} as an exact integer"
        )
    if not _valid_identifier(document.get("videoId")):
        issues.append(
            "observation document videoId must be a Task4 safe identifier"
        )
    if type(strict_review_audit) is not bool:
        issues.append("strict_review_audit must be an exact boolean")

    observations = document.get("observations")
    if not isinstance(observations, list):
        issues.append("observation document observations must be a list")
        return issues

    observed_ids: list[str] = []
    seen_ids: set[str] = set()
    previous_end_ms: int | None = None
    video_id = document.get("videoId")
    frame_path_owners: dict[str, int] = {}
    duplicate_document_evidence = False
    captured_observations: list[dict[str, object] | None] = []
    for index, raw_observation in enumerate(observations):
        path = f"observations[{index}]"
        if not isinstance(raw_observation, Mapping):
            captured_observations.append(None)
            issues.append(f"{path}: observation must be an object")
            continue
        observation, row_failure = _snapshot_mapping(raw_observation)
        if row_failure == "invalid-keys":
            captured_observations.append(None)
            issues.append(
                f"{path}: observation has unknown fields or invalid keys"
            )
            continue
        if observation is None:
            captured_observations.append(None)
            issues.append(f"{path}: observation could not be safely read")
            continue
        captured_observations.append(observation)
        row_issues = _validate_observation_snapshot(observation)
        issues.extend(f"{path}: {issue}" for issue in row_issues)
        segment_id = observation.get("segmentId")
        if _valid_identifier(segment_id):
            assert isinstance(segment_id, str)
            observed_ids.append(segment_id)
            if segment_id in seen_ids:
                issues.append(f"{path}.segmentId is a duplicate segmentId")
            else:
                seen_ids.add(segment_id)
            frame_paths = observation.get("referenceFramePaths")
            if _valid_identifier(video_id) and isinstance(frame_paths, list):
                expected_prefix = f"frames/{video_id}/{segment_id}/"
                for frame_path in frame_paths:
                    if isinstance(frame_path, str):
                        owner = frame_path_owners.get(frame_path)
                        if owner is None:
                            frame_path_owners[frame_path] = index
                        elif owner != index:
                            duplicate_document_evidence = True
                    if (
                        isinstance(frame_path, str)
                        and not frame_path.startswith(expected_prefix)
                    ):
                        issues.append(
                            f"{path}.referenceFramePaths must belong to "
                            "document videoId and segmentId"
                        )
                        break
        start_ms = observation.get("startMs")
        end_ms = observation.get("endMs")
        if type(start_ms) is int and type(end_ms) is int:
            if previous_end_ms is not None and start_ms < previous_end_ms:
                issues.append(
                    f"{path}.startMs must be >= previous observation endMs"
                )
            if start_ms < end_ms:
                previous_end_ms = end_ms
        if (
            strict_review_audit is True
            and observation.get("reviewStatus") == "reviewed"
        ):
            if "reviewer" not in observation:
                issues.append(
                    f"{path}.reviewer is required in strict review mode"
                )
            if "reviewedAt" not in observation:
                issues.append(
                    f"{path}.reviewedAt is required in strict review mode"
                )
    if duplicate_document_evidence:
        issues.append(
            "reference frame evidence is duplicated across observations"
        )

    expected_ids: list[str] | None = None
    if known_segment_ids is not None:
        if (
            not isinstance(known_segment_ids, (list, tuple))
            or any(
                not _valid_identifier(segment_id)
                for segment_id in known_segment_ids
            )
            or len(set(known_segment_ids)) != len(known_segment_ids)
        ):
            issues.append(
                "known_segment_ids must be an ordered unique collection "
                "of Task4 safe identifiers"
            )
        else:
            expected_ids = list(known_segment_ids)
            if observed_ids != expected_ids:
                issues.append(
                    "observation document must exactly cover known_segment_ids "
                    "in source order"
                )

    coverage_ids = expected_ids if expected_ids is not None else observed_ids
    row_by_id = {
        row.get("segmentId"): row
        for row in captured_observations
        if row is not None and isinstance(row.get("segmentId"), str)
    }
    if known_ranges_by_segment is not None:
        if not isinstance(known_ranges_by_segment, Mapping):
            issues.append("known_ranges_by_segment must be a mapping")
        else:
            known_ranges, range_failure = _snapshot_mapping(
                known_ranges_by_segment
            )
            if range_failure == "invalid-keys":
                issues.append(
                    "known_ranges_by_segment has invalid keys"
                )
            elif known_ranges is None:
                issues.append(
                    "known_ranges_by_segment could not be safely read"
                )
            else:
                if set(known_ranges) != set(coverage_ids):
                    issues.append(
                        "known_ranges_by_segment must exactly cover "
                        "segment IDs"
                    )
                for segment_id in coverage_ids:
                    expected_range = known_ranges.get(segment_id)
                    if (
                        not isinstance(expected_range, (list, tuple))
                        or len(expected_range) != 2
                        or type(expected_range[0]) is not int
                        or type(expected_range[1]) is not int
                    ):
                        issues.append(
                            "known range must contain two exact integers"
                        )
                        continue
                    row = row_by_id.get(segment_id)
                    if row is not None and (
                        row.get("startMs"),
                        row.get("endMs"),
                    ) != tuple(expected_range):
                        issues.append(
                            "observation range must exactly match known range"
                        )

    if known_frame_paths_by_segment is not None:
        if not isinstance(known_frame_paths_by_segment, Mapping):
            issues.append(
                "known_frame_paths_by_segment must be a mapping"
            )
        else:
            known_frames, frame_failure = _snapshot_mapping(
                known_frame_paths_by_segment
            )
            if frame_failure == "invalid-keys":
                issues.append(
                    "known_frame_paths_by_segment has invalid keys"
                )
            elif known_frames is None:
                issues.append(
                    "known_frame_paths_by_segment could not be safely read"
                )
            else:
                if set(known_frames) != set(coverage_ids):
                    issues.append(
                        "known_frame_paths_by_segment must exactly cover "
                        "segment IDs"
                    )
                known_frame_owners: set[str] = set()
                duplicate_known_evidence = False
                for segment_id in coverage_ids:
                    expected_paths = known_frames.get(segment_id)
                    if (
                        not isinstance(expected_paths, (list, tuple))
                        or not expected_paths
                        or any(
                            not _safe_frame_path(item)
                            for item in expected_paths
                        )
                    ):
                        issues.append(
                            "known frame paths must be non-empty safe "
                            "relative POSIX paths"
                        )
                        continue
                    unique_expected_paths = set(expected_paths)
                    if len(unique_expected_paths) != len(expected_paths):
                        issues.append("known frame paths must be unique")
                    for expected_path in unique_expected_paths:
                        if expected_path in known_frame_owners:
                            duplicate_known_evidence = True
                        else:
                            known_frame_owners.add(expected_path)
                    row = row_by_id.get(segment_id)
                    if row is not None and row.get(
                        "referenceFramePaths"
                    ) != list(expected_paths):
                        issues.append(
                            "observation frame paths must exactly match "
                            "known frame paths"
                        )
                if duplicate_known_evidence:
                    issues.append(
                        "known frame evidence must be unique across segments"
                    )
    return issues


def build_review_worksheet(
    video_id: object,
    segments_document: object,
    frame_paths_by_segment: object,
) -> dict[str, object]:
    """Build a complete unreviewed worksheet document."""
    try:
        if (
            not _valid_identifier(video_id)
            or not isinstance(segments_document, Mapping)
            or validate_segments(segments_document)
            or segments_document.get("videoId") != video_id
            or not isinstance(frame_paths_by_segment, Mapping)
        ):
            raise VideoObservationError(
                "review worksheet inputs are invalid"
            )
        segments = segments_document.get("segments")
        if not isinstance(segments, list):
            raise VideoObservationError(
                "review worksheet inputs are invalid"
            )
        if any(
            not isinstance(segment, Mapping)
            or not _valid_identifier(segment.get("segmentId"))
            for segment in segments
        ):
            raise VideoObservationError(
                "review worksheet inputs are invalid"
            )
        segment_ids = [segment["segmentId"] for segment in segments]
        if set(frame_paths_by_segment) != set(segment_ids):
            raise VideoObservationError(
                "review worksheet inputs are invalid"
            )

        observations: list[dict[str, object]] = []
        all_frame_paths: set[str] = set()
        expected_names = ("first.jpg", "mid.jpg", "final.jpg")
        for segment in segments:
            segment_id = segment["segmentId"]
            frame_paths = frame_paths_by_segment[segment_id]
            if (
                not isinstance(frame_paths, (list, tuple))
                or len(frame_paths) != 3
                or any(not _safe_frame_path(path) for path in frame_paths)
                or len(set(frame_paths)) != 3
            ):
                raise VideoObservationError(
                    "review worksheet inputs are invalid"
                )
            expected_prefix = f"frames/{video_id}/{segment_id}/"
            if tuple(
                PurePosixPath(path).name for path in frame_paths
            ) != expected_names or any(
                not path.startswith(expected_prefix) for path in frame_paths
            ):
                raise VideoObservationError(
                    "review worksheet inputs are invalid"
                )
            if all_frame_paths.intersection(frame_paths):
                raise VideoObservationError(
                    "review worksheet inputs are invalid"
                )
            all_frame_paths.update(frame_paths)
            observations.append(
                {
                    "segmentId": segment_id,
                    "startMs": segment["startMs"],
                    "endMs": segment["endMs"],
                    "referenceFramePaths": list(frame_paths),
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
            )
        document = {
            "schemaVersion": VIDEO_OBSERVATIONS_SCHEMA_VERSION,
            "videoId": video_id,
            "observations": observations,
        }
        if validate_observation_document(
            document,
            known_segment_ids=segment_ids,
            known_ranges_by_segment={
                segment["segmentId"]: (
                    segment["startMs"],
                    segment["endMs"],
                )
                for segment in segments
            },
            known_frame_paths_by_segment=frame_paths_by_segment,
        ):
            raise VideoObservationError(
                "review worksheet inputs are invalid"
            )
        return document
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except VideoObservationError:
        raise
    except Exception:
        raise VideoObservationError(
            "review worksheet inputs are invalid"
        ) from None


def export_review_worksheet(
    output: object,
    video_id: object,
    segments_document: object,
    frame_paths_by_segment: object,
) -> object:
    """Export a new deterministic review worksheet."""
    if os.name != "nt":
        raise VideoObservationError(
            "review worksheet export requires Windows"
        )
    if not _valid_identifier(video_id):
        raise VideoObservationError(
            "review worksheet export inputs are invalid"
        )
    try:
        output_path = Path(output)
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        raise VideoObservationError(
            "review worksheet export inputs are invalid"
        ) from None
    if ".." in output_path.parts:
        raise VideoObservationError(
            "review worksheet export inputs are invalid"
        )
    document = build_review_worksheet(
        video_id,
        segments_document,
        frame_paths_by_segment,
    )
    committed = False
    try:
        payload = (
            json.dumps(
                document,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
        ).encode("utf-8")
        review_directory = output_path / "review"
        target_name = f"{video_id}.json"
        temp_name = (
            f".{video_id}.{secrets.token_hex(16)}.tmp.json"
        )
        with _preserving_context(
            open_output_directory(
                review_directory,
                create=True,
            )
        ) as guarded_output:
            existing_handle = None
            try:
                existing_handle = guarded_output.open_artifact_handle(
                    target_name,
                    mutable=False,
                )
                existing_handle.snapshot()
            except FileNotFoundError:
                pass
            else:
                raise VideoObservationError(
                    "review worksheet already exists"
                )
            finally:
                if existing_handle is not None:
                    _close_export_handle(
                        existing_handle,
                        delete=False,
                    )
            handle = guarded_output.create_artifact_handle(temp_name)
            published = False
            try:
                handle.write_durable(payload)
                guarded_output.assert_stable()
                handle.rename_no_replace(target_name)
                guarded_output.assert_stable()
                published = True
                committed = True
            finally:
                _close_export_handle(handle, delete=not published)
        return f"review/{target_name}"
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except VideoObservationError:
        if committed:
            raise VideoObservationError(
                "review worksheet committed; cleanup failed"
            ) from None
        raise
    except Exception:
        if committed:
            raise VideoObservationError(
                "review worksheet committed; cleanup failed"
            ) from None
        raise VideoObservationError(
            "review worksheet export failed"
        ) from None


__all__ = [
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
]
