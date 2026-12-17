"""Deterministically instantiate cinematic main screenplay documents."""

from __future__ import annotations

from typing import Any

from tools.story_generation.corpus import clean_text
from tools.story_generation.narrative_filter import classify_evidence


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


def build_main_document(
    *,
    storyline: dict[str, Any],
    quests: list[dict[str, Any]],
    cutscenes: list[dict[str, Any]],
    assembly: dict[str, Any],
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
    scenes: list[dict[str, Any]] = []
    block_ordinal = 0

    for scene_sequence, scene_plan in enumerate(assembly.get("scenes") or [], 1):
        shots: list[dict[str, Any]] = []
        scene_evidence = list(scene_plan.get("evidenceIds") or [])
        for shot_sequence, shot_plan in enumerate(
            scene_plan.get("shots") or [],
            1,
        ):
            shot_id = str(shot_plan["shotId"])
            shot_evidence = list(shot_plan.get("evidenceIds") or [])
            if shot_sequence == 1:
                for evidence_id in scene_evidence:
                    if evidence_id not in shot_evidence:
                        shot_evidence.insert(0, evidence_id)
            for evidence_id in shot_evidence:
                if evidence_id not in evidence_index:
                    raise ValueError(f"unknown assembly evidence: {evidence_id}")
                if shot_id not in evidence_to_shots[evidence_id]:
                    evidence_to_shots[evidence_id].append(shot_id)

            adaptation = shot_plan.get("adaptation")
            adaptation_kinds = (
                list(adaptation.get("kinds") or [])
                if isinstance(adaptation, dict)
                else []
            )
            compress_dialogue = "compression" in adaptation_kinds
            quest_dialogue_ids = [
                evidence_id
                for evidence_id in shot_evidence
                if evidence_index[evidence_id].get("sourceType") == "quest"
                and classifications[evidence_id].destination == "narrative"
                and classifications[evidence_id].narrative_role == "dialogue"
            ]
            compressed_ids = (
                set(quest_dialogue_ids)
                if compress_dialogue and len(quest_dialogue_ids) > 1
                else set()
            )
            compressed_written = False
            blocks: list[dict[str, Any]] = []
            for evidence_id in shot_evidence:
                classification = classifications[evidence_id]
                if classification.destination != "narrative":
                    continue
                item = evidence_index[evidence_id]
                if evidence_id in compressed_ids:
                    if compressed_written:
                        continue
                    block_ordinal += 1
                    compressed_written = True
                    blocks.append(
                        {
                            "blockId": (
                                f"block-{storyline['storylineId']}-"
                                f"{block_ordinal:04d}"
                            ),
                            "type": "dialogue",
                            "textZh": " / ".join(
                                classifications[value].retained_text_zh
                                for value in quest_dialogue_ids
                            ),
                            "provenance": {
                                "mode": "adapted",
                                "evidenceIds": quest_dialogue_ids,
                                "adaptation": {
                                    "kinds": adaptation_kinds,
                                    "noteZh": str(
                                        adaptation.get("noteZh") or ""
                                    ),
                                },
                            },
                        }
                    )
                    continue

                block_ordinal += 1
                is_cutscene = item.get("sourceType") == "cutscene"
                blocks.append(
                    {
                        "blockId": (
                            f"block-{storyline['storylineId']}-"
                            f"{block_ordinal:04d}"
                        ),
                        "type": _block_type(classification.narrative_role),
                        "textZh": classification.retained_text_zh,
                        "provenance": {
                            "mode": "normalized" if is_cutscene else "verbatim",
                            "evidenceIds": [evidence_id],
                        },
                    }
                )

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
                    "sequence": shot_sequence,
                    "characterAssessment": assessment,
                    "characters": characters,
                    "blocks": blocks,
                    "provenance": {
                        "questEvidenceIds": quest_evidence_ids,
                        "cutsceneEvidenceIds": cutscene_evidence_ids,
                    },
                }
            )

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
        scenes.append(
            {
                "sceneId": str(scene_plan["sceneId"]),
                "sequence": scene_sequence,
                "headingZh": str(scene_plan.get("headingZh") or "场景未定"),
                "questIds": scene_quest_ids,
                "cutsceneIds": scene_cutscene_ids,
                "shots": shots,
            }
        )

    dispositions: list[dict[str, Any]] = []
    for evidence_id, item in evidence_index.items():
        classification = classifications[evidence_id]
        shot_ids = evidence_to_shots[evidence_id]
        if classification.destination == "narrative" and shot_ids:
            destination = "screenplay"
            reason = "叙事证据已进入电影剧本镜头。"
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

    synopsis_facts = list(assembly.get("synopsisFacts") or [])
    quest_ids = list(storyline.get("questIds") or [])
    cutscene_ids = [str(item["cutsceneId"]) for item in cutscenes]
    shot_count = sum(len(scene["shots"]) for scene in scenes)
    return {
        "schemaVersion": 2,
        "storyline": {
            "storylineId": str(storyline["storylineId"]),
            "groupIds": list(storyline.get("groupIds") or []),
            "slug": str(storyline.get("slug") or storyline["storylineId"]),
            "displayTitle": str(
                storyline.get("displayTitle")
                or assembly.get("titleZh")
                or storyline["storylineId"]
            ),
        },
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
        "cutsceneIds": cutscene_ids,
        "scenes": scenes,
        "dispositions": dispositions,
        "metrics": {
            "questCount": len(quest_ids),
            "cutsceneCount": len(cutscene_ids),
            "sceneCount": len(scenes),
            "shotCount": shot_count,
            "narrativeEvidenceCount": len(evidence_index),
            "disposedEvidenceCount": len(dispositions),
        },
    }
