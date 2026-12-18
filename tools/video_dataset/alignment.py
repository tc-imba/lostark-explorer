"""Monotonic alignment of video observations to screenplay shots."""

from __future__ import annotations

import copy
import re
import unicodedata
from array import array
from collections.abc import Mapping, Sequence
from difflib import SequenceMatcher
from typing import NamedTuple


_MARKUP_PATTERN = re.compile(r"<[^>]+>|\[[^\]]+\]")
_NON_TEXT_PATTERN = re.compile(r"[^\w\u3400-\u9fff]+", re.UNICODE)
_PLAYER_MARKERS = (
    "主角",
    "冒险家",
    "玩家",
    "player",
    "pc",
)
_BACK_UP = 0
_BACK_LEFT = 1
_BACK_MATCH = 2


class VideoAlignmentError(RuntimeError):
    """A safe screenplay/video alignment failure."""


def _alignment_key(
    alignment: Mapping[str, object],
) -> tuple[str, str, str]:
    video_id = alignment.get("videoId")
    segment_id = alignment.get("segmentId")
    shot_id = alignment.get("shotId")
    if not all(
        isinstance(value, str) and value
        for value in (video_id, segment_id, shot_id)
    ):
        raise VideoAlignmentError("alignment rows are invalid")
    return video_id, segment_id, shot_id


def _normalized_alignment(
    alignment: Mapping[str, object],
) -> dict[str, object]:
    video_id, segment_id, shot_id = _alignment_key(alignment)
    try:
        result = copy.deepcopy(dict(alignment))
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        raise VideoAlignmentError("alignment rows are invalid") from None
    if "alignmentId" not in result:
        result["alignmentId"] = (
            f"align-{video_id}-{segment_id}-{shot_id}"
        )
    return result


