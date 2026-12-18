"""Deterministically instantiate cinematic main screenplay documents."""

from __future__ import annotations

import re
from typing import Any

from tools.story_generation.corpus import clean_text
from tools.story_generation.narrative_filter import classify_evidence


_CHINESE_TEXT_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_SOURCE_FRAGMENT_SPLIT_RE = re.compile(r"[\r\n。！？!?；;，,]+")
_TEXT_MATCH_NOISE_RE = re.compile(r"[\W_]+", re.UNICODE)
_MIN_EXCLUDED_FRAGMENT_CHINESE_CHARACTERS = 4
_CONTENT_ACTOR_PREFIXES = (
    "冒险家",
    "主角",
    "他们",
    "众人",
    "你",
    "她",
    "他",
)
_PLACE_CONTEXT_SUFFIXES = (
    "内部",
    "外部",
    "里面",
    "之中",
    "附近",
    "周围",
)


def index_main_evidence(
    quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Build one source-aware evidence index for quests and cutscenes."""
    result: dict[str, dict[str, Any]] = {}
    for quest in quests:
        quest_id = int(quest["questId"])
        for item in quest.get("evidence") or []:
            evidence_id = str(item["evidenceId"])
            if evidence_id in result:
                raise ValueError(f"duplicate evidence ID: {evidence_id}")
            result[evidence_id] = {
                **item,
                "sourceType": "quest",
                "questId": quest_id,
            }
    for cutscene in cutscenes:
        if cutscene.get("status") != "confirmed":
            raise ValueError(
                f"unconfirmed cutscene cannot enter main screenplay: "
                f"{cutscene.get('cutsceneId')}"
            )
        cutscene_id = str(cutscene["cutsceneId"])
        quest_ids = list(cutscene.get("questIds") or [])
        for entry in cutscene.get("entries") or []:
            evidence_id = str(entry["evidenceId"])
            if evidence_id in result:
                raise ValueError(f"duplicate evidence ID: {evidence_id}")
            result[evidence_id] = {
                **entry,
                "kind": "dialogue",
                "normalizedChinese": clean_text(str(entry.get("textZh") or "")),
                "sourceType": "cutscene",
                "cutsceneId": cutscene_id,
                "questId": quest_ids[0] if quest_ids else None,
            }
    return result


def _block_type(role: str | None) -> str:
    return {
        "dialogue": "dialogue",
        "choice": "choice",
        "visual": "visual",
        "plot-action": "action",
        "plot-result": "result",
        "fact": "fact",
    }.get(role, "fact")


def _final_character(
    proposal: dict[str, Any],
) -> dict[str, Any]:
    return {
        "characterId": str(proposal.get("characterId") or "unknown"),
        "displayName": str(proposal.get("displayName") or "未知角色"),
        "status": str(proposal.get("status") or "unknown"),
        "confidence": float(proposal.get("confidence") or 0.0),
        "evidenceIds": list(proposal.get("evidenceIds") or []),
        "rationaleZh": str(
            proposal.get("rationaleZh") or "装配计划未提供角色依据。"
        ),
    }


def _authored_block(
    *,
    storyline_id: str,
    ordinal: int,
    block_plan: dict[str, Any],
    shot_evidence: set[str],
    evidence_index: dict[str, dict[str, Any]],
    shot_adaptation: dict[str, Any] | None,
) -> dict[str, Any]:
    evidence_ids = list(block_plan.get("evidenceIds") or [])
    if not evidence_ids:
        raise ValueError("authored screenplay block must cite evidence")
    for evidence_id in evidence_ids:
        if evidence_id not in evidence_index:
            raise ValueError(f"unknown authored block evidence: {evidence_id}")
        if evidence_id not in shot_evidence:
            raise ValueError(
                f"authored block evidence is outside shot: {evidence_id}"
            )
    mode = str(block_plan.get("mode") or "adapted")
    provenance: dict[str, Any] = {
        "mode": mode,
        "evidenceIds": evidence_ids,
    }
    if mode == "adapted":
        adaptation = block_plan.get("adaptation")
        if not isinstance(adaptation, dict):
            adaptation = shot_adaptation
        if not isinstance(adaptation, dict):
            adaptation = {
                "kinds": ["screenplay-prose"],
                "noteZh": "将多条来源整理为可拍摄的电影剧本表述。",
            }
        provenance["adaptation"] = {
            "kinds": list(adaptation.get("kinds") or ["screenplay-prose"]),
            "noteZh": str(
                adaptation.get("noteZh")
                or "将多条来源整理为可拍摄的电影剧本表述。"
            ),
        }
    block = {
        "blockId": f"block-{storyline_id}-{ordinal:04d}",
        "type": str(block_plan.get("type") or "action"),
        "textZh": clean_text(str(block_plan.get("textZh") or "")),
        "provenance": provenance,
    }
    speaker = block_plan.get("speakerZh")
    if isinstance(speaker, str) and speaker.strip():
        block["speakerZh"] = speaker.strip()
    return block


def _cited_evidence_ids(value: Any) -> set[str]:
    evidence_ids: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "evidenceIds" and isinstance(item, list):
                evidence_ids.update(
                    str(evidence_id)
                    for evidence_id in item
                    if isinstance(evidence_id, str) and evidence_id
                )
            else:
                evidence_ids.update(_cited_evidence_ids(item))
    elif isinstance(value, list):
        for item in value:
            evidence_ids.update(_cited_evidence_ids(item))
    return evidence_ids


def _normalized_visible_text(value: Any) -> str:
    return _TEXT_MATCH_NOISE_RE.sub("", clean_text(str(value or "")))


def _indexed_source_text(item: dict[str, Any] | None) -> str:
    if item is None:
        return ""
    return str(
        item.get("normalizedChinese")
        or item.get("textZh")
        or ""
    )


def _is_substantive_chinese_fragment(value: str) -> bool:
    return (
        len(_CHINESE_TEXT_RE.findall(value))
        >= _MIN_EXCLUDED_FRAGMENT_CHINESE_CHARACTERS
    )


def _excluded_fragment_variants(value: Any) -> set[str]:
    normalized = _normalized_visible_text(value)
    if not normalized:
        return set()
    candidates = {normalized}
    for prefix in _CONTENT_ACTOR_PREFIXES:
        if normalized.startswith(prefix):
            candidates.add(normalized[len(prefix) :])
            break
    expanded = set(candidates)
    for candidate in candidates:
        for suffix in _PLACE_CONTEXT_SUFFIXES:
            if candidate.endswith(suffix):
                expanded.add(candidate[: -len(suffix)])
        if "的" in candidate:
            tail = candidate.rsplit("的", 1)[-1]
            expanded.add(tail)
            for suffix in _PLACE_CONTEXT_SUFFIXES:
                if tail.endswith(suffix):
                    expanded.add(tail[: -len(suffix)])
    return {
        candidate
        for candidate in expanded
        if _is_substantive_chinese_fragment(candidate)
    }


def _excluded_source_fragments(
    excluded_evidence_ids: set[str],
    evidence_index: dict[str, dict[str, Any]],
) -> tuple[str, ...]:
    fragments: set[str] = set()
    for evidence_id in sorted(excluded_evidence_ids):
        item = evidence_index.get(evidence_id)
        if item is None:
            continue
        source_text = _indexed_source_text(item)
        for value in _SOURCE_FRAGMENT_SPLIT_RE.split(source_text):
            fragments.update(_excluded_fragment_variants(value))
    return tuple(sorted(fragments, key=lambda value: (-len(value), value)))


def _contains_unsupported_excluded_source_text(
    value: Any,
    evidence_ids: list[str],
    excluded_fragments: tuple[str, ...],
    excluded_evidence_ids: set[str],
    evidence_index: dict[str, dict[str, Any]],
) -> bool:
    normalized = _normalized_visible_text(value)
    if not normalized:
        return False
    allowed_source_texts = [
        _normalized_visible_text(
            _indexed_source_text(evidence_index.get(evidence_id))
        )
        for evidence_id in evidence_ids
        if evidence_id not in excluded_evidence_ids
    ]
    for fragment in excluded_fragments:
        if fragment not in normalized:
            continue
        if any(
            fragment in allowed_source_text
            for allowed_source_text in allowed_source_texts
        ):
            continue
        return True
    return False


def build_main_document(
    *,
    storyline: dict[str, Any],
    quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    assembly: dict[str, Any],
    chronology_dispositions: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build one final screenplay without model-authored source facts."""
    evidence_index = index_main_evidence(quests, cutscenes)
    classifications = {
        evidence_id: classify_evidence(item)
        for evidence_id, item in evidence_index.items()
    }
    evidence_to_shots: dict[str, list[str]] = {
        evidence_id: [] for evidence_id in evidence_index
    }
    chronology_dispositions = chronology_dispositions or {}
    excluded_evidence_ids = set(chronology_dispositions)
    excluded_source_fragments = _excluded_source_fragments(
        excluded_evidence_ids,
        evidence_index,
    )
    scenes: list[dict[str, Any]] = []
    block_ordinal = 0
    last_surviving_original_index: int | None = None

    for original_scene_index, scene_plan in enumerate(
        assembly.get("scenes") or []
    ):
        scene_body_plan = {
            key: value
            for key, value in scene_plan.items()
            if key != "transition"
        }
        if _cited_evidence_ids(scene_body_plan) & excluded_evidence_ids:
            continue
        scene_evidence = list(scene_plan.get("evidenceIds") or [])
        heading_zh = str(scene_plan.get("headingZh") or "场景未定")
        if _contains_unsupported_excluded_source_text(
            heading_zh,
            scene_evidence,
            excluded_source_fragments,
            excluded_evidence_ids,
            evidence_index,
        ):
            continue
        transition = scene_plan.get("transition")
        removed_predecessor = (
            bool(scenes)
            and last_surviving_original_index is not None
            and original_scene_index > last_surviving_original_index + 1
        )
        if (
            isinstance(transition, dict)
            and (
                bool(
                    _cited_evidence_ids(transition)
                    & excluded_evidence_ids
                )
                or _contains_unsupported_excluded_source_text(
                    transition.get("textZh"),
                    list(transition.get("evidenceIds") or []),
                    excluded_source_fragments,
                    excluded_evidence_ids,
                    evidence_index,
                )
            )
            and not removed_predecessor
        ):
            continue
        scene_sequence = len(scenes) + 1
        shots: list[dict[str, Any]] = []
        shot_plans = list(scene_plan.get("shots") or [])
        accepted_shot_evidence: list[tuple[str, list[str]]] = []
        for shot_plan in shot_plans:
            shot_id = str(shot_plan["shotId"])
            shot_evidence = list(shot_plan.get("evidenceIds") or [])
            if not shot_evidence and len(shot_plans) == 1:
                shot_evidence = list(scene_evidence)
            if not shot_evidence:
                raise ValueError(
                    "multi-shot assembly shots must cite their own evidence"
                )
            for evidence_id in shot_evidence:
                if evidence_id not in evidence_index:
                    raise ValueError(f"unknown assembly evidence: {evidence_id}")
                if evidence_id in chronology_dispositions:
                    raise ValueError(
                        "chronology-excluded evidence cannot enter a shot: "
                        f"{evidence_id}"
                    )

            adaptation = (
                shot_plan.get("adaptation")
                if isinstance(shot_plan.get("adaptation"), dict)
                else None
            )
            blocks: list[dict[str, Any]] = []
            authored_blocks = list(shot_plan.get("blocks") or [])
            if authored_blocks:
                for block_plan in authored_blocks:
                    block_evidence = list(
                        block_plan.get("evidenceIds") or []
                    )
                    if _contains_unsupported_excluded_source_text(
                        block_plan.get("textZh"),
                        block_evidence,
                        excluded_source_fragments,
                        excluded_evidence_ids,
                        evidence_index,
                    ):
                        continue
                    block_ordinal += 1
                    blocks.append(
                        _authored_block(
                            storyline_id=str(storyline["storylineId"]),
                            ordinal=block_ordinal,
                            block_plan=block_plan,
                            shot_evidence=set(shot_evidence),
                            evidence_index=evidence_index,
                            shot_adaptation=adaptation,
                        )
                    )
            else:
                # Side-story generation still shares this builder and retains
                # its older evidence-selection assembly contract. Main-story
                # assemblies are independently required to provide authored
                # blocks by validate_main_assembly.
                for evidence_id in shot_evidence:
                    classification = classifications[evidence_id]
                    if classification.destination != "narrative":
                        continue
                    item = evidence_index[evidence_id]
                    is_cutscene = item.get("sourceType") == "cutscene"
                    block_text = classification.retained_text_zh
                    if _contains_unsupported_excluded_source_text(
                        block_text,
                        [evidence_id],
                        excluded_source_fragments,
                        excluded_evidence_ids,
                        evidence_index,
                    ):
                        continue
                    block_ordinal += 1
                    blocks.append(
                        {
                            "blockId": (
                                f"block-{storyline['storylineId']}-"
                                f"{block_ordinal:04d}"
                            ),
                            "type": _block_type(
                                classification.narrative_role
                            ),
                            "textZh": block_text,
                            "provenance": {
                                "mode": (
                                    "normalized"
                                    if is_cutscene
                                    else "verbatim"
                                ),
                                "evidenceIds": [evidence_id],
                            },
                        }
                    )
            if not blocks:
                continue

            proposals = list(shot_plan.get("characterProposals") or [])
            characters = [_final_character(proposal) for proposal in proposals]
            if characters:
                assessment = (
                    "unknown"
                    if all(item["status"] == "unknown" for item in characters)
                    else "identified"
                )
            else:
                assessment = "unknown"
                characters = [
                    {
                        "characterId": "unknown",
                        "displayName": "未知角色",
                        "status": "unknown",
                        "confidence": 0.0,
                        "evidenceIds": shot_evidence[:1],
                        "rationaleZh": "来源没有提供足够的角色身份信号。",
                    }
                ]
            quest_evidence_ids = [
                evidence_id
                for evidence_id in shot_evidence
                if evidence_index[evidence_id].get("sourceType") == "quest"
            ]
            cutscene_evidence_ids = [
                evidence_id
                for evidence_id in shot_evidence
                if evidence_index[evidence_id].get("sourceType") == "cutscene"
            ]
            shots.append(
                {
                    "shotId": shot_id,
                    "sequence": len(shots) + 1,
                    "characterAssessment": assessment,
                    "characters": characters,
                    "blocks": blocks,
                    "provenance": {
                        "questEvidenceIds": quest_evidence_ids,
                        "cutsceneEvidenceIds": cutscene_evidence_ids,
                    },
                }
            )
            accepted_shot_evidence.append((shot_id, shot_evidence))

        if not shots or not any(
            block.get("type") == "action"
            for shot in shots
            for block in shot["blocks"]
        ):
            continue

        scene_source_ids = {
            evidence_id
            for shot in shots
            for evidence_id in [
                *shot["provenance"]["questEvidenceIds"],
                *shot["provenance"]["cutsceneEvidenceIds"],
            ]
        }
        scene_quest_ids = sorted(
            {
                int(evidence_index[evidence_id]["questId"])
                for evidence_id in scene_source_ids
                if evidence_index[evidence_id].get("questId") is not None
            }
        )
        scene_cutscene_ids = sorted(
            {
                str(evidence_index[evidence_id]["cutsceneId"])
                for evidence_id in scene_source_ids
                if evidence_index[evidence_id].get("sourceType") == "cutscene"
            }
        )
        scene = {
            "sceneId": str(scene_plan["sceneId"]),
            "sequence": scene_sequence,
            "headingZh": heading_zh,
            "questIds": scene_quest_ids,
            "cutsceneIds": scene_cutscene_ids,
            "shots": shots,
        }
        if removed_predecessor:
            previous_scene = scenes[-1]
            previous_shot = previous_scene["shots"][-1]
            current_shot = shots[0]
            previous_endpoint = [
                *previous_shot["provenance"]["questEvidenceIds"],
                *previous_shot["provenance"]["cutsceneEvidenceIds"],
            ][-1]
            current_endpoint = [
                *current_shot["provenance"]["questEvidenceIds"],
                *current_shot["provenance"]["cutsceneEvidenceIds"],
            ][0]
            transition_evidence = list(
                dict.fromkeys([previous_endpoint, current_endpoint])
            )
            transition_text = (
                "中间场景未通过叙事证据校验并被移除；现有来源无法直接说明"
                "前后两个保留场景之间的完整经过。"
            )
            scene["transition"] = {
                "status": "discontinuous",
                "textZh": transition_text,
                "evidenceIds": transition_evidence,
                "reasons": ["main-group-order"],
            }
            block_ordinal += 1
            current_shot["blocks"].insert(
                0,
                {
                    "blockId": (
                        f"block-{storyline['storylineId']}-"
                        f"{block_ordinal:04d}"
                    ),
                    "type": "discontinuity",
                    "textZh": f"【剧情断点：{transition_text}】",
                    "provenance": {
                        "mode": "adapted",
                        "evidenceIds": [current_endpoint],
                        "adaptation": {
                            "kinds": ["discontinuity-marker"],
                            "noteZh": (
                                "明确标注中间场景因未通过叙事证据校验"
                                "而被过滤。"
                            ),
                        },
                    },
                },
            )
        elif isinstance(transition, dict):
            scene["transition"] = {
                "status": str(transition.get("status") or ""),
                "textZh": clean_text(str(transition.get("textZh") or "")),
                "evidenceIds": list(transition.get("evidenceIds") or []),
                "reasons": list(transition.get("reasons") or []),
            }
        for shot_id, shot_evidence in accepted_shot_evidence:
            for evidence_id in shot_evidence:
                if shot_id not in evidence_to_shots[evidence_id]:
                    evidence_to_shots[evidence_id].append(shot_id)
        scenes.append(scene)
        last_surviving_original_index = original_scene_index

    dispositions: list[dict[str, Any]] = []
    for evidence_id, item in evidence_index.items():
        chronology_disposition = chronology_dispositions.get(evidence_id)
        if chronology_disposition is not None:
            disposition = {
                "evidenceId": evidence_id,
                "destination": str(
                    chronology_disposition.get("destination")
                    or "reference-only"
                ),
                "shotIds": [],
                "reasonZh": str(
                    chronology_disposition.get("reasonZh")
                    or "来源时序未将该证据纳入可见剧本。"
                ),
            }
            chronology_status = chronology_disposition.get(
                "chronologyStatus"
            )
            if chronology_status:
                disposition["chronologyStatus"] = str(chronology_status)
            dispositions.append(disposition)
            continue
        classification = classifications[evidence_id]
        shot_ids = evidence_to_shots[evidence_id]
        if classification.destination == "narrative" and shot_ids:
            destination = "screenplay"
            reason = "叙事证据已进入电影剧本镜头。"
        elif classification.destination == "narrative":
            destination = "reference-only"
            reason = "叙事证据未通过可见剧本校验，保留为参考来源。"
            shot_ids = []
        else:
            destination = classification.destination
            reason = classification.reason_zh
            shot_ids = []
        dispositions.append(
            {
                "evidenceId": evidence_id,
                "destination": destination,
                "shotIds": shot_ids,
                "reasonZh": reason,
            }
        )

    synopsis_facts = [
        fact
        for fact in assembly.get("synopsisFacts") or []
        if not (_cited_evidence_ids(fact) & excluded_evidence_ids)
        and not _contains_unsupported_excluded_source_text(
            fact.get("textZh"),
            list(fact.get("evidenceIds") or []),
            excluded_source_fragments,
            excluded_evidence_ids,
            evidence_index,
        )
    ]
    quest_ids = list(storyline.get("questIds") or [])
    supporting_quest_ids = list(storyline.get("supportingQuestIds") or [])
    cutscene_ids = [str(item["cutsceneId"]) for item in cutscenes]
    shot_count = sum(len(scene["shots"]) for scene in scenes)
    storyline_metadata = {
        "storylineId": str(storyline["storylineId"]),
        "groupIds": list(storyline.get("groupIds") or []),
        "slug": str(storyline.get("slug") or storyline["storylineId"]),
        "displayTitle": str(
            storyline.get("displayTitle")
            or assembly.get("titleZh")
            or storyline["storylineId"]
        ),
    }
    chapter_type = storyline.get("chapterType")
    if isinstance(chapter_type, str) and chapter_type:
        storyline_metadata["chapterType"] = chapter_type
    return {
        "schemaVersion": 2,
        "storyline": storyline_metadata,
        "titleZh": str(
            assembly.get("titleZh")
            or storyline.get("displayTitle")
            or storyline["storylineId"]
        ),
        "synopsisZh": "".join(
            str(fact.get("textZh") or "") for fact in synopsis_facts
        ),
        "synopsisProvenance": [
            {
                "textZh": str(fact.get("textZh") or ""),
                "evidenceIds": list(fact.get("evidenceIds") or []),
            }
            for fact in synopsis_facts
        ],
        "questIds": quest_ids,
        "supportingQuestIds": supporting_quest_ids,
        "cutsceneIds": cutscene_ids,
        "scenes": scenes,
        "dispositions": dispositions,
        "metrics": {
            "questCount": len(quest_ids),
            "supportingQuestCount": len(supporting_quest_ids),
            "cutsceneCount": len(cutscene_ids),
            "sceneCount": len(scenes),
            "shotCount": shot_count,
            "narrativeEvidenceCount": len(evidence_index),
            "disposedEvidenceCount": len(dispositions),
        },
    }
