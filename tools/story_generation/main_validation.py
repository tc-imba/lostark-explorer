"""Per-story and aggregate audits for cinematic main screenplays."""

from __future__ import annotations

from typing import Any

from tools.story_generation.chronology import (
    STRONG_CONTINUITY_REASONS,
    WEAK_CONTINUITY_REASONS,
)
from tools.story_generation.corpus import storyline_sort_key
from tools.story_generation.main_contracts import (
    is_valid_source_chronology_conflict_disposition,
    validate_main_document,
)
from tools.story_generation.narrative_filter import (
    contains_gameplay_instruction,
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
                if contains_gameplay_instruction(text):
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

    expected_transitions = max(
        0,
        len(document.get("scenes") or []) - 1,
    )
    classified_transitions = sum(
        isinstance(scene.get("transition"), dict)
        and (scene.get("transition") or {}).get("status")
        in {"continuous", "inferred", "discontinuous"}
        for scene in (document.get("scenes") or [])[1:]
    )
    discontinuous_transitions = sum(
        (scene.get("transition") or {}).get("status") == "discontinuous"
        for scene in document.get("scenes") or []
    )
    weak_continuity_transitions = sum(
        (scene.get("transition") or {}).get("status") == "continuous"
        and bool((scene.get("transition") or {}).get("reasons"))
        and set((scene.get("transition") or {}).get("reasons") or []).issubset(
            WEAK_CONTINUITY_REASONS
        )
        and not (
            set((scene.get("transition") or {}).get("reasons") or [])
            & STRONG_CONTINUITY_REASONS
        )
        for scene in document.get("scenes") or []
    )
    source_chronology_conflicts = len(
        {
            str(disposition.get("evidenceId"))
            for disposition in document.get("dispositions") or []
            if isinstance(disposition, dict)
            and is_valid_source_chronology_conflict_disposition(
                disposition
            )
            and disposition.get("evidenceId") in source_index
        }
    )
    if weak_continuity_transitions:
        issues.append(
            _issue(
                "weak-continuity",
                "连续转场只能由弱时序理由支持。",
                storyline_id=storyline_id,
            )
        )
    unexplained_transitions = max(
        0,
        expected_transitions - classified_transitions,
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
            "discontinuousTransitions": discontinuous_transitions,
            "weakContinuityTransitions": weak_continuity_transitions,
            "sourceChronologyConflicts": source_chronology_conflicts,
            "unexplainedTransitions": unexplained_transitions,
        },
        "issues": issues,
        "candidateContentPassed": not issues,
    }


def validate_main_chapter_declaration(
    *,
    definitions: Any,
    documents: list[dict[str, Any]] | None = None,
    require_prologue: bool,
) -> list[dict[str, Any]]:
    """Validate the strict chapter-zero contract for prologue-aware data."""
    if not require_prologue:
        return []

    definition_list = (
        definitions if isinstance(definitions, list) else []
    )
    definitions_are_objects = all(
        isinstance(definition, dict)
        for definition in definition_list
    )
    issues: list[dict[str, Any]] = []
    if not (
        isinstance(definitions, list)
        and definitions_are_objects
        and len(definition_list) == 1
        and str(definition_list[0].get("storylineId") or "") == "0"
        and definition_list[0].get("chapterType") == "prologue"
    ):
        issues.append(
            _issue(
                "main-prologue-declaration",
                "序幕声明必须且只能包含 ID 0、chapterType 为 prologue 的一个章节。",
                storyline_id="0",
            )
        )

    if documents is None:
        return issues

    chapter_zero_documents = [
        document
        for document in documents
        if str(
            (document.get("storyline") or {}).get("storylineId") or ""
        )
        == "0"
    ]
    prologue_documents = [
        document
        for document in documents
        if (document.get("storyline") or {}).get("chapterType")
        == "prologue"
    ]
    if not (
        len(chapter_zero_documents) == 1
        and len(prologue_documents) == 1
        and chapter_zero_documents[0] is prologue_documents[0]
    ):
        issues.append(
            _issue(
                "main-prologue-declaration",
                "序幕文档必须且只能包含 ID 0、chapterType 为 prologue 的一个章节。",
                storyline_id="0",
            )
        )
    return issues


