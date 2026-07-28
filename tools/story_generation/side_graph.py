"""Authoritative side-story chains, branches, variants, and cycles."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tools.story_generation.corpus import clean_text


_AUTHORITATIVE_TYPES = {
    "precede",
    "choice-precede",
    "progress",
    "none-progress",
    "incomplete",
    "exclusive",
}
_ORDER_TYPES = {"precede", "choice-precede", "progress"}


@dataclass(frozen=True, slots=True)
class SideStoryBranch:
    kind: str
    from_quest_ids: list[int]
    to_quest_ids: list[int]
    relationship_type: str


@dataclass(frozen=True, slots=True)
class SideStoryVariant:
    class_key: str
    quest_ids: list[int]
    alternate_group_id: int


@dataclass(frozen=True, slots=True)
class SideStoryDefinition:
    side_story_id: str
    root_quest_ids: list[int]
    ordered_quest_ids: list[int]
    branches: list[SideStoryBranch]
    class_variants: list[SideStoryVariant]
    ordering_basis: str
    warnings: list[str]


@dataclass(frozen=True, slots=True)
class SideStoryGraph:
    stories: list[SideStoryDefinition]
    quest_to_story: dict[int, str]
    warnings: list[str]


class _UnionFind:
    def __init__(self, values: list[int]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: int) -> int:
        parent = self.parent[value]
        if parent != value:
            self.parent[value] = self.find(parent)
        return self.parent[value]

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root == right_root:
            return
        if left_root < right_root:
            self.parent[right_root] = left_root
        else:
            self.parent[left_root] = right_root


def _class_keys(quest: dict[str, Any]) -> list[str]:
    policy = quest.get("policy") or {}
    return sorted(
        {
            str(value)
            for value in policy.get("classKeys") or []
            if str(value)
        }
    )


def _quest_title(quest: dict[str, Any]) -> str:
    for item in quest.get("evidence") or []:
        if item.get("kind") == "title":
            return clean_text(
                str(
                    item.get("normalizedChinese")
                    or item.get("rawChinese")
                    or ""
                )
            )
    return ""


def _continuation_targets(
    current_id: int,
    relationship_type: str,
    target_ids: list[int],
) -> list[int]:
    if relationship_type == "choice-precede" or len(target_ids) == 1:
        return target_ids
    family = current_id // 100
    same_family = [
        target_id
        for target_id in target_ids
        if target_id // 100 == family
    ]
    return same_family


def _ordered_component(
    members: list[int],
    order_edges: set[tuple[int, int]],
) -> tuple[list[int], list[int], list[str], str]:
    member_set = set(members)
    outgoing = {quest_id: set() for quest_id in members}
    indegree = {quest_id: 0 for quest_id in members}
    for source, target in order_edges:
        if source not in member_set or target not in member_set:
            continue
        if target not in outgoing[source]:
            outgoing[source].add(target)
            indegree[target] += 1
    roots = sorted(
        quest_id for quest_id, degree in indegree.items() if degree == 0
    )
    available = list(roots)
    ordered: list[int] = []
    while available:
        current = available.pop(0)
        ordered.append(current)
        for target in sorted(outgoing[current]):
            indegree[target] -= 1
            if indegree[target] == 0:
                available.append(target)
                available.sort()
    warnings = []
    if len(roots) > 1:
        warnings.append("multi-root")
    if len(ordered) != len(members):
        warnings.extend(["cycle", "root-unresolved"])
        ordered.extend(sorted(member_set - set(ordered)))
        if not roots:
            roots = [min(members)]
        basis = "typed-graph-with-cycle"
    elif order_edges:
        basis = "typed-relationships"
    else:
        basis = "standalone"
    return roots, ordered, warnings, basis


def build_side_story_graph(
    quests: list[dict[str, Any]],
    alternates: dict[int, list[int]],
) -> SideStoryGraph:
    """Build components only from typed relations and explicit alternates."""
    quest_by_id = {
        int(quest["questId"]): quest
        for quest in quests
    }
    quest_ids = sorted(quest_by_id)
    union = _UnionFind(quest_ids)
    order_edges: set[tuple[int, int]] = set()
    branches: list[tuple[int, SideStoryBranch]] = []
    warnings: list[str] = []

    for current_id, quest in quest_by_id.items():
        targets_by_type: dict[str, set[int]] = {}
        for relationship in quest.get("relationships") or []:
            relationship_type = str(relationship.get("type") or "")
            if (
                relationship_type not in _AUTHORITATIVE_TYPES
                or relationship.get("confidence") != "typed"
            ):
                continue
            targets = targets_by_type.setdefault(relationship_type, set())
            targets.update(
                int(raw_target)
                for raw_target in relationship.get("questIds") or []
                if int(raw_target) in quest_by_id
                and int(raw_target) != current_id
            )
        for relationship_type, raw_targets in targets_by_type.items():
            target_ids = sorted(
                raw_targets
            )
            continuation_targets = set(
                _continuation_targets(
                    current_id,
                    relationship_type,
                    target_ids,
                )
            )
            for target_id in target_ids:
                if relationship_type in _ORDER_TYPES:
                    if target_id not in continuation_targets:
                        continue
                    union.union(current_id, target_id)
                    order_edges.add((target_id, current_id))
                if relationship_type == "choice-precede":
                    branches.append(
                        (
                            current_id,
                            SideStoryBranch(
                                kind="choice",
                                from_quest_ids=[target_id],
                                to_quest_ids=[current_id],
                                relationship_type=relationship_type,
                            ),
                        )
                    )
                elif relationship_type in {
                    "exclusive",
                    "none-progress",
                    "incomplete",
                }:
                    branches.append(
                        (
                            current_id,
                            SideStoryBranch(
                                kind="exclusive",
                                from_quest_ids=[target_id],
                                to_quest_ids=[current_id],
                                relationship_type=relationship_type,
                            ),
                        )
                    )

    normalized_alternates: dict[int, list[int]] = {}
    alternate_variant_clusters: dict[int, list[list[int]]] = {}
    for group_id, raw_members in alternates.items():
        members = sorted(
            {
                int(quest_id)
                for quest_id in raw_members
                if int(quest_id) in quest_by_id
            }
        )
        if not members:
            continue
        normalized_alternates[int(group_id)] = members
        clusters: list[list[int]] = []
        explicit_class_members = [
            quest_id
            for quest_id in members
            if _class_keys(quest_by_id[quest_id])
        ]
        if len(explicit_class_members) >= 2:
            clusters.append(explicit_class_members)
        by_title: dict[str, list[int]] = {}
        for quest_id in members:
            title = _quest_title(quest_by_id[quest_id])
            if title:
                by_title.setdefault(title, []).append(quest_id)
        for title_members in by_title.values():
            if len(title_members) >= 2:
                clusters.append(sorted(title_members))
        deduplicated_clusters = []
        seen_clusters: set[tuple[int, ...]] = set()
        for cluster in clusters:
            signature = tuple(sorted(set(cluster)))
            if len(signature) < 2 or signature in seen_clusters:
                continue
            seen_clusters.add(signature)
            deduplicated_clusters.append(list(signature))
            first = signature[0]
            for quest_id in signature[1:]:
                union.union(first, quest_id)
        alternate_variant_clusters[int(group_id)] = deduplicated_clusters

    components: dict[int, list[int]] = {}
    for quest_id in quest_ids:
        components.setdefault(union.find(quest_id), []).append(quest_id)

    stories: list[SideStoryDefinition] = []
    for members in sorted(components.values(), key=lambda item: min(item)):
        roots, ordered, component_warnings, basis = _ordered_component(
            members,
            order_edges,
        )
        member_set = set(members)
        component_branches = sorted(
            [
                branch
                for owner, branch in branches
                if owner in member_set
                and set(branch.from_quest_ids).issubset(member_set)
                and set(branch.to_quest_ids).issubset(member_set)
            ],
            key=lambda item: (
                item.from_quest_ids,
                item.to_quest_ids,
                item.relationship_type,
            ),
        )
        variants = []
        for group_id, clusters in alternate_variant_clusters.items():
            for cluster in clusters:
                selected = [
                    quest_id
                    for quest_id in cluster
                    if quest_id in member_set
                ]
                if len(selected) < 2:
                    continue
                for quest_id in selected:
                    keys = _class_keys(quest_by_id[quest_id])
                    if not keys:
                        keys = [f"alternate-{group_id}-{quest_id}"]
                    for class_key in keys:
                        variants.append(
                            SideStoryVariant(
                                class_key=class_key,
                                quest_ids=[quest_id],
                                alternate_group_id=group_id,
                            )
                        )
        choice_targets: dict[int, set[int]] = {}
        for branch in component_branches:
            if branch.kind != "choice" or len(branch.to_quest_ids) != 1:
                continue
            destination = branch.to_quest_ids[0]
            choice_targets.setdefault(destination, set()).update(
                branch.from_quest_ids
            )
        for destination, target_ids in choice_targets.items():
            if len(target_ids) < 2:
                continue
            titles = {
                _quest_title(quest_by_id[quest_id])
                for quest_id in target_ids
            }
            if len(titles) != 1 or not next(iter(titles)):
                continue
            for quest_id in sorted(target_ids):
                keys = _class_keys(quest_by_id[quest_id])
                if not keys:
                    keys = [f"choice-{quest_id}"]
                for class_key in keys:
                    variants.append(
                        SideStoryVariant(
                            class_key=class_key,
                            quest_ids=[quest_id],
                            alternate_group_id=destination,
                        )
                    )
        deduplicated_variants: dict[
            tuple[str, tuple[int, ...]],
            SideStoryVariant,
        ] = {}
        for item in variants:
            key = (item.class_key, tuple(item.quest_ids))
            existing = deduplicated_variants.get(key)
            if (
                existing is None
                or item.alternate_group_id < existing.alternate_group_id
            ):
                deduplicated_variants[key] = item
        variants = list(deduplicated_variants.values())
        variants.sort(
            key=lambda item: (
                item.class_key,
                item.quest_ids,
                item.alternate_group_id,
            )
        )
        side_story_id = f"S{min(roots or members)}"
        stories.append(
            SideStoryDefinition(
                side_story_id=side_story_id,
                root_quest_ids=roots,
                ordered_quest_ids=ordered,
                branches=component_branches,
                class_variants=variants,
                ordering_basis=basis,
                warnings=component_warnings,
            )
        )
        warnings.extend(
            f"{side_story_id}:{warning}"
            for warning in component_warnings
        )

    stories.sort(
        key=lambda item: (
            min(item.root_quest_ids or item.ordered_quest_ids),
            item.side_story_id,
        )
    )
    quest_to_story = {
        quest_id: story.side_story_id
        for story in stories
        for quest_id in story.ordered_quest_ids
    }
    return SideStoryGraph(
        stories=stories,
        quest_to_story=quest_to_story,
        warnings=warnings,
    )
