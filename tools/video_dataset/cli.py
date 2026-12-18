from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import secrets
import shutil
import stat
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from pathlib import PurePosixPath

from tools.story_publication import (
    atomic_promote_many,
    promote_video_tree_with_root_commit,
    publication_release_lock_path,
    repository_release_lock,
)
from tools.video_dataset import (
    SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
    VIDEO_SEGMENTS_SCHEMA_VERSION,
)
from tools.video_dataset.alignment import (
    VideoAlignmentError,
    align_segments,
    overlay_alignments,
)
from tools.video_dataset.catalog import (
    CatalogError,
    build_video_catalog,
    validate_built_catalog,
)
from tools.video_dataset.contracts import (
    ALIGNMENT_STATUS_VALUES,
    classify_alignment_confidence,
    validate_alignments,
    validate_catalog,
    validate_generation_records,
    validate_segments,
)
from tools.video_dataset.export import (
    VideoExportError,
    export_generation_dataset,
    publish_reference_frames,
)
from tools.video_dataset.observations import (
    VideoObservationError,
    export_review_worksheet,
    validate_observation_document,
)
from tools.video_dataset.paths import canonical_reference_frame_path
from tools.video_dataset.publication import (
    TARGET_NAME,
    LockUnavailable,
    PublicationError,
    exclusive_index_lock,
    open_output_directory,
    open_transaction_log,
    publish_catalog,
    recover_publication,
)
from tools.video_dataset.segments import (
    VideoSegmentError,
    detect_scene_boundaries,
    extract_segment_frames,
    segments_from_boundaries,
)
from tools.video_dataset.tooling import VideoToolError, resolve_media_tools


DEFAULT_OUTPUT = ".story-work/video-dataset"
DEFAULT_STABLE_AGE_SECONDS = 60
CATALOG_NAME = TARGET_NAME
ALIGNMENT_INPUT_NAME = "alignment-input.json"
ALIGNMENTS_NAME = "shot-video-alignments.json"
EXPORT_DIRECTORY_NAME = "export"
EXIT_CONFIG = 2
EXIT_PROCESSING = 3
EXIT_WRITE = 4
_CURRENT_STORY_ALIGNMENT = object()


class CliConfigError(RuntimeError):
    """A safe command configuration failure."""


class CatalogWriteError(RuntimeError):
    """A safe catalog publication failure."""


class SegmentWorkflowError(RuntimeError):
    """A safe video-segmentation workflow failure."""


class AlignmentWorkflowError(RuntimeError):
    """A safe screenplay/video alignment workflow failure."""


class ExportWorkflowError(RuntimeError):
    """A safe video dataset export workflow failure."""


class DatasetWriteError(RuntimeError):
    """A safe derived video dataset publication failure."""


def _publication_platform_name() -> str:
    return os.name


class SafeArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        del message
        self.print_usage(sys.stderr)
        self.exit(2, f"{self.prog}: error: invalid command arguments\n")


