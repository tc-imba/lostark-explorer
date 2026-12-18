"""Local burned-in Chinese subtitle extraction for review worksheets."""

from __future__ import annotations

import copy
import json
import math
import os
import re
import secrets
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path


_SPEAKER_PATTERN = re.compile(
    r"^\s*([\u3400-\u9fff·]{1,12})\s*[:：]\s*(.+?)\s*$"
)
_WATERMARK_MARKERS = ("bilibili", "哔哩哔哩")
_UI_MARKERS = (
    "鼠标",
    "快捷键",
    "技能窗口",
    "升级技能",
    "接收任务",
    "退出",
    "全部跳过",
    "跳过序幕",
    "战斗",
    "远征队",
    "方舟商店",
    "社区",
    "移动",
    "生命值",
    "按下",
    "点击",
    "选择职业",
    "创建角色",
    "决定外形",
    "后退",
)


class LocalOcrError(RuntimeError):
    """A safe local OCR extraction failure."""


def _canonical_character_name(value: str) -> str:
    return "艾伦" if value == "阿曼" else value


def _unique(values: Sequence[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = value.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _is_watermark(text: str) -> bool:
    folded = text.casefold()
    return any(marker in folded for marker in _WATERMARK_MARKERS)


def _is_ui_text(text: str) -> bool:
    return any(marker in text for marker in _UI_MARKERS)


def _valid_box(value: object) -> list[int] | None:
    if (
        not isinstance(value, (list, tuple))
        or len(value) != 4
        or any(type(item) is not int or item < 0 for item in value)
    ):
        return None
    left, top, right, bottom = value
    if right <= left or bottom <= top:
        return None
    return [left, top, right, bottom]


def derive_segment_observation(
    segment: Mapping[str, object],
    lines: Sequence[Mapping[str, object]],
) -> dict[str, object]:
    """Derive conservative, unreviewed observations from OCR lines."""
    dialogue: list[str] = []
    speakers: list[str] = []
    confidences: list[float] = []
    has_watermark = False
    has_hud = False
    for line in lines:
        text = line.get("textZh")
        confidence = line.get("confidence")
        box = _valid_box(line.get("box"))
        width = line.get("frameWidth")
        height = line.get("frameHeight")
        if (
            not isinstance(text, str)
            or not text.strip()
            or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not math.isfinite(float(confidence))
            or box is None
            or type(width) is not int
            or type(height) is not int
            or width <= 0
            or height <= 0
        ):
            continue
        text = text.strip()
        has_watermark = has_watermark or _is_watermark(text)
        ui_text = _is_ui_text(text)
        has_hud = has_hud or ui_text
        match = _SPEAKER_PATTERN.fullmatch(text)
        if match is not None:
            speaker = _canonical_character_name(match.group(1))
            spoken = match.group(2).strip()
            if not _is_ui_text(spoken):
                speakers.append(speaker)
                dialogue.append(spoken)
                confidences.append(float(confidence))
            has_hud = True
            continue
        left, top, right, bottom = box
        centered_lower_text = (
            left >= int(width * 0.2)
            and right <= int(width * 0.85)
            and top >= int(height * 0.72)
            and len(text) >= 4
        )
        if centered_lower_text and not ui_text and not _is_watermark(text):
            dialogue.append(text)
            confidences.append(float(confidence))
        if (
            left < int(width * 0.22)
            or right > int(width * 0.78)
            or top < int(height * 0.18)
            or bottom > int(height * 0.82)
        ) and not _is_watermark(text):
            has_hud = True

    subtitles = _unique(dialogue)
    visible_characters = _unique(speakers)
    if subtitles:
        usage = "unresolved"
    elif has_hud:
        usage = "gameplay-heavy"
    else:
        usage = "unresolved"
    confidence = (
        round(sum(confidences) / len(confidences), 6)
        if confidences
        else 0
    )
    return {
        "segmentId": segment["segmentId"],
        "startMs": segment["startMs"],
        "endMs": segment["endMs"],
        "referenceFramePaths": list(
            segment.get("referenceFramePaths", [])
        ),
        "subtitleZh": subtitles,
        "visibleCharacters": visible_characters,
        "actionsZh": [],
        "locationZh": None,
        "lightingZh": None,
        "cameraScaleZh": None,
        "cameraMovementZh": None,
        "hasHud": has_hud,
        "hasCommentary": False,
        "hasWatermark": has_watermark,
        "usage": usage,
        "reviewStatus": "unreviewed",
        "confidence": confidence,
        "method": "local-ocr",
        "reviewer": None,
        "reviewedAt": None,
    }


def _ocr_lines(
    frame_path: Path,
    engine: Callable[[str], object],
) -> list[dict[str, object]]:
    try:
        from PIL import Image

        with Image.open(frame_path) as image:
            width, height = image.size
        raw_result = engine(str(frame_path))
        result = (
            raw_result[0]
            if isinstance(raw_result, tuple) and len(raw_result) >= 1
            else raw_result
        )
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        raise LocalOcrError("local OCR frame processing failed") from None
    if result is None:
        return []
    if not isinstance(result, (list, tuple)):
        raise LocalOcrError("local OCR result is invalid")
    lines: list[dict[str, object]] = []
    for item in result:
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        points, text, confidence = item[:3]
        if (
            not isinstance(points, (list, tuple))
            or len(points) < 4
            or not isinstance(text, str)
            or isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
        ):
            continue
        try:
            xs = [int(round(float(point[0]))) for point in points]
            ys = [int(round(float(point[1]))) for point in points]
        except (IndexError, TypeError, ValueError):
            continue
        lines.append(
            {
                "textZh": text,
                "confidence": float(confidence),
                "box": [min(xs), min(ys), max(xs), max(ys)],
                "frameWidth": width,
                "frameHeight": height,
            }
        )
    return lines


def build_local_ocr_observations(
    output: Path,
    worksheet: Mapping[str, object],
    *,
    engine: Callable[[str], object],
) -> dict[str, object]:
    """Scan worksheet frames and return local-OCR observation candidates."""
    try:
        observations = worksheet.get("observations")
        video_id = worksheet.get("videoId")
        if (
            not isinstance(output, Path)
            or not isinstance(video_id, str)
            or not isinstance(observations, list)
            or not callable(engine)
        ):
            raise LocalOcrError("local OCR inputs are invalid")
        derived: list[dict[str, object]] = []
        for observation in observations:
            if not isinstance(observation, Mapping):
                raise LocalOcrError("local OCR inputs are invalid")
            frame_paths = observation.get("referenceFramePaths")
            if not isinstance(frame_paths, list):
                raise LocalOcrError("local OCR inputs are invalid")
            lines: list[dict[str, object]] = []
            for relative_path in frame_paths:
                if (
                    not isinstance(relative_path, str)
                    or Path(relative_path).is_absolute()
                    or ".." in Path(relative_path).parts
                ):
                    raise LocalOcrError("local OCR inputs are invalid")
                lines.extend(
                    _ocr_lines(output / relative_path, engine)
                )
            derived.append(
                derive_segment_observation(observation, lines)
            )
        return {
            "schemaVersion": copy.deepcopy(
                worksheet.get("schemaVersion", 1)
            ),
            "videoId": video_id,
            "observations": derived,
        }
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except LocalOcrError:
        raise
    except Exception:
        raise LocalOcrError("local OCR inputs are invalid") from None


def export_local_ocr_observations(
    output: Path,
    worksheet: Mapping[str, object],
    *,
    engine: Callable[[str], object],
) -> str:
    """Write deterministic local-OCR candidates below the dataset output."""
    document = build_local_ocr_observations(
        output,
        worksheet,
        engine=engine,
    )
    video_id = document["videoId"]
    assert isinstance(video_id, str)
    relative_path = (
        Path("observations") / "local-ocr" / f"{video_id}.json"
    )
    target = output / relative_path
    temporary = target.with_name(
        f".{target.name}.{secrets.token_hex(16)}.tmp"
    )
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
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
        with temporary.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    except (KeyboardInterrupt, MemoryError, SystemExit):
        raise
    except Exception:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise LocalOcrError(
            "local OCR observations could not be written"
        ) from None
    return relative_path.as_posix()


__all__ = [
    "LocalOcrError",
    "build_local_ocr_observations",
    "derive_segment_observation",
    "export_local_ocr_observations",
]