def validate_main_manifest_documents(
    *,
    entries: list[dict[str, Any]],
    documents: list[dict[str, Any]],
    prologue_declared: bool,
    require_complete_prologue: bool = True,
) -> list[dict[str, Any]]:
    """Require manifest chapter identity/type to agree with every document."""
    issues = validate_main_chapter_declaration(
        definitions=[
            entry
            for entry in entries
            if entry.get("chapterType") == "prologue"
            or str(entry.get("storylineId") or "") == "0"
        ],
        documents=documents,
        require_prologue=(
            prologue_declared and require_complete_prologue
        ),
    )
    for entry, document in zip(entries, documents):
        entry_id = str(entry.get("storylineId") or "")
        entry_type = entry.get("chapterType")
        storyline = document.get("storyline") or {}
        document_id = str(storyline.get("storylineId") or "")
        document_type = storyline.get("chapterType")
        expected_type = "prologue" if entry_id == "0" else "main"
        if (
            entry_id != document_id
            or (
                prologue_declared
                and (
                    entry_type != expected_type
                    or document_type != expected_type
                    or entry_type != document_type
                )
            )
        ):
            issues.append(
                _issue(
                    "main-manifest-document-mismatch",
                    "主线清单中的章节 ID/type 必须与对应文档完全一致。",
                    storyline_id=entry_id or document_id,
                )
            )
    if len(entries) != len(documents):
        issues.append(
            _issue(
                "main-manifest-document-mismatch",
                "主线清单条目数必须与已加载章节文档数一致。",
                storyline_id="all",
            )
        )
    return issues


def validate_main_manifest_declaration(
    *,
    entries: list[dict[str, Any]],
    prologue_declared: bool,
) -> list[dict[str, Any]]:
    """Validate prologue/main typing from the complete main manifest."""
    issues = validate_main_chapter_declaration(
        definitions=[
            entry
            for entry in entries
            if entry.get("chapterType") == "prologue"
            or str(entry.get("storylineId") or "") == "0"
        ],
        require_prologue=prologue_declared,
    )
    if not prologue_declared:
        return issues
    for entry in entries:
        storyline_id = str(entry.get("storylineId") or "")
        expected_type = (
            "prologue" if storyline_id == "0" else "main"
        )
        if entry.get("chapterType") != expected_type:
            issues.append(
                _issue(
                    (
                        "main-prologue-declaration"
                        if storyline_id == "0"
                        else "main-chapter-type"
                    ),
                    "主线清单中的 chapterType 必须与章节 ID 一致。",
                    storyline_id=storyline_id,
                )
            )
    return issues


