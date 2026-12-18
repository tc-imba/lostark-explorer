"""Strict validation for public story, evidence, audit, and release contracts."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable

from .contracts import (
    FULL_SCHEMA_VERSION,
    AuditIssue,
    CoverageMetrics,
    ValidationResult,
)


SCHEMA_VERSION = 1


def _coverage_pair(value: Any) -> tuple[int, int] | None:
    if isinstance(value, str):
        match = re.fullmatch(r"\s*(\d+)\s*/\s*(\d+)\s*", value)
        if match:
            return int(match.group(1)), int(match.group(2))
        return None
    if isinstance(value, dict):
        covered = next(
            (
                value[key]
                for key in ("covered", "disposed", "actual", "complete")
                if key in value
            ),
            None,
        )
        total = value.get("total")
        if isinstance(covered, int) and isinstance(total, int):
            return covered, total
    return None


def _full_issue(code: str, message: str, **context: Any) -> AuditIssue:
    return {
        "code": code,
        "severity": "error",
        "messageZh": message,
        **{key: value for key, value in context.items() if value is not None},
    }


def _extend_stage_issues(
    target: list[AuditIssue],
    stage: str,
    report: dict[str, Any],
) -> None:
    stage_issues = report.get("issues") or []
    for raw_issue in stage_issues:
        if not isinstance(raw_issue, dict):
            target.append(
                _full_issue(
                    "full-invalid-stage-issue",
                    "阶段审计返回了无效问题记录。",
                    stage=stage,
                )
            )
            continue
        issue = dict(raw_issue)
        issue.setdefault("severity", "error")
        issue.setdefault("messageZh", f"{stage} 阶段审计失败。")
        issue.setdefault("code", f"full-{stage}-issue")
        issue.setdefault("stage", stage)
        target.append(issue)  # type: ignore[arg-type]
    if report.get("candidateContentPassed") is not True and not stage_issues:
        target.append(
            _full_issue(
                f"full-{stage}-gate",
                f"{stage} 阶段没有通过候选内容门禁。",
                stage=stage,
            )
        )


def build_full_audit(
    source: dict[str, Any],
    main_audit: dict[str, Any],
    side_audit: dict[str, Any],
    cutscene_audit: dict[str, Any],
    frontend_contract: dict[str, Any],
) -> dict[str, Any]:
    """Build the fail-closed schema-v2 audit for the complete story corpus."""
    issues: list[AuditIssue] = []
    source_counts = source.get("counts") or {}
    quests = source.get("quests") or []
    classifications = [
        quest.get("classification")
        for quest in quests
        if isinstance(quest, dict)
    ]
    classified_count = sum(
        value in {"main", "non-main"} for value in classifications
    )
    main_count = sum(value == "main" for value in classifications)
    non_main_count = sum(value == "non-main" for value in classifications)

    if (
        source.get("schemaVersion") != FULL_SCHEMA_VERSION
        or len(quests) != 4006
        or source_counts.get("quests") != 4006
        or source_counts.get("main") != 631
        or source_counts.get("nonMain") != 3375
        or main_count != 631
        or non_main_count != 3375
    ):
        issues.append(
            _full_issue(
                "full-source-counts",
                "完整语料必须精确包含 4,006 个任务、631 个主线任务和 3,375 个非主线任务。",
            )
        )
    if classified_count != len(quests):
        first_unclassified = next(
            (
                quest.get("questId")
                for quest in quests
                if isinstance(quest, dict)
                and quest.get("classification") not in {"main", "non-main"}
            ),
            None,
        )
        issues.append(
            _full_issue(
                "full-unclassified-quest",
                "每个任务都必须具有 main 或 non-main 分类。",
                questId=first_unclassified,
            )
        )

    main_coverage = main_audit.get("coverage") or {}
    prologue_pair = _coverage_pair(
        main_coverage.get("prologueChapters")
    )
    main_quest_pair = _coverage_pair(main_coverage.get("mainQuests"))
    main_story_pair = _coverage_pair(main_coverage.get("mainStorylines"))
    if (
        prologue_pair != (1, 1)
        or main_quest_pair != (631, 631)
        or main_story_pair != (22, 22)
    ):
        issues.append(
            _full_issue(
                "full-main-coverage",
                "主线必须精确覆盖 1 个序幕、631 个任务和 22 条故事线。",
            )
        )

    side_coverage = side_audit.get("coverage") or {}
    classified_side_pair = _coverage_pair(
        side_coverage.get("classifiedNonMainQuests")
    )
    summarized_pair = _coverage_pair(
        side_coverage.get("summarizedNarrativeQuests")
    )
    assigned_pair = _coverage_pair(
        side_coverage.get("assignedNarrativeQuests")
    )
    screenplay_pair = _coverage_pair(side_coverage.get("sideScreenplays"))
    side_story_count = side_coverage.get("sideStories")
    if classified_side_pair != (3375, 3375):
        issues.append(
            _full_issue(
                "full-side-classification-coverage",
                "所有 3,375 个非主线任务都必须完成分类。",
            )
        )
    summaries_complete = (
        summarized_pair is not None
        and summarized_pair[0] == summarized_pair[1]
        and summarized_pair[1] > 0
    )
    screenplays_complete = (
        assigned_pair is not None
        and assigned_pair[0] == assigned_pair[1]
        and assigned_pair == summarized_pair
        and isinstance(side_story_count, int)
        and side_story_count > 0
        and screenplay_pair == (side_story_count, side_story_count)
    )
    if not summaries_complete:
        issues.append(
            _full_issue(
                "full-side-summary-coverage",
                "每个叙事支线任务都必须具有引用摘要。",
            )
        )
    if not screenplays_complete:
        issues.append(
            _full_issue(
                "full-side-screenplay-coverage",
                "每个叙事支线任务都必须分配到完整电影剧本。",
            )
        )

    disposition_pair = _coverage_pair(
        frontend_contract.get("sourceDispositionCoverage")
    )
    if (
        disposition_pair is None
        or disposition_pair[0] != disposition_pair[1]
        or disposition_pair[1] <= 0
    ):
        issues.append(
            _full_issue(
                "full-source-disposition-coverage",
                "每条公开来源都必须具有明确去向。",
            )
        )

    default_match_pair = _coverage_pair(
        frontend_contract.get("defaultMatchEvidenceCoverage")
    )
    match_counts = side_audit.get("matchLevelCounts") or {}
    expected_default_matches = int(match_counts.get("confirmed") or 0) + int(
        match_counts.get("high") or 0
    )
    if (
        default_match_pair is None
        or default_match_pair[0] != default_match_pair[1]
        or default_match_pair[1] != expected_default_matches
    ):
        issues.append(
            _full_issue(
                "full-default-match-evidence",
                "每个默认补充建议都必须具有结构证据与放置说明。",
            )
        )

    if (
        frontend_contract.get("mainDocumentDigestsUnchanged") is not True
        or frontend_contract.get("sideTextInjectedIntoMainProvenance") is True
        or side_audit.get("mainDocumentDigestsUnchanged") is False
    ):
        issues.append(
            _full_issue(
                "full-main-document-integrity",
                "支线匹配不得改变主线剧本字节或注入主线来源。",
            )
        )

    for stage, report in (
        ("main", main_audit),
        ("side", side_audit),
        ("cutscene", cutscene_audit),
        ("frontend", frontend_contract),
    ):
        _extend_stage_issues(issues, stage, report)

    coverage = {
        "quests": f"{classified_count} / 4006",
        "prologueChapters": (
            f"{prologue_pair[0]} / {prologue_pair[1]}"
            if prologue_pair
            else "0 / 1"
        ),
        "mainQuests": (
            f"{main_quest_pair[0]} / {main_quest_pair[1]}"
            if main_quest_pair
            else "0 / 631"
        ),
        "mainStorylines": (
            f"{main_story_pair[0]} / {main_story_pair[1]}"
            if main_story_pair
            else "0 / 22"
        ),
        "classifiedNonMainQuests": (
            f"{classified_side_pair[0]} / {classified_side_pair[1]}"
            if classified_side_pair
            else "0 / 3375"
        ),
        "narrativeSideSummaries": (
            "all / all"
            if summaries_complete
            else (
                f"{summarized_pair[0]} / {summarized_pair[1]}"
                if summarized_pair
                else "0 / all"
            )
        ),
        "sideScreenplays": (
            "all / all"
            if screenplays_complete
            else (
                f"{assigned_pair[0]} / {assigned_pair[1]}"
                if assigned_pair
                else "0 / all"
            )
        ),
    }
    error_counts = Counter(
        issue["code"]
        for issue in issues
        if issue.get("severity") == "error"
    )
    warning_counts = Counter(
        issue["code"]
        for issue in issues
        if issue.get("severity") == "warning"
    )
    return {
        "schemaVersion": FULL_SCHEMA_VERSION,
        "generatedAtUtc": datetime.now(timezone.utc).isoformat(),
        "sourceDigest": str(source.get("sourceDigest") or ""),
        "coverage": coverage,
        "categoryCounts": dict(side_audit.get("categoryCounts") or {}),
        "matchLevelCounts": dict(match_counts),
        "cutsceneCoverage": dict(cutscene_audit.get("coverage") or {}),
        "errorCounts": dict(sorted(error_counts.items())),
        "warningCounts": dict(sorted(warning_counts.items())),
        "issues": issues,
        "candidateContentPassed": not error_counts,
        "publishable": False,
    }


def _issue(code: str, message: str, **context: Any) -> AuditIssue:
    return {
        "code": code,
        "severity": "error",
        "messageZh": message,
        **{key: value for key, value in context.items() if value is not None},
    }


def _flatten_evidence(
    evidence_by_quest: dict[int, list[dict[str, Any]]],
) -> tuple[set[int], dict[str, dict[str, Any]], list[AuditIssue]]:
    quests = set(evidence_by_quest)
    evidence: dict[str, dict[str, Any]] = {}
    issues = []
    for quest_id, items in evidence_by_quest.items():
        for item in items:
            evidence_id = item.get("evidenceId")
            if (
                not isinstance(evidence_id, str)
                or evidence_id in evidence
                or item.get("questId") != quest_id
            ):
                issues.append(
                    _issue(
                        "INVALID_EVIDENCE_REFERENCE",
                        "证据 ID 重复、缺失或任务归属错误。",
                        questId=quest_id,
                        evidenceId=evidence_id,
                    )
                )
                continue
            evidence[evidence_id] = item
    return quests, evidence, issues


def _validate_character(
    character: dict[str, Any],
    valid_evidence: dict[str, dict[str, Any]],
    block_id: str,
    declared_quests: set[int],
) -> list[AuditIssue]:
    status = character.get("status")
    name = character.get("displayName")
    confidence = character.get("confidence")
    evidence_ids = character.get("evidenceIds") or []
    rationale = str(character.get("rationaleZh") or "").strip()
    evidence_set = set(evidence_ids)
    valid = (
        bool(character.get("characterId"))
        and bool(rationale)
        and evidence_set.issubset(valid_evidence)
        and all(
            valid_evidence[evidence_id].get("kind") == "dialogue"
            and valid_evidence[evidence_id].get("questId") in declared_quests
            for evidence_id in evidence_set
        )
    )
    if status == "known":
        valid = (
            valid
            and name not in {"", "未知角色"}
            and confidence == 1
            and bool(evidence_ids)
        )
    elif status == "inferred":
        valid = (
            valid
            and isinstance(name, str)
            and "（推断）" in name
            and isinstance(confidence, (int, float))
            and 0.60 <= confidence <= 1
            and bool(evidence_ids)
        )
    elif status == "unknown":
        valid = (
            valid
            and name == "未知角色"
            and confidence == 0
            and bool(evidence_ids)
        )
    else:
        valid = False
    return (
        []
        if valid
        else [
            _issue(
                "INVALID_CHARACTER_ATTRIBUTION",
                "角色归属不符合 known/inferred/unknown 规则。",
                blockId=block_id,
            )
        ]
    )


def _aligned_text(
    block_text: str,
    evidence_ids: Iterable[str],
    valid_evidence: dict[str, dict[str, Any]],
) -> bool:
    return any(
        block_text.strip()
        == str(valid_evidence[evidence_id].get("normalizedChinese") or "").strip()
        for evidence_id in evidence_ids
        if evidence_id in valid_evidence
    )


def _validate_synopsis(
    document: dict[str, Any],
    evidence_index: dict[str, dict[str, Any]],
    declared_quests: set[int],
) -> list[AuditIssue]:
    synopsis = str(document.get("synopsisZh") or "").strip()
    provenance = document.get("synopsisProvenance")
    valid = bool(synopsis) and isinstance(provenance, list) and bool(provenance)
    sentences = [
        sentence.strip()
        for sentence in re.split(r"(?<=[。！？])\s*", synopsis)
        if sentence.strip()
    ]
    valid = valid and all(re.search(r"\[Q\d+\]", sentence) for sentence in sentences)
    if isinstance(provenance, list):
        valid = valid and len(sentences) == len(provenance)
        for index, fact in enumerate(provenance):
            if not isinstance(fact, dict):
                valid = False
                continue
            text = str(fact.get("textZh") or "").strip()
            evidence_ids = fact.get("evidenceIds") or []
            quest_ids = fact.get("questIds") or []
            items = [
                evidence_index[evidence_id]
                for evidence_id in evidence_ids
                if evidence_id in evidence_index
            ]
            expected_quests = {item["questId"] for item in items}
            if (
                not text
                or text not in synopsis
                or len(items) != len(evidence_ids)
                or set(quest_ids) != expected_quests
                or not expected_quests
                or not expected_quests.issubset(declared_quests)
                or any(f"[Q{quest_id}]" not in synopsis for quest_id in quest_ids)
            ):
                valid = False
            citations = " ".join(
                f"[Q{quest_id}]" for quest_id in sorted(set(quest_ids))
            )
            if index >= len(sentences):
                valid = False
                continue
            sentence = sentences[index]
            punctuation = sentence[-1:] if sentence[-1:] in "。！？" else ""
            sentence_body = (
                sentence[:-1].strip() if punctuation else sentence.strip()
            )
            if (
                not punctuation
                or sentence_body
                != f"{text.rstrip('。！？')} {citations}".strip()
            ):
                valid = False
    if valid:
        return []
    return [
        _issue(
            "INVALID_SYNOPSIS_PROVENANCE",
            "梗概的每个事实句必须有精确任务引用和证据归属。",
        )
    ]


def validate_storyline(
    document: dict[str, Any],
    evidence_by_quest: dict[int, list[dict[str, Any]]],
    *,
    expected_storyline: dict[str, Any] | None = None,
) -> ValidationResult:
    """Validate the complete frontend StorylineDocument contract."""
    issues: list[AuditIssue] = []
    quest_ids, evidence_index, evidence_issues = _flatten_evidence(
        evidence_by_quest
    )
    issues.extend(evidence_issues)
    if document.get("schemaVersion") != SCHEMA_VERSION:
        issues.append(
            _issue("INVALID_SCHEMA_VERSION", "故事线 schemaVersion 不受支持。")
        )

    definition = document.get("storyline") or {}
    group_ids = definition.get("groupIds") or []
    derived_id = "+".join(str(value) for value in sorted(set(group_ids)))
    derived_slug = derived_id.replace("+", "-")
    definition_valid = (
        definition.get("storylineId") == derived_id
        and definition.get("slug") == derived_slug
        and isinstance(definition.get("displayTitle"), str)
        and bool(definition.get("displayTitle"))
        and definition.get("questIds") == document.get("questIds")
        and definition.get("orderBasis") in {"dependency", "mixed", "numeric"}
        and isinstance(definition.get("orderNotes"), list)
    )
    if expected_storyline is not None:
        definition_valid = definition_valid and all(
            definition.get(key) == expected_storyline.get(key)
            for key in (
                "storylineId",
                "groupIds",
                "slug",
                "questIds",
                "orderBasis",
                "orderNotes",
            )
        )
    if not definition_valid:
        issues.append(
            _issue(
                "INVALID_STORYLINE_DEFINITION",
                "故事线定义、组合、slug 或任务成员不一致。",
                storylineId=definition.get("storylineId"),
            )
        )

    declared_list = document.get("questIds") or []
    declared_quests = set(declared_list)
    if (
        len(declared_list) != len(declared_quests)
        or declared_quests != quest_ids
    ):
        issues.append(
            _issue(
                "INVALID_QUEST_REFERENCE",
                "故事线任务集合与证据任务集合不一致。",
            )
        )
    issues.extend(_validate_synopsis(document, evidence_index, declared_quests))

    scenes = document.get("scenes") or []
    scene_ids = [scene.get("sceneId") for scene in scenes]
    if (
        any(not scene_id for scene_id in scene_ids)
        or len(scene_ids) != len(set(scene_ids))
    ):
        issues.append(
            _issue("DUPLICATE_SCENE_ID", "场景 ID 缺失或重复。")
        )
    covered_quests: set[int] = set()
    blocks: dict[str, dict[str, Any]] = {}
    adaptation_counts: Counter[str] = Counter()
    character_counts = {"known": 0, "inferred": 0, "unknown": 0}
    for scene in scenes:
        scene_quests = scene.get("questIds") or []
        scene_valid = (
            scene.get("storylineId") == definition.get("storylineId")
            and bool(scene_quests)
            and len(scene_quests) == len(set(scene_quests))
            and set(scene_quests).issubset(declared_quests)
            and isinstance(scene.get("sequence"), int)
            and bool(scene.get("headingZh"))
            and bool(scene.get("blocks"))
        )
        if not scene_valid:
            issues.append(
                _issue(
                    "INVALID_SCENE_MEMBERSHIP",
                    "场景归属、任务成员、顺序、标题或内容无效。",
                    storylineId=definition.get("storylineId"),
                    sceneId=scene.get("sceneId"),
                )
            )
        covered_quests.update(
            quest_id for quest_id in scene_quests if quest_id in declared_quests
        )
        for block in scene.get("blocks") or []:
            block_id = str(block.get("blockId") or "")
            if not block_id or block_id in blocks:
                issues.append(
                    _issue(
                        "INVALID_BLOCK_REFERENCE",
                        "剧本块 ID 缺失或重复。",
                        blockId=block_id or None,
                    )
                )
                continue
            blocks[block_id] = block
            provenance = block.get("provenance") or {}
            mode = provenance.get("mode")
            cited_quests = provenance.get("questIds") or []
            cited_evidence = provenance.get("evidenceIds") or []
            evidence_items = [
                evidence_index[evidence_id]
                for evidence_id in cited_evidence
                if evidence_id in evidence_index
            ]
            exact_quests = {item["questId"] for item in evidence_items}
            membership_valid = (
                len(evidence_items) == len(cited_evidence)
                and set(cited_quests) == exact_quests
                and set(cited_quests).issubset(set(scene_quests))
            )
            if not membership_valid:
                issues.append(
                    _issue(
                        "INVALID_EVIDENCE_MEMBERSHIP",
                        "剧本块的任务引用必须精确等于证据归属并属于当前场景。",
                        blockId=block_id,
                    )
                )
            if mode == "adapted":
                adaptation = provenance.get("adaptation") or {}
                if (
                    not cited_quests
                    or not adaptation.get("kinds")
                    or not str(adaptation.get("noteZh") or "").strip()
                ):
                    issues.append(
                        _issue(
                            "UNMARKED_ADAPTATION",
                            "改编块必须声明任务、改编类型和中文说明。",
                            blockId=block_id,
                        )
                    )
                adaptation_counts.update(adaptation.get("kinds") or [])
            else:
                if not cited_evidence:
                    issues.append(
                        _issue(
                            "UNCITED_BLOCK",
                            "非改编的实质内容必须引用证据。",
                            blockId=block_id,
                        )
                    )
                elif mode not in {"verbatim", "normalized"} or not _aligned_text(
                    str(block.get("textZh") or ""),
                    cited_evidence,
                    evidence_index,
                ):
                    issues.append(
                        _issue(
                            "UNMARKED_ADAPTATION",
                            "文本无法与所引证据对齐，必须标记为改编。",
                            blockId=block_id,
                        )
                    )
                if provenance.get("adaptation"):
                    issues.append(
                        _issue(
                            "UNMARKED_ADAPTATION",
                            "非改编块不得携带改编元数据。",
                            blockId=block_id,
                        )
                    )
            if block.get("type") == "dialogue" and block.get("character") is None:
                issues.append(
                    _issue(
                        "MISSING_DIALOGUE_CHARACTER",
                        "对白块必须包含角色对象。",
                        blockId=block_id,
                    )
                )
            elif block.get("character") is not None:
                issues.extend(
                    _validate_character(
                        block["character"],
                        evidence_index,
                        block_id,
                        declared_quests,
                    )
                )
                status = block["character"].get("status")
                if status in character_counts:
                    character_counts[status] += 1

    for quest_id in sorted(declared_quests - covered_quests):
        issues.append(
            _issue(
                "QUEST_WITHOUT_SCENE",
                "任务没有任何场景覆盖。",
                questId=quest_id,
            )
        )

    appendix = {
        entry.get("appendixEntryId"): entry
        for entry in document.get("appendix") or []
        if entry.get("appendixEntryId")
    }
    dispositions_by_evidence: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for disposition in document.get("dispositions") or []:
        evidence_id = disposition.get("evidenceId")
        if evidence_id not in evidence_index:
            issues.append(
                _issue(
                    "INVALID_EVIDENCE_REFERENCE",
                    "处置记录引用了无效证据。",
                    evidenceId=evidence_id,
                )
            )
            continue
        dispositions_by_evidence[evidence_id].append(disposition)
        if disposition.get("questId") != evidence_index[evidence_id]["questId"]:
            issues.append(
                _issue(
                    "INVALID_EVIDENCE_MEMBERSHIP",
                    "处置任务与证据任务不一致。",
                    evidenceId=evidence_id,
                )
            )
        if disposition.get("destination") == "screenplay":
            block_ids = disposition.get("blockIds") or []
            if (
                not block_ids
                or any(block_id not in blocks for block_id in block_ids)
                or any(
                    evidence_id
                    not in blocks[block_id]["provenance"].get("evidenceIds", [])
                    for block_id in block_ids
                )
            ):
                issues.append(
                    _issue(
                        "INVALID_BLOCK_REFERENCE",
                        "剧本处置必须指向实际引用该证据的剧本块。",
                        evidenceId=evidence_id,
                    )
                )
        elif disposition.get("destination") == "appendix":
            entry = appendix.get(disposition.get("appendixEntryId"))
            if (
                entry is None
                or evidence_id not in entry.get("evidenceIds", [])
                or evidence_index[evidence_id]["questId"]
                not in entry.get("questIds", [])
                or not disposition.get("appendixReason")
                or not str(disposition.get("noteZh") or "").strip()
            ):
                issues.append(
                    _issue(
                        "INVALID_APPENDIX_DISPOSITION",
                        "附录处置必须与有效条目、任务、原因和说明一致。",
                        evidenceId=evidence_id,
                    )
                )
        else:
            issues.append(
                _issue(
                    "INVALID_DISPOSITION",
                    "证据处置目标无效。",
                    evidenceId=evidence_id,
                )
            )

    for evidence_id in evidence_index:
        count = len(dispositions_by_evidence[evidence_id])
        if count == 0:
            issues.append(
                _issue(
                    "OMITTED_EVIDENCE",
                    "证据没有剧本或附录处置。",
                    evidenceId=evidence_id,
                )
            )
        elif count > 1:
            issues.append(
                _issue(
                    "DUPLICATE_DISPOSITION",
                    "证据只能有一条处置记录。",
                    evidenceId=evidence_id,
                )
            )

    disposed = {
        evidence_id
        for evidence_id, values in dispositions_by_evidence.items()
        if len(values) == 1
    }
    screenplay_count = sum(
        values[0].get("destination") == "screenplay"
        for evidence_id, values in dispositions_by_evidence.items()
        if evidence_id in disposed
    )
    appendix_count = sum(
        values[0].get("destination") == "appendix"
        for evidence_id, values in dispositions_by_evidence.items()
        if evidence_id in disposed
    )
    expected_metrics = {
        "questCount": len(declared_quests),
        "sceneCoveredQuestCount": len(covered_quests),
        "totalEvidenceItems": len(evidence_index),
        "disposedEvidenceItems": len(disposed),
        "adaptationCounts": dict(sorted(adaptation_counts.items())),
        "characterCounts": character_counts,
    }
    if document.get("metrics") != expected_metrics:
        issues.append(
            _issue("INVALID_METRICS", "故事线指标与实际内容不一致。")
        )

    passed = not any(issue["severity"] == "error" for issue in issues)
    coverage: CoverageMetrics = {
        "totalMainQuests": len(quest_ids),
        "coveredMainQuests": len(quest_ids & covered_quests),
        "totalStorylines": 1,
        "validStorylines": int(passed),
        "totalEvidenceItems": len(evidence_index),
        "disposedEvidenceItems": len(disposed),
        "screenplayEvidenceItems": screenplay_count,
        "appendixEvidenceItems": appendix_count,
    }
    error_counts = Counter(
        issue["code"] for issue in issues if issue["severity"] == "error"
    )
    warning_counts = Counter(
        issue["code"] for issue in issues if issue["severity"] == "warning"
    )
    return {
        "coverage": coverage,
        "issues": issues,
        "errorCounts": dict(sorted(error_counts.items())),
        "warningCounts": dict(sorted(warning_counts.items())),
        "characterAttributions": character_counts,
        "adaptations": dict(sorted(adaptation_counts.items())),
        "candidateContentPassed": passed,
        "publishable": False,
    }


def build_candidate_audit(
    *,
    storyline_results: list[dict[str, Any]],
    source_digest: str,
    candidate_digest: str,
    model: str,
    pilot_actual: int,
    expected_main_quests: int = 631,
    expected_storylines: int = 22,
    expected_pilot_quests: int = 16,
    expected_evidence_items: int | None = None,
) -> dict[str, Any]:
    coverage_keys = (
        "totalMainQuests",
        "coveredMainQuests",
        "totalStorylines",
        "validStorylines",
        "totalEvidenceItems",
        "disposedEvidenceItems",
        "screenplayEvidenceItems",
        "appendixEvidenceItems",
    )
    coverage = {
        key: sum(result["coverage"].get(key, 0) for result in storyline_results)
        for key in coverage_keys
    }
    evidence_expected = (
        coverage["totalEvidenceItems"]
        if expected_evidence_items is None
        else expected_evidence_items
    )
    issues = [
        issue for result in storyline_results for issue in result.get("issues", [])
    ]
    character_attributions = {
        status: sum(
            result.get("characterAttributions", {}).get(status, 0)
            for result in storyline_results
        )
        for status in ("known", "inferred", "unknown")
    }
    adaptations = dict(
        sorted(
            sum(
                (
                    Counter(result.get("adaptations", {}))
                    for result in storyline_results
                ),
                Counter(),
            ).items()
        )
    )
    storyline_summaries = [
        {
            "storylineId": result.get("storylineId", ""),
            "questCoverage": (
                f"{result['coverage']['coveredMainQuests']} / "
                f"{result['coverage']['totalMainQuests']}"
            ),
            "evidenceCoverage": (
                f"{result['coverage']['disposedEvidenceItems']} / "
                f"{result['coverage']['totalEvidenceItems']}"
            ),
            "errors": sum(result.get("errorCounts", {}).values()),
        }
        for result in storyline_results
    ]
    passed = (
        all(result.get("candidateContentPassed") for result in storyline_results)
        and coverage["totalMainQuests"] == expected_main_quests
        and coverage["coveredMainQuests"] == expected_main_quests
        and coverage["totalStorylines"] == expected_storylines
        and coverage["validStorylines"] == expected_storylines
        and coverage["totalEvidenceItems"] == evidence_expected
        and coverage["disposedEvidenceItems"] == evidence_expected
        and pilot_actual == expected_pilot_quests
    )
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generatedAtUtc": datetime.now(timezone.utc).isoformat(),
        "sourceDigest": source_digest,
        "candidateArtifactDigest": candidate_digest,
        "model": model,
        "pilot": {
            "storylineId": "4+19",
            "expectedQuestCount": expected_pilot_quests,
            "actualQuestCount": pilot_actual,
            "passed": pilot_actual == expected_pilot_quests,
        },
        "coverage": coverage,
        "errorCounts": dict(
            sorted(
                Counter(
                    issue["code"]
                    for issue in issues
                    if issue["severity"] == "error"
                ).items()
            )
        ),
        "warningCounts": dict(
            sorted(
                Counter(
                    issue["code"]
                    for issue in issues
                    if issue["severity"] == "warning"
                ).items()
            )
        ),
        "issues": issues,
        "candidateContentPassed": passed,
        "publishable": False,
        "characterAttributions": character_attributions,
        "adaptations": adaptations,
        "storylines": storyline_summaries,
    }


def validate_release_attestation(
    attestation: dict[str, Any],
    *,
    candidate_digest: str,
    audit_digest: str,
    build_digest: str,
    expected_schema_version: int = SCHEMA_VERSION,
) -> list[str]:
    errors = []
    if attestation.get("schemaVersion") != expected_schema_version:
        errors.append("schemaVersion mismatch")
    expected = {
        "candidateArtifactDigest": candidate_digest,
        "auditReportDigest": audit_digest,
        "productionBuildDigest": build_digest,
    }
    for key, value in expected.items():
        if attestation.get(key) != value:
            errors.append(f"{key} mismatch")
    checks = attestation.get("checks") or {}
    for key in (
        "candidateContentGate",
        "unitTests",
        "componentTests",
        "endToEndTests",
        "productionBuild",
        "secretScan",
    ):
        if checks.get(key) is not True:
            errors.append(f"{key} not passed")
    if attestation.get("publishable") is not True:
        errors.append("publishable must be true")
    return errors
