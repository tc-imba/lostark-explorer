"""Canonical quest loading, grouping, ordering, and evidence normalization."""

from __future__ import annotations

import html
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


EXPECTED_MAIN_QUESTS = 631
EXPECTED_STORYLINES = 22
PILOT_STORYLINE_ID = "4+19"
PROLOGUE_STORYLINE_ID = "0"
PROLOGUE_TITLE_ZH = "序幕：遗忘之地"
PROLOGUE_QUEST_IDS = (
    101901,
    101902,
    1700001,
    1700401,
    1700402,
    1700403,
    1700404,
)
PROLOGUE_SUPPORTING_QUEST_IDS: tuple[int, ...] = ()
STORYLINE_ONE_REQUIRED_SUPPORTING_QUEST_ID = 201001
PILOT_CHAIN = (
    817001,
    818001,
    818002,
    818003,
    818004,
    819001,
    819002,
    819003,
    819004,
    819005,
    819006,
    819007,
    819008,
    819009,
    818005,
    818006,
)

_PC_NAME_RE = re.compile(r"<\$\s*pcname\s*/?\s*>", re.IGNORECASE)
_ACTION_MACRO_RE = re.compile(r"<\$\s*macro\b[^>]*>", re.IGNORECASE)
_HOTKEY_MACRO_RE = re.compile(r"<\$\s*hotkey[^>]*>", re.IGNORECASE)
_OTHER_MACRO_RE = re.compile(r"<\$[^>]*>", re.IGNORECASE)
_BREAK_RE = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
_NEXT_RE = re.compile(r"<\s*/?\s*next\s*>", re.IGNORECASE)
_PARAGRAPH_CLOSE_RE = re.compile(r"<\s*/\s*p\s*>", re.IGNORECASE)
_IMAGE_RE = re.compile(r"<\s*img\b[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_HORIZONTAL_SPACE_RE = re.compile(r"[^\S\r\n]+")
_SPACE_AROUND_NEWLINE_RE = re.compile(r" *\n *")
_EXCESS_NEWLINES_RE = re.compile(r"\n{3,}")
_CHOICE_RE = re.compile(
    r"^(?:\[[^\]]*选择[^\]]*\]\s*)?"
    r"(?:询问|表示|说自己|介绍自己|答应|拒绝|出示|结束谈话|"
    r"把.+(?:交给|贴|放|递给)|关于)"
)
_UI_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"道具等级",
        r"任务成功",
        r"任务失败",
        r"混沌地牢",
        r"好感度.*增加后",
        r"打开背包",
        r"背包里",
        r"任务背包",
        r"背包窗口",
        r"快捷键",
        r"按下.+键",
        r"点击.+按钮",
        r"完成.+任务.+才能",
        r"执行.+任务期间",
        r"才能执行任务",
        r"\d+分钟后失效",
    )
)
_GENERIC_SUCCESS = {"任务成功", "任务完成", "完成任务"}


class CorpusError(ValueError):
    """Raised when the canonical corpus violates a locked invariant."""


def storyline_sort_key(storyline_id: str) -> tuple[int, ...]:
    """Sort numeric storyline combinations by their integer components."""
    parts = storyline_id.split("+")
    if not parts or any(not part.isdigit() for part in parts):
        raise CorpusError(f"invalid storyline ID: {storyline_id}")
    return tuple(int(part) for part in parts)


def clean_text(value: str) -> str:
    """Normalize game markup without adding narrative content."""
    if not value:
        return ""
    text = html.unescape(value).replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\xa0", " ")
    text = _PC_NAME_RE.sub("主角", text)
    text = _ACTION_MACRO_RE.sub("（动作）", text)
    text = _HOTKEY_MACRO_RE.sub("", text)
    text = _OTHER_MACRO_RE.sub("", text)
    text = _IMAGE_RE.sub("", text)
    text = _NEXT_RE.sub("\n\n", text)
    text = _BREAK_RE.sub("\n", text)
    text = _PARAGRAPH_CLOSE_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = _HORIZONTAL_SPACE_RE.sub(" ", text)
    text = _SPACE_AROUND_NEWLINE_RE.sub("\n", text)
    text = _EXCESS_NEWLINES_RE.sub("\n\n", text)
    return text.strip()


def _clean_summary(value: str) -> str:
    lines = []
    for line in clean_text(value).splitlines():
        stripped = line.strip()
        if stripped and any(pattern.search(stripped) for pattern in _UI_PATTERNS):
            continue
        lines.append(stripped)
    return _EXCESS_NEWLINES_RE.sub("\n\n", "\n".join(lines)).strip()


