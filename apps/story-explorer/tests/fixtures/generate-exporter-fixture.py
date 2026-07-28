"""Generate canonical frontend fixture bytes with the production exporter."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPOSITORY_ROOT))

from tools.story_generation.export import export_candidate
from tools.story_generation.screenplay import build_storyline_document


ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "exporter-story-data"


def quest(quest_id: int) -> dict:
    evidence_id = f"Q{quest_id}:storyNode:0001"
    return {
        "questId": quest_id,
        "title": f"任务 {quest_id}",
        "inferredMainStory": True,
        "fullArcCombination": [4, 19],
        "referencedQuestIds": [],
        "evidence": [
            {
                "evidenceId": evidence_id,
                "questId": quest_id,
                "localizationKey": f"que.{quest_id}.01",
                "kind": "storyNode",
                "rawChinese": f"前往地点 {quest_id}",
                "normalizedChinese": f"前往地点 {quest_id}",
                "explicitlyReferenced": True,
                "sourceOrder": 0,
            }
        ],
    }


def main() -> None:
    quest_ids = list(range(1001, 1017))
    storyline = {
        "storylineId": "4+19",
        "groupIds": [4, 19],
        "slug": "4-19",
        "questIds": quest_ids,
        "orderBasis": "dependency",
        "orderNotes": [],
    }
    quests = [quest(quest_id) for quest_id in quest_ids]
    quest_index = {item["questId"]: item for item in quests}
    metadata = {
        "titleZh": "导出器集成故事线",
        "synopsisFacts": [
            {
                "textZh": "故事从这里开始",
                "evidenceIds": ["Q1001:storyNode:0001"],
                "questIds": [1001],
            }
        ],
        "sceneHeadings": {
            str(quest_id): f"场景 {quest_id}" for quest_id in quest_ids
        },
        "orderingNotes": [],
        "characterProposals": [],
    }
    document = build_storyline_document(
        storyline,
        quest_index,
        metadata=metadata,
    )
    audit = {
        "schemaVersion": 1,
        "generatedAtUtc": "2026-07-27T12:00:00Z",
        "sourceDigest": "source-integration",
        "candidateArtifactDigest": "candidate-integration",
        "model": "gpt-5.6-sol",
        "pilot": {
            "storylineId": "4+19",
            "expectedQuestCount": 16,
            "actualQuestCount": 16,
            "passed": True,
        },
        "coverage": {
            "totalMainQuests": 16,
            "coveredMainQuests": 16,
            "totalStorylines": 1,
            "validStorylines": 1,
            "totalEvidenceItems": 16,
            "disposedEvidenceItems": 16,
            "screenplayEvidenceItems": 16,
            "appendixEvidenceItems": 0,
        },
        "errorCounts": {},
        "warningCounts": {},
        "issues": [],
        "candidateContentPassed": True,
        "publishable": False,
    }

    if OUTPUT.exists():
        shutil.rmtree(OUTPUT)
    export_candidate(
        OUTPUT,
        {"schemaVersion": 1, "quests": quests, "storylines": [storyline]},
        {"4+19": document},
        audit,
        audit_report_digest="audit-integration",
        production_build_digest="build-integration",
    )


if __name__ == "__main__":
    main()
