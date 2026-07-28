"""Row-first classification for every non-main quest."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from tools.story_generation.corpus import clean_text
from tools.story_generation.narrative_filter import classify_evidence


SIDE_CATEGORIES = {
    "narrative-world",
    "narrative-character",
    "narrative-journey",
    "narrative-affinity",
    "narrative-class",
    "narrative-event",
    "gameplay-guide",
    "repeatable",
    "system-only",
    "alternate",
    "unresolved",
}

_KIND_MAP = {
    "title": "title",
    "summary": "summary",
    "stageObjective": "storyNode",
    "talk": "dialogue",
    "balloon": "dialogue",
    "choice": "choice",
    "popup": "visual",
    "success": "result",
    "failure": "failure",
    "other": "other",
}

_GAMEPLAY_GUIDE_TITLE = re.compile(
    r"^\s*(?:"
    r"\[\s*指引\s*\]|"
    r"【\s*指引\s*】|"
    r"特性\s*[:：]|"
    r"修行者之路\s*[:：]\s*特性|"
    r"一直按到底吧|"
    r"一直按住吧|"
    r"连击动作\s*[！!：:]|"
    r"开关技能|"
    r"吟唱技能|"
    r".*(?:"
    r"移动技能|起身技能|异常状态|瘫痪|战斗道具|蓄力|"
    r"引导技能|连击技能|连锁技能|开关技能|吟唱|叠加|"
    r"觉醒技能|打断怪物|头部攻击|身后攻击|反攻|"
    r"部位破坏|即时防御"
    r")\s*$"
    r")"
)


@dataclass(frozen=True, slots=True)
class SideQuestClassification:
    quest_id: int
    category: str
    narrative: bool
    repeatable: bool
    historical_event: bool
    class_keys: list[str]
    confidence: float
    reason_zh: str
    evidence_ids: list[str]
    row_dispositions: list[dict[str, Any]]


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [
            item
            for nested in value.values()
            for item in _strings(nested)
        ]
    if isinstance(value, (list, tuple, set)):
        return [item for nested in value for item in _strings(nested)]
    return []


def _policy_strings(quest: dict[str, Any]) -> list[str]:
    return [
        *(_strings(quest.get("policy") or {})),
        *(_strings(quest.get("loaStructure") or {})),
    ]


def _title(quest: dict[str, Any]) -> str:
    for item in quest.get("evidence") or []:
        if item.get("kind") == "title":
            return clean_text(
                str(
                    item.get("normalizedChinese")
                    or item.get("rawChinese")
                    or ""
                )
            )
    return ""


def _normalized_row(item: dict[str, Any]) -> dict[str, Any]:
    return {
        **item,
        "kind": _KIND_MAP.get(str(item.get("kind") or ""), "other"),
        "sourceType": "quest",
        "normalizedChinese": clean_text(
            str(
                item.get("normalizedChinese")
                or item.get("rawChinese")
                or ""
            )
        ),
    }


def classify_side_quest(
    quest: dict[str, Any],
) -> SideQuestClassification:
    """Classify rows before assigning one auditable quest category."""
    quest_id = int(quest["questId"])
    evidence = list(quest.get("evidence") or [])
    row_dispositions = []
    narrative_ids = []
    for item in evidence:
        normalized = _normalized_row(item)
        classification = classify_evidence(normalized)
        evidence_id = str(item.get("evidenceId") or "")
        row_dispositions.append(
            {
                "evidenceId": evidence_id,
                "destination": classification.destination,
                "narrativeRole": classification.narrative_role,
                "retainedTextZh": classification.retained_text_zh,
                "reasonZh": classification.reason_zh,
            }
        )
        if classification.destination == "narrative":
            narrative_ids.append(evidence_id)

    policy = quest.get("policy") or {}
    policy_strings = _policy_strings(quest)
    policy_text = " ".join(policy_strings).casefold()
    repeatable = any(
        marker in policy_text
        for marker in (
            "repeat",
            "onceaday",
            "onceaweek",
            "daily",
            "weekly",
            "每日",
            "每周",
        )
    )
    class_keys = sorted(
        {
            str(value)
            for value in policy.get("classKeys") or []
            if str(value)
        }
    )
    event_window = any(
        isinstance(policy.get(key), int) and policy[key] > 0
        for key in (
            "enable_year",
            "disable_year",
            "season_contents_type",
        )
    )
    historical_event = (
        bool(policy.get("historicalEvent"))
        or event_window
        or any(
            marker in policy_text
            for marker in ("eventperiod", "historicalevent", "活动期限")
        )
    )
    title = _title(quest)
    title_folded = title.casefold()
    alternate = bool(quest.get("alternateGroupIds"))
    explicit_gameplay_guide = bool(_GAMEPLAY_GUIDE_TITLE.search(title))
    narrative = bool(narrative_ids) and not explicit_gameplay_guide

    if not evidence:
        category = "unresolved"
        confidence = 0.25
        reason = "任务没有可分类的国服文本或结构证据。"
    elif alternate:
        category = "alternate"
        confidence = 0.95
        reason = "任务属于显式职业、选择或版本替代组。"
    elif explicit_gameplay_guide:
        category = "gameplay-guide"
        confidence = 0.98
        reason = "任务标题明确标识为玩法指引或职业机制教学。"
    elif narrative:
        if class_keys:
            category = "narrative-class"
            reason = "任务含独立剧情，并具有职业限定结构。"
        elif historical_event:
            category = "narrative-event"
            reason = "任务含独立剧情，并带有活动时间属性。"
        elif (
            "affinity" in policy_text
            or "好感" in policy_text
            or "信赖" in title
        ):
            category = "narrative-affinity"
            reason = "任务含独立剧情，并具有好感度或信赖条件。"
        elif any(
            marker in title_folded
            for marker in ("[角色]", "【角色】", "角色故事")
        ):
            category = "narrative-character"
            reason = "任务标题与剧情证据表明它是角色背景故事。"
        elif any(
            marker in title_folded
            for marker in ("[旅程]", "【旅程】", "远征", "远航")
        ):
            category = "narrative-journey"
            reason = "任务标题与剧情证据表明它是连续旅程故事。"
        else:
            category = "narrative-world"
            reason = "任务保留了非机械性的摘要、对白或剧情结果。"
        confidence = 0.9
    elif repeatable:
        category = "repeatable"
        confidence = 0.9
        reason = "任务具有可重复条件，且没有独立叙事证据。"
    elif any(
        marker in title_folded
        for marker in ("[指引]", "【指引】", "指南", "教程", "精炼")
    ):
        category = "gameplay-guide"
        confidence = 0.95
        reason = "任务仅包含教学、界面或玩法解锁内容。"
    else:
        category = "system-only"
        confidence = 0.85
        reason = "任务有可审计来源，但没有形成独立剧情。"

    evidence_ids = narrative_ids or [
        str(item.get("evidenceId") or "")
        for item in evidence
        if item.get("evidenceId")
    ]
    return SideQuestClassification(
        quest_id=quest_id,
        category=category,
        narrative=narrative,
        repeatable=repeatable,
        historical_event=historical_event,
        class_keys=class_keys,
        confidence=confidence,
        reason_zh=reason,
        evidence_ids=evidence_ids,
        row_dispositions=row_dispositions,
    )
