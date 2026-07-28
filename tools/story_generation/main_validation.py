"""Per-story and aggregate audits for cinematic main screenplays."""

from __future__ import annotations

import re
from typing import Any

from tools.story_generation.corpus import storyline_sort_key
from tools.story_generation.main_contracts import validate_main_document


_GAMEPLAY_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"点击.+按钮",
        r"传送点",
        r"按下?.{0,8}[A-Z0-9]+键",
        r"快捷键",
        r"道具等级",
        r"打开背包",
        r"领取奖励",
    )
)


def _issue(
    code: str,
    message_zh: str,
    *,
    storyline_id: str,
    scene_id: str | None = None,
    shot_id: str | None = None,
    evidence_id: str | None = None,
) -> dict[str, Any]:
    value: dict[str, Any] = {
        "code": code,
        "severity": "error",
        "messageZh": message_zh,
        "storylineId": storyline_id,
    }
    if scene_id is not None:
        value["sceneId"] = scene_id
    if shot_id is not None:
        value["shotId"] = shot_id
    if evidence_id is not None:
        value["evidenceId"] = evidence_id
    return value


def validate_main_story(
    document: dict[str, Any],
    source_index: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Audit one cinematic main document against its exact sources."""
    storyline_id = str(
        (document.get("storyline") or {}).get("storylineId") or ""
    )
    issues = [
        _issue(
            "main-contract",
            error,
            storyline_id=storyline_id,
        )
        for error in validate_main_document(
            document,
            evidence_index=source_index,
        )
    ]

    for scene in document.get("scenes") or []:
        scene_id = str(scene.get("sceneId") or "")
        for shot in scene.get("shots") or []:
            shot_id = str(shot.get("shotId") or "")
            for block in shot.get("blocks") or []:
                text = str(block.get("textZh") or "")
                if any(pattern.search(text) for pattern in _GAMEPLAY_PATTERNS):
                    issues.append(
                        _issue(
                            "gameplay-in-screenplay",
                            "电影剧本正文包含游戏操作说明。",
                            storyline_id=storyline_id,
                            scene_id=scene_id,
                            shot_id=shot_id,
                        )
                    )
            for evidence_id in (
                (shot.get("provenance") or {}).get(
                    "cutsceneEvidenceIds"
                )
                or []
            ):
                source = source_index.get(evidence_id) or {}
                if source.get("cutsceneStatus", "confirmed") != "confirmed":
                    issues.append(
                        _issue(
                            "unconfirmed-cutscene",
                            "未确认或冲突过场不得进入电影剧本。",
                            storyline_id=storyline_id,
                            scene_id=scene_id,
                            shot_id=shot_id,
                            evidence_id=evidence_id,
                        )
                    )

    return {
        "storylineId": storyline_id,
        "coverage": {
            "quests": len(document.get("questIds") or []),
            "cutscenes": len(document.get("cutsceneIds") or []),
            "scenes": len(document.get("scenes") or []),
            "shots": sum(
                len(scene.get("shots") or [])
                for scene in document.get("scenes") or []
            ),
            "evidence": len(source_index),
            "dispositions": len(document.get("dispositions") or []),
        },
        "issues": issues,
        "candidateContentPassed": not issues,
    }


def validate_all_main(
    *,
    documents: list[dict[str, Any]],
    corpus: dict[str, Any],
) -> dict[str, Any]:
    """Audit natural order, exact 22/631 coverage, and every story."""
    expected_storylines = [
        str(item["storylineId"]) for item in corpus.get("storylines") or []
    ]
    actual_storylines = [
        str((document.get("storyline") or {}).get("storylineId") or "")
        for document in documents
    ]
    issues: list[dict[str, Any]] = []
    if len(expected_storylines) != 22 or len(documents) != 22:
        issues.append(
            _issue(
                "main-storyline-count",
                "主线电影剧本必须精确覆盖 22 条故事线。",
                storyline_id="all",
            )
        )
    natural_expected = sorted(expected_storylines, key=storyline_sort_key)
    if expected_storylines != natural_expected or actual_storylines != natural_expected:
        issues.append(
            _issue(
                "main-storyline-order",
                "主线故事线必须按自然数字顺序排列。",
                storyline_id="all",
            )
        )

    source_indexes = corpus.get("sourceIndexes") or {}
    for document in documents:
        storyline_id = str(
            (document.get("storyline") or {}).get("storylineId") or ""
        )
        report = validate_main_story(
            document,
            source_indexes.get(storyline_id, {}),
        )
        issues.extend(report["issues"])

    expected_quest_ids = {
        int(quest["questId"]) for quest in corpus.get("quests") or []
    }
    actual_quest_ids = [
        int(quest_id)
        for document in documents
        for quest_id in document.get("questIds") or []
    ]
    if (
        len(expected_quest_ids) != 631
        or len(actual_quest_ids) != 631
        or len(set(actual_quest_ids)) != 631
        or set(actual_quest_ids) != expected_quest_ids
    ):
        issues.append(
            _issue(
                "main-quest-coverage",
                "主线电影剧本必须精确且唯一覆盖 631 个任务。",
                storyline_id="all",
            )
        )

    covered_storylines = len(set(actual_storylines) & set(expected_storylines))
    covered_quests = len(set(actual_quest_ids) & expected_quest_ids)
    return {
        "coverage": {
            "mainQuests": f"{covered_quests} / {len(expected_quest_ids)}",
            "mainStorylines": (
                f"{covered_storylines} / {len(expected_storylines)}"
            ),
        },
        "issues": issues,
        "errorCounts": {
            code: sum(issue["code"] == code for issue in issues)
            for code in sorted({issue["code"] for issue in issues})
        },
        "candidateContentPassed": not issues,
    }
