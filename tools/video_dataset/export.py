"""Export provenance-rich records for video generation and web references."""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sys
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from . import (
    VIDEO_GENERATION_DATASET_SCHEMA_VERSION,
    VIDEO_SEGMENTS_SCHEMA_VERSION,
)
from .paths import canonical_reference_frame_path


_SAFE_FILE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")


class VideoExportError(RuntimeError):
    """A safe generation-dataset export failure."""


def _cleanup_temporary(path: Path) -> None:
    active_error = sys.exception()
    try:
        path.unlink(missing_ok=True)
    except BaseException as cleanup_error:
        if active_error is not None:
            try:
                active_error.add_note(
                    "video export temporary cleanup failed"
                )
            except BaseException:
                pass
            return
        if isinstance(
            cleanup_error,
            (KeyboardInterrupt, MemoryError, SystemExit),
        ):
            raise
        raise VideoExportError(
            "video dataset export failed"
        ) from None


def _write_bytes(path: Path, payload: bytes) -> None:
    temporary = path.with_name(
        f".{path.name}.{secrets.token_hex(16)}.tmp"
    )
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        raise VideoExportError("video dataset export failed") from None
    finally:
        _cleanup_temporary(temporary)


def _write_json(path: Path, value: object) -> None:
    try:
        payload = (
            json.dumps(
                value,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                indent=2,
            )
            + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError):
        raise VideoExportError("video dataset export failed") from None
    _write_bytes(path, payload)


def _jsonl_payload(values: Sequence[object]) -> bytes:
    try:
        return "".join(
            json.dumps(
                value,
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            )
            + "\n"
            for value in values
        ).encode("utf-8")
    except (TypeError, ValueError):
        raise VideoExportError("video dataset export failed") from None


def _write_jsonl(path: Path, values: Sequence[object]) -> None:
    payload = _jsonl_payload(values)
    _write_bytes(path, payload)


def _story_sort_key(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.split("+"))
    except ValueError:
        return (10**18,)


def _text_list(values: object) -> list[str]:
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, str) and value]


def _character_names(shot: Mapping[str, object]) -> list[str]:
    characters = shot.get("characters")
    if not isinstance(characters, list):
        return []
    result: list[str] = []
    for character in characters:
        if not isinstance(character, Mapping):
            continue
        display_name = character.get("displayName")
        if isinstance(display_name, str) and display_name:
            result.append(display_name)
    return list(dict.fromkeys(result))


def _alignment_reference(
    alignment: Mapping[str, object],
    *,
    segment_index: Mapping[str, Mapping[str, object]],
) -> dict[str, object] | None:
    video_id = alignment.get("videoId")
    segment_id = alignment.get("segmentId")
    start_ms = alignment.get("startMs")
    end_ms = alignment.get("endMs")
    if (
        not isinstance(video_id, str)
        or not isinstance(segment_id, str)
        or type(start_ms) is not int
        or type(end_ms) is not int
    ):
        return None
    segment = segment_index.get(segment_id)
    usage = (
        segment.get("usage", "unresolved")
        if isinstance(segment, Mapping)
        else "unresolved"
    )
    return {
        "videoId": video_id,
        "segmentId": segment_id,
        "startMs": start_ms,
        "endMs": end_ms,
        "confidence": alignment.get("confidence", 0),
        "status": alignment.get("status", "unresolved"),
        "reviewStatus": alignment.get(
            "reviewStatus",
            "unreviewed",
        ),
        "usage": usage,
        "referenceFramePaths": _text_list(
            alignment.get("referenceFramePaths")
        ),
    }


