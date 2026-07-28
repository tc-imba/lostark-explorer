"""Tests for loa_structure.py"""

import struct
import unittest

from scripts.story_data.loa_structure import (
    LoaParseError,
    _scan_tokens,
    _build_stages,
    parse_loa_bytes,
)


def _make_loa(
    quest_id: int,
    seq_block_count: int,
    *,
    body: bytes = b"",
    tail_refs: list[int] | None = None,
) -> bytes:
    """Build a minimal valid LOA payload."""
    header = struct.pack("<f", 1.0) + struct.pack("<I", 1) + struct.pack("<I", quest_id) + struct.pack("<I", seq_block_count)
    payload = header + body
    if tail_refs:
        ref_bytes = b"".join(struct.pack("<i", r) for r in tail_refs)
        payload = payload + ref_bytes
    return payload


def _str_block(s: str) -> bytes:
    """Encode a length-prefixed null-terminated ASCII string."""
    encoded = s.encode("ascii") + b"\x00"
    return struct.pack("<I", len(encoded)) + encoded


def _make_body(*names: str) -> bytes:
    return b"\x00" * 4 + b"".join(_str_block(n) for n in names)


class ScanTokensTests(unittest.TestCase):
    def test_finds_cef_and_que_strings(self):
        body = _str_block("CEFQuestSeq_StageStep") + _str_block("que.999.title")
        data = _make_loa(999, 3, body=body)
        tokens = _scan_tokens(data)
        names = [t for _, t in tokens]
        self.assertIn("CEFQuestSeq_StageStep", names)
        self.assertIn("que.999.title", names)

    def test_ignores_non_cef_non_que_strings(self):
        body = _str_block("SomeOtherClass_Foo")
        data = _make_loa(1, 3, body=body)
        tokens = _scan_tokens(data)
        names = [t for _, t in tokens]
        self.assertNotIn("SomeOtherClass_Foo", names)


class BuildStagesTests(unittest.TestCase):
    def _tokens_from_names(self, *names: str) -> list[tuple[int, str]]:
        offset = 0
        result = []
        for name in names:
            result.append((offset, name))
            offset += len(name) + 10  # simulate spacing
        return result

    def test_single_stage_with_talk_npc(self):
        tokens = self._tokens_from_names(
            "CEFQuestSeq_StageStart",
            "CEFQuestSeq_StageStep",
            "CEFQuestOption_End_TalkNPC",
            "que.1.01_01",
            "CEFQuestSeq_StageEnd",
            "que.1.title",
            "que.1.summary",
            "que.1.success",
        )
        stages, post_locs, start_conds = _build_stages(tokens, 3)
        self.assertEqual(1, len(stages))
        self.assertEqual("TalkNPC", stages[0]["endCondition"])
        self.assertEqual(["que.1.01_01"], stages[0]["locKeys"])
        self.assertIn("que.1.title", post_locs)
        self.assertEqual([], start_conds)

    def test_two_stages_preserves_order(self):
        tokens = self._tokens_from_names(
            "CEFQuestSeq_StageStart",
            "CEFQuestSeq_StageStep",
            "CEFQuestOption_End_BalloonTalkNPC",
            "que.2.01_01",
            "CEFQuestSeq_StageStep",
            "CEFQuestOption_End_VisitVolume",
            "que.2.02_01",
            "CEFQuestSeq_StageEnd",
            "que.2.title",
        )
        stages, _, _ = _build_stages(tokens, 4)
        self.assertEqual(2, len(stages))
        self.assertEqual(1, stages[0]["index"])
        self.assertEqual("BalloonTalkNPC", stages[0]["endCondition"])
        self.assertEqual(2, stages[1]["index"])
        self.assertEqual("VisitVolume", stages[1]["endCondition"])

    def test_offer_types_collected(self):
        tokens = self._tokens_from_names(
            "CEFQuestSeq_StageStart",
            "CEFQuestSeq_StageStep",
            "CEFQuestOption_Offer_QuestItem",
            "CEFQuestOption_Offer_Buff",
            "CEFQuestOption_End_KillMonster",
            "que.3.01_01",
            "CEFQuestSeq_StageEnd",
            "que.3.title",
        )
        stages, _, _ = _build_stages(tokens, 3)
        self.assertEqual(["Offer_QuestItem", "Offer_Buff"], stages[0]["offers"])

    def test_start_condition_captured(self):
        tokens = self._tokens_from_names(
            "CEFQuestSeq_StageStart",
            "CEFQuestSeq_StageStep",
            "CEFQuestOption_End_TalkNPC",
            "que.4.01_01",
            "CEFQuestSeq_StageEnd",
            "que.4.title",
            "CEFQuestStartCondition_PrecedeQuest",
        )
        _, _, start_conds = _build_stages(tokens, 3)
        self.assertEqual(["Cond_PrecedeQuest"], start_conds)

    def test_fail_condition_captured(self):
        tokens = self._tokens_from_names(
            "CEFQuestSeq_StageStart",
            "CEFQuestSeq_StageStep",
            "CEFQuestOption_Fail_TimeOver",
            "CEFQuestOption_End_KillBoss",
            "que.5.01_01",
            "CEFQuestSeq_StageEnd",
            "que.5.title",
        )
        stages, _, _ = _build_stages(tokens, 3)
        self.assertEqual("TimeOver", stages[0]["failCondition"])


