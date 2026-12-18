"""Prompt construction and response validation for cinematic main assembly."""

from __future__ import annotations

import json
from typing import Any

from tools.story_generation.chronology import (
    KNOWN_CONTINUITY_REASONS,
    STRONG_CONTINUITY_REASONS,
    WEAK_CONTINUITY_REASONS,
)
from tools.story_generation.narrative_filter import (
    contains_gameplay_instruction,
)

MAIN_PROMPT_VERSION = "main-cinematic-v4"
MAIN_POLICY_VERSION = "cinematic-policy-v4"
TRANSITION_STATUSES = {"continuous", "inferred", "discontinuous"}
BLOCK_TYPES = {
    "action",
    "dialogue",
    "discontinuity",
    "fact",
    "result",
    "visual",
}
BLOCK_MODES = {"verbatim", "normalized", "adapted"}


def build_main_prompt(
    storyline: dict[str, Any],
    quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    source: dict[str, Any],
) -> str:
    """Build a constrained evidence-bound screenplay prompt."""
    payload = {
        "promptVersion": MAIN_PROMPT_VERSION,
        "policyVersion": MAIN_POLICY_VERSION,
        "sourceDigest": source.get("sourceDigest"),
        "storyline": storyline,
        "quests": quests,
        "cutscenes": cutscenes,
        "evidence": list((source.get("evidenceIndex") or {}).values()),
        "narrativeEvidenceIds": source.get("narrativeEvidenceIds") or [],
        "cutsceneDialogueOrder": source.get("cutsceneDialogueOrder") or {},
        "acceptedTransitionReasons": {
            "strong": sorted(STRONG_CONTINUITY_REASONS),
            "weak": sorted(WEAK_CONTINUITY_REASONS),
            "other": sorted(
                KNOWN_CONTINUITY_REASONS
                - STRONG_CONTINUITY_REASONS
                - WEAK_CONTINUITY_REASONS
            ),
        },
        "outputSchema": {
            "titleZh": "string",
            "synopsisFacts": [
                {"textZh": "string", "evidenceIds": ["evidence-id"]}
            ],
            "scenes": [
                {
                    "sceneId": "scene-<storyline>-<ordinal>",
                    "headingZh": "内景/外景 · 地点 · 时间",
                    "evidenceIds": ["evidence-id"],
                    "transition": {
                        "status": "continuous|inferred|discontinuous",
                        "textZh": "string",
                        "evidenceIds": ["evidence-id"],
                        "reasons": sorted(KNOWN_CONTINUITY_REASONS),
                    },
                    "shots": [
                        {
                            "shotId": "shot-<storyline>-<ordinal>",
                            "evidenceIds": ["evidence-id"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action|dialogue|discontinuity",
                                    "textZh": "string",
                                    "speakerZh": "string|null",
                                    "mode": "verbatim|normalized|adapted",
                                    "evidenceIds": ["evidence-id"],
                                    "adaptation": {
                                        "kinds": ["compression|connective-prose"],
                                        "noteZh": "string",
                                    },
                                }
                            ],
                        }
                    ],
                }
            ],
            "metadataAudit": {
                "sourceDigest": source.get("sourceDigest"),
                "promptVersion": MAIN_PROMPT_VERSION,
                "policyVersion": MAIN_POLICY_VERSION,
            },
        },
    }
    return (
        "你是电影剧本编剧。直接撰写电影剧本，不要返回证据台账或游戏流程。\n"
        "可以使用克制的连接性叙述，把同一事件的任务目标、摘要、对白和过场"
        "合成为可拍摄动作；每个事实块仍须引用输入证据。\n"
        "不得新增证据无法支持的事件，不得写游戏操作。\n"
        "不得改写或重排过场对白；普通任务对白的压缩、合并或重排必须记录改编。\n"
        "角色显示名只能使用国服目录；推测角色必须有至少两类独立信号且置信度"
        "不低于 0.75。\n"
        "每场至少包含一个动作块。第二场起必须提供 transition；来源不能解释"
        "转场时使用 discontinuous，并写出【剧情断点：……】块。\n"
        "每个 transition 必须提供非空 reasons；continuous 至少包含一个强时序"
        "理由。强理由仅限："
        + "、".join(sorted(STRONG_CONTINUITY_REASONS))
        + "。弱理由仅限："
        + "、".join(sorted(WEAK_CONTINUITY_REASONS))
        + "；弱理由不能单独支持 continuous。\n"
        "每条叙事证据必须有处置位置，所有 ID 必须来自输入。\n\n"
        + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    )


