"""Prompt construction and response validation for cinematic main assembly."""

from __future__ import annotations

import json
from typing import Any


MAIN_PROMPT_VERSION = "main-cinematic-v1"
MAIN_POLICY_VERSION = "cinematic-policy-v1"


def build_main_prompt(
    storyline: dict[str, Any],
    quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    source: dict[str, Any],
) -> str:
    """Build a constrained assembly-only prompt."""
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
        "outputSchema": {
            "titleZh": "string",
            "synopsisFacts": [
                {"textZh": "string", "evidenceIds": ["evidence-id"]}
            ],
            "scenes": [
                {
                    "sceneId": "scene-<storyline>-<ordinal>",
                    "headingZh": "string",
                    "evidenceIds": ["evidence-id"],
                    "shots": [
                        {
                            "shotId": "shot-<storyline>-<ordinal>",
                            "evidenceIds": ["evidence-id"],
                            "characterProposals": [],
                            "adaptation": {
                                "kinds": ["compression"],
                                "noteZh": "string",
                            },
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
        "你是电影剧本装配编辑。只返回场景与镜头装配计划，不直接撰写最终剧本。\n"
        "不得新增未引用事实，不得把任务目标直接改写成动作，不得写游戏操作。\n"
        "不得改写或重排过场对白；普通任务对白的压缩、合并或重排必须记录改编。\n"
        "角色显示名只能使用国服目录；推测角色必须有至少两类独立信号且置信度"
        "不低于 0.75。\n"
        "每条叙事证据必须被梗概、场景或镜头引用，所有 ID 必须来自输入。\n\n"
        + json.dumps(payload, ensure_ascii=False, sort_keys=True)
    )


def _ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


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

        shots = scene.get("shots")
        if not isinstance(shots, list) or not shots:
            errors.append(f"scene {scene_index} must contain shots")
            shots = []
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