def _unique_source_alignments(
    rows: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    result: list[dict[str, object]] = []
    by_key: dict[tuple[str, str, str], dict[str, object]] = {}
    for row in rows:
        normalized = _normalized_alignment(row)
        key = _alignment_key(normalized)
        previous = by_key.get(key)
        if previous is None:
            by_key[key] = normalized
            result.append(normalized)
        elif previous != normalized:
            raise VideoAlignmentError(
                "alignment rows contain conflicting duplicates"
            )
    return result


def overlay_alignments(
    *,
    historical: Sequence[Mapping[str, object]],
    automatic: Sequence[Mapping[str, object]],
) -> list[dict[str, object]]:
    """Preserve historical keys and append new automatic rows stably."""
    if (
        not isinstance(historical, Sequence)
        or isinstance(historical, (str, bytes))
        or not isinstance(automatic, Sequence)
        or isinstance(automatic, (str, bytes))
        or not all(isinstance(row, Mapping) for row in historical)
        or not all(isinstance(row, Mapping) for row in automatic)
    ):
        raise VideoAlignmentError("alignment rows are invalid")

    result: list[dict[str, object]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for normalized in _unique_source_alignments(historical):
        key = _alignment_key(normalized)
        seen_keys.add(key)
        result.append(normalized)

    normalized_automatic = _unique_source_alignments(automatic)
    normalized_automatic.sort(key=_alignment_key)
    for row in normalized_automatic:
        key = _alignment_key(row)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        result.append(row)
    return result


def normalize_dialogue(value: object) -> str:
    """Normalize localized dialogue for conservative exact matching."""
    if not isinstance(value, str):
        return ""
    text = unicodedata.normalize("NFKC", value)
    text = _MARKUP_PATTERN.sub("", text)
    text = text.replace("阿曼", "艾伦")
    for marker in _PLAYER_MARKERS:
        text = text.replace(marker, "主角")
    return _NON_TEXT_PATTERN.sub("", text).casefold()


def _text_values(record: Mapping[str, object], key: str) -> list[str]:
    values = record.get(key)
    if not isinstance(values, list):
        return []
    return [value for value in values if isinstance(value, str)]


def _normalized_text_values(
    record: Mapping[str, object],
    key: str,
) -> tuple[str, ...]:
    return tuple(
        normalized
        for value in _text_values(record, key)
        if (normalized := normalize_dialogue(value))
    )


def _normalized_character_values(
    record: Mapping[str, object],
    key: str,
) -> frozenset[str]:
    values = record.get(key)
    if not isinstance(values, list):
        return frozenset()
    result: set[str] = set()
    for value in values:
        if isinstance(value, str):
            result.add(normalize_dialogue(value))
        elif isinstance(value, Mapping):
            display_name = value.get("displayName")
            if isinstance(display_name, str):
                result.add(normalize_dialogue(display_name))
    result.discard("")
    return frozenset(result)


def _max_normalized_text_similarity(
    shot_texts: Sequence[str],
    segment_texts: Sequence[str],
) -> tuple[float, bool]:
    if not shot_texts or not segment_texts:
        return 0.0, False
    exact = any(
        shot == segment
        for shot in shot_texts
        for segment in segment_texts
    )
    similarity = max(
        SequenceMatcher(None, shot, segment).ratio()
        for shot in shot_texts
        for segment in segment_texts
    )
    return similarity, exact


class _ShotFeatures(NamedTuple):
    dialogue: tuple[str, ...]
    characters: frozenset[str]
    location: str
    hint_text: str


class _SegmentFeatures(NamedTuple):
    dialogue: tuple[str, ...]
    characters: frozenset[str]
    location: str


def _shot_features(
    shot: Mapping[str, object],
) -> _ShotFeatures:
    hint_text = normalize_dialogue(
        " ".join(
            value
            for key in ("titleZh", "headingZh", "chapterTitleZh")
            for value in [shot.get(key)]
            if isinstance(value, str)
        )
    )
    return _ShotFeatures(
        dialogue=_normalized_text_values(shot, "dialogueZh"),
        characters=_normalized_character_values(shot, "characters"),
        location=normalize_dialogue(shot.get("locationZh")),
        hint_text=hint_text,
    )


def _segment_features(
    segment: Mapping[str, object],
) -> _SegmentFeatures:
    return _SegmentFeatures(
        dialogue=_normalized_text_values(segment, "subtitleZh"),
        characters=_normalized_character_values(
            segment,
            "visibleCharacters",
        ),
        location=normalize_dialogue(segment.get("locationZh")),
    )


def _score_features(
    shot: _ShotFeatures,
    segment: _SegmentFeatures,
    filename_hints: Sequence[str],
) -> tuple[float, list[str]]:
    exact = bool(
        shot.dialogue
        and segment.dialogue
        and any(
            shot_text == segment_text
            for shot_text in shot.dialogue
            for segment_text in segment.dialogue
        )
    )
    character_overlap = 0.0
    if shot.characters and segment.characters:
        character_overlap = len(
            shot.characters & segment.characters
        ) / len(shot.characters | segment.characters)

    location_compatibility = 0.0
    if (
        shot.location
        and segment.location
        and (
            shot.location in segment.location
            or segment.location in shot.location
        )
    ):
        location_compatibility = 1.0

    filename_match = 0.0
    if shot.hint_text and any(
        hint in shot.hint_text
        for hint in filename_hints
    ):
        filename_match = 1.0

    if exact:
        similarity = 1.0
    elif not (
        character_overlap
        or location_compatibility
        or filename_match
    ):
        similarity = 0.0
    else:
        similarity, _ = _max_normalized_text_similarity(
            shot.dialogue,
            segment.dialogue,
        )

    reasons: list[str] = []
    if exact:
        reasons.append("exact-dialogue")
    elif similarity >= 0.6:
        reasons.append("dialogue-overlap")
    if character_overlap:
        reasons.append("character-overlap")
    if location_compatibility:
        reasons.append("location-compatible")
    if filename_match:
        reasons.append("filename-hint")

    score = (
        (0.55 if exact else 0.0)
        + similarity * 0.20
        + character_overlap * 0.10
        + location_compatibility * 0.05
        + filename_match * 0.10
    )
    if exact:
        score = max(score, 0.95)
    return min(1.0, round(score, 6)), reasons


def _alignment_status(score: float) -> str:
    if score >= 0.90:
        return "high-confidence"
    if score >= 0.65:
        return "candidate"
    return "unresolved"


def align_segments(
    *,
    shots: Sequence[Mapping[str, object]],
    segments: Sequence[Mapping[str, object]],
    filename_hints: Sequence[str],
) -> list[dict[str, object]]:
    """Maximize evidence score while preserving segment and shot order."""
    if (
        not isinstance(shots, Sequence)
        or isinstance(shots, (str, bytes))
        or not isinstance(segments, Sequence)
        or isinstance(segments, (str, bytes))
        or not isinstance(filename_hints, Sequence)
        or isinstance(filename_hints, (str, bytes))
        or not all(isinstance(item, Mapping) for item in shots)
        or not all(isinstance(item, Mapping) for item in segments)
    ):
        raise VideoAlignmentError("alignment inputs are invalid")
    if not shots or not segments:
        return []

    shot_features = [_shot_features(shot_item) for shot_item in shots]
    segment_features = [
        _segment_features(segment_item) for segment_item in segments
    ]
    normalized_hints = tuple(
        normalized
        for hint in filename_hints
        if isinstance(hint, str)
        and (normalized := normalize_dialogue(hint))
    )
    shot_count = len(shots)
    width = shot_count + 1
    previous_scores = [0.0] * width
    cell_count = (len(segments) + 1) * width
    backpointers = bytearray(cell_count)
    predecessor_type = "H" if shot_count <= 65_535 else "I"
    match_predecessors = array(predecessor_type, [0]) * cell_count
    for segment_number, segment_feature in enumerate(
        segment_features,
        start=1,
    ):
        current_scores = [0.0] * width
        best_prefix_score = float("-inf")
        best_prefix_column = 0
        for shot_number, shot_feature in enumerate(
            shot_features,
            start=1,
        ):
            if (
                previous_scores[shot_number]
                > best_prefix_score
            ):
                best_prefix_score = previous_scores[shot_number]
                best_prefix_column = shot_number
            best_score = previous_scores[shot_number]
            action = _BACK_UP
            pair_score, _ = _score_features(
                shot_feature,
                segment_feature,
                normalized_hints,
            )
            if pair_score >= 0.20:
                candidate_score = best_prefix_score + pair_score
                if candidate_score > best_score:
                    best_score = candidate_score
                    action = _BACK_MATCH
            if current_scores[shot_number - 1] > best_score:
                best_score = current_scores[shot_number - 1]
                action = _BACK_LEFT
            current_scores[shot_number] = best_score
            backpointers[
                segment_number * width + shot_number
            ] = action
            if action == _BACK_MATCH:
                match_predecessors[
                    segment_number * width + shot_number
                ] = best_prefix_column
        previous_scores = current_scores

    matched_indexes: list[tuple[int, int]] = []
    segment_number = len(segments)
    shot_number = shot_count
    while segment_number > 0 and shot_number > 0:
        action = backpointers[
            segment_number * width + shot_number
        ]
        if action == _BACK_LEFT:
            shot_number -= 1
        elif action == _BACK_MATCH:
            matched_indexes.append(
                (segment_number - 1, shot_number - 1)
            )
            predecessor_column = match_predecessors[
                segment_number * width + shot_number
            ]
            segment_number -= 1
            shot_number = predecessor_column
        else:
            segment_number -= 1
    matched_indexes.reverse()

    result: list[dict[str, object]] = []
    for segment_index, shot_index in matched_indexes:
        segment_item = segments[segment_index]
        shot_item = shots[shot_index]
        confidence, reasons = _score_features(
            shot_features[shot_index],
            segment_features[segment_index],
            normalized_hints,
        )
        segment_id = segment_item.get("segmentId")
        shot_id = shot_item.get("shotId")
        video_id = segment_item.get("videoId")
        if not all(
            isinstance(value, str) and value
            for value in (segment_id, shot_id, video_id)
        ):
            continue
        result.append(
            {
                "alignmentId": (
                    f"align-{video_id}-{segment_id}-{shot_id}"
                ),
                "videoId": video_id,
                "segmentId": segment_id,
                "shotId": shot_id,
                "startMs": segment_item.get("startMs"),
                "endMs": segment_item.get("endMs"),
                "confidence": confidence,
                "status": _alignment_status(confidence),
                "reviewStatus": segment_item.get(
                    "reviewStatus",
                    "unreviewed",
                ),
                "reasons": list(reasons),
            }
        )
    return result


__all__ = [
    "VideoAlignmentError",
    "align_segments",
    "normalize_dialogue",
    "overlay_alignments",
]