class ParseLoaBytesTests(unittest.TestCase):
    def _make_full_loa(self, quest_id: int, stages_names: list[list[str]]) -> bytes:
        """Build a realistic LOA with stage data."""
        body = (
            _str_block("CEFQuestSeq_StageStart") + b"\x00" * 8
        )
        for i, opts in enumerate(stages_names, 1):
            body += _str_block("CEFQuestSeq_StageStep") + b"\x00" * 8
            for opt in opts:
                body += _str_block(opt) + b"\x00" * 8
            body += _str_block(f"que.{quest_id}.0{i}_01") + b"\x00" * 4
        body += (
            _str_block("CEFQuestSeq_StageEnd") + b"\x00" * 4
            + _str_block(f"que.{quest_id}.title") + b"\x00" * 4
            + _str_block(f"que.{quest_id}.summary") + b"\x00" * 4
            + _str_block(f"que.{quest_id}.success") + b"\x00" * 4
        )
        seq_count = 2 + len(stages_names)  # StageStart + StageEnd + steps
        return _make_loa(quest_id, seq_count, body=body)

    def test_header_fields(self):
        data = self._make_full_loa(817001, [["CEFQuestOption_End_TalkNPC"]])
        result = parse_loa_bytes(data)
        self.assertEqual(817001, result["questId"])
        self.assertEqual(1, result["stageCount"])

    def test_stage_end_condition(self):
        data = self._make_full_loa(
            100,
            [
                ["CEFQuestOption_End_ClearDungeon"],
                ["CEFQuestOption_End_TalkNPC"],
            ],
        )
        result = parse_loa_bytes(data)
        self.assertEqual(2, result["stageCount"])
        self.assertEqual("ClearDungeon", result["stages"][0]["endCondition"])
        self.assertEqual("TalkNPC", result["stages"][1]["endCondition"])

    def test_metadata_keys(self):
        data = self._make_full_loa(200, [["CEFQuestOption_End_VisitVolume"]])
        result = parse_loa_bytes(data)
        self.assertEqual("que.200.title", result["titleKey"])
        self.assertEqual("que.200.summary", result["summaryKey"])
        self.assertEqual("que.200.success", result["successKey"])

    def test_rejects_wrong_magic(self):
        data = b"\x00\x00\x00\x00" + b"\x00" * 20
        with self.assertRaises(LoaParseError):
            parse_loa_bytes(data)

    def test_tail_references(self):
        data = self._make_full_loa(1001, [["CEFQuestOption_End_TalkNPC"]])
        ref_bytes = struct.pack("<i", 1002) + struct.pack("<i", 1003)
        data = data + ref_bytes
        result = parse_loa_bytes(data, known_quest_ids={1001, 1002, 1003})
        self.assertIn(1002, result["referencedQuestIds"])
        self.assertIn(1003, result["referencedQuestIds"])

    def test_parses_typed_relationship_ids(self):
        relation_types = {
            "CEFQuestStartCondition_PrecedeQuest": "precede",
            "CEFQuestStartCondition_ChoicePrecedeQuest": "choice-precede",
            "CEFQuestStartCondition_ProgressQuest": "progress",
            "CEFQuestStartCondition_NoneProgressQuest": "none-progress",
            "CEFQuestStartCondition_IncompleteQuest": "incomplete",
            "CEFQuestStartCondition_ExclusiveQuest": "exclusive",
        }

        for index, (class_name, relation_type) in enumerate(relation_types.items()):
            with self.subTest(class_name):
                quest_id = 203000 + index
                related_id = 204000 + index
                unrelated_id = 205000 + index
                prefix = (
                    _str_block("CEFQuestSeq_StageStart")
                    + _str_block("CEFQuestSeq_StageStep")
                    + _str_block("CEFQuestOption_End_TalkNPC")
                    + _str_block(f"que.{quest_id}.01_01")
                    + _str_block("CEFQuestSeq_StageEnd")
                )
                expected_offset = 16 + len(prefix)
                condition_payload = (
                    struct.pack("<I", 1)
                    + struct.pack("<I", related_id)
                    + b"\x00" * 12
                )
                body = (
                    prefix
                    + _str_block(class_name)
                    + condition_payload
                    + _str_block("CEFQuestStartCondition_Item")
                    + struct.pack("<I", unrelated_id)
                )

                result = parse_loa_bytes(
                    _make_loa(quest_id, 3, body=body),
                    known_quest_ids={quest_id, related_id, unrelated_id},
                )

                self.assertEqual(
                    [
                        {
                            "type": relation_type,
                            "className": class_name,
                            "questIds": [related_id],
                            "offset": expected_offset,
                            "confidence": "typed",
                        }
                    ],
                    result["relationships"],
                )


class LiveDataSmokeTest(unittest.TestCase):
    """Smoke test against real extracted game files (skipped if not present)."""

    LOA_DIR = "D:/lostark-extracted/EFGame/data1/Common_Extra/XMLData/Quest"

    def setUp(self):
        import os
        if not os.path.isdir(self.LOA_DIR):
            self.skipTest("Extracted game data not available")

    def test_parse_first_ten_quests(self):
        from pathlib import Path
        from scripts.story_data.loa_structure import parse_loa_bytes

        questdir = Path(self.LOA_DIR)
        files = sorted(questdir.glob("*.loa"), key=lambda p: int(p.stem))[:10]
        known_ids = {int(f.stem) for f in questdir.glob("*.loa") if f.stem.isdigit()}

        for f in files:
            with self.subTest(f.name):
                result = parse_loa_bytes(f.read_bytes(), known_ids)
                self.assertEqual(int(f.stem), result["questId"])
                self.assertGreater(result["stageCount"], 0)
                self.assertEqual(result["stageCount"], len(result["stages"]))
                for stage in result["stages"]:
                    self.assertIsNotNone(stage["endCondition"])
                    self.assertGreater(stage["index"], 0)


if __name__ == "__main__":
    unittest.main()