def _stable_age(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError:
        raise argparse.ArgumentTypeError("invalid stable age") from None
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("invalid stable age")
    return seconds


def _add_output(command_parser: argparse.ArgumentParser) -> None:
    command_parser.add_argument("--output", default=DEFAULT_OUTPUT)


def _add_media_source(command_parser: argparse.ArgumentParser) -> None:
    command_parser.add_argument("--video-root", required=True)
    command_parser.add_argument("--ffmpeg-dir")


def _add_stable_age(command_parser: argparse.ArgumentParser) -> None:
    command_parser.add_argument(
        "--stable-age-seconds",
        type=_stable_age,
        default=DEFAULT_STABLE_AGE_SECONDS,
    )


def parser() -> argparse.ArgumentParser:
    command_parser = SafeArgumentParser(prog="video-dataset")
    subparsers = command_parser.add_subparsers(dest="mode", required=True)

    index_parser = subparsers.add_parser("index")
    _add_media_source(index_parser)
    _add_output(index_parser)
    _add_stable_age(index_parser)

    segment_parser = subparsers.add_parser("segment")
    _add_media_source(segment_parser)
    _add_output(segment_parser)
    segment_parser.add_argument("--video-id")

    align_parser = subparsers.add_parser("align")
    align_parser.add_argument("--story-data", required=True)
    _add_output(align_parser)
    align_parser.add_argument("--observations")

    export_parser = subparsers.add_parser("export")
    export_parser.add_argument("--story-data", required=True)
    _add_output(export_parser)
    export_parser.add_argument("--public-output")

    all_parser = subparsers.add_parser("all")
    _add_media_source(all_parser)
    all_parser.add_argument("--story-data", required=True)
    _add_output(all_parser)
    _add_stable_age(all_parser)
    all_parser.add_argument("--observations")
    all_parser.add_argument("--public-output")

    return command_parser


def _is_reparse_stat(file_stat: os.stat_result) -> bool:
    attributes = getattr(file_stat, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(file_stat.st_mode) or bool(
        attributes & reparse_flag
    )


def _existing_components(path: Path) -> list[Path]:
    components: list[Path] = []
    current = path
    while True:
        if current.exists() or current.is_symlink():
            components.append(current)
        if current.parent == current:
            break
        current = current.parent
    components.reverse()
    return components


def _reject_reparse_components(path: Path) -> None:
    try:
        for component in _existing_components(path):
            if _is_reparse_stat(os.lstat(component)):
                raise CliConfigError(
                    "output path is not a regular directory"
                )
    except CliConfigError:
        raise
    except OSError:
        raise CliConfigError(
            "output path cannot be inspected"
        ) from None


def _is_relative_to(path: Path, parent: Path) -> bool:
    try:
        path.relative_to(parent)
    except ValueError:
        return False
    return True


def _resolve_paths(
    video_root_value: str,
    output_value: str,
) -> tuple[Path, Path]:
    try:
        video_root = Path(video_root_value).resolve(strict=True)
        output = Path(os.path.abspath(output_value))
    except (OSError, RuntimeError):
        raise CliConfigError(
            "input or output path is invalid"
        ) from None
    if not video_root.is_dir():
        raise CliConfigError("video root must be a directory")
    _validate_output_separation(video_root, output)
    return video_root, output


def _validate_output_separation(
    video_root: Path,
    output: Path,
) -> None:
    if (
        output == video_root
        or _is_relative_to(output, video_root)
        or _is_relative_to(video_root, output)
    ):
        raise CliConfigError(
            "output must be separate from video root"
        )


def _paths_overlap(first: Path, second: Path) -> bool:
    return (
        first == second
        or _is_relative_to(first, second)
        or _is_relative_to(second, first)
    )


def _resolve_story_work_paths(
    story_data_value: str,
    output_value: str,
) -> tuple[Path, Path]:
    try:
        story_data = Path(story_data_value).resolve(strict=True)
        output = Path(os.path.abspath(output_value))
    except (OSError, RuntimeError):
        raise CliConfigError(
            "story data or output path is invalid"
        ) from None
    if not story_data.is_dir():
        raise CliConfigError("story data must be a directory")
    _reject_reparse_components(output)
    if _paths_overlap(story_data, output):
        raise CliConfigError(
            "output must be separate from story data"
        )
    return story_data, output


def _resolve_public_output(
    value: str,
    *,
    dataset_root: Path,
    story_data: Path,
    video_root: Path | None = None,
) -> Path:
    try:
        public_output = Path(os.path.abspath(value))
    except (OSError, RuntimeError):
        raise CliConfigError("public output path is invalid") from None
    _reject_reparse_components(public_output)
    canonical_public_output = story_data / "video"
    forbidden_roots = (
        dataset_root,
        *(() if video_root is None else (video_root,)),
    )
    if any(
        _paths_overlap(root, public_output)
        for root in forbidden_roots
    ) or (
        public_output != canonical_public_output
        and _paths_overlap(story_data, public_output)
    ):
        raise CliConfigError(
            "public output must be separate from input and dataset paths"
        )
    return public_output


def _read_json(
    path: Path,
    *,
    error_type: type[RuntimeError],
    message: str,
) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise error_type(message) from None


def _storyline_sort_key(value: str) -> tuple[int, object]:
    try:
        return (0, tuple(int(part) for part in value.split("+")))
    except ValueError:
        return (1, value)


def _safe_story_file(
    story_data: Path,
    relative_value: object,
) -> Path:
    if not isinstance(relative_value, str) or not relative_value:
        raise AlignmentWorkflowError(
            "story manifest entry is invalid"
        )
    relative = PurePosixPath(relative_value)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or not relative.parts
    ):
        raise AlignmentWorkflowError(
            "story manifest entry is invalid"
        )
    try:
        path = story_data.joinpath(*relative.parts).resolve(strict=True)
    except (OSError, RuntimeError):
        raise AlignmentWorkflowError(
            "story document is unavailable"
        ) from None
    if not path.is_file() or not _is_relative_to(path, story_data):
        raise AlignmentWorkflowError(
            "story manifest entry is invalid"
        )
    return path


def _load_stories(
    story_data: Path,
    *,
    error_type: type[RuntimeError] = AlignmentWorkflowError,
) -> tuple[
    dict[str, Mapping[str, object]],
    list[dict[str, str]],
]:
    manifest = _read_json(
        story_data / "main" / "manifest.json",
        error_type=error_type,
        message="story manifest is unavailable",
    )
    if not isinstance(manifest, Mapping):
        raise error_type("story manifest is invalid")
    raw_entries = manifest.get("storylines")
    if not isinstance(raw_entries, list):
        raise error_type("story manifest is invalid")
    entries: list[tuple[str, str, str]] = []
    seen_storyline_ids: set[str] = set()
    for entry in raw_entries:
        if not isinstance(entry, Mapping):
            raise error_type("story manifest is invalid")
        storyline_id = entry.get("storylineId")
        story_path = entry.get("storyPath")
        display_title = entry.get("displayTitle", "")
        if (
            not isinstance(storyline_id, str)
            or not storyline_id
            or not isinstance(story_path, str)
            or not story_path
            or not isinstance(display_title, str)
            or storyline_id in seen_storyline_ids
        ):
            raise error_type("story manifest is invalid")
        seen_storyline_ids.add(storyline_id)
        entries.append((storyline_id, story_path, display_title))
    entries.sort(key=lambda item: _storyline_sort_key(item[0]))

    stories: dict[str, Mapping[str, object]] = {}
    metadata: list[dict[str, str]] = []
    for storyline_id, story_path, display_title in entries:
        try:
            path = _safe_story_file(story_data, story_path)
        except AlignmentWorkflowError:
            raise error_type("story document is unavailable") from None
        story = _read_json(
            path,
            error_type=error_type,
            message="story document is unavailable",
        )
        if not isinstance(story, Mapping):
            raise error_type("story document is invalid")
        storyline = story.get("storyline")
        if (
            not isinstance(storyline, Mapping)
            or storyline.get("storylineId") != storyline_id
        ):
            raise error_type("story document is invalid")
        stories[storyline_id] = story
        metadata.append(
            {
                "storylineId": storyline_id,
                "displayTitle": display_title,
                "storyPath": story_path,
            }
        )
    return stories, metadata


def _flatten_story_shots(
    stories: Mapping[str, Mapping[str, object]],
) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    seen_shot_ids: set[str] = set()
    for storyline_id, story in stories.items():
        storyline = story.get("storyline")
        title = (
            storyline.get("displayTitle")
            if isinstance(storyline, Mapping)
            else story.get("titleZh")
        )
        scenes = story.get("scenes")
        if not isinstance(scenes, list):
            raise AlignmentWorkflowError("story document is invalid")
        for scene in scenes:
            if not isinstance(scene, Mapping):
                raise AlignmentWorkflowError(
                    "story document is invalid"
                )
            scene_id = scene.get("sceneId")
            heading = scene.get("headingZh")
            shots = scene.get("shots")
            if (
                not isinstance(scene_id, str)
                or not isinstance(heading, str)
                or not isinstance(shots, list)
            ):
                raise AlignmentWorkflowError(
                    "story document is invalid"
                )
            for shot in shots:
                if not isinstance(shot, Mapping):
                    raise AlignmentWorkflowError(
                        "story document is invalid"
                    )
                shot_id = shot.get("shotId")
                blocks = shot.get("blocks")
                characters = shot.get("characters", [])
                if (
                    not isinstance(shot_id, str)
                    or not shot_id
                    or shot_id in seen_shot_ids
                    or not isinstance(blocks, list)
                    or not isinstance(characters, list)
                ):
                    raise AlignmentWorkflowError(
                        "story document is invalid"
                    )
                seen_shot_ids.add(shot_id)
                dialogue = [
                    block["textZh"]
                    for block in blocks
                    if isinstance(block, Mapping)
                    and block.get("type") == "dialogue"
                    and isinstance(block.get("textZh"), str)
                    and block.get("textZh")
                ]
                result.append(
                    {
                        "storylineId": storyline_id,
                        "sceneId": scene_id,
                        "shotId": shot_id,
                        "sequence": shot.get("sequence"),
                        "dialogueZh": dialogue,
                        "characters": list(characters),
                        "locationZh": heading,
                        "headingZh": heading,
                        "chapterTitleZh": (
                            title if isinstance(title, str) else ""
                        ),
                        "titleZh": (
                            title if isinstance(title, str) else ""
                        ),
                    }
                )
    return result


def _reject_catalog_reparse(catalog_path: Path) -> None:
    try:
        file_stat = os.lstat(catalog_path)
    except FileNotFoundError:
        return
    except OSError:
        raise CatalogWriteError(
            "catalog target cannot be inspected"
        ) from None
    if _is_reparse_stat(file_stat) or not stat.S_ISREG(
        file_stat.st_mode
    ):
        raise CliConfigError(
            "catalog target must be a regular file"
        )


def _validate_document(document: object) -> None:
    try:
        issues = validate_catalog(document)
        if not issues:
            issues = validate_built_catalog(document)
    except (MemoryError, KeyboardInterrupt, SystemExit):
        raise
    except Exception:
        raise CatalogError(
            "generated video catalog failed validation"
        ) from None
    if issues:
        raise CatalogError(
            "generated video catalog failed validation"
        )


def _serialize_catalog(document: object) -> bytes:
    try:
        serialized = json.dumps(
            document,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            indent=2,
        )
    except (OverflowError, TypeError, ValueError):
        raise CatalogError(
            "generated video catalog is not JSON serializable"
        ) from None
    return (serialized + "\n").encode("utf-8")


def _validate_readback(
    payload: bytes,
    *,
    expected_payload: bytes,
    expected_document: object,
) -> None:
    try:
        document = json.loads(payload.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        raise PublicationError(
            "catalog readback is invalid"
        ) from None
    try:
        _validate_document(document)
    except CatalogError:
        raise PublicationError(
            "catalog readback failed validation"
        ) from None
    if payload != expected_payload or document != expected_document:
        raise PublicationError(
            "catalog readback did not match"
        )


def _run_index(args: argparse.Namespace) -> int:
    if _publication_platform_name() != "nt":
        raise CliConfigError("publication requires Windows")
    video_root, output_path = _resolve_paths(
        args.video_root,
        args.output,
    )
    document: object
    with open_output_directory(output_path, create=True) as output:
        _validate_output_separation(video_root, output.path)
        with exclusive_index_lock(output):
            with open_transaction_log(output) as transaction_log:
                output.assert_stable()
                _reject_catalog_reparse(output.child(CATALOG_NAME))
                recover_publication(
                    output,
                    transaction_log=transaction_log,
                )
                output.assert_stable()

                try:
                    ffmpeg_directory = (
                        None
                        if args.ffmpeg_dir is None
                        else Path(args.ffmpeg_dir)
                    )
                    tools = resolve_media_tools(ffmpeg_directory)
                except VideoToolError:
                    raise
                except (MemoryError, KeyboardInterrupt, SystemExit):
                    raise
                except Exception:
                    raise VideoToolError(
                        "media tools could not be resolved"
                    ) from None

                try:
                    document = build_video_catalog(
                        video_root,
                        tools,
                        stable_age_seconds=args.stable_age_seconds,
                    )
                except (CatalogError, VideoToolError):
                    raise
                except (MemoryError, KeyboardInterrupt, SystemExit):
                    raise
                except Exception:
                    raise CatalogError(
                        "video catalog could not be built"
                    ) from None

                output.assert_stable()
                _validate_document(document)
                payload = _serialize_catalog(document)
                publish_catalog(
                    output,
                    payload,
                    transaction_log=transaction_log,
                    readback_validator=(
                        lambda readback: _validate_readback(
                            readback,
                            expected_payload=payload,
                            expected_document=document,
                        )
                    ),
                )

    totals = document["totals"]
    print(
        f"indexed {CATALOG_NAME}: "
        f"status={document['scanStatus']} "
        f"discovered={totals['discovered']} "
        f"cataloged={totals['cataloged']} "
        f"skipped={totals['skipped']}"
    )
    return 0


def _load_catalog(output_path: Path) -> dict[str, object]:
    try:
        payload = (output_path / CATALOG_NAME).read_text(encoding="utf-8")
        document = json.loads(payload)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise SegmentWorkflowError(
            "video catalog is unavailable"
        ) from None
    if validate_catalog(document) or validate_built_catalog(document):
        raise SegmentWorkflowError("video catalog is invalid")
    assert isinstance(document, dict)
    return document


def _load_workflow_catalog(
    output_path: Path,
    *,
    error_type: type[RuntimeError],
) -> dict[str, object]:
    document = _read_json(
        output_path / CATALOG_NAME,
        error_type=error_type,
        message="video catalog is unavailable",
    )
    try:
        invalid = (
            validate_catalog(document)
            or validate_built_catalog(document)
        )
    except (MemoryError, KeyboardInterrupt, SystemExit):
        raise
    except Exception:
        raise error_type("video catalog is invalid") from None
    if invalid or not isinstance(document, dict):
        raise error_type("video catalog is invalid")
    return document


def _filename_hints(relative_path: object) -> list[str]:
    if not isinstance(relative_path, str) or not relative_path:
        raise AlignmentWorkflowError("video catalog is invalid")
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise AlignmentWorkflowError("video catalog is invalid")
    candidates = [relative.stem, *relative.parts[:-1]]
    return list(
        dict.fromkeys(
            value
            for value in candidates
            if isinstance(value, str) and value
        )
    )


def _load_segment_inputs(
    output_path: Path,
    catalog: Mapping[str, object],
    *,
    error_type: type[RuntimeError],
) -> tuple[
    list[dict[str, object]],
    dict[str, dict[str, object]],
]:
    videos = catalog.get("videos")
    if not isinstance(videos, list):
        raise error_type("video catalog is invalid")
    catalog_videos: dict[str, Mapping[str, object]] = {}
    video_order: list[str] = []
    for video in videos:
        if not isinstance(video, Mapping):
            raise error_type("video catalog is invalid")
        video_id = video.get("videoId")
        if (
            not isinstance(video_id, str)
            or not video_id
            or video_id in catalog_videos
        ):
            raise error_type("video catalog is invalid")
        catalog_videos[video_id] = video
        video_order.append(video_id)

    segments_directory = output_path / "video-segments"
    try:
        segment_files = sorted(
            (
                path
                for path in segments_directory.iterdir()
                if path.is_file() and path.suffix.casefold() == ".json"
            ),
            key=lambda path: (path.name.casefold(), path.name),
        )
    except OSError:
        raise error_type("video segments are unavailable") from None
    if not segment_files:
        raise error_type("video segments are unavailable")

    segments_by_video: dict[str, list[dict[str, object]]] = {}
    segment_index: dict[str, dict[str, object]] = {}
    for path in segment_files:
        document = _read_json(
            path,
            error_type=error_type,
            message="video segments are unavailable",
        )
        if validate_segments(document) or not isinstance(
            document,
            Mapping,
        ):
            raise error_type("video segments are invalid")
        video_id = document.get("videoId")
        raw_segments = document.get("segments")
        if (
            not isinstance(video_id, str)
            or video_id not in catalog_videos
            or path.stem != video_id
            or video_id in segments_by_video
            or not isinstance(raw_segments, list)
        ):
            raise error_type("video segments are invalid")
        enriched_segments: list[dict[str, object]] = []
        for raw_segment in raw_segments:
            if not isinstance(raw_segment, Mapping):
                raise error_type("video segments are invalid")
            segment_id = raw_segment.get("segmentId")
            if (
                not isinstance(segment_id, str)
                or not segment_id
                or segment_id in segment_index
            ):
                raise error_type("video segments are invalid")
            segment = dict(raw_segment)
            segment["videoId"] = video_id
            enriched_segments.append(segment)
            segment_index[segment_id] = segment
        segments_by_video[video_id] = enriched_segments

    result: list[dict[str, object]] = []
    for video_id in video_order:
        segments = segments_by_video.get(video_id)
        if segments is None:
            continue
        video = catalog_videos[video_id]
        try:
            hints = _filename_hints(video.get("relativePath"))
        except AlignmentWorkflowError:
            raise error_type("video catalog is invalid") from None
        result.append(
            {
                "videoId": video_id,
                "relativePath": video.get("relativePath"),
                "durationMs": video.get("durationMs"),
                "filenameHints": hints,
                "segments": segments,
            }
        )
    return result, segment_index


def _observation_files(
    value: str | None,
    *,
    output_path: Path,
) -> list[Path]:
    explicit = value is not None
    raw_path = (
        Path(value)
        if value is not None
        else output_path / "observations"
    )
    try:
        path = raw_path.resolve(strict=True)
    except FileNotFoundError:
        if explicit:
            raise CliConfigError(
                "observations path is unavailable"
            ) from None
        return []
    except (OSError, RuntimeError):
        raise CliConfigError("observations path is invalid") from None
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise CliConfigError(
            "observations path must be a file or directory"
        )
    try:
        files = sorted(
            (
                candidate
                for candidate in path.rglob("*.json")
                if candidate.is_file()
            ),
            key=lambda candidate: (
                candidate.relative_to(path).as_posix().casefold(),
                candidate.relative_to(path).as_posix(),
            ),
        )
    except (OSError, RuntimeError):
        raise CliConfigError(
            "observations path cannot be inspected"
        ) from None
    if explicit and not files:
        raise CliConfigError("observations directory is empty")
    return files


def _load_observations(
    value: str | None,
    *,
    output_path: Path,
    segment_index: Mapping[str, Mapping[str, object]],
) -> dict[str, dict[str, object]]:
    result: dict[str, dict[str, object]] = {}
    for path in _observation_files(value, output_path=output_path):
        document = _read_json(
            path,
            error_type=AlignmentWorkflowError,
            message="video observations are unavailable",
        )
        validation_document = document
        if isinstance(document, Mapping):
            raw_observations = document.get("observations")
            if isinstance(raw_observations, list):
                validation_rows: list[object] = []
                for observation in raw_observations:
                    if not isinstance(observation, Mapping):
                        validation_rows.append(observation)
                        continue
                    validation_row = dict(observation)
                    if (
                        validation_row.get("reviewStatus")
                        == "unreviewed"
                        and validation_row.get("method") == "local-ocr"
                    ):
                        validation_row["reviewStatus"] = "reviewed"
                        confidence = validation_row.get("confidence")
                        if (
                            not isinstance(confidence, bool)
                            and confidence == 0
                        ):
                            validation_row["confidence"] = 1e-12
                        if validation_row.get("reviewer") is None:
                            validation_row.pop("reviewer", None)
                        if validation_row.get("reviewedAt") is None:
                            validation_row.pop("reviewedAt", None)
                    validation_rows.append(validation_row)
                validation_document = dict(document)
                validation_document["observations"] = validation_rows
        try:
            issues = validate_observation_document(validation_document)
        except (MemoryError, KeyboardInterrupt, SystemExit):
            raise
        except Exception:
            raise AlignmentWorkflowError(
                "video observations are invalid"
            ) from None
        if issues or not isinstance(document, Mapping):
            raise AlignmentWorkflowError(
                "video observations are invalid"
            )
        video_id = document.get("videoId")
        observations = document.get("observations")
        if (
            not isinstance(video_id, str)
            or not isinstance(observations, list)
        ):
            raise AlignmentWorkflowError(
                "video observations are invalid"
            )
        for observation in observations:
            if not isinstance(observation, Mapping):
                raise AlignmentWorkflowError(
                    "video observations are invalid"
                )
            segment_id = observation.get("segmentId")
            segment = (
                segment_index.get(segment_id)
                if isinstance(segment_id, str)
                else None
            )
            if (
                segment is None
                or segment.get("videoId") != video_id
                or segment.get("startMs") != observation.get("startMs")
                or segment.get("endMs") != observation.get("endMs")
                or segment_id in result
            ):
                raise AlignmentWorkflowError(
                    "video observations are invalid"
                )
            result[segment_id] = dict(observation)
    return result


def _enrich_segments(
    videos: list[dict[str, object]],
    segment_index: dict[str, dict[str, object]],
    observations: Mapping[str, Mapping[str, object]],
) -> None:
    defaults: dict[str, object] = {
        "referenceFramePaths": [],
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
        "reviewStatus": "unreviewed",
        "confidence": 0,
        "method": None,
        "reviewer": None,
        "reviewedAt": None,
    }
    for video in videos:
        segments = video.get("segments")
        if not isinstance(segments, list):
            raise AlignmentWorkflowError("video segments are invalid")
        for index, raw_segment in enumerate(segments):
            if not isinstance(raw_segment, Mapping):
                raise AlignmentWorkflowError(
                    "video segments are invalid"
                )
            segment_id = raw_segment.get("segmentId")
            if not isinstance(segment_id, str):
                raise AlignmentWorkflowError(
                    "video segments are invalid"
                )
            enriched = dict(raw_segment)
            enriched.update(defaults)
            observation = observations.get(segment_id)
            if observation is not None:
                enriched.update(observation)
                enriched["videoId"] = raw_segment.get("videoId")
            segments[index] = enriched
            segment_index[segment_id] = enriched


def _write_workflow_json(path: Path, document: object) -> None:
    try:
        _publish_json(path, document)
    except SegmentWorkflowError:
        raise DatasetWriteError(
            "video dataset artifact could not be written"
        ) from None


def _load_story_root_manifest(
    story_data: Path,
) -> tuple[dict[str, object], bytes]:
    path = story_data / "manifest.json"
    try:
        payload = path.read_bytes()
        document = json.loads(payload.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise DatasetWriteError(
            "story root manifest is unavailable"
        ) from None
    if (
        not isinstance(document, dict)
        or type(document.get("schemaVersion")) is not int
        or document.get("schemaVersion") != 2
    ):
        raise DatasetWriteError(
            "story root manifest is invalid"
        )
    return document, payload


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        records = [json.loads(line) for line in lines]
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise DatasetWriteError(
            "published video dataset is incomplete"
        ) from None
    if any(not isinstance(record, dict) for record in records):
        raise DatasetWriteError(
            "published video dataset is incomplete"
        )
    return records


def _safe_published_frame_path(
    public_output: Path,
    raw_path: object,
) -> Path:
    relative = canonical_reference_frame_path(raw_path)
    if relative is None:
        raise DatasetWriteError(
            "published video dataset is incomplete"
        )
    try:
        output_resolved = public_output.resolve(strict=True)
        frame = output_resolved.joinpath(
            *relative.parts
        ).resolve(strict=True)
    except (OSError, RuntimeError):
        raise DatasetWriteError(
            "published video dataset is incomplete"
        ) from None
    if (
        not frame.is_file()
        or not _is_relative_to(frame, output_resolved)
    ):
        raise DatasetWriteError(
            "published video dataset is incomplete"
        )
    return frame


def _verify_export_complete(
    export_output: Path,
    *,
    known_shot_ids: list[str],
    segment_index: Mapping[str, Mapping[str, object]],
    expected_story_snapshot_digest: str | None = None,
) -> None:
    manifest = _read_json(
        export_output / "manifest.json",
        error_type=DatasetWriteError,
        message="published video dataset is incomplete",
    )
    if (
        not isinstance(manifest, Mapping)
        or manifest.get("schemaVersion") != 1
        or manifest.get("catalogPath") != CATALOG_NAME
        or manifest.get("generationDatasetPath")
        != "video-generation-dataset.jsonl"
        or manifest.get("alignmentDatasetPath")
        != "shot-video-alignments.jsonl"
        or manifest.get("byShotPathTemplate")
        != "alignments/by-shot/{shotId}.json"
        or (
            expected_story_snapshot_digest is not None
            and manifest.get("storySnapshotDigest")
            != expected_story_snapshot_digest
        )
    ):
        raise DatasetWriteError(
            "published video dataset is incomplete"
        )
    catalog = _load_workflow_catalog(
        export_output,
        error_type=DatasetWriteError,
    )
    records = _read_jsonl(
        export_output / "video-generation-dataset.jsonl"
    )
    alignment_rows = _read_jsonl(
        export_output / "shot-video-alignments.jsonl"
    )
    if (
        type(manifest.get("generationRecordCount")) is not int
        or manifest.get("generationRecordCount") != len(records)
        or type(manifest.get("alignmentCount")) is not int
        or manifest.get("alignmentCount") != len(alignment_rows)
    ):
        raise DatasetWriteError(
            "published video dataset is incomplete"
        )
    try:
        issues = validate_generation_records(
            records,
            known_shot_ids=known_shot_ids,
            video_index=_catalog_video_index(
                catalog,
                error_type=DatasetWriteError,
            ),
            segment_index=segment_index,
        )
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except DatasetWriteError:
        raise
    except Exception:
        raise DatasetWriteError(
            "published video dataset is incomplete"
        ) from None
    if issues:
        raise DatasetWriteError(
            "published video dataset is incomplete"
        )

    seen_shot_ids: set[str] = set()
    for record in records:
        shot_id = record.get("shotId")
        references = record.get("videoReferences")
        if (
            not isinstance(shot_id, str)
            or not shot_id
            or not shot_id.isascii()
            or any(
                not (
                    character.isalnum()
                    or character in "._-"
                )
                for character in shot_id
            )
            or shot_id in seen_shot_ids
            or not isinstance(references, list)
        ):
            raise DatasetWriteError(
                "published video dataset is incomplete"
            )
        seen_shot_ids.add(shot_id)
        shard = _read_json(
            (
                export_output
                / "alignments"
                / "by-shot"
                / f"{shot_id}.json"
            ),
            error_type=DatasetWriteError,
            message="published video dataset is incomplete",
        )
        if (
            not isinstance(shard, Mapping)
            or shard.get("shotId") != shot_id
            or shard.get("videoReferences") != references
        ):
            raise DatasetWriteError(
                "published video dataset is incomplete"
            )
        for reference in references:
            if not isinstance(reference, Mapping):
                raise DatasetWriteError(
                    "published video dataset is incomplete"
                )
            frame_paths = reference.get("referenceFramePaths")
            if not isinstance(frame_paths, list):
                raise DatasetWriteError(
                    "published video dataset is incomplete"
                )
            for frame_path in frame_paths:
                _safe_published_frame_path(
                    export_output,
                    frame_path,
                )


def _serialized_story_video_manifest(
    original_document: Mapping[str, object],
    *,
    story_snapshot_digest: str | None = None,
) -> bytes:
    updated = dict(original_document)
    video_entry = {
        "manifestPath": "video/manifest.json",
        "available": True,
    }
    if story_snapshot_digest is not None:
        video_entry["storySnapshotDigest"] = story_snapshot_digest
    updated["video"] = video_entry
    try:
        return (
            json.dumps(
                updated,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                indent=2,
            )
            + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError):
        raise DatasetWriteError(
            "story root manifest is invalid"
        ) from None


def _publish_story_video_manifest(
    story_data: Path,
    *,
    original_document: Mapping[str, object],
    original_payload: bytes,
    updated_payload: bytes | None = None,
) -> None:
    path = story_data / "manifest.json"
    temporary = path.with_name(
        f".{path.name}.{secrets.token_hex(16)}.tmp"
    )
    try:
        if path.read_bytes() != original_payload:
            raise DatasetWriteError(
                "story root manifest changed during publication"
            )
        payload = (
            _serialized_story_video_manifest(original_document)
            if updated_payload is None
            else updated_payload
        )
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except DatasetWriteError:
        raise
    except OSError:
        raise DatasetWriteError(
            "story root manifest is unavailable"
        ) from None
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def _publish_local_reference_frames(
    *,
    dataset_root: Path,
    local_output: Path,
    references: list[dict[str, object]],
) -> int:
    try:
        dataset_resolved = dataset_root.resolve(strict=True)
        local_resolved = local_output.resolve(strict=False)
    except (OSError, RuntimeError):
        raise DatasetWriteError(
            "local reference frame export failed"
        ) from None
    if (
        dataset_resolved == local_resolved
        or not _is_relative_to(local_resolved, dataset_resolved)
    ):
        raise ExportWorkflowError(
            "local reference frame export inputs are invalid"
        )

    relative_paths: set[str] = set()
    for reference in references:
        if not isinstance(reference, Mapping):
            raise ExportWorkflowError(
                "local reference frame export inputs are invalid"
            )
        raw_paths = reference.get("referenceFramePaths")
        if not isinstance(raw_paths, list):
            raise ExportWorkflowError(
                "local reference frame export inputs are invalid"
            )
        for raw_path in raw_paths:
            relative = canonical_reference_frame_path(raw_path)
            if relative is None:
                raise ExportWorkflowError(
                    "local reference frame export inputs are invalid"
                )
            relative_paths.add(relative.as_posix())

    copied = 0
    for relative_text in sorted(relative_paths):
        relative = Path(*PurePosixPath(relative_text).parts)
        try:
            source = (dataset_resolved / relative).resolve(strict=True)
        except (OSError, RuntimeError):
            raise DatasetWriteError(
                "local reference frame export failed"
            ) from None
        if (
            not source.is_file()
            or not _is_relative_to(source, dataset_resolved)
            or _is_relative_to(source, local_resolved)
        ):
            raise ExportWorkflowError(
                "local reference frame export inputs are invalid"
            )
        destination = local_resolved / relative
        _reject_reparse_components(destination)
        temporary = destination.with_name(
            f".{destination.name}.{secrets.token_hex(16)}.tmp"
        )
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            _reject_reparse_components(destination)
            with source.open("rb") as source_stream:
                with temporary.open("xb") as destination_stream:
                    shutil.copyfileobj(
                        source_stream,
                        destination_stream,
                    )
                    destination_stream.flush()
                    os.fsync(destination_stream.fileno())
            os.replace(temporary, destination)
        except (KeyboardInterrupt, MemoryError, SystemExit):
            raise
        except CliConfigError:
            raise
        except Exception:
            raise DatasetWriteError(
                "local reference frame export failed"
            ) from None
        finally:
            active_error = sys.exception()
            try:
                temporary.unlink(missing_ok=True)
            except BaseException as cleanup_error:
                if active_error is not None:
                    try:
                        active_error.add_note(
                            "local reference frame temporary cleanup failed"
                        )
                    except BaseException:
                        pass
                elif isinstance(
                    cleanup_error,
                    (KeyboardInterrupt, MemoryError, SystemExit),
                ):
                    raise
                else:
                    raise DatasetWriteError(
                        "local reference frame export failed"
                    ) from None
        copied += 1
    return copied


def _catalog_source(video_root: Path, relative_path: object) -> Path:
    if not isinstance(relative_path, str) or not relative_path:
        raise SegmentWorkflowError("catalog source path is invalid")
    relative = Path(relative_path.replace("/", os.sep))
    if relative.is_absolute() or ".." in relative.parts:
        raise SegmentWorkflowError("catalog source path is invalid")
    try:
        source = (video_root / relative).resolve(strict=True)
    except (OSError, RuntimeError):
        raise SegmentWorkflowError(
            "catalog source is unavailable"
        ) from None
    if not source.is_file() or not _is_relative_to(source, video_root):
        raise SegmentWorkflowError("catalog source path is invalid")
    return source


def _publish_json(path: Path, document: object) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = (
            json.dumps(
                document,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                indent=2,
            )
            + "\n"
        ).encode("utf-8")
        temporary = path.with_name(
            f".{path.name}.{secrets.token_hex(16)}.tmp"
        )
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except (OSError, TypeError, ValueError):
        try:
            temporary.unlink(missing_ok=True)
        except (OSError, UnboundLocalError):
            pass
        raise SegmentWorkflowError(
            "video segment document could not be written"
        ) from None


def _run_segment(args: argparse.Namespace) -> int:
    video_root, output_path = _resolve_paths(
        args.video_root,
        args.output,
    )
    catalog = _load_catalog(output_path)
    videos = catalog.get("videos")
    if not isinstance(videos, list):
        raise SegmentWorkflowError("video catalog is invalid")
    selected = [
        video
        for video in videos
        if isinstance(video, dict)
        and (
            getattr(args, "video_id", None) is None
            or video.get("videoId") == getattr(args, "video_id", None)
        )
    ]
    if getattr(args, "video_id", None) is not None and not selected:
        raise SegmentWorkflowError("video id is unknown")

    ffmpeg_directory = (
        None if args.ffmpeg_dir is None else Path(args.ffmpeg_dir)
    )
    tools = resolve_media_tools(ffmpeg_directory)
    segmented = 0
    total_segments = 0
    for video in selected:
        video_id = video.get("videoId")
        duration_ms = video.get("durationMs")
        if (
            not isinstance(video_id, str)
            or type(duration_ms) is not int
            or duration_ms <= 0
        ):
            raise SegmentWorkflowError("video catalog is invalid")
        source = _catalog_source(video_root, video.get("relativePath"))
        boundaries = detect_scene_boundaries(
            tools,
            source,
            duration_ms=duration_ms,
        )
        ranges = segments_from_boundaries(duration_ms, boundaries)
        segments: list[dict[str, object]] = []
        frame_paths_by_segment: dict[str, list[str]] = {}
        for index, (start_ms, end_ms) in enumerate(ranges, start=1):
            segment_id = f"seg-{video_id}-{index:04d}"
            segments.append(
                {
                    "segmentId": segment_id,
                    "startMs": start_ms,
                    "endMs": end_ms,
                    "usage": "unresolved",
                }
            )
            frame_paths_by_segment[segment_id] = extract_segment_frames(
                tools,
                source,
                source_root=video_root,
                output=output_path,
                video_id=video_id,
                segment_id=segment_id,
                start_ms=start_ms,
                end_ms=end_ms,
            )
        document = {
            "schemaVersion": VIDEO_SEGMENTS_SCHEMA_VERSION,
            "videoId": video_id,
            "durationMs": duration_ms,
            "segments": segments,
        }
        if validate_segments(document):
            raise SegmentWorkflowError(
                "generated video segments failed validation"
            )
        export_review_worksheet(
            output_path,
            video_id,
            document,
            frame_paths_by_segment,
        )
        _publish_json(
            output_path / "video-segments" / f"{video_id}.json",
            document,
        )
        segmented += 1
        total_segments += len(segments)
    print(
        "video segmentation complete: "
        f"segmented={segmented} segments={total_segments}"
    )
    return 0


def _catalog_video_index(
    catalog: Mapping[str, object],
    *,
    error_type: type[RuntimeError],
) -> dict[str, dict[str, object]]:
    videos = catalog.get("videos")
    if not isinstance(videos, list):
        raise error_type("video catalog is invalid")
    result: dict[str, dict[str, object]] = {}
    for video in videos:
        if not isinstance(video, Mapping):
            raise error_type("video catalog is invalid")
        video_id = video.get("videoId")
        duration_ms = video.get("durationMs")
        if (
            not isinstance(video_id, str)
            or not video_id
            or type(duration_ms) is not int
            or duration_ms <= 0
            or video_id in result
        ):
            raise error_type("video catalog is invalid")
        result[video_id] = {"durationMs": duration_ms}
    return result


def _run_align(args: argparse.Namespace) -> int:
    story_data, output_path = _resolve_story_work_paths(
        args.story_data,
        args.output,
    )
    observations_value = (
        None
        if args.observations is None
        else os.path.abspath(args.observations)
    )
    stories, story_metadata = _load_stories(story_data)
    shots = _flatten_story_shots(stories)
    catalog = _load_workflow_catalog(
        output_path,
        error_type=AlignmentWorkflowError,
    )
    videos, segment_index = _load_segment_inputs(
        output_path,
        catalog,
        error_type=AlignmentWorkflowError,
    )
    observations = _load_observations(
        observations_value,
        output_path=output_path,
        segment_index=segment_index,
    )
    _enrich_segments(videos, segment_index, observations)

    alignments: list[dict[str, object]] = []
    for video in videos:
        segments = video.get("segments")
        filename_hints = video.get("filenameHints")
        if (
            not isinstance(segments, list)
            or not isinstance(filename_hints, list)
        ):
            raise AlignmentWorkflowError(
                "alignment inputs are invalid"
            )
        matches = align_segments(
            shots=shots,
            segments=segments,
            filename_hints=filename_hints,
        )
        for match in matches:
            segment_id = match.get("segmentId")
            segment = (
                segment_index.get(segment_id)
                if isinstance(segment_id, str)
                else None
            )
            if segment is None:
                raise AlignmentWorkflowError(
                    "generated alignments are invalid"
                )
            alignment = dict(match)
            alignment["usage"] = segment.get(
                "usage",
                "unresolved",
            )
            alignment["referenceFramePaths"] = list(
                segment.get("referenceFramePaths", [])
            )
            alignments.append(alignment)
    alignments = overlay_alignments(
        historical=_load_historical_alignment_rows(
            story_data,
            error_type=AlignmentWorkflowError,
        ),
        automatic=alignments,
    )

    alignment_input = {
        "schemaVersion": SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
        "stories": story_metadata,
        "shots": shots,
        "videos": videos,
    }
    alignment_document = {
        "schemaVersion": SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
        "alignments": alignments,
    }
    try:
        issues = validate_alignments(
            alignment_document,
            known_shot_ids=[shot["shotId"] for shot in shots],
            video_index=_catalog_video_index(
                catalog,
                error_type=AlignmentWorkflowError,
            ),
            segment_index=segment_index,
        )
    except (MemoryError, KeyboardInterrupt, SystemExit):
        raise
    except AlignmentWorkflowError:
        raise
    except Exception:
        raise AlignmentWorkflowError(
            "generated alignments are invalid"
        ) from None
    if issues:
        raise AlignmentWorkflowError(
            "generated alignments are invalid"
        )

    _write_workflow_json(
        output_path / ALIGNMENT_INPUT_NAME,
        alignment_input,
    )
    _write_workflow_json(
        output_path / ALIGNMENTS_NAME,
        alignment_document,
    )
    segment_count = sum(
        len(video["segments"])
        for video in videos
        if isinstance(video.get("segments"), list)
    )
    print(
        "video alignment complete: "
        f"shots={len(shots)} "
        f"segments={segment_count} "
        f"alignments={len(alignments)}"
    )
    return 0


def _load_alignment_artifact(
    output_path: Path,
) -> list[dict[str, object]]:
    document = _read_json(
        output_path / ALIGNMENTS_NAME,
        error_type=ExportWorkflowError,
        message="video alignments are unavailable",
    )
    if (
        not isinstance(document, Mapping)
        or document.get("schemaVersion")
        != SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION
    ):
        raise ExportWorkflowError("video alignments are invalid")
    raw_alignments = document.get("alignments")
    if not isinstance(raw_alignments, list):
        raise ExportWorkflowError("video alignments are invalid")
    alignments: list[dict[str, object]] = []
    for alignment in raw_alignments:
        if not isinstance(alignment, Mapping):
            raise ExportWorkflowError("video alignments are invalid")
        alignments.append(dict(alignment))
    return alignments


def _load_historical_alignment_rows(
    story_data: Path,
    *,
    error_type: type[RuntimeError],
) -> list[dict[str, object]]:
    path = story_data / "video" / "shot-video-alignments.jsonl"
    if not path.exists():
        return []
    try:
        rows = _read_jsonl(path)
    except DatasetWriteError:
        raise error_type("video alignments are invalid") from None
    result: list[dict[str, object]] = []
    for row in rows:
        normalized = dict(row)
        confidence = normalized.get("confidence")
        status = normalized.get("status")
        if status in ALIGNMENT_STATUS_VALUES:
            try:
                normalized["status"] = classify_alignment_confidence(
                    confidence
                )
            except ValueError:
                pass
        result.append(normalized)
    return result


def _story_snapshot_digest(
    story_data: Path,
    story_metadata: list[dict[str, str]],
    *,
    alignment_payload: bytes | object = _CURRENT_STORY_ALIGNMENT,
) -> str:
    entries: list[tuple[str, bytes | None]] = []
    paths = [
        "main/manifest.json",
        *[item["storyPath"] for item in story_metadata],
        "video/shot-video-alignments.jsonl",
    ]
    for relative_text in paths:
        relative = PurePosixPath(relative_text)
        if (
            relative.is_absolute()
            or relative.as_posix() != relative_text
            or any(part in {"", ".", ".."} for part in relative.parts)
        ):
            raise ExportWorkflowError("story snapshot is invalid")
        if (
            relative_text == "video/shot-video-alignments.jsonl"
            and alignment_payload is not _CURRENT_STORY_ALIGNMENT
        ):
            if not isinstance(alignment_payload, bytes):
                raise ExportWorkflowError("story snapshot is invalid")
            payload = alignment_payload
        else:
            path = story_data.joinpath(*relative.parts)
            try:
                payload = path.read_bytes() if path.exists() else None
            except OSError:
                raise ExportWorkflowError(
                    "story snapshot is unavailable"
                ) from None
        entries.append((relative_text, payload))
    digest = hashlib.sha256()
    for relative_text, payload in entries:
        encoded_path = relative_text.encode("utf-8")
        digest.update(len(encoded_path).to_bytes(8, "big"))
        digest.update(encoded_path)
        if payload is None:
            digest.update(b"\x00")
        else:
            digest.update(b"\x01")
            digest.update(len(payload).to_bytes(8, "big"))
            digest.update(payload)
    return f"sha256:{digest.hexdigest()}"


def _build_export_segment_view(
    *,
    output_path: Path,
    videos: list[dict[str, object]],
    source_segment_index: Mapping[str, Mapping[str, object]],
) -> dict[str, dict[str, object]]:
    try:
        export_videos = copy.deepcopy(videos)
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        raise ExportWorkflowError("video segments are invalid") from None
    export_segment_index: dict[str, dict[str, object]] = {}
    for video in export_videos:
        segments = video.get("segments")
        if not isinstance(segments, list):
            raise ExportWorkflowError("video segments are invalid")
        for segment in segments:
            if not isinstance(segment, dict):
                raise ExportWorkflowError("video segments are invalid")
            segment_id = segment.get("segmentId")
            if (
                not isinstance(segment_id, str)
                or segment_id in export_segment_index
            ):
                raise ExportWorkflowError("video segments are invalid")
            export_segment_index[segment_id] = segment
    if set(export_segment_index) != set(source_segment_index):
        raise ExportWorkflowError("video segments are invalid")
    try:
        observations = _load_observations(
            None,
            output_path=output_path,
            segment_index=source_segment_index,
        )
        _enrich_segments(
            export_videos,
            export_segment_index,
            observations,
        )
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except (AlignmentWorkflowError, CliConfigError):
        raise ExportWorkflowError("video observations are invalid") from None
    return export_segment_index


def _run_export(args: argparse.Namespace) -> int:
    story_data, output_path = _resolve_story_work_paths(
        args.story_data,
        args.output,
    )
    public_output = (
        None
        if args.public_output is None
        else _resolve_public_output(
            args.public_output,
            dataset_root=output_path,
            story_data=story_data,
        )
    )
    canonical_public_output = (
        public_output is not None
        and public_output == story_data / "video"
    )
    canonical_lock_path = (
        publication_release_lock_path(story_data)
        if canonical_public_output
        else None
    )
    source_story_snapshot_digest: str | None = None
    if canonical_lock_path is not None:
        try:
            with repository_release_lock(canonical_lock_path):
                stories, story_metadata = _load_stories(
                    story_data,
                    error_type=ExportWorkflowError,
                )
                historical_alignments = (
                    _load_historical_alignment_rows(
                        story_data,
                        error_type=ExportWorkflowError,
                    )
                )
                source_story_snapshot_digest = _story_snapshot_digest(
                    story_data,
                    story_metadata,
                )
        except RuntimeError:
            raise DatasetWriteError(
                "story video publication failed"
            ) from None
    else:
        stories, story_metadata = _load_stories(
            story_data,
            error_type=ExportWorkflowError,
        )
        historical_alignments = _load_historical_alignment_rows(
            story_data,
            error_type=ExportWorkflowError,
        )
    try:
        shots = _flatten_story_shots(stories)
    except AlignmentWorkflowError:
        raise ExportWorkflowError("story document is invalid") from None
    catalog = _load_workflow_catalog(
        output_path,
        error_type=ExportWorkflowError,
    )
    videos, source_segment_index = _load_segment_inputs(
        output_path,
        catalog,
        error_type=ExportWorkflowError,
    )
    segment_index = _build_export_segment_view(
        output_path=output_path,
        videos=videos,
        source_segment_index=source_segment_index,
    )
    try:
        alignments = overlay_alignments(
            historical=historical_alignments,
            automatic=_load_alignment_artifact(output_path),
        )
    except VideoAlignmentError:
        raise ExportWorkflowError("video alignments are invalid") from None
    try:
        issues = validate_alignments(
            {
                "schemaVersion": SHOT_VIDEO_ALIGNMENT_SCHEMA_VERSION,
                "alignments": alignments,
            },
            known_shot_ids=[shot["shotId"] for shot in shots],
            video_index=_catalog_video_index(
                catalog,
                error_type=ExportWorkflowError,
            ),
            segment_index=segment_index,
        )
    except (MemoryError, KeyboardInterrupt, SystemExit):
        raise
    except ExportWorkflowError:
        raise
    except Exception:
        raise ExportWorkflowError(
            "video alignments are invalid"
        ) from None
    if issues:
        raise ExportWorkflowError("video alignments are invalid")

    local_output = output_path / EXPORT_DIRECTORY_NAME
    release_root: Path | None = None
    public_build_output = public_output
    if public_output is not None:
        staging_parent = (
            story_data.parent
            if canonical_public_output
            else public_output.parent
        )
        try:
            staging_parent.mkdir(parents=True, exist_ok=True)
            release_root = Path(
                tempfile.mkdtemp(
                    prefix=f".{public_output.name}-release-",
                    dir=staging_parent,
                )
            )
        except OSError:
            raise DatasetWriteError(
                "video publication staging could not be created"
            ) from None
        public_build_output = release_root / public_output.name

    try:
        copied_frames = _publish_local_reference_frames(
            dataset_root=output_path,
            local_output=local_output,
            references=alignments,
        )
        if public_build_output is not None:
            copied_frames += publish_reference_frames(
                dataset_root=output_path,
                public_output=public_build_output,
                references=alignments,
            )
        _write_workflow_json(
            local_output / CATALOG_NAME,
            catalog,
        )
        if public_build_output is not None:
            _write_workflow_json(
                public_build_output / CATALOG_NAME,
                catalog,
            )
        story_snapshot_digest_builder = (
            (
                lambda payload: _story_snapshot_digest(
                    story_data,
                    story_metadata,
                    alignment_payload=payload,
                )
            )
            if canonical_public_output
            else None
        )
        manifest = export_generation_dataset(
            output=local_output,
            stories=stories,
            catalog=catalog,
            segments=segment_index,
            alignments=alignments,
            story_snapshot_digest_builder=story_snapshot_digest_builder,
        )
        candidate_story_snapshot_digest = (
            manifest.get("storySnapshotDigest")
            if canonical_public_output
            else None
        )
        if canonical_public_output and not isinstance(
            candidate_story_snapshot_digest,
            str,
        ):
            raise DatasetWriteError(
                "story video publication staging is unavailable"
            )
        _verify_export_complete(
            local_output,
            known_shot_ids=[
                shot["shotId"] for shot in shots
            ],
            segment_index=segment_index,
            expected_story_snapshot_digest=candidate_story_snapshot_digest,
        )
        if public_build_output is not None:
            public_manifest = export_generation_dataset(
                output=public_build_output,
                stories=stories,
                catalog=catalog,
                segments=segment_index,
                alignments=alignments,
                story_snapshot_digest_builder=(
                    story_snapshot_digest_builder
                ),
            )
            public_story_snapshot_digest = public_manifest.get(
                "storySnapshotDigest"
            )
            if (
                canonical_public_output
                and public_story_snapshot_digest
                != candidate_story_snapshot_digest
            ):
                raise DatasetWriteError(
                    "story snapshot changed during publication"
                )
            _verify_export_complete(
                public_build_output,
                known_shot_ids=[
                    shot["shotId"] for shot in shots
                ],
                segment_index=segment_index,
                expected_story_snapshot_digest=(
                    candidate_story_snapshot_digest
                ),
            )
        if canonical_public_output:
            if public_build_output is None:
                raise DatasetWriteError(
                    "video publication staging is unavailable"
                )
            if (
                canonical_lock_path is None
                or source_story_snapshot_digest is None
                or candidate_story_snapshot_digest is None
            ):
                raise DatasetWriteError(
                    "story video publication staging is unavailable"
                )
            try:
                with repository_release_lock(canonical_lock_path):
                    if (
                        _story_snapshot_digest(
                            story_data,
                            story_metadata,
                        )
                        != source_story_snapshot_digest
                    ):
                        raise DatasetWriteError(
                            "story snapshot changed during publication"
                        )
                    root_document, root_payload = (
                        _load_story_root_manifest(story_data)
                    )
                    updated_payload = (
                        _serialized_story_video_manifest(
                            root_document,
                            story_snapshot_digest=(
                                candidate_story_snapshot_digest
                            ),
                        )
                    )

                    def commit_root(payload: bytes) -> None:
                        _publish_story_video_manifest(
                            story_data,
                            original_document=root_document,
                            original_payload=root_payload,
                            updated_payload=payload,
                        )

                    def validate_promoted() -> None:
                        if (
                            _story_snapshot_digest(
                                story_data,
                                story_metadata,
                            )
                            != candidate_story_snapshot_digest
                        ):
                            raise DatasetWriteError(
                                "promoted story video snapshot is invalid"
                            )
                        _verify_export_complete(
                            story_data / "video",
                            known_shot_ids=[
                                shot["shotId"] for shot in shots
                            ],
                            segment_index=segment_index,
                            expected_story_snapshot_digest=(
                                candidate_story_snapshot_digest
                            ),
                        )

                    promote_video_tree_with_root_commit(
                        candidate_video=public_build_output,
                        story_data=story_data,
                        original_root_payload=root_payload,
                        updated_root_payload=updated_payload,
                        commit_root=commit_root,
                        validate_promoted=validate_promoted,
                    )
            except RuntimeError:
                raise DatasetWriteError(
                    "story video publication failed"
                ) from None
        elif public_output is not None:
            if public_build_output is None:
                raise DatasetWriteError(
                    "video publication staging is unavailable"
                )
            lock_path = publication_release_lock_path(public_output)
            try:
                with repository_release_lock(lock_path):
                    atomic_promote_many(
                        ((public_build_output, public_output),),
                        validate=lambda: _verify_export_complete(
                            public_output,
                            known_shot_ids=[
                                shot["shotId"] for shot in shots
                            ],
                            segment_index=segment_index,
                        ),
                    )
            except (KeyboardInterrupt, MemoryError, SystemExit):
                raise
            except Exception:
                raise DatasetWriteError(
                    "video publication failed"
                ) from None
    finally:
        if release_root is not None and release_root.exists():
            try:
                shutil.rmtree(release_root)
            except OSError:
                pass
    print(
        "video export complete: "
        f"records={manifest['generationRecordCount']} "
        f"alignments={manifest['alignmentCount']} "
        f"frames={copied_frames}"
    )
    return 0


def _bind_all_paths(args: argparse.Namespace) -> argparse.Namespace:
    bound = argparse.Namespace(**vars(args))
    for name in (
        "video_root",
        "story_data",
        "output",
        "observations",
        "public_output",
        "ffmpeg_dir",
    ):
        value = getattr(bound, name, None)
        if value is not None:
            setattr(bound, name, os.path.abspath(value))
    return bound


def _validate_all_paths(args: argparse.Namespace) -> None:
    video_root, output_path = _resolve_paths(
        args.video_root,
        args.output,
    )
    story_data, story_output = _resolve_story_work_paths(
        args.story_data,
        args.output,
    )
    if story_output != output_path:
        raise CliConfigError("dataset output path is invalid")
    if args.public_output is not None:
        _resolve_public_output(
            args.public_output,
            dataset_root=output_path,
            story_data=story_data,
            video_root=video_root,
        )


def _run_all(args: argparse.Namespace) -> int:
    args = _bind_all_paths(args)
    _validate_all_paths(args)
    for runner in (
        _run_index,
        _run_segment,
        _run_align,
        _run_export,
    ):
        exit_code = runner(args)
        if exit_code:
            return exit_code
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        runners = {
            "index": _run_index,
            "segment": _run_segment,
            "align": _run_align,
            "export": _run_export,
            "all": _run_all,
        }
        return runners[args.mode](args)
    except CliConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return EXIT_CONFIG
    except (
        SegmentWorkflowError,
        VideoObservationError,
        VideoSegmentError,
    ):
        print("video segmentation failed", file=sys.stderr)
        return EXIT_PROCESSING
    except (AlignmentWorkflowError, VideoAlignmentError):
        print("video alignment failed", file=sys.stderr)
        return EXIT_PROCESSING
    except ExportWorkflowError:
        print("video export failed", file=sys.stderr)
        return EXIT_PROCESSING
    except (CatalogError, VideoToolError):
        print("video catalog processing failed", file=sys.stderr)
        return EXIT_PROCESSING
    except (
        CatalogWriteError,
        DatasetWriteError,
        VideoExportError,
        PublicationError,
        LockUnavailable,
        OSError,
    ):
        print("video dataset write failed", file=sys.stderr)
        return EXIT_WRITE


if __name__ == "__main__":
    raise SystemExit(main())
