"""Exact coverage audits for all non-main quests and side stories."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, is_dataclass
from typing import Any

from tools.story_generation.narrative_filter import (
    contains_gameplay_instruction,
)


_NARRATIVE_CATEGORIES = {
    "narrative-world",
    "narrative-character",
    "narrative-journey",
    "narrative-affinity",
    "narrative-class",
    "narrative-event",
    "alternate",
}
_STRUCTURAL_MATCH_SIGNALS = {
    "typed-quest-relation",
    "shared-trigger",
    "shared-cutscene",
    "shared-zone",
    "shared-character",
    "shared-entity",
}


def _value(item: Any) -> dict[str, Any]:
    if is_dataclass(item):
        return asdict(item)
    return dict(item)


def _field(item: dict[str, Any], camel: str, snake: str) -> Any:
    if camel in item:
        return item[camel]
    return item.get(snake)


def _issue(code: str, message_zh: str, **context: Any) -> dict[str, Any]:
    return {
        "code": code,
        "severity": "error",
        "messageZh": message_zh,
        **context,
    }


def validate_all_side(
    source: dict[str, Any],
    classifications: dict[int, Any],
    summaries: dict[int, dict[str, Any]],
    stories: list[dict[str, Any]],
    matches: dict[str, list[Any]],
) -> dict[str, Any]:
    """Require complete classification, summary, story, and match coverage."""
    issues: list[dict[str, Any]] = []
    non_main_ids = {
        int(quest["questId"])
        for quest in source.get("quests") or []
        if quest.get("classification") == "non-main"
    }
    classification_values = {
        int(quest_id): _value(value)
        for quest_id, value in classifications.items()
    }
    classified_ids = set(classification_values)
    if classified_ids != non_main_ids:
        for quest_id in sorted(non_main_ids - classified_ids):
            issues.append(
                _issue(
                    "missing-side-classification",
                    "非主线任务缺少分类。",
                    questId=quest_id,
                )
            )
        for quest_id in sorted(classified_ids - non_main_ids):
            issues.append(
                _issue(
                    "extra-side-classification",
                    "分类引用了非语料中的任务。",
                    questId=quest_id,
                )
            )

    narrative_ids = {
        quest_id
        for quest_id, value in classification_values.items()
        if bool(value.get("narrative"))
        or value.get("category") in _NARRATIVE_CATEGORIES
    }
    summarized_ids = set(summaries)
    for quest_id in sorted(narrative_ids - summarized_ids):
        issues.append(
            _issue(
                "missing-side-summary",
                "叙事支线任务缺少引用摘要。",
                questId=quest_id,
            )
        )

    assigned: list[int] = []
    story_ids: set[str] = set()
    for story in stories:
        definition = story.get("sideStory") or {}
        side_story_id = str(
            definition.get("sideStoryId")
            or story.get("sideStoryId")
            or ""
        )
        if not side_story_id or side_story_id in story_ids:
            issues.append(
                _issue(
                    "invalid-side-story-id",
                    "支线故事 ID 缺失或重复。",
                    sideStoryId=side_story_id,
                )
            )
        story_ids.add(side_story_id)
        quest_ids = [
            int(value) for value in story.get("questIds") or []
        ]
        assigned.extend(quest_ids)
        scenes = story.get("scenes") or []
        shots = [
            shot
            for scene in scenes
            for shot in scene.get("shots") or []
        ]
        if not scenes or not shots:
            issues.append(
                _issue(
                    "side-story-without-shots",
                    "叙事支线必须使用电影场景与镜头结构。",
                    sideStoryId=side_story_id,
                )
            )
        if not story.get("shortSummaryZh") or not story.get("fullSummaryZh"):
            issues.append(
                _issue(
                    "side-story-without-summary",
                    "支线故事缺少短摘要或完整总结。",
                    sideStoryId=side_story_id,
                )
            )
        for shot in shots:
            provenance = shot.get("provenance") or {}
            blocks = shot.get("blocks") or []
            if not blocks:
                issues.append(
                    _issue(
                        "side-shot-without-blocks",
                        "支线镜头缺少电影剧本内容。",
                        sideStoryId=side_story_id,
                        shotId=shot.get("shotId"),
                    )
                )
            for block in blocks:
                if contains_gameplay_instruction(
                    str(block.get("textZh") or "")
                ):
                    issues.append(
                        _issue(
                            "gameplay-in-side-screenplay",
                            "支线电影剧本正文包含游戏操作说明。",
                            sideStoryId=side_story_id,
                            shotId=shot.get("shotId"),
                        )
                    )
            if not (
                provenance.get("questEvidenceIds")
                or provenance.get("cutsceneEvidenceIds")
            ):
                issues.append(
                    _issue(
                        "side-shot-without-source",
                        "支线镜头缺少来源。",
                        sideStoryId=side_story_id,
                        shotId=shot.get("shotId"),
                    )
                )
            if (
                shot.get("characterAssessment") != "none-visible"
                and not shot.get("characters")
            ):
                issues.append(
                    _issue(
                        "side-shot-without-character-analysis",
                        "支线镜头缺少角色分析。",
                        sideStoryId=side_story_id,
                        shotId=shot.get("shotId"),
                    )
                )

    assigned_set = set(assigned)
    for quest_id in sorted(narrative_ids - assigned_set):
        issues.append(
            _issue(
                "unassigned-side-quest",
                "叙事任务未分配到支线故事、变体或独立故事。",
                questId=quest_id,
            )
        )
    if len(assigned) != len(assigned_set):
        issues.append(
            _issue(
                "duplicate-side-assignment",
                "叙事任务被重复分配到多个默认支线故事。",
            )
        )

    level_counts: Counter[str] = Counter()
    for side_story_id, values in matches.items():
        for raw_match in values:
            match = _value(raw_match)
            level = str(match.get("level") or "")
            level_counts[level] += 1
            default = bool(
                _field(
                    match,
                    "defaultRecommendation",
                    "default_recommendation",
                )
            )
            signals = (
                _field(match, "evidenceSignals", "evidence_signals")
                or []
            )
            structural = {
                str(signal.get("kind") or "")
                for signal in signals
                if signal.get("kind") in _STRUCTURAL_MATCH_SIGNALS
            }
            required = 2 if level == "high" else 1
            if default and (
                level not in {"confirmed", "high"}
                or len(structural) < required
            ):
                issues.append(
                    _issue(
                        "unexplained-default-match",
                        "默认补充建议缺少足够的结构证据。",
                        sideStoryId=side_story_id,
                    )
                )

    category_counts = Counter(
        str(value.get("category") or "unresolved")
        for value in classification_values.values()
    )
    classified_coverage = len(non_main_ids & classified_ids)
    summarized_coverage = len(narrative_ids & summarized_ids)
    assigned_coverage = len(narrative_ids & assigned_set)
    return {
        "coverage": {
            "classifiedNonMainQuests": (
                f"{classified_coverage} / {len(non_main_ids)}"
            ),
            "summarizedNarrativeQuests": (
                f"{summarized_coverage} / {len(narrative_ids)}"
            ),
            "assignedNarrativeQuests": (
                f"{assigned_coverage} / {len(narrative_ids)}"
            ),
            "sideStories": len(stories),
        },
        "categoryCounts": dict(sorted(category_counts.items())),
        "unresolvedCount": category_counts.get("unresolved", 0),
        "matchLevelCounts": dict(sorted(level_counts.items())),
        "issues": issues,
        "errorCounts": {
            code: sum(issue["code"] == code for issue in issues)
            for code in sorted({issue["code"] for issue in issues})
        },
        "candidateContentPassed": not issues,
    }
