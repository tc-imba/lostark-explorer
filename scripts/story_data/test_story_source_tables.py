"""Tests for read-only cinematic support table access."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.story_data.story_source_tables import read_story_tables


class StorySourceTableTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.table_root = (
            self.root / "data2" / "EFGame_Extra" / "ClientData" / "TableData"
        )
        self.table_root.mkdir(parents=True)
        self._create_fixture_databases()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_database(self, filename: str, statements: list[str]) -> None:
        connection = sqlite3.connect(self.table_root / filename)
        try:
            for statement in statements:
                connection.execute(statement)
            connection.commit()
        finally:
            connection.close()

    def _create_fixture_databases(self) -> None:
        self._create_database(
            "EFTable_SceneReplay.db",
            [
                """
                CREATE TABLE SceneReplay (
                    PrimaryKey INTEGER,
                    SecondaryKey INTEGER,
                    Name TEXT,
                    ZoneId INTEGER,
                    TriggerUnitIndex INTEGER,
                    CondQuestId INTEGER,
                    SceneGroupName TEXT,
                    SceneName TEXT,
                    SceneGroupIndex INTEGER,
                    SceneIndex INTEGER,
                    SceneSubIndex INTEGER,
                    SourceRow INTEGER
                )
                """,
                """
                INSERT INTO SceneReplay VALUES (
                    1000104, 0, '石板过场', 10201, 10001, 202001,
                    'scene.group.1', 'scene.name.1000104', 1, 4, 0, 10
                )
                """,
            ],
        )
        self._create_database(
            "EFTable_QuestZoneInfo.db",
            [
                """
                CREATE TABLE QuestZoneInfo (
                    PrimaryKey INTEGER,
                    SecondaryKey INTEGER,
                    MapIndex INTEGER
                )
                """,
                "INSERT INTO QuestZoneInfo VALUES (202001, 1, 10201)",
                "INSERT INTO QuestZoneInfo VALUES (202001, 2, 10201)",
            ],
        )
        self._create_database(
            "EFTable_QuestAlternate.db",
            [
                """
                CREATE TABLE QuestAlternate (
                    PrimaryKey INTEGER,
                    SecondaryKey INTEGER,
                    QuestId INTEGER,
                    SourceRow INTEGER
                )
                """,
                "INSERT INTO QuestAlternate VALUES (4501990, 0, 4501101, 1)",
                "INSERT INTO QuestAlternate VALUES (4501990, 0, 4501102, 2)",
            ],
        )
        self._create_database(
            "EFTable_QuestPolicy.db",
            [
                """
                CREATE TABLE QuestPolicy (
                    PrimaryKey INTEGER,
                    SecondaryKey INTEGER,
                    ClassifyType INTEGER,
                    ClassifyIndex INTEGER,
                    DeleteIfNotExist INTEGER,
                    EnableYear INTEGER,
                    EnableMonth INTEGER,
                    EnableDay INTEGER,
                    EnableHour INTEGER,
                    EnableMinute INTEGER,
                    DisableYear INTEGER,
                    DisableMonth INTEGER,
                    DisableDay INTEGER,
                    DisableHour INTEGER,
                    DisableMinute INTEGER,
                    SeasonContentsType INTEGER
                )
                """,
                """
                INSERT INTO QuestPolicy VALUES (
                    202001, 0, 0, 0, 0,
                    -1, -1, -1, -1, -1,
                    2027, 1, 2, 3, 4, 0
                )
                """,
            ],
        )
        self._create_database(
            "EFTable_Npc.db",
            [
                """
                CREATE TABLE Npc (
                    PrimaryKey INTEGER,
                    SecondaryKey INTEGER,
                    TitleName TEXT,
                    Name TEXT,
                    Model TEXT,
                    Comment1 TEXT,
                    SourceRow INTEGER
                )
                """,
                """
                INSERT INTO Npc VALUES (
                    20015, 0, '', 'tip.name.npc.armen',
                    'EFDLChar_Armen.Armen', '아만', 20
                )
                """,
            ],
        )
        self._create_database(
            "EFTable_GameMsg.db",
            [
                """
                CREATE TABLE GameMsg_Chinese (
                    [KEY] TEXT,
                    MSG TEXT,
                    SOUND TEXT
                )
                """,
                """
                CREATE TABLE GameMsg_Korean (
                    [KEY] TEXT,
                    MSG TEXT,
                    SOUND TEXT
                )
                """,
                """
                INSERT INTO GameMsg_Chinese VALUES (
                    'sys.friendship.farewell_armen', '与艾伦告别', 'armen_farewell'
                )
                """,
                """
                INSERT INTO GameMsg_Korean VALUES (
                    'sys.friendship.farewell_armen', '아만과 작별', 'armen_farewell'
                )
                """,
            ],
        )
        self._create_database(
            "EFTable_ZoneLevel.db",
            [
                """
                CREATE TABLE ZoneLevel (
                    PrimaryKey INTEGER,
                    InitialDungeonQuest01 INTEGER,
                    InitialDungeonQuest02 INTEGER,
                    InitialDungeonQuest03 INTEGER,
                    InitialDungeonQuest04 INTEGER,
                    InitialDungeonQuest05 INTEGER,
                    InitialDungeonQuest06 INTEGER,
                    InitialDungeonQuest07 INTEGER
                )
                """,
                """
                INSERT INTO ZoneLevel VALUES (
                    10212, 201001, 0, 0, 0, 0, 0, 0
                )
                """,
            ],
        )

    def test_reads_required_story_tables(self):
        catalog = read_story_tables(self.root)

        self.assertEqual(
            202001,
            catalog.scene_replays[1000104].cond_quest_id,
        )
        self.assertEqual(4, catalog.scene_replays[1000104].scene_index)
        self.assertEqual([10201], catalog.quest_zones[202001])
        self.assertEqual(
            [4501101, 4501102],
            catalog.quest_alternates[4501990],
        )
        self.assertEqual(
            {10212: [201001]},
            catalog.dungeon_initial_quests,
        )
        self.assertEqual(2027, catalog.quest_policies[202001].disable_year)
        self.assertEqual("tip.name.npc.armen", catalog.npc_rows[20015].name_key)
        self.assertTrue(
            catalog.chinese_messages[
                "sys.friendship.farewell_armen"
            ].message.startswith("与")
        )

    def test_opens_every_database_in_read_only_mode(self):
        real_connect = sqlite3.connect
        uris: list[str] = []

        def recording_connect(database, *args, **kwargs):
            uris.append(str(database))
            return real_connect(database, *args, **kwargs)

        with mock.patch(
            "scripts.story_data.story_source_tables.sqlite3.connect",
            side_effect=recording_connect,
        ):
            read_story_tables(self.root)

        self.assertEqual(7, len(uris))
        self.assertTrue(all("mode=ro" in uri for uri in uris))


if __name__ == "__main__":
    unittest.main()