def _ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def _assembly_scene_evidence_ids(scene: Any) -> set[str]:
    if not isinstance(scene, dict):
        return set()
    evidence_ids = set(_ids(scene.get("evidenceIds")))
    for shot in scene.get("shots") or []:
        if isinstance(shot, dict):
            evidence_ids.update(_ids(shot.get("evidenceIds")))
    return evidence_ids


def validate_main_assembly(
    value: Any,
    source: dict[str, Any],
) -> list[str]:
    """Validate an assembly response against exact source evidence."""
    errors: list[str] = []
    if not isinstance(value, dict):
        return ["assembly must be an object"]
    if not isinstance(value.get("titleZh"), str) or not value["titleZh"].strip():
        errors.append("titleZh must be non-empty")

    evidence_index = source.get("evidenceIndex") or {}
    known_ids = set(evidence_index)
    required_ids = set(source.get("narrativeEvidenceIds") or [])
    used_ids: list[str] = []
    shot_evidence_order: list[str] = []

    synopsis_facts = value.get("synopsisFacts")
    if not isinstance(synopsis_facts, list) or not synopsis_facts:
        errors.append("synopsisFacts must not be empty")
        synopsis_facts = []
    for index, fact in enumerate(synopsis_facts, 1):
        if not isinstance(fact, dict):
            errors.append(f"synopsis fact {index} must be an object")
            continue
        evidence_ids = _ids(fact.get("evidenceIds"))
        if not evidence_ids:
            errors.append(f"synopsis fact {index} must have citations")
        used_ids.extend(evidence_ids)

    scene_ids: set[str] = set()
    shot_ids: set[str] = set()
    scenes = value.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        errors.append("scenes must not be empty")
        scenes = []
    scene_evidence_ids = [
        _assembly_scene_evidence_ids(scene) for scene in scenes
    ]
    for scene_index, scene in enumerate(scenes, 1):
        if not isinstance(scene, dict):
            errors.append(f"scene {scene_index} must be an object")
            continue
        scene_id = scene.get("sceneId")
        if not isinstance(scene_id, str) or not scene_id:
            errors.append(f"scene {scene_index} has invalid sceneId")
        elif scene_id in scene_ids:
            errors.append(f"duplicate sceneId {scene_id}")
        else:
            scene_ids.add(scene_id)
        scene_evidence = _ids(scene.get("evidenceIds"))
        if not scene_evidence:
            errors.append(f"scene {scene_index} must cite evidence")
        used_ids.extend(scene_evidence)
        transition = scene.get("transition")
        if scene_index == 1:
            if transition is not None and not isinstance(transition, dict):
                errors.append("scene 1 transition must be an object when present")
        elif not isinstance(transition, dict):
            errors.append(f"scene {scene_index} transition is required")
        if isinstance(transition, dict):
            status = transition.get("status")
            if status not in TRANSITION_STATUSES:
                errors.append(f"scene {scene_index} transition status is invalid")
            transition_text = transition.get("textZh")
            if (
                not isinstance(transition_text, str)
                or not transition_text.strip()
            ):
                errors.append(
                    f"scene {scene_index} transition textZh must be non-empty"
                )
            raw_reasons = transition.get("reasons")
            transition_reasons = _ids(raw_reasons)
            if not isinstance(raw_reasons, list) or not transition_reasons:
                errors.append(
                    f"scene {scene_index} transition reasons "
                    "must be a non-empty list"
                )
            unknown_reasons = [
                reason
                for reason in (
                    raw_reasons
                    if isinstance(raw_reasons, list)
                    else []
                )
                if (
                    not isinstance(reason, str)
                    or not reason
                    or reason not in KNOWN_CONTINUITY_REASONS
                )
            ]
            if unknown_reasons:
                errors.append(
                    f"scene {scene_index} transition reasons contain "
                    "unknown values: "
                    + ", ".join(repr(reason) for reason in unknown_reasons)
                )
            if (
                status == "continuous"
                and not (
                    set(transition_reasons)
                    & STRONG_CONTINUITY_REASONS
                )
            ):
                errors.append(
                    f"scene {scene_index} continuous transition requires "
                    "a strong continuity reason"
                )
            transition_evidence = _ids(transition.get("evidenceIds"))
            used_ids.extend(transition_evidence)
            if status in TRANSITION_STATUSES and not transition_evidence:
                errors.append(
                    f"scene {scene_index} {status} transition requires evidence"
                )
            if scene_index > 1 and transition_evidence:
                previous_scene_evidence = scene_evidence_ids[scene_index - 2]
                current_scene_evidence = scene_evidence_ids[scene_index - 1]
                transition_evidence_set = set(transition_evidence)
                if not transition_evidence_set.issubset(
                    previous_scene_evidence | current_scene_evidence
                ):
                    errors.append(
                        f"scene {scene_index} transition evidence must belong "
                        "to the adjacent scenes"
                    )
                if not (
                    transition_evidence_set & previous_scene_evidence
                ):
                    errors.append(
                        f"scene {scene_index} transition must cite the "
                        "previous adjacent scene"
                    )
                if not transition_evidence_set & current_scene_evidence:
                    errors.append(
                        f"scene {scene_index} transition must cite the "
                        "current adjacent scene"
                    )

        shots = scene.get("shots")
        if not isinstance(shots, list) or not shots:
            errors.append(f"scene {scene_index} must contain shots")
            shots = []
        scene_has_action = False
        scene_has_discontinuity = False
        for shot_index, shot in enumerate(shots, 1):
            if not isinstance(shot, dict):
                errors.append(
                    f"scene {scene_index} shot {shot_index} must be an object"
                )
                continue
            shot_id = shot.get("shotId")
            if not isinstance(shot_id, str) or not shot_id:
                errors.append(
                    f"scene {scene_index} shot {shot_index} has invalid shotId"
                )
            elif shot_id in shot_ids:
                errors.append(f"duplicate shotId {shot_id}")
            else:
                shot_ids.add(shot_id)
            shot_evidence = _ids(shot.get("evidenceIds"))
            if not shot_evidence:
                errors.append(f"shot {shot_id} must cite evidence")
            used_ids.extend(shot_evidence)
            shot_evidence_order.extend(shot_evidence)
            shot_evidence_set = set(shot_evidence)

            adaptation = shot.get("adaptation")
            if adaptation is not None and (
                not isinstance(adaptation, dict)
                or not _ids(adaptation.get("kinds"))
                or not isinstance(adaptation.get("noteZh"), str)
                or not adaptation["noteZh"].strip()
            ):
                errors.append(f"shot {shot_id} adaptation is incomplete")

            proposals = shot.get("characterProposals", [])
            if not isinstance(proposals, list):
                errors.append(f"shot {shot_id} characterProposals must be a list")
                proposals = []
            for proposal_index, proposal in enumerate(proposals, 1):
                path = f"shot {shot_id} character proposal {proposal_index}"
                if not isinstance(proposal, dict):
                    errors.append(f"{path} must be an object")
                    continue
                if proposal.get("displayName") == "阿曼":
                    errors.append(f"{path} uses forbidden old CN name 阿曼")
                status = proposal.get("status")
                confidence = proposal.get("confidence")
                proposal_evidence = _ids(proposal.get("evidenceIds"))
                signal_kinds = set(_ids(proposal.get("signalKinds")))
                used_ids.extend(proposal_evidence)
                if not set(proposal_evidence).issubset(set(shot_evidence)):
                    errors.append(f"{path} evidence must belong to the shot")
                if status == "inferred":
                    if not isinstance(confidence, (int, float)) or confidence < 0.75:
                        errors.append(f"{path} inferred confidence must be >= 0.75")
                    if len(signal_kinds) < 2 or len(set(proposal_evidence)) < 2:
                        errors.append(f"{path} requires two independent signals")

            blocks = shot.get("blocks")
            if not isinstance(blocks, list) or not blocks:
                errors.append(f"shot {shot_id} blocks must not be empty")
                blocks = []
            for block_index, block in enumerate(blocks, 1):
                path = f"shot {shot_id} block {block_index}"
                if not isinstance(block, dict):
                    errors.append(f"{path} must be an object")
                    continue
                block_type = block.get("type")
                if block_type not in BLOCK_TYPES:
                    errors.append(f"{path} type is invalid")
                scene_has_action = scene_has_action or block_type == "action"
                scene_has_discontinuity = (
                    scene_has_discontinuity
                    or block_type == "discontinuity"
                )
                text = block.get("textZh")
                if not isinstance(text, str) or not text.strip():
                    errors.append(f"{path} textZh must be non-empty")
                elif contains_gameplay_instruction(text):
                    errors.append(f"{path} contains gameplay instruction")
                elif "阿曼" in text:
                    errors.append(f"{path} uses forbidden old CN name 阿曼")
                speaker = block.get("speakerZh")
                if speaker is not None and not isinstance(speaker, str):
                    errors.append(f"{path} speakerZh must be a string or null")
                if speaker == "阿曼":
                    errors.append(f"{path} uses forbidden old CN name 阿曼")
                mode = block.get("mode")
                if mode not in BLOCK_MODES:
                    errors.append(f"{path} mode is invalid")
                block_evidence = _ids(block.get("evidenceIds"))
                used_ids.extend(block_evidence)
                if not block_evidence:
                    errors.append(f"{path} must cite evidence")
                elif not set(block_evidence).issubset(shot_evidence_set):
                    errors.append(f"{path} evidence must belong to the shot")
                block_adaptation = block.get("adaptation")
                if block_adaptation is not None and (
                    not isinstance(block_adaptation, dict)
                    or not _ids(block_adaptation.get("kinds"))
                    or not isinstance(block_adaptation.get("noteZh"), str)
                    or not block_adaptation["noteZh"].strip()
                ):
                    errors.append(f"{path} adaptation is incomplete")
        if not scene_has_action:
            errors.append(f"scene {scene_index} requires an action block")
        if (
            isinstance(transition, dict)
            and transition.get("status") == "discontinuous"
            and not scene_has_discontinuity
        ):
            errors.append(
                f"scene {scene_index} discontinuous transition requires "
                "a discontinuity block"
            )

    invented = sorted(set(used_ids) - known_ids)
    for evidence_id in invented:
        errors.append(f"assembly references invented evidence {evidence_id}")
    missing = sorted(required_ids - set(used_ids))
    if missing:
        errors.append(
            "assembly does not dispose every narrative evidence ID: "
            + ", ".join(missing[:5])
        )

    for cutscene_id, expected_order in (
        source.get("cutsceneDialogueOrder") or {}
    ).items():
        expected = [item for item in expected_order if item in required_ids]
        actual = [
            item
            for item in shot_evidence_order
            if evidence_index.get(item, {}).get("cutsceneId") == cutscene_id
        ]
        if actual != expected:
            errors.append(
                f"cutscene dialogue order mismatch for {cutscene_id}"
            )

    audit = value.get("metadataAudit")
    if not isinstance(audit, dict):
        errors.append("metadataAudit must be an object")
    else:
        expected_audit = {
            "sourceDigest": source.get("sourceDigest"),
            "promptVersion": MAIN_PROMPT_VERSION,
            "policyVersion": MAIN_POLICY_VERSION,
        }
        for key, expected in expected_audit.items():
            if audit.get(key) != expected:
                errors.append(f"metadataAudit.{key} must equal {expected}")
    return errors