def export_generation_dataset(
    *,
    output: Path,
    stories: Mapping[str, Mapping[str, object]],
    catalog: Mapping[str, object],
    segments: Mapping[str, Mapping[str, object]],
    alignments: Sequence[Mapping[str, object]],
    story_snapshot_digest: str | None = None,
    story_snapshot_digest_builder: Callable[[bytes], str] | None = None,
) -> dict[str, object]:
    """Export one generation record and one web shard per screenplay shot."""
    if (
        not isinstance(output, Path)
        or not isinstance(stories, Mapping)
        or not isinstance(catalog, Mapping)
        or not isinstance(segments, Mapping)
        or not isinstance(alignments, Sequence)
        or isinstance(alignments, (str, bytes))
        or (
            story_snapshot_digest_builder is not None
            and not callable(story_snapshot_digest_builder)
        )
        or (
            story_snapshot_digest is not None
            and story_snapshot_digest_builder is not None
        )
    ):
        raise VideoExportError("video dataset export inputs are invalid")
    alignment_by_shot: dict[str, list[dict[str, object]]] = defaultdict(
        list
    )
    segment_rows: list[dict[str, object]] = []
    for segment_id in sorted(segments):
        segment = segments[segment_id]
        if (
            not isinstance(segment_id, str)
            or not segment_id
            or not isinstance(segment, Mapping)
        ):
            raise VideoExportError(
                "video dataset export inputs are invalid"
            )
        segment_rows.append(
            {
                "schemaVersion": VIDEO_SEGMENTS_SCHEMA_VERSION,
                "segmentId": segment_id,
                "videoId": segment.get("videoId"),
                "startMs": segment.get("startMs"),
                "endMs": segment.get("endMs"),
                "usage": segment.get("usage"),
                "referenceFramePaths": _text_list(
                    segment.get("referenceFramePaths")
                ),
            }
        )
    raw_alignment_rows: list[dict[str, object]] = []
    for alignment in alignments:
        if not isinstance(alignment, Mapping):
            raise VideoExportError("video dataset export inputs are invalid")
        shot_id = alignment.get("shotId")
        if not isinstance(shot_id, str) or not shot_id:
            continue
        reference = _alignment_reference(
            alignment,
            segment_index=segments,
        )
        if reference is None:
            continue
        alignment_id = alignment.get("alignmentId")
        if not isinstance(alignment_id, str) or not alignment_id:
            alignment_id = (
                f"align-{reference['videoId']}-"
                f"{reference['segmentId']}-{shot_id}"
            )
        raw_alignment_rows.append(
            {
                "alignmentId": alignment_id,
                "shotId": shot_id,
                **reference,
            }
        )
        if reference["usage"] != "usable":
            continue
        alignment_by_shot[shot_id].append(reference)
    generation_records: list[dict[str, object]] = []
    by_shot_documents: list[tuple[str, dict[str, object]]] = []
    for storyline_id in sorted(stories, key=_story_sort_key):
        story = stories[storyline_id]
        storyline = story.get("storyline")
        title = (
            storyline.get("displayTitle")
            if isinstance(storyline, Mapping)
            else story.get("titleZh")
        )
        scenes = story.get("scenes")
        if not isinstance(scenes, list):
            raise VideoExportError("video dataset export inputs are invalid")
        for scene in scenes:
            if not isinstance(scene, Mapping):
                raise VideoExportError(
                    "video dataset export inputs are invalid"
                )
            scene_id = scene.get("sceneId")
            heading = scene.get("headingZh")
            shots = scene.get("shots")
            if (
                not isinstance(scene_id, str)
                or not isinstance(heading, str)
                or not isinstance(shots, list)
            ):
                raise VideoExportError(
                    "video dataset export inputs are invalid"
                )
            continuity = scene.get("continuity")
            continuity_input = (
                continuity.get("inZh")
                if isinstance(continuity, Mapping)
                else None
            )
            continuity_output = (
                continuity.get("outZh")
                if isinstance(continuity, Mapping)
                else None
            )
            for shot in shots:
                if not isinstance(shot, Mapping):
                    raise VideoExportError(
                        "video dataset export inputs are invalid"
                    )
                shot_id = shot.get("shotId")
                blocks = shot.get("blocks")
                if (
                    not isinstance(shot_id, str)
                    or not _SAFE_FILE_ID.fullmatch(shot_id)
                    or not isinstance(blocks, list)
                ):
                    raise VideoExportError(
                        "video dataset export inputs are invalid"
                    )
                actions: list[str] = []
                dialogue: list[dict[str, str]] = []
                screenplay: list[str] = []
                for block in blocks:
                    if not isinstance(block, Mapping):
                        continue
                    text = block.get("textZh")
                    block_type = block.get("type")
                    if not isinstance(text, str) or not text:
                        continue
                    screenplay.append(text)
                    if block_type == "dialogue":
                        speaker = block.get("speakerZh")
                        dialogue.append(
                            {
                                "speakerZh": (
                                    speaker
                                    if isinstance(speaker, str)
                                    else "未知角色"
                                ),
                                "textZh": text,
                            }
                        )
                    elif block_type in {
                        "action",
                        "visual",
                        "fact",
                        "discontinuity",
                    }:
                        actions.append(text)
                references = sorted(
                    alignment_by_shot.get(shot_id, []),
                    key=lambda item: (
                        str(item["videoId"]),
                        int(item["startMs"]),
                    ),
                )
                characters = _character_names(shot)
                provenance = shot.get("provenance")
                quest_evidence = (
                    _text_list(provenance.get("questEvidenceIds"))
                    if isinstance(provenance, Mapping)
                    else []
                )
                cutscene_evidence = (
                    _text_list(
                        provenance.get("cutsceneEvidenceIds")
                    )
                    if isinstance(provenance, Mapping)
                    else []
                )
                record = {
                    "schemaVersion": (
                        VIDEO_GENERATION_DATASET_SCHEMA_VERSION
                    ),
                    "storylineId": storyline_id,
                    "storylineTitleZh": (
                        title if isinstance(title, str) else ""
                    ),
                    "sceneId": scene_id,
                    "shotId": shot_id,
                    "sceneHeadingZh": heading,
                    "screenplayZh": "\n".join(screenplay),
                    "actionsZh": actions,
                    "dialogueZh": dialogue,
                    "charactersZh": characters,
                    "dramaticIntentZh": scene.get(
                        "dramaticPurposeZh",
                        scene.get("turnZh", ""),
                    ),
                    "cameraGuidanceZh": [],
                    "targetDurationSeconds": max(
                        4,
                        min(
                            20,
                            round(
                                sum(len(text) for text in screenplay)
                                / 18
                            ),
                        ),
                    ),
                    "continuity": {
                        "inputZh": continuity_input,
                        "outputZh": continuity_output,
                    },
                    "positivePromptZh": "；".join(
                        [
                            heading,
                            "、".join(characters),
                            *actions[:3],
                        ]
                    ),
                    "negativePromptZh": (
                        "游戏 HUD、任务追踪、按键提示、技能栏、"
                        "聊天窗口、鼠标指针、水印、直播弹幕、"
                        "界面数字、低清晰度、角色身份漂移"
                    ),
                    "videoStatus": (
                        "available" if references else "missing"
                    ),
                    "videoReferences": references,
                    "reviewStatus": (
                        "reviewed"
                        if references
                        and all(
                            item["reviewStatus"] == "reviewed"
                            for item in references
                        )
                        else "unreviewed"
                    ),
                    "provenance": {
                        "questEvidenceIds": quest_evidence,
                        "cutsceneEvidenceIds": cutscene_evidence,
                    },
                }
                generation_records.append(record)
                by_shot_documents.append(
                    (
                        shot_id,
                        {
                            "schemaVersion": 1,
                            "shotId": shot_id,
                            "videoStatus": record["videoStatus"],
                            "reviewStatus": record["reviewStatus"],
                            "videoReferences": references,
                        },
                    )
                )

    alignment_payload = _jsonl_payload(raw_alignment_rows)
    bound_story_snapshot_digest = story_snapshot_digest
    if story_snapshot_digest_builder is not None:
        try:
            bound_story_snapshot_digest = story_snapshot_digest_builder(
                alignment_payload
            )
        except (KeyboardInterrupt, MemoryError, SystemExit):
            raise
        except Exception:
            raise VideoExportError("video dataset export failed") from None
        if (
            not isinstance(bound_story_snapshot_digest, str)
            or not bound_story_snapshot_digest
        ):
            raise VideoExportError("video dataset export failed")

    _write_jsonl(
        output / "video-segments.jsonl",
        segment_rows,
    )
    _write_jsonl(
        output / "video-generation-dataset.jsonl",
        generation_records,
    )
    _write_bytes(
        output / "shot-video-alignments.jsonl",
        alignment_payload,
    )
    for shot_id, document in by_shot_documents:
        _write_json(
            output / "alignments" / "by-shot" / f"{shot_id}.json",
            document,
        )
    manifest = {
        "schemaVersion": 1,
        "catalogPath": "video-catalog.json",
        "segmentDatasetPath": "video-segments.jsonl",
        "generationDatasetPath": "video-generation-dataset.jsonl",
        "alignmentDatasetPath": "shot-video-alignments.jsonl",
        "byShotPathTemplate": "alignments/by-shot/{shotId}.json",
        "storylineCount": len(stories),
        "segmentCount": len(segment_rows),
        "generationRecordCount": len(generation_records),
        "alignmentCount": len(raw_alignment_rows),
    }
    if bound_story_snapshot_digest is not None:
        manifest["storySnapshotDigest"] = bound_story_snapshot_digest
    _write_json(output / "manifest.json", manifest)
    return manifest