def validate_all_main(
    *,
    documents: list[dict[str, Any]],
    corpus: dict[str, Any],
) -> dict[str, Any]:
    """Audit one prologue plus exact canonical 22/631 coverage."""
    raw_prologue_definitions = corpus.get("prologues")
    prologue_definitions = (
        raw_prologue_definitions
        if isinstance(raw_prologue_definitions, list)
        else []
    )
    expected_prologues = [
        str(item.get("storylineId") or "")
        for item in prologue_definitions
        if isinstance(item, dict)
    ]
    expected_storylines = [
        str(item["storylineId"]) for item in corpus.get("storylines") or []
    ]
    actual_storylines = [
        str((document.get("storyline") or {}).get("storylineId") or "")
        for document in documents
    ]
    expected_chapters = sorted(
        [*expected_prologues, *expected_storylines],
        key=lambda value: (
            storyline_sort_key(value)
            if value
            and all(part.isdigit() for part in value.split("+"))
            else (10**18,)
        ),
    )
    prologue_documents = [
        document
        for document in documents
        if str(
            (document.get("storyline") or {}).get("storylineId") or ""
        )
        in expected_prologues
    ]
    canonical_documents = [
        document
        for document in documents
        if str(
            (document.get("storyline") or {}).get("storylineId") or ""
        )
        in expected_storylines
    ]
    prologue_declared = "prologues" in corpus
    issues = validate_main_chapter_declaration(
        definitions=raw_prologue_definitions,
        documents=documents,
        require_prologue=prologue_declared,
    )
    if prologue_declared:
        for document in canonical_documents:
            storyline = document.get("storyline") or {}
            if storyline.get("chapterType") != "main":
                issues.append(
                    _issue(
                        "main-chapter-type",
                        "规范主线章节的 chapterType 必须为 main。",
                        storyline_id=str(
                            storyline.get("storylineId") or ""
                        ),
                    )
                )
    if (
        len(expected_storylines) != 22
        or len(canonical_documents) != 22
    ):
        issues.append(
            _issue(
                "main-storyline-count",
                "主线电影剧本必须精确覆盖 22 条故事线。",
                storyline_id="all",
            )
        )
    if prologue_declared and (
        len(expected_prologues) != 1
        or len(prologue_documents) != 1
        or len(documents) != len(expected_chapters)
    ):
        issues.append(
            _issue(
                "main-chapter-count",
                "主线电影剧本必须包含 1 个序幕和 22 条规范故事线。",
                storyline_id="all",
            )
        )
    if actual_storylines != expected_chapters:
        issues.append(
            _issue(
                "main-storyline-order",
                "主线章节必须按自然数字顺序排列。",
                storyline_id="all",
            )
        )

    source_indexes = corpus.get("sourceIndexes") or {}
    story_reports: dict[str, dict[str, Any]] = {}
    for document in documents:
        storyline_id = str(
            (document.get("storyline") or {}).get("storylineId") or ""
        )
        report = validate_main_story(
            document,
            source_indexes.get(storyline_id, {}),
        )
        story_reports[storyline_id] = report
        issues.extend(report["issues"])

    expected_quest_ids = {
        int(quest["questId"]) for quest in corpus.get("quests") or []
    }
    actual_quest_ids = [
        int(quest_id)
        for document in canonical_documents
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
    canonical_reports = [
        story_reports[str((document.get("storyline") or {}).get(
            "storylineId"
        ) or "")]
        for document in canonical_documents
    ]
    continuous_storylines = sum(
        report["coverage"]["unexplainedTransitions"] == 0
        for report in canonical_reports
    )
    unexplained_transitions = sum(
        report["coverage"]["unexplainedTransitions"]
        for report in canonical_reports
    )
    weak_continuity_transitions = sum(
        report["coverage"]["weakContinuityTransitions"]
        for report in canonical_reports
    )
    source_chronology_conflicts = sum(
        report["coverage"]["sourceChronologyConflicts"]
        for report in canonical_reports
    )
    document_by_storyline = {
        str((document.get("storyline") or {}).get("storylineId") or ""):
        document
        for document in documents
    }
    return {
        "coverage": {
            "prologueChapters": (
                f"{len(prologue_documents)} / {len(expected_prologues)}"
            ),
            "mainQuests": f"{covered_quests} / {len(expected_quest_ids)}",
            "mainStorylines": (
                f"{covered_storylines} / {len(expected_storylines)}"
            ),
            "continuousStorylines": (
                f"{continuous_storylines} / {len(expected_storylines)}"
            ),
        },
        "totals": {
            "weakContinuityTransitions": weak_continuity_transitions,
            "sourceChronologyConflicts": source_chronology_conflicts,
            "unexplainedTransitions": unexplained_transitions,
        },
        "storylines": {
            storyline_id: {
                "supportingQuestIds": list(
                    document_by_storyline.get(storyline_id, {}).get(
                        "supportingQuestIds"
                    )
                    or []
                ),
                "discontinuousTransitions": report["coverage"][
                    "discontinuousTransitions"
                ],
                "weakContinuityTransitions": report["coverage"][
                    "weakContinuityTransitions"
                ],
                "sourceChronologyConflicts": report["coverage"][
                    "sourceChronologyConflicts"
                ],
                "unexplainedTransitions": report["coverage"][
                    "unexplainedTransitions"
                ],
            }
            for storyline_id, report in story_reports.items()
        },
        "issues": issues,
        "errorCounts": {
            code: sum(issue["code"] == code for issue in issues)
            for code in sorted({issue["code"] for issue in issues})
        },
        "candidateContentPassed": not issues,
    }
