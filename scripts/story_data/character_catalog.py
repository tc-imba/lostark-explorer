"""CN-authoritative character catalog and conservative signal inference."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from scripts.story_data.story_source_tables import StoryTableCatalog


_LEGACY_ALIASES = {
    "아만": ("Armen", "阿曼"),
}
_GENERIC_MODEL_TOKENS = {
    "char",
    "efdlchar",
    "monster",
    "npc",
    "townsfolk",
}
_DETERMINISTIC_SIGNAL_KINDS = {
    "character-id",
    "localization-key",
    "npc-id",
}


def _normalize_alias(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).strip().casefold()
    return "".join(character for character in normalized if character.isalnum())


def _ascii_aliases(value: str) -> set[str]:
    aliases: set[str] = set()
    for token in re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", value):
        if token.casefold() in _GENERIC_MODEL_TOKENS:
            continue
        aliases.add(token[0].upper() + token[1:])
    return aliases


@dataclass(frozen=True, slots=True)
class CharacterCatalogEntry:
    character_id: str
    display_name: str
    status: str
    aliases: list[str]
    npc_ids: list[int]
    localization_keys: list[str]


@dataclass(frozen=True, slots=True)
class CharacterSignal:
    kind: str
    value: str
    evidence_id: str


@dataclass(frozen=True, slots=True)
class CharacterCandidate:
    character_id: str
    display_name: str
    status: str
    confidence: float
    evidence_ids: list[str]
    rationale: str


@dataclass(slots=True)
class _EntryBuilder:
    display_name: str
    korean_name: str
    aliases: set[str] = field(default_factory=set)
    npc_ids: set[int] = field(default_factory=set)
    localization_keys: set[str] = field(default_factory=set)


@dataclass(frozen=True, slots=True)
class CharacterCatalog:
    entries: dict[str, CharacterCatalogEntry]
    alias_index: dict[str, tuple[str, ...]]
    npc_index: dict[int, str]
    localization_key_index: dict[str, str]

    def resolve_alias(self, alias: str) -> CharacterCatalogEntry | None:
        candidates = self.alias_index.get(_normalize_alias(alias), ())
        if len(candidates) == 1:
            return self.entries[candidates[0]]
        for part in re.split(r"[^A-Za-z0-9가-힣一-龥]+", alias):
            if not part:
                continue
            candidates = self.alias_index.get(_normalize_alias(part), ())
            if len(candidates) == 1:
                return self.entries[candidates[0]]
        return None

    def resolve_npc(self, npc_id: int) -> CharacterCatalogEntry | None:
        character_id = self.npc_index.get(npc_id)
        return self.entries.get(character_id) if character_id else None

    def resolve_localization_key(
        self,
        localization_key: str,
    ) -> CharacterCatalogEntry | None:
        character_id = self.localization_key_index.get(localization_key)
        return self.entries.get(character_id) if character_id else None


def build_character_catalog(tables: StoryTableCatalog) -> CharacterCatalog:
    """Pair NPC names by exact localization key and retain aliases internally."""
    builders: dict[tuple[str, str], _EntryBuilder] = {}
    for npc_id, npc in sorted(tables.npc_rows.items()):
        if not npc.name_key:
            continue
        chinese = tables.chinese_messages.get(npc.name_key)
        korean = tables.korean_messages.get(npc.name_key)
        if chinese is None or korean is None:
            continue
        display_name = chinese.message.strip()
        korean_name = korean.message.strip()
        if not display_name or not korean_name:
            continue
        if korean_name == "아만" and display_name == "阿曼":
            display_name = "艾伦"

        key = (display_name, korean_name)
        builder = builders.setdefault(
            key,
            _EntryBuilder(
                display_name=display_name,
                korean_name=korean_name,
            ),
        )
        builder.npc_ids.add(npc_id)
        builder.localization_keys.add(npc.name_key)
        builder.aliases.update({display_name, korean_name})
        builder.aliases.update(_LEGACY_ALIASES.get(korean_name, ()))
        builder.aliases.update(_ascii_aliases(npc.name_key.rsplit(".", 1)[-1]))
        builder.aliases.update(_ascii_aliases(npc.model))
        if npc.comment:
            builder.aliases.add(npc.comment)

    entries: dict[str, CharacterCatalogEntry] = {}
    alias_candidates: dict[str, set[str]] = {}
    npc_index: dict[int, str] = {}
    localization_key_index: dict[str, str] = {}
    for builder in sorted(
        builders.values(),
        key=lambda item: (
            min(item.npc_ids),
            item.display_name,
            item.korean_name,
        ),
    ):
        character_id = f"CHR{min(builder.npc_ids):08d}"
        aliases = sorted(
            builder.aliases,
            key=lambda value: (_normalize_alias(value), value),
        )
        entry = CharacterCatalogEntry(
            character_id=character_id,
            display_name=builder.display_name,
            status="known",
            aliases=aliases,
            npc_ids=sorted(builder.npc_ids),
            localization_keys=sorted(builder.localization_keys),
        )
        entries[character_id] = entry
        for alias in aliases:
            normalized = _normalize_alias(alias)
            if normalized:
                alias_candidates.setdefault(normalized, set()).add(character_id)
        for npc_id in entry.npc_ids:
            npc_index[npc_id] = character_id
        for localization_key in entry.localization_keys:
            localization_key_index[localization_key] = character_id

    return CharacterCatalog(
        entries=entries,
        alias_index={
            alias: tuple(sorted(character_ids))
            for alias, character_ids in alias_candidates.items()
        },
        npc_index=npc_index,
        localization_key_index=localization_key_index,
    )


def _resolve_signal(
    signal: CharacterSignal,
    catalog: CharacterCatalog,
) -> CharacterCatalogEntry | None:
    if signal.kind == "npc-id":
        try:
            return catalog.resolve_npc(int(signal.value))
        except ValueError:
            return None
    if signal.kind == "character-id":
        return catalog.entries.get(signal.value)
    if signal.kind == "localization-key":
        return catalog.resolve_localization_key(signal.value)
    return catalog.resolve_alias(signal.value)


def infer_character(
    signals: list[CharacterSignal],
    catalog: CharacterCatalog,
) -> CharacterCandidate:
    """Infer only when deterministic evidence or two independent signals agree."""
    resolved: list[tuple[CharacterSignal, CharacterCatalogEntry]] = []
    for signal in signals:
        entry = _resolve_signal(signal, catalog)
        if entry is not None:
            resolved.append((signal, entry))

    evidence_ids: list[str] = []
    for signal, _ in resolved:
        if signal.evidence_id not in evidence_ids:
            evidence_ids.append(signal.evidence_id)

    deterministic = [
        (signal, entry)
        for signal, entry in resolved
        if signal.kind in _DETERMINISTIC_SIGNAL_KINDS
    ]
    if deterministic:
        character_ids = {entry.character_id for _, entry in deterministic}
        if len(character_ids) == 1:
            entry = deterministic[0][1]
            return CharacterCandidate(
                character_id=entry.character_id,
                display_name=entry.display_name,
                status="known",
                confidence=1.0,
                evidence_ids=evidence_ids,
                rationale="确定性 NPC、角色 ID 或本地化键连接。",
            )

    by_character: dict[str, list[tuple[CharacterSignal, CharacterCatalogEntry]]] = {}
    for signal, entry in resolved:
        by_character.setdefault(entry.character_id, []).append((signal, entry))
    ranked = sorted(
        by_character.values(),
        key=lambda matches: (
            len({signal.kind for signal, _ in matches}),
            len(matches),
            matches[0][1].character_id,
        ),
        reverse=True,
    )
    if ranked:
        best = ranked[0]
        independent_kinds = {signal.kind for signal, _ in best}
        tied = (
            len(ranked) > 1
            and len({signal.kind for signal, _ in ranked[1]})
            == len(independent_kinds)
        )
        confidence = min(0.95, 0.5 + 0.15 * len(independent_kinds))
        if len(independent_kinds) >= 2 and confidence >= 0.75 and not tied:
            entry = best[0][1]
            return CharacterCandidate(
                character_id=entry.character_id,
                display_name=entry.display_name,
                status="inferred",
                confidence=confidence,
                evidence_ids=evidence_ids,
                rationale="两个或以上独立信号指向同一国服角色目录项。",
            )

    return CharacterCandidate(
        character_id="unknown",
        display_name="未知角色",
        status="unknown",
        confidence=0.0,
        evidence_ids=evidence_ids,
        rationale="缺少确定性连接或两个相互独立的一致信号。",
    )