def load_canonical(path: str | Path) -> dict[str, Any]:
    """Load and minimally verify the canonical exporter document."""
    source_path = Path(path)
    with source_path.open("r", encoding="utf-8-sig") as source:
        document = json.load(source)
    if not isinstance(document, dict) or not isinstance(document.get("quests"), list):
        raise CorpusError("canonical JSON must contain a quests array")
    if not document.get("mainStoryMembershipInferred"):
        raise CorpusError("canonical JSON must declare inferred main membership")
    return document


def load_enriched_source(path: str | Path) -> dict[str, Any]:
    """Load and validate the private schema-v2 cinematic source."""
    from scripts.story_data.story_source_contracts import validate_story_source

    with Path(path).open("r", encoding="utf-8-sig") as source:
        return validate_story_source(json.load(source))


def load_compact_aid(path: str | Path) -> dict[int, dict[str, Any]]:
    """Load the deterministic Chinese writing aid keyed by quest ID."""
    records: dict[int, dict[str, Any]] = {}
    with Path(path).open("r", encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            record = json.loads(line)
            quest_id = record.get("id")
            if not isinstance(quest_id, int) or quest_id in records:
                raise CorpusError(f"invalid compact aid quest at line {line_number}")
            records[quest_id] = record
    return records


def _storyline_key(group_ids: Iterable[int]) -> tuple[str, list[int]]:
    normalized = sorted(set(group_ids))
    if not normalized:
        raise CorpusError("main quest has no group IDs")
    return "+".join(str(value) for value in normalized), normalized


_EVIDENCE_KIND_BY_SOURCE = {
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


def _evidence_units(
    canonical_quest: dict[str, Any], aid: dict[str, Any]
) -> list[dict[str, Any]]:
    del aid
    quest_id = canonical_quest["questId"]
    ordinals: dict[str, int] = defaultdict(int)
    first_by_raw_signature: dict[tuple[str, str], str] = {}
    evidence: list[dict[str, Any]] = []
    for source_order, row in enumerate(canonical_quest.get("texts") or []):
        raw_chinese = str(row.get("chinese") or "")
        if not raw_chinese.strip():
            continue
        source_kind = str(row.get("kind") or "other")
        kind = _EVIDENCE_KIND_BY_SOURCE.get(source_kind, "other")
        ordinals[kind] += 1
        evidence_id = f"Q{quest_id}:{kind}:{ordinals[kind]:04d}"
        signature = (source_kind, raw_chinese.strip())
        item = {
            "evidenceId": evidence_id,
            "questId": quest_id,
            "localizationKey": str(row.get("key") or ""),
            "kind": kind,
            "rawChinese": raw_chinese,
            "normalizedChinese": clean_text(raw_chinese),
            "explicitlyReferenced": bool(row.get("explicitlyReferenced")),
            "sourceOrder": source_order,
        }
        sound_event = str(row.get("sound") or "")
        if sound_event:
            item["soundEvent"] = sound_event
        if signature in first_by_raw_signature:
            item["duplicateOf"] = first_by_raw_signature[signature]
        else:
            first_by_raw_signature[signature] = evidence_id
        evidence.append(item)
    return evidence


def _order_quests(
    quest_ids: list[int], references: dict[int, list[int]]
) -> tuple[list[int], str, list[str]]:
    members = set(quest_ids)
    outgoing = {
        quest_id: sorted(
            {
                target
                for target in references.get(quest_id, [])
                if target in members and target != quest_id
            }
        )
        for quest_id in quest_ids
    }
    indegree = {quest_id: 0 for quest_id in quest_ids}
    for targets in outgoing.values():
        for target in targets:
            indegree[target] += 1

    available = sorted(
        quest_id for quest_id, degree in indegree.items() if degree == 0
    )
    ordered: list[int] = []
    ambiguous = False
    while available:
        if len(available) > 1:
            ambiguous = True
        current = available.pop(0)
        ordered.append(current)
        for target in outgoing[current]:
            indegree[target] -= 1
            if indegree[target] == 0:
                available.append(target)
                available.sort()

    if len(ordered) != len(quest_ids):
        remaining = sorted(members - set(ordered))
        ordered.extend(remaining)
        return ordered, "numeric", ["dependency cycle; numeric fallback applied"]
    edge_count = sum(len(targets) for targets in outgoing.values())
    if edge_count == 0:
        return ordered, "numeric", ["no internal dependency edges"]
    if ambiguous:
        return ordered, "mixed", ["ambiguous dependency tie; numeric fallback applied"]
    return ordered, "dependency", []


def _order_storylines(
    storylines: list[dict[str, Any]],
    references: dict[int, list[int]],
) -> list[dict[str, Any]]:
    by_id = {item["storylineId"]: item for item in storylines}
    quest_to_storyline = {
        quest_id: item["storylineId"]
        for item in storylines
        for quest_id in item["questIds"]
    }
    edges: dict[str, set[str]] = {
        storyline_id: set() for storyline_id in by_id
    }
    for quest_id, targets in references.items():
        source = quest_to_storyline.get(quest_id)
        if source is None:
            continue
        for target_id in targets:
            target = quest_to_storyline.get(target_id)
            if target is not None and target != source:
                edges[source].add(target)

    node_key = lambda node: (
        min(by_id[node]["questIds"]),
        tuple(by_id[node]["groupIds"]),
    )
    index = 0
    indexes: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    components: list[list[str]] = []

    def visit(node: str) -> None:
        nonlocal index
        indexes[node] = index
        lowlinks[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for target in sorted(edges[node], key=node_key):
            if target not in indexes:
                visit(target)
                lowlinks[node] = min(lowlinks[node], lowlinks[target])
            elif target in on_stack:
                lowlinks[node] = min(lowlinks[node], indexes[target])
        if lowlinks[node] == indexes[node]:
            component = []
            while True:
                member = stack.pop()
                on_stack.remove(member)
                component.append(member)
                if member == node:
                    break
            components.append(sorted(component, key=node_key))

    for storyline_id in sorted(by_id, key=node_key):
        if storyline_id not in indexes:
            visit(storyline_id)

    component_of = {
        member: component_index
        for component_index, component in enumerate(components)
        for member in component
    }
    component_edges = {index: set() for index in range(len(components))}
    indegree = {index: 0 for index in range(len(components))}
    for source, targets in edges.items():
        source_component = component_of[source]
        for target in targets:
            target_component = component_of[target]
            if (
                source_component != target_component
                and target_component not in component_edges[source_component]
            ):
                component_edges[source_component].add(target_component)
                indegree[target_component] += 1

    component_key = lambda value: min(
        node_key(member) for member in components[value]
    )
    available = sorted(
        (value for value, degree in indegree.items() if degree == 0),
        key=component_key,
    )
    ordered = []
    while available:
        component_index = available.pop(0)
        component = components[component_index]
        if len(component) > 1:
            for storyline_id in component:
                by_id[storyline_id].setdefault("corpusOrderNotes", []).append(
                    "cross-storyline dependency cycle; numeric fallback applied"
                )
        ordered.extend(by_id[storyline_id] for storyline_id in component)
        for target in sorted(
            component_edges[component_index], key=component_key
        ):
            indegree[target] -= 1
            if indegree[target] == 0:
                available.append(target)
                available.sort(key=component_key)
    return ordered


def build_corpus(
    document: dict[str, Any], compact_aid: dict[int, dict[str, Any]]
) -> dict[str, Any]:
    """Build the locked 631-quest, 22-storyline normalized corpus."""
    selected = [
        quest for quest in document["quests"] if quest.get("isMainStoryInferred")
    ]
    if len(selected) != EXPECTED_MAIN_QUESTS:
        raise CorpusError(
            f"expected {EXPECTED_MAIN_QUESTS} inferred-main quests, got {len(selected)}"
        )
    quest_ids = [quest.get("questId") for quest in selected]
    if any(not isinstance(quest_id, int) for quest_id in quest_ids):
        raise CorpusError("all selected quests must have integer quest IDs")
    if len(set(quest_ids)) != len(quest_ids):
        raise CorpusError("selected quest IDs must be unique")
    if set(quest_ids) != set(compact_aid):
        raise CorpusError("compact aid must contain exactly the selected quests")

    normalized_quests: list[dict[str, Any]] = []
    grouped: dict[str, list[int]] = defaultdict(list)
    groups_by_key: dict[str, list[int]] = {}
    references: dict[int, list[int]] = {}
    for quest in selected:
        quest_id = quest["questId"]
        aid = compact_aid[quest_id]
        storyline_id, group_ids = _storyline_key(quest.get("mainGroupIds") or [])
        if sorted(set(aid.get("arc") or [])) != group_ids:
            raise CorpusError(f"compact aid group mismatch for Q{quest_id}")
        grouped[storyline_id].append(quest_id)
        groups_by_key[storyline_id] = group_ids
        references[quest_id] = list(quest.get("referencedQuestIds") or [])
        normalized_quests.append(
            {
                "questId": quest_id,
                "title": str(aid.get("title") or ""),
                "inferredMainStory": True,
                "fullArcCombination": group_ids,
                "referencedQuestIds": references[quest_id],
                "evidence": _evidence_units(quest, aid),
            }
        )

    if len(grouped) != EXPECTED_STORYLINES:
        raise CorpusError(
            f"expected {EXPECTED_STORYLINES} storylines, got {len(grouped)}"
        )
    storylines = []
    for storyline_id, members in grouped.items():
        ordered, basis, notes = _order_quests(members, references)
        storylines.append(
            {
                "storylineId": storyline_id,
                "groupIds": groups_by_key[storyline_id],
                "slug": storyline_id.replace("+", "-"),
                "questIds": ordered,
                "orderBasis": basis,
                "orderNotes": notes,
            }
        )
    pilot = next(
        item for item in storylines if item["storylineId"] == PILOT_STORYLINE_ID
    )
    if tuple(pilot["questIds"]) != PILOT_CHAIN:
        raise CorpusError("pilot dependency chain does not match the verified chain")

    ordered_storylines = _order_storylines(storylines, references)
    quest_order = {
        quest_id: (storyline_index, quest_index)
        for storyline_index, storyline in enumerate(ordered_storylines)
        for quest_index, quest_id in enumerate(storyline["questIds"])
    }
    normalized_quests.sort(key=lambda quest: quest_order[quest["questId"]])
    return {
        "schemaVersion": 1,
        "sourceSchemaVersion": document.get("schemaVersion"),
        "quests": normalized_quests,
        "storylines": ordered_storylines,
    }


def build_main_corpus(source: dict[str, Any]) -> dict[str, Any]:
    """Build the naturally ordered cinematic-main corpus from schema v2."""
    from tools.story_generation.narrative_filter import classify_evidence

    selected = [
        quest
        for quest in source.get("quests", [])
        if quest.get("classification") == "main"
        and quest.get("isMainStoryInferred") is True
    ]
    if len(selected) != EXPECTED_MAIN_QUESTS:
        raise CorpusError(
            f"expected {EXPECTED_MAIN_QUESTS} inferred-main quests, "
            f"got {len(selected)}"
        )
    quest_ids = [quest.get("questId") for quest in selected]
    if any(not isinstance(quest_id, int) for quest_id in quest_ids):
        raise CorpusError("all cinematic main quest IDs must be integers")
    if len(set(quest_ids)) != len(quest_ids):
        raise CorpusError("cinematic main quest IDs must be unique")
    for prologue_quest_id in (
        *PROLOGUE_QUEST_IDS,
        *PROLOGUE_SUPPORTING_QUEST_IDS,
    ):
        if prologue_quest_id in quest_ids:
            raise CorpusError(
                "prologue ownership violation: "
                f"Q{prologue_quest_id} must not appear in canonical "
                "main quests"
            )

    grouped: dict[str, list[int]] = defaultdict(list)
    groups_by_key: dict[str, list[int]] = {}
    references: dict[int, list[int]] = {}
    normalized_quests: list[dict[str, Any]] = []
    for quest in selected:
        quest_id = int(quest["questId"])
        storyline_id, group_ids = _storyline_key(
            quest.get("mainGroupIds") or []
        )
        grouped[storyline_id].append(quest_id)
        groups_by_key[storyline_id] = group_ids
        references[quest_id] = list(quest.get("referencedQuestIds") or [])
        evidence = _evidence_units(quest, {})
        title = next(
            (
                item["normalizedChinese"]
                for item in evidence
                if item["kind"] == "title"
            ),
            "",
        )
        normalized_quests.append(
            {
                "questId": quest_id,
                "title": title,
                "inferredMainStory": True,
                "fullArcCombination": group_ids,
                "referencedQuestIds": references[quest_id],
                "relationships": list(quest.get("relationships") or []),
                "zones": list(quest.get("zones") or []),
                "zoneEvidence": list(quest.get("zoneEvidence") or []),
                "cutsceneIds": list(quest.get("cutsceneIds") or []),
                "cutsceneCandidateIds": list(
                    quest.get("cutsceneCandidateIds") or []
                ),
                "characterIds": list(quest.get("characterIds") or []),
                "dungeonNarrativeQuestIds": list(
                    quest.get("dungeonNarrativeQuestIds") or []
                ),
                "dungeonNarrativeLinks": list(
                    quest.get("dungeonNarrativeLinks") or []
                ),
                "evidence": evidence,
            }
        )

    if len(grouped) != EXPECTED_STORYLINES:
        raise CorpusError(
            f"expected {EXPECTED_STORYLINES} storylines, got {len(grouped)}"
        )
    storylines: list[dict[str, Any]] = []
    for storyline_id in sorted(grouped, key=storyline_sort_key):
        ordered, basis, notes = _order_quests(
            grouped[storyline_id],
            references,
        )
        storylines.append(
            {
                "storylineId": storyline_id,
                "groupIds": groups_by_key[storyline_id],
                "slug": storyline_id.replace("+", "-"),
                "displayTitle": f"故事线 {storyline_id}",
                "questIds": ordered,
                "orderBasis": basis,
                "orderNotes": notes,
            }
        )

    pilot = next(
        item
        for item in storylines
        if item["storylineId"] == PILOT_STORYLINE_ID
    )
    if tuple(pilot["questIds"]) != PILOT_CHAIN:
        raise CorpusError("pilot dependency chain does not match the verified chain")

    quest_order = {
        quest_id: (storyline_index, quest_index)
        for storyline_index, storyline in enumerate(storylines)
        for quest_index, quest_id in enumerate(storyline["questIds"])
    }
    normalized_quests.sort(key=lambda quest: quest_order[quest["questId"]])

    source_quests_by_id = {
        int(quest["questId"]): quest
        for quest in source.get("quests", [])
    }
    prologue_source_quests: list[dict[str, Any]] = []
    for prologue_quest_id in PROLOGUE_QUEST_IDS:
        prologue_source_quest = source_quests_by_id.get(prologue_quest_id)
        if prologue_source_quest is None:
            raise CorpusError(
                f"required prologue quest Q{prologue_quest_id} "
                "is missing from source"
            )
        prologue_source_quests.append(prologue_source_quest)

    main_quests_by_id = {
        int(quest["questId"]): quest
        for quest in normalized_quests
    }
    supporting_storylines: dict[int, set[str]] = defaultdict(set)
    supporting_order: dict[int, tuple[int, int]] = {}
    for storyline_index, storyline in enumerate(storylines):
        supporting_ids: list[int] = []
        for main_quest_id in storyline["questIds"]:
            main_quest = main_quests_by_id[main_quest_id]
            for supporting_id in main_quest["dungeonNarrativeQuestIds"]:
                source_quest = source_quests_by_id.get(supporting_id)
                if (
                    source_quest is None
                    or source_quest.get("classification") != "non-main"
                ):
                    continue
                supporting_storylines[supporting_id].add(
                    storyline["storylineId"]
                )
                if supporting_id not in supporting_ids:
                    supporting_order.setdefault(
                        supporting_id,
                        (storyline_index, len(supporting_ids)),
                    )
                    supporting_ids.append(supporting_id)
        storyline["supportingQuestIds"] = supporting_ids

    supporting_quests: list[dict[str, Any]] = []
    for supporting_id, storyline_ids in supporting_storylines.items():
        source_quest = source_quests_by_id[supporting_id]
        evidence = _evidence_units(source_quest, {})
        title = next(
            (
                item["normalizedChinese"]
                for item in evidence
                if item["kind"] == "title"
            ),
            "",
        )
        supporting_quests.append(
            {
                "questId": supporting_id,
                "title": title,
                "inferredMainStory": False,
                "supportingStorylineIds": sorted(
                    storyline_ids,
                    key=storyline_sort_key,
                ),
                "referencedQuestIds": list(
                    source_quest.get("referencedQuestIds") or []
                ),
                "relationships": list(
                    source_quest.get("relationships") or []
                ),
                "zones": list(source_quest.get("zones") or []),
                "zoneEvidence": list(
                    source_quest.get("zoneEvidence") or []
                ),
                "cutsceneIds": list(
                    source_quest.get("cutsceneIds") or []
                ),
                "cutsceneCandidateIds": list(
                    source_quest.get("cutsceneCandidateIds") or []
                ),
                "characterIds": list(
                    source_quest.get("characterIds") or []
                ),
                "evidence": evidence,
            }
        )
    supporting_quests.sort(
        key=lambda quest: supporting_order[int(quest["questId"])]
    )
    storyline_one = next(
        (
            storyline
            for storyline in storylines
            if storyline["storylineId"] == "1"
        ),
        None,
    )
    required_supporting_quest_id = STORYLINE_ONE_REQUIRED_SUPPORTING_QUEST_ID
    if (
        storyline_one is None
        or required_supporting_quest_id
        not in storyline_one["supportingQuestIds"]
        or required_supporting_quest_id
        not in {
            int(quest["questId"])
            for quest in supporting_quests
        }
    ):
        raise CorpusError(
            "prologue ownership violation: "
            f"Q{required_supporting_quest_id} must remain in storyline 1 "
            "supportingQuestIds and supportingQuests"
        )

    prologue_quests: list[dict[str, Any]] = []
    prologue_evidence_ids: list[str] = []
    for prologue_source_quest in prologue_source_quests:
        prologue_quest_id = int(prologue_source_quest["questId"])
        prologue_evidence = _evidence_units(prologue_source_quest, {})
        narrative_prologue_evidence = [
            item
            for item in prologue_evidence
            if classify_evidence(item).destination == "narrative"
        ]
        if (
            prologue_quest_id == PROLOGUE_QUEST_IDS[0]
            and not narrative_prologue_evidence
        ):
            raise CorpusError(
                f"required prologue quest Q{prologue_quest_id} "
                "has no narrative evidence"
            )
        prologue_title = next(
            (
                item["normalizedChinese"]
                for item in prologue_evidence
                if item["kind"] == "title"
            ),
            "",
        )
        prologue_quests.append(
            {
                "questId": prologue_quest_id,
                "title": prologue_title,
                "inferredMainStory": False,
                "fullArcCombination": [],
                "referencedQuestIds": list(
                    prologue_source_quest.get("referencedQuestIds") or []
                ),
                "relationships": list(
                    prologue_source_quest.get("relationships") or []
                ),
                "zones": list(prologue_source_quest.get("zones") or []),
                "zoneEvidence": list(
                    prologue_source_quest.get("zoneEvidence") or []
                ),
                "cutsceneIds": list(
                    prologue_source_quest.get("cutsceneIds") or []
                ),
                "cutsceneCandidateIds": list(
                    prologue_source_quest.get("cutsceneCandidateIds") or []
                ),
                "characterIds": list(
                    prologue_source_quest.get("characterIds") or []
                ),
                "dungeonNarrativeQuestIds": list(
                    prologue_source_quest.get(
                        "dungeonNarrativeQuestIds"
                    )
                    or []
                ),
                "dungeonNarrativeLinks": list(
                    prologue_source_quest.get("dungeonNarrativeLinks") or []
                ),
                "evidence": prologue_evidence,
            }
        )
        prologue_evidence_ids.extend(
            item["evidenceId"] for item in narrative_prologue_evidence
        )
    prologue = {
        "storylineId": PROLOGUE_STORYLINE_ID,
        "chapterType": "prologue",
        "groupIds": [],
        "slug": PROLOGUE_STORYLINE_ID,
        "displayTitle": PROLOGUE_TITLE_ZH,
        "questIds": list(PROLOGUE_QUEST_IDS),
        "supportingQuestIds": list(PROLOGUE_SUPPORTING_QUEST_IDS),
        "evidenceIds": prologue_evidence_ids,
    }

    confirmed_cutscene_ids = {
        cutscene_id
        for quest in [
            *normalized_quests,
            *supporting_quests,
            *prologue_quests,
        ]
        for cutscene_id in quest["cutsceneIds"]
    }
    cutscenes = [
        cutscene
        for cutscene in source.get("cutscenes", [])
        if cutscene.get("cutsceneId") in confirmed_cutscene_ids
        and cutscene.get("status") == "confirmed"
    ]
    if {item["cutsceneId"] for item in cutscenes} != confirmed_cutscene_ids:
        raise CorpusError("every main cutscene ID must resolve to a confirmed source")

    return {
        "schemaVersion": 2,
        "sourceSchemaVersion": source.get("schemaVersion"),
        "sourceDigest": source.get("sourceDigest"),
        "quests": normalized_quests,
        "supportingQuests": supporting_quests,
        "prologues": [prologue],
        "prologueQuests": prologue_quests,
        "cutscenes": cutscenes,
        "characters": list(source.get("characters") or []),
        "storylines": storylines,
    }
