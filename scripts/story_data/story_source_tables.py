"""Read-only access to SQLite tables used by cinematic story enrichment."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path


_TABLE_ROOT = Path("data2") / "EFGame_Extra" / "ClientData" / "TableData"


@dataclass(frozen=True, slots=True)
class SceneReplayRow:
    scene_replay_id: int
    secondary_key: int
    name: str
    zone_id: int
    trigger_unit_index: int
    cond_quest_id: int
    scene_group_name_key: str
    scene_name_key: str
    scene_group_index: int
    scene_index: int
    scene_sub_index: int
    source_row: int


@dataclass(frozen=True, slots=True)
class QuestPolicyRow:
    quest_id: int
    secondary_key: int
    classify_type: int
    classify_index: int
    delete_if_not_exist: bool
    enable_year: int
    enable_month: int
    enable_day: int
    enable_hour: int
    enable_minute: int
    disable_year: int
    disable_month: int
    disable_day: int
    disable_hour: int
    disable_minute: int
    season_contents_type: int


@dataclass(frozen=True, slots=True)
class NpcRow:
    npc_id: int
    secondary_key: int
    title_name_key: str
    name_key: str
    model: str
    comment: str
    source_row: int


@dataclass(frozen=True, slots=True)
class GameMessage:
    message: str
    sound: str


@dataclass(frozen=True, slots=True)
class StoryTableCatalog:
    scene_replays: dict[int, SceneReplayRow]
    quest_zones: dict[int, list[int]]
    dungeon_initial_quests: dict[int, list[int]]
    quest_alternates: dict[int, list[int]]
    quest_policies: dict[int, QuestPolicyRow]
    npc_rows: dict[int, NpcRow]
    chinese_messages: dict[str, GameMessage]
    korean_messages: dict[str, GameMessage]


def _connect_readonly(efgame_root: Path, filename: str) -> sqlite3.Connection:
    path = (efgame_root / _TABLE_ROOT / filename).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"required story table is missing: {path}")
    connection = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _read_scene_replays(efgame_root: Path) -> dict[int, SceneReplayRow]:
    connection = _connect_readonly(efgame_root, "EFTable_SceneReplay.db")
    try:
        rows = connection.execute(
            """
            SELECT
                PrimaryKey,
                SecondaryKey,
                Name,
                ZoneId,
                TriggerUnitIndex,
                CondQuestId,
                SceneGroupName,
                SceneName,
                SceneGroupIndex,
                SceneIndex,
                SceneSubIndex,
                SourceRow
            FROM SceneReplay
            ORDER BY PrimaryKey, SecondaryKey, SourceRow
            """
        )
        result: dict[int, SceneReplayRow] = {}
        for row in rows:
            scene_id = int(row["PrimaryKey"])
            result.setdefault(
                scene_id,
                SceneReplayRow(
                    scene_replay_id=scene_id,
                    secondary_key=int(row["SecondaryKey"]),
                    name=str(row["Name"] or ""),
                    zone_id=int(row["ZoneId"]),
                    trigger_unit_index=int(row["TriggerUnitIndex"]),
                    cond_quest_id=int(row["CondQuestId"]),
                    scene_group_name_key=str(row["SceneGroupName"] or ""),
                    scene_name_key=str(row["SceneName"] or ""),
                    scene_group_index=int(row["SceneGroupIndex"]),
                    scene_index=int(row["SceneIndex"]),
                    scene_sub_index=int(row["SceneSubIndex"]),
                    source_row=int(row["SourceRow"]),
                ),
            )
        return result
    finally:
        connection.close()


def _read_quest_zones(efgame_root: Path) -> dict[int, list[int]]:
    connection = _connect_readonly(efgame_root, "EFTable_QuestZoneInfo.db")
    try:
        result: dict[int, set[int]] = {}
        for row in connection.execute(
            """
            SELECT PrimaryKey, MapIndex
            FROM QuestZoneInfo
            ORDER BY PrimaryKey, SecondaryKey
            """
        ):
            result.setdefault(int(row["PrimaryKey"]), set()).add(
                int(row["MapIndex"])
            )
        return {
            quest_id: sorted(zone_ids)
            for quest_id, zone_ids in sorted(result.items())
        }
    finally:
        connection.close()


def _read_dungeon_initial_quests(
    efgame_root: Path,
) -> dict[int, list[int]]:
    connection = _connect_readonly(efgame_root, "EFTable_ZoneLevel.db")
    try:
        columns = [
            f"InitialDungeonQuest{index:02d}"
            for index in range(1, 8)
        ]
        result: dict[int, list[int]] = {}
        for row in connection.execute(
            "SELECT PrimaryKey, "
            + ", ".join(columns)
            + " FROM ZoneLevel ORDER BY PrimaryKey"
        ):
            quest_ids = [
                int(row[column])
                for column in columns
                if int(row[column]) > 0
            ]
            if quest_ids:
                result[int(row["PrimaryKey"])] = quest_ids
        return result
    finally:
        connection.close()


def _read_quest_alternates(efgame_root: Path) -> dict[int, list[int]]:
    connection = _connect_readonly(efgame_root, "EFTable_QuestAlternate.db")
    try:
        result: dict[int, list[int]] = {}
        for row in connection.execute(
            """
            SELECT PrimaryKey, QuestId
            FROM QuestAlternate
            ORDER BY PrimaryKey, SourceRow, SecondaryKey, QuestId
            """
        ):
            alternate_id = int(row["PrimaryKey"])
            quest_id = int(row["QuestId"])
            values = result.setdefault(alternate_id, [])
            if quest_id not in values:
                values.append(quest_id)
        return result
    finally:
        connection.close()


def _read_quest_policies(efgame_root: Path) -> dict[int, QuestPolicyRow]:
    connection = _connect_readonly(efgame_root, "EFTable_QuestPolicy.db")
    try:
        result: dict[int, QuestPolicyRow] = {}
        for row in connection.execute(
            """
            SELECT
                PrimaryKey,
                SecondaryKey,
                ClassifyType,
                ClassifyIndex,
                DeleteIfNotExist,
                EnableYear,
                EnableMonth,
                EnableDay,
                EnableHour,
                EnableMinute,
                DisableYear,
                DisableMonth,
                DisableDay,
                DisableHour,
                DisableMinute,
                SeasonContentsType
            FROM QuestPolicy
            ORDER BY PrimaryKey, SecondaryKey
            """
        ):
            quest_id = int(row["PrimaryKey"])
            result.setdefault(
                quest_id,
                QuestPolicyRow(
                    quest_id=quest_id,
                    secondary_key=int(row["SecondaryKey"]),
                    classify_type=int(row["ClassifyType"]),
                    classify_index=int(row["ClassifyIndex"]),
                    delete_if_not_exist=bool(row["DeleteIfNotExist"]),
                    enable_year=int(row["EnableYear"]),
                    enable_month=int(row["EnableMonth"]),
                    enable_day=int(row["EnableDay"]),
                    enable_hour=int(row["EnableHour"]),
                    enable_minute=int(row["EnableMinute"]),
                    disable_year=int(row["DisableYear"]),
                    disable_month=int(row["DisableMonth"]),
                    disable_day=int(row["DisableDay"]),
                    disable_hour=int(row["DisableHour"]),
                    disable_minute=int(row["DisableMinute"]),
                    season_contents_type=int(row["SeasonContentsType"]),
                ),
            )
        return result
    finally:
        connection.close()


def _read_npcs(efgame_root: Path) -> dict[int, NpcRow]:
    connection = _connect_readonly(efgame_root, "EFTable_Npc.db")
    try:
        result: dict[int, NpcRow] = {}
        for row in connection.execute(
            """
            SELECT
                PrimaryKey,
                SecondaryKey,
                TitleName,
                Name,
                Model,
                Comment1,
                SourceRow
            FROM Npc
            ORDER BY PrimaryKey, SecondaryKey, SourceRow
            """
        ):
            npc_id = int(row["PrimaryKey"])
            result.setdefault(
                npc_id,
                NpcRow(
                    npc_id=npc_id,
                    secondary_key=int(row["SecondaryKey"]),
                    title_name_key=str(row["TitleName"] or ""),
                    name_key=str(row["Name"] or ""),
                    model=str(row["Model"] or ""),
                    comment=str(row["Comment1"] or ""),
                    source_row=int(row["SourceRow"]),
                ),
            )
        return result
    finally:
        connection.close()


def _read_messages(
    connection: sqlite3.Connection,
    table: str,
) -> dict[str, GameMessage]:
    return {
        str(row["KEY"]): GameMessage(
            message=str(row["MSG"] or ""),
            sound=str(row["SOUND"] or ""),
        )
        for row in connection.execute(
            f"SELECT [KEY], MSG, SOUND FROM [{table}]"
        )
    }


def _read_localization(
    efgame_root: Path,
) -> tuple[dict[str, GameMessage], dict[str, GameMessage]]:
    connection = _connect_readonly(efgame_root, "EFTable_GameMsg.db")
    try:
        return (
            _read_messages(connection, "GameMsg_Chinese"),
            _read_messages(connection, "GameMsg_Korean"),
        )
    finally:
        connection.close()


def read_story_tables(efgame_root: str | Path) -> StoryTableCatalog:
    """Read the six required databases without permitting SQLite writes."""
    root = Path(efgame_root)
    chinese_messages, korean_messages = _read_localization(root)
    return StoryTableCatalog(
        scene_replays=_read_scene_replays(root),
        quest_zones=_read_quest_zones(root),
        dungeon_initial_quests=_read_dungeon_initial_quests(root),
        quest_alternates=_read_quest_alternates(root),
        quest_policies=_read_quest_policies(root),
        npc_rows=_read_npcs(root),
        chinese_messages=chinese_messages,
        korean_messages=korean_messages,
    )
