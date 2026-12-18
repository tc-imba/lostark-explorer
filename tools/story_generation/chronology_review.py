"""Generate and verify deterministic dispositions for chronology reviews."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter
from collections.abc import Mapping
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
GENERATOR_VERSION = "chronology-review-v2"
GENERATOR_MODULE = "tools.story_generation.chronology_review"
HASH_ALGORITHM = "sha256"
COMMAND_TEMPLATE = (
    "py -3 -B -m tools.story_generation.chronology_review "
    "--audit <auditPath> --output <outputPath>"
)
VERIFY_COMMAND_TEMPLATE = f"{COMMAND_TEMPLATE} --verify"

_WEAK_REASON = "weak-only-transition"
_UNRESOLVED_REASON = "unresolved-location"
_SOURCE_CONFLICT_REASON = "source-chronology-conflict"
_KNOWN_REASON_CODES = {
    _WEAK_REASON,
    _UNRESOLVED_REASON,
    _SOURCE_CONFLICT_REASON,
}
_LOCATOR_FIELDS = (
    "sceneId",
    "fromSceneId",
    "toSceneId",
    "eventId",
)


class ReviewChecklistError(ValueError):
    """Raised when an audit or review checklist fails closed."""


def _mapping(value: object, path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ReviewChecklistError(f"{path} must be an object")
    return dict(value)


def _list(value: object, path: str) -> list[Any]:
    if not isinstance(value, list):
        raise ReviewChecklistError(f"{path} must be a list")
    return value


def _string(value: object, path: str) -> str:
    if not isinstance(value, str) or not value:
        raise ReviewChecklistError(f"{path} must be a non-empty string")
    return value


def _string_list(value: object, path: str) -> list[str]:
    result: list[str] = []
    for index, item in enumerate(_list(value, path)):
        result.append(_string(item, f"{path}[{index}]"))
    return result


def _chapter_sort_key(value: str) -> tuple[int, tuple[int, ...], str]:
    parts = value.split("+")
    if all(part.isdigit() for part in parts):
        return (0, tuple(int(part) for part in parts), "")
    return (1, (), value)


def _review_sort_key(
    value: Mapping[str, Any],
) -> tuple[tuple[int, tuple[int, ...], str], str, str]:
    return (
        _chapter_sort_key(str(value["chapterId"])),
        str(value["reasonCode"]),
        str(value["reviewId"]),
    )


def _validate_digest(value: str) -> str:
    if (
        len(value) != 64
        or any(character not in "0123456789abcdef" for character in value)
    ):
        raise ReviewChecklistError(
            "audit_sha256 must be a lowercase sha256 hex digest"
        )
    return value


def _review_id_set_digest(review_ids: list[str]) -> str:
    payload = "".join(f"{review_id}\n" for review_id in sorted(review_ids))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _audit_reviews(audit: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw_reviews = _list(
        audit.get("reviewRequired"),
        "audit.reviewRequired",
    )
    reviews = [
        _mapping(item, f"audit.reviewRequired[{index}]")
        for index, item in enumerate(raw_reviews)
    ]
    review_ids = [
        _string(item.get("id"), f"audit.reviewRequired[{index}].id")
        for index, item in enumerate(reviews)
    ]
    duplicates = sorted(
        review_id
        for review_id, count in Counter(review_ids).items()
        if count > 1
    )
    if duplicates:
        raise ReviewChecklistError(
            "duplicate audit review IDs: " + ", ".join(duplicates)
        )
    totals = _mapping(audit.get("totals"), "audit.totals")
    declared_count = totals.get("reviewRequired")
    if declared_count != len(reviews):
        raise ReviewChecklistError(
            "audit.totals.reviewRequired does not match reviewRequired"
        )
    return reviews


def _weak_attempt_index(
    audit: Mapping[str, Any],
) -> dict[tuple[str, str, str, tuple[str, ...]], dict[str, Any]]:
    result: dict[
        tuple[str, str, str, tuple[str, ...]],
        dict[str, Any],
    ] = {}
    for index, raw in enumerate(
        _list(
            audit.get("weakOnlyTransitionAttempts"),
            "audit.weakOnlyTransitionAttempts",
        )
    ):
        path = f"audit.weakOnlyTransitionAttempts[{index}]"
        item = _mapping(raw, path)
        key = (
            _string(item.get("chapterId"), f"{path}.chapterId"),
            _string(item.get("fromSceneId"), f"{path}.fromSceneId"),
            _string(item.get("toSceneId"), f"{path}.toSceneId"),
            tuple(
                sorted(
                    _string_list(
                        item.get("evidenceIds"),
                        f"{path}.evidenceIds",
                    )
                )
            ),
        )
        if key in result:
            raise ReviewChecklistError(
                "duplicate weak-only transition attempt locator"
            )
        result[key] = item
    return result


def _review_disposition(
    review: Mapping[str, Any],
    *,
    weak_attempts: Mapping[
        tuple[str, str, str, tuple[str, ...]],
        dict[str, Any],
    ],
    path: str,
) -> dict[str, Any]:
    review_id = _string(review.get("id"), f"{path}.id")
    chapter_id = _string(review.get("chapterId"), f"{path}.chapterId")
    reason_code = _string(review.get("reasonCode"), f"{path}.reasonCode")
    if reason_code not in _KNOWN_REASON_CODES:
        raise ReviewChecklistError(
            f"{path}.reasonCode has unknown reasonCode: {reason_code}"
        )
    evidence_ids = _string_list(
        review.get("evidenceIds"),
        f"{path}.evidenceIds",
    )
    result: dict[str, Any] = {
        "reviewId": review_id,
        "chapterId": chapter_id,
        "reasonCode": reason_code,
    }
    for field in _LOCATOR_FIELDS:
        if field in review and review[field] is not None:
            result[field] = _string(review[field], f"{path}.{field}")
    result["evidenceIds"] = evidence_ids
    if "offendingEvidenceIds" in review:
        offending = _string_list(
            review["offendingEvidenceIds"],
            f"{path}.offendingEvidenceIds",
        )
        if offending:
            result["offendingEvidenceIds"] = offending

    if reason_code == _WEAK_REASON:
        try:
            attempt_key = (
                chapter_id,
                _string(
                    review.get("fromSceneId"),
                    f"{path}.fromSceneId",
                ),
                _string(
                    review.get("toSceneId"),
                    f"{path}.toSceneId",
                ),
                tuple(sorted(evidence_ids)),
            )
        except ReviewChecklistError:
            raise ReviewChecklistError(
                f"{path} weak-only review is missing transition locators"
            ) from None
        attempt = weak_attempts.get(attempt_key)
        if attempt is None:
            raise ReviewChecklistError(
                f"{path} has no matching weak-only transition attempt"
            )
        if attempt.get("status") != "inferred":
            raise ReviewChecklistError(
                f"{path} weak-only transition must remain inferred, "
                "not continuous"
            )
        result.update(
            {
                "disposition": (
                    "correctly-inferred / acceptable discontinuity"
                ),
                "rationaleZh": (
                    "该转场当前状态为 inferred，而非 continuous；"
                    "现有证据只支持弱时序推断。视频证据可用于将其"
                    "升级为 confirmed，但不应在缺少证据时强行标记连续。"
                ),
                "recommendedAction": (
                    "保留 inferred 审阅；如获得可定位的视频证据，"
                    "再升级为 confirmed。"
                ),
                "videoEvidenceNeeded": False,
            }
        )
    elif reason_code == _UNRESOLVED_REASON:
        result.update(
            {
                "disposition": "unresolved due missing source/video",
                "rationaleZh": (
                    "当前审计无法从来源元数据可靠确定场景地点，"
                    "缺少可定位的视频或权威地点来源；保留 review，"
                    "避免把目的地或推测地点写成当前场景。"
                ),
                "recommendedAction": (
                    "保留地点审阅；获得可定位的视频或权威地点来源后"
                    "再补充地点。"
                ),
                "videoEvidenceNeeded": True,
            }
        )
    else:
        result.update(
            {
                "disposition": (
                    "intentionally excluded by stronger chronology"
                ),
                "rationaleZh": (
                    "该证据已由证据级时序覆盖明确标记为冲突，"
                    "不会进入可见电影剧本；更强的任务链、场景顺序或"
                    "去重依据已决定其只作为来源参考保留。"
                ),
                "recommendedAction": (
                    "维持当前排除并仅保留为来源参考；只有出现新的"
                    "权威来源或可定位视频证据时才重新审阅。"
                ),
                "videoEvidenceNeeded": False,
            }
        )
    return result


def _generated_input_facts(
    reviews: list[dict[str, Any]],
) -> dict[str, Any]:
    reason_counts = Counter(
        str(item["reasonCode"]) for item in reviews
    )
    chapter_counts = Counter(
        str(item["chapterId"]) for item in reviews
    )
    reason_chapter_counts = Counter(
        (str(item["chapterId"]), str(item["reasonCode"]))
        for item in reviews
    )
    review_ids = [str(item["reviewId"]) for item in reviews]
    return {
        "reviewCount": len(reviews),
        "reviewIdSetSha256": _review_id_set_digest(review_ids),
        "reasonCounts": [
            {"reasonCode": reason_code, "count": reason_counts[reason_code]}
            for reason_code in sorted(reason_counts)
        ],
        "chapterCounts": [
            {"chapterId": chapter_id, "count": chapter_counts[chapter_id]}
            for chapter_id in sorted(
                chapter_counts,
                key=_chapter_sort_key,
            )
        ],
        "reasonChapterCounts": [
            {
                "chapterId": chapter_id,
                "reasonCode": reason_code,
                "count": reason_chapter_counts[(chapter_id, reason_code)],
            }
            for chapter_id, reason_code in sorted(
                reason_chapter_counts,
                key=lambda item: (
                    _chapter_sort_key(item[0]),
                    item[1],
                ),
            )
        ],
    }


def build_review_checklist(
    audit: Mapping[str, Any],
    *,
    audit_path: str,
    audit_sha256: str,
) -> dict[str, Any]:
    """Build one stable disposition for every chronology review record."""
    normalized_path = _string(audit_path, "audit_path").replace("\\", "/")
    if Path(normalized_path).is_absolute():
        raise ReviewChecklistError("audit_path must be workspace-relative")
    digest = _validate_digest(audit_sha256)
    audit_document = _mapping(audit, "audit")
    source_reviews = _audit_reviews(audit_document)
    weak_attempts = _weak_attempt_index(audit_document)
    reviews = [
        _review_disposition(
            review,
            weak_attempts=weak_attempts,
            path=f"audit.reviewRequired[{index}]",
        )
        for index, review in enumerate(source_reviews)
    ]
    reviews.sort(key=_review_sort_key)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatorVersion": GENERATOR_VERSION,
        "generatorModule": GENERATOR_MODULE,
        "commandTemplate": COMMAND_TEMPLATE,
        "verifyCommandTemplate": VERIFY_COMMAND_TEMPLATE,
        "hashAlgorithm": HASH_ALGORITHM,
        "auditPath": normalized_path,
        "auditSha256": digest,
        "generatedInputFacts": _generated_input_facts(reviews),
        "reviews": reviews,
    }


def verify_review_checklist(
    audit: Mapping[str, Any],
    checklist: Mapping[str, Any],
    *,
    audit_path: str,
    audit_sha256: str,
) -> None:
    """Fail closed unless a checklist exactly covers its source audit."""
    document = _mapping(checklist, "checklist")
    actual_digest = _validate_digest(audit_sha256)
    if document.get("auditSha256") != actual_digest:
        raise ReviewChecklistError("audit digest is stale")

    actual_reviews = [
        _mapping(item, f"checklist.reviews[{index}]")
        for index, item in enumerate(
            _list(document.get("reviews"), "checklist.reviews")
        )
    ]
    actual_ids = [
        _string(item.get("reviewId"), f"checklist.reviews[{index}].reviewId")
        for index, item in enumerate(actual_reviews)
    ]
    duplicates = sorted(
        review_id
        for review_id, count in Counter(actual_ids).items()
        if count > 1
    )
    if duplicates:
        raise ReviewChecklistError(
            "duplicate review IDs: " + ", ".join(duplicates)
        )

    expected = build_review_checklist(
        audit,
        audit_path=audit_path,
        audit_sha256=actual_digest,
    )
    expected_ids = {
        item["reviewId"] for item in expected["reviews"]
    }
    actual_id_set = set(actual_ids)
    missing = sorted(expected_ids - actual_id_set)
    if missing:
        raise ReviewChecklistError(
            "missing review IDs: " + ", ".join(missing)
        )
    extra = sorted(actual_id_set - expected_ids)
    if extra:
        raise ReviewChecklistError(
            "extra review IDs: " + ", ".join(extra)
        )
    if document != expected:
        raise ReviewChecklistError(
            "checklist content, ordering, or generated input facts mismatch"
        )


def _workspace_relative(
    path: Path,
    *,
    workspace_root: Path,
    label: str,
) -> str:
    try:
        relative = path.resolve().relative_to(workspace_root.resolve())
    except ValueError:
        raise ReviewChecklistError(
            f"{label} must stay within the workspace"
        ) from None
    return relative.as_posix()


def _load_json(path: Path, label: str) -> tuple[bytes, dict[str, Any]]:
    try:
        payload = path.read_bytes()
    except OSError as error:
        raise ReviewChecklistError(f"cannot read {label}: {error}") from error
    try:
        value = json.loads(payload)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ReviewChecklistError(f"{label} is not valid JSON") from error
    return payload, _mapping(value, label)


def _write_json_atomic(path: Path, value: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (
        json.dumps(
            value,
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    ).encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary_path = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Generate or verify deterministic chronology review dispositions."
        )
    )
    parser.add_argument("--audit", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify an existing output instead of rewriting it.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    workspace_root = Path.cwd()
    audit_file = Path(args.audit)
    output_file = Path(args.output)
    if not audit_file.is_absolute():
        audit_file = workspace_root / audit_file
    if not output_file.is_absolute():
        output_file = workspace_root / output_file
    try:
        audit_path = _workspace_relative(
            audit_file,
            workspace_root=workspace_root,
            label="audit",
        )
        _workspace_relative(
            output_file,
            workspace_root=workspace_root,
            label="output",
        )
        audit_bytes, audit = _load_json(audit_file, "audit")
        audit_sha256 = hashlib.sha256(audit_bytes).hexdigest()
        if args.verify:
            _, checklist = _load_json(output_file, "checklist")
            verify_review_checklist(
                audit,
                checklist,
                audit_path=audit_path,
                audit_sha256=audit_sha256,
            )
            print(
                "verified chronology review checklist: "
                f"{len(checklist['reviews'])} reviews; "
                f"auditSha256={audit_sha256}"
            )
            return 0
        checklist = build_review_checklist(
            audit,
            audit_path=audit_path,
            audit_sha256=audit_sha256,
        )
        _write_json_atomic(output_file, checklist)
        print(
            "generated chronology review checklist: "
            f"{len(checklist['reviews'])} reviews; "
            f"auditSha256={audit_sha256}"
        )
        return 0
    except ReviewChecklistError as error:
        print(f"chronology review failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
