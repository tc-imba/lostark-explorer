"""Tests for CN-authoritative character names and signal inference."""

from __future__ import annotations

import unittest

from scripts.story_data.character_catalog import (
    CharacterSignal,
    build_character_catalog,
    infer_character,
)
from scripts.story_data.story_source_tables import (
    GameMessage,
    NpcRow,
    StoryTableCatalog,
)


def table_catalog_fixture() -> StoryTableCatalog:
    return StoryTableCatalog(
        scene_replays={},
        quest_zones={},
        dungeon_initial_quests={},
        quest_alternates={},
        quest_policies={},
        npc_rows={
            20015: NpcRow(
                npc_id=20015,
                secondary_key=0,
                title_name_key="",
                name_key="tip.name.npc.armen",
                model="EFDLChar_Armen.Armen",
                comment="아만",
                source_row=1,
            )
        },
        chinese_messages={
            "tip.name.npc.armen": GameMessage("艾伦", ""),
            "sys.friendship.farewell_armen": GameMessage(
                "与艾伦告别",
                "armen_farewell",
            ),
        },
        korean_messages={
            "tip.name.npc.armen": GameMessage("아만", ""),
            "sys.friendship.farewell_armen": GameMessage(
                "아만과 작별",
                "armen_farewell",
            ),
        },
    )


class CharacterCatalogTests(unittest.TestCase):
    def test_builds_cn_authoritative_armen_aliases(self):
        catalog = build_character_catalog(table_catalog_fixture())

        for alias in ("아만", "Armen", "armen", "阿曼", "艾伦"):
            with self.subTest(alias):
                armen = catalog.resolve_alias(alias)
                self.assertIsNotNone(armen)
                self.assertEqual("艾伦", armen.display_name)
                self.assertEqual("known", armen.status)
                self.assertNotEqual("阿曼", armen.display_name)
        self.assertIn("Armen", catalog.resolve_alias("아만").aliases)

    def test_two_independent_alias_signals_infer_character(self):
        catalog = build_character_catalog(table_catalog_fixture())

        candidate = infer_character(
            signals=[
                CharacterSignal(
                    "sound-token",
                    "armen",
                    "Q202001:dialogue:0001",
                ),
                CharacterSignal(
                    "scene-actor",
                    "아만",
                    "C1000104:actor:0001",
                ),
            ],
            catalog=catalog,
        )

        self.assertEqual("艾伦", candidate.display_name)
        self.assertEqual("inferred", candidate.status)
        self.assertGreaterEqual(candidate.confidence, 0.75)
        self.assertEqual(
            [
                "Q202001:dialogue:0001",
                "C1000104:actor:0001",
            ],
            candidate.evidence_ids,
        )

    def test_single_indirect_signal_remains_unknown(self):
        catalog = build_character_catalog(table_catalog_fixture())

        candidate = infer_character(
            signals=[
                CharacterSignal(
                    "sound-token",
                    "armen",
                    "Q202001:dialogue:0001",
                )
            ],
            catalog=catalog,
        )

        self.assertEqual("unknown", candidate.status)
        self.assertEqual("未知角色", candidate.display_name)

    def test_npc_id_is_deterministic_known_identity(self):
        catalog = build_character_catalog(table_catalog_fixture())

        candidate = infer_character(
            signals=[
                CharacterSignal(
                    "npc-id",
                    "20015",
                    "Q202001:npc:0001",
                )
            ],
            catalog=catalog,
        )

        self.assertEqual("known", candidate.status)
        self.assertEqual("艾伦", candidate.display_name)
        self.assertEqual(1.0, candidate.confidence)


if __name__ == "__main__":
    unittest.main()