def publish_reference_frames(
    *,
    dataset_root: Path,
    public_output: Path,
    references: Sequence[Mapping[str, object]],
) -> int:
    """Copy only referenced derived frames into the public video dataset."""
    if (
        not isinstance(dataset_root, Path)
        or not isinstance(public_output, Path)
        or not isinstance(references, Sequence)
        or isinstance(references, (str, bytes))
    ):
        raise VideoExportError("reference frame export inputs are invalid")
    try:
        dataset_resolved = dataset_root.resolve(strict=True)
        public_resolved = public_output.resolve(strict=False)
    except (OSError, RuntimeError):
        raise VideoExportError(
            "reference frame export inputs are invalid"
        ) from None
    if (
        dataset_resolved == public_resolved
        or dataset_resolved in public_resolved.parents
        or public_resolved in dataset_resolved.parents
    ):
        raise VideoExportError(
            "reference frame export inputs are invalid"
        )
    relative_paths: set[str] = set()
    for reference in references:
        if not isinstance(reference, Mapping):
            raise VideoExportError(
                "reference frame export inputs are invalid"
            )
        for raw_path in _text_list(
            reference.get("referenceFramePaths")
        ):
            relative = canonical_reference_frame_path(raw_path)
            if relative is None:
                raise VideoExportError(
                    "reference frame export inputs are invalid"
                )
            relative_paths.add(relative.as_posix())
    copied = 0
    for relative_text in sorted(relative_paths):
        relative = Path(*relative_text.split("/"))
        try:
            source = (dataset_resolved / relative).resolve(strict=True)
        except (OSError, RuntimeError):
            raise VideoExportError(
                "referenced frame is unavailable"
            ) from None
        if (
            not source.is_file()
            or dataset_resolved not in source.parents
        ):
            raise VideoExportError(
                "reference frame export inputs are invalid"
            )
        destination = public_resolved / relative
        temporary = destination.with_name(
            f".{destination.name}.{secrets.token_hex(16)}.tmp"
        )
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as source_stream:
                with temporary.open("xb") as destination_stream:
                    shutil.copyfileobj(source_stream, destination_stream)
                    destination_stream.flush()
                    os.fsync(destination_stream.fileno())
            os.replace(temporary, destination)
        except (KeyboardInterrupt, MemoryError, SystemExit):
            raise
        except Exception:
            raise VideoExportError(
                "reference frame export failed"
            ) from None
        finally:
            _cleanup_temporary(temporary)
        copied += 1
    return copied


__all__ = [
    "VideoExportError",
    "export_generation_dataset",
    "publish_reference_frames",
]
