"""Classify evidence chronology with audited, source-controlled overrides."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal, Mapping, TypedDict, cast


CHRONOLOGY_POLICY_VERSION = "chronology-v2"
TemporalRole = Literal[
    "preamble",
    "present",
    "retrospective",
    "transition",
    "conflicting",
]
DestinationChapterId = Literal[
    "0",
    "1",
    "2",
    "3",
    "4",
    "4+19",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
    "11",
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "18",
    "19",
    "19+20",
    "20",
]
TransitionStatus = Literal["continuous", "inferred", "discontinuous"]


class ChronologyOverride(TypedDict):
    evidenceId: str
    role: TemporalRole
    destinationChapterId: DestinationChapterId | None
    reasonZh: str


class TemporalClassification(TypedDict):
    role: TemporalRole
    destinationChapterId: DestinationChapterId | None
    reasonCode: str


class TransitionAssessment(TypedDict):
    status: TransitionStatus
    reasons: list[str]
    evidenceIds: list[str]


TEMPORAL_ROLES: set[TemporalRole] = {
    "preamble",
    "present",
    "retrospective",
    "transition",
    "conflicting",
}
KNOWN_DESTINATION_CHAPTER_IDS: frozenset[str] = frozenset(
    {
        "0",
        "1",
        "2",
        "3",
        "4",
        "4+19",
        "5",
        "6",
        "7",
        "8",
        "9",
        "10",
        "11",
        "12",
        "13",
        "14",
        "15",
        "16",
        "17",
        "18",
        "19",
        "19+20",
        "20",
    }
)
STRONG_CONTINUITY_REASONS = {
    "explicit-dialogue-bridge",
    "quest-stage-order",
    "typed-successor",
    "confirmed-cutscene-order",
    "reviewed-video-order",
    "cause-effect-text",
}
WEAK_CONTINUITY_REASONS = {
    "shared-wrapper",
    "shared-zone",
    "main-group-order",
}
DISCONTINUITY_REASONS = {"no-supported-order", "source-chronology-conflict"}
KNOWN_CONTINUITY_REASONS = frozenset(
    STRONG_CONTINUITY_REASONS
    | WEAK_CONTINUITY_REASONS
    | DISCONTINUITY_REASONS
)

_MAIN_ORDER_REASONS = {
    "main-storyline-order",
    "prologue-chapter-order",
    "prologue-supporting-order",
    "supporting-storyline-order",
}
_TYPED_SUCCESSOR_SOURCE_REASONS = {
    "typed-successor",
    "quest-successor",
    "typed-quest-relation",
}
_CAUSE_EFFECT_RE = re.compile(
    r"随后|于是|因此|因而|继而|紧接着|随即|接着|从而|为此|"
    r"脱险后|获救后|战斗结束后|击退.*后"
)
_DIALOGUE_BRIDGE_RE = re.compile(
    r"到达.+后|之后|接下来|随后|赶往|前往|继续|返回|进入|就来找我"
)
_DIALOGUE_DESTINATION_RE = re.compile(
    r"(?:到达|前往|赶往|返回|进入|去往)"
    r"([\u3400-\u4dbf\u4e00-\u9fff·]{2,16}?)"
    r"(?:后|吧|。|！|，|,|$)"
)
_CHINESE_TEXT_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_DESTINATION_NOISE_RE = re.compile(r"[\W_]+", re.UNICODE)
_GENERIC_DESTINATIONS = {
    "这里",
    "那里",
    "内部",
    "外部",
    "前方",
    "附近",
    "深处",
}

_ROOT_FIELDS = {"schemaVersion", "overrides"}
_OVERRIDE_FIELDS = {
    "evidenceId",
    "role",
    "destinationChapterId",
    "reasonZh",
}


def _event_evidence_ids(value: Mapping[str, Any]) -> list[str]:
    raw = value.get("evidenceIds")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, str) and item]


def _event_reasons(value: Mapping[str, Any]) -> set[str]:
    raw = value.get("chronologyReasons")
    if not isinstance(raw, list):
        return set()
    return {str(item) for item in raw if str(item)}


def _event_cutscene_id(value: Mapping[str, Any]) -> str | None:
    explicit = value.get("cutsceneId")
    if isinstance(explicit, str) and explicit:
        return explicit
    cutscene_ids = {
        evidence_id.split(":", 1)[0]
        for evidence_id in _event_evidence_ids(value)
        if evidence_id.startswith("C") and ":" in evidence_id
    }
    if len(cutscene_ids) == 1:
        return next(iter(cutscene_ids))
    return None


def _ordered_events(
    previous: Mapping[str, Any],
    current: Mapping[str, Any],
) -> bool:
    previous_sequence = previous.get("sequence")
    current_sequence = current.get("sequence")
    return (
        isinstance(previous_sequence, int)
        and isinstance(current_sequence, int)
        and previous_sequence < current_sequence
    )


def _dialogue_bridge_matches_current(
    previous_text: str,
    current_text: str,
    context: Mapping[str, Any],
) -> bool:
    if not _DIALOGUE_BRIDGE_RE.search(previous_text):
        return False
    current_context = _DESTINATION_NOISE_RE.sub(
        "",
        current_text
        + "\n"
        + str(context.get("currentTitle") or "")
        + "\n"
        + str(context.get("currentHeading") or "")
        + "\n"
        + str(context.get("currentEvidenceText") or "")
    )
    for match in _DIALOGUE_DESTINATION_RE.finditer(previous_text):
        destination = _DESTINATION_NOISE_RE.sub("", match.group(1))
        if (
            destination in _GENERIC_DESTINATIONS
            or destination.endswith("的")
            or "的方法" in destination
            or len(_CHINESE_TEXT_RE.findall(destination)) < 2
        ):
            continue
        if destination in current_context:
            return True
    return False


def assess_transition(
    previous: Mapping[str, Any],
    current: Mapping[str, Any],
    *,
    previous_text: str = "",
    current_text: str = "",
    context: Mapping[str, Any] | None = None,
) -> TransitionAssessment:
    """Classify an adjacent narrative transition from explicit evidence."""
    reasons: list[str] = []

    def add_reason(reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    current_source_reasons = _event_reasons(current)
    ordered = _ordered_events(previous, current)
    same_quest = (
        previous.get("questId") is not None
        and previous.get("questId") == current.get("questId")
    )
    if (
        (same_quest and ordered)
        or "dungeon-stage-order" in current_source_reasons
    ):
        add_reason("quest-stage-order")

    if (
        ordered
        and previous.get("kind") == "cutscene"
        and current.get("kind") == "cutscene"
        and _event_cutscene_id(previous) is not None
        and _event_cutscene_id(previous) == _event_cutscene_id(current)
        and "confirmed-cutscene-order" in current_source_reasons
    ):
        add_reason("confirmed-cutscene-order")

    if "reviewed-video-order" in current_source_reasons:
        add_reason("reviewed-video-order")

    if current_source_reasons & _TYPED_SUCCESSOR_SOURCE_REASONS:
        add_reason("typed-successor")

    combined_text = f"{previous_text}\n{current_text}"
    previous_dialogue_supported = bool(
        (context or {}).get("previousDialogueSupported")
        or (context or {}).get("dialogueSupported")
    )
    if (
        previous_dialogue_supported
        and _dialogue_bridge_matches_current(
            previous_text,
            current_text,
            context or {},
        )
    ):
        add_reason("explicit-dialogue-bridge")
    elif _CAUSE_EFFECT_RE.search(combined_text):
        add_reason("cause-effect-text")

    if (
        previous.get("wrapperQuestId") is not None
        and previous.get("wrapperQuestId") == current.get("wrapperQuestId")
    ):
        add_reason("shared-wrapper")
    if (
        previous.get("zoneId") is not None
        and previous.get("zoneId") == current.get("zoneId")
    ):
        add_reason("shared-zone")
    if current_source_reasons & _MAIN_ORDER_REASONS:
        add_reason("main-group-order")

    has_strong_reason = bool(
        set(reasons) & STRONG_CONTINUITY_REASONS
    )
    chronology_supported = current.get("chronologyConfidence") in {
        "confirmed",
        "supported",
    }
    if has_strong_reason:
        status: TransitionStatus = "continuous"
    elif reasons and chronology_supported:
        status = "inferred"
    else:
        status = "discontinuous"
        if not reasons:
            add_reason("no-supported-order")

    previous_evidence = _event_evidence_ids(previous)
    current_evidence = _event_evidence_ids(current)
    evidence_ids: list[str] = []
    for evidence_id in [
        *previous_evidence[-1:],
        *current_evidence[:1],
    ]:
        if evidence_id not in evidence_ids:
            evidence_ids.append(evidence_id)
    return {
        "status": status,
        "reasons": reasons,
        "evidenceIds": evidence_ids,
    }


def _validate_exact_fields(
    value: object,
    *,
    expected: set[str],
    path: str,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    actual = set(value)
    if actual != expected:
        missing = sorted(expected - actual)
        unknown = sorted(actual - expected)
        details: list[str] = []
        if missing:
            details.append(f"missing fields {missing}")
        if unknown:
            details.append(f"unknown fields {unknown}")
        raise ValueError(f"{path} has invalid fields: {', '.join(details)}")
    return value


def _validate_destination_chapter_id(
    value: object,
    *,
    path: str,
) -> DestinationChapterId | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{path} must be null or a storyline string")
    if value not in KNOWN_DESTINATION_CHAPTER_IDS:
        raise ValueError(f"{path} must be a known destination chapter ID")
    return cast(DestinationChapterId, value)


def _validate_override(
    value: object,
    *,
    path: str,
    expected_evidence_id: str | None = None,
) -> ChronologyOverride:
    item = _validate_exact_fields(
        value,
        expected=_OVERRIDE_FIELDS,
        path=path,
    )
    evidence_id = item["evidenceId"]
    if not isinstance(evidence_id, str) or not evidence_id:
        raise ValueError(f"{path}.evidenceId must be non-empty")
    if evidence_id != evidence_id.strip():
        raise ValueError(
            f"{path}.evidenceId must not have surrounding whitespace"
        )
    if (
        expected_evidence_id is not None
        and evidence_id != expected_evidence_id
    ):
        raise ValueError(f"{path}.evidenceId must match its mapping key")

    role = item["role"]
    if not isinstance(role, str) or role not in TEMPORAL_ROLES:
        raise ValueError(f"{path}.role is invalid")

    reason_zh = item["reasonZh"]
    if not isinstance(reason_zh, str) or not reason_zh.strip():
        raise ValueError(f"{path}.reasonZh must be non-empty")

    return {
        "evidenceId": evidence_id,
        "role": cast(TemporalRole, role),
        "destinationChapterId": _validate_destination_chapter_id(
            item["destinationChapterId"],
            path=f"{path}.destinationChapterId",
        ),
        "reasonZh": reason_zh,
    }


def load_chronology_overrides(
    path: Path | None = None,
) -> dict[str, ChronologyOverride]:
    """Load and strictly validate chronology overrides by evidence ID."""
    source = path or (
        Path(__file__).with_name("data") / "chronology_overrides.json"
    )
    document = json.loads(source.read_text(encoding="utf-8"))
    root = _validate_exact_fields(
        document,
        expected=_ROOT_FIELDS,
        path="chronology overrides",
    )
    if (
        type(root["schemaVersion"]) is not int
        or root["schemaVersion"] != 1
    ):
        raise ValueError("chronology overrides schemaVersion must be 1")
    raw_overrides = root["overrides"]
    if not isinstance(raw_overrides, list):
        raise ValueError("chronology overrides.overrides must be a list")

    overrides: dict[str, ChronologyOverride] = {}
    for index, raw_item in enumerate(raw_overrides):
        item_path = f"chronology overrides.overrides[{index}]"
        item = _validate_override(
            raw_item,
            path=item_path,
        )
        evidence_id = item["evidenceId"]
        if evidence_id in overrides:
            raise ValueError(f"duplicate evidenceId {evidence_id}")
        overrides[evidence_id] = item
    return overrides


def classify_temporal_role(
    evidence: dict[str, Any],
    *,
    overrides: Mapping[str, ChronologyOverride],
) -> TemporalClassification:
    """Classify one evidence record, preferring an explicit override."""
    evidence_id = evidence["evidenceId"]
    if not isinstance(evidence_id, str) or not evidence_id:
        raise ValueError("evidence.evidenceId must be non-empty")
    override = overrides.get(evidence_id)
    if override is not None:
        validated_override = _validate_override(
            override,
            path=f"overrides[{evidence_id!r}]",
            expected_evidence_id=evidence_id,
        )
        return {
            "role": validated_override["role"],
            "destinationChapterId": validated_override[
                "destinationChapterId"
            ],
            "reasonCode": "explicit-chronology-override",
        }

    kind = str(evidence.get("kind") or "")
    role: TemporalRole = (
        "retrospective"
        if kind in {"summary", "result", "success"}
        else "present"
    )
    return {
        "role": role,
        "destinationChapterId": None,
        "reasonCode": f"default-{kind or 'other'}",
    }
