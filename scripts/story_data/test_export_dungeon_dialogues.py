import json
import tempfile
import unittest
from pathlib import Path

from scripts.story_data.export_dungeon_dialogues import (
    export_dungeon_dialogues,
    _build_groups,
    _extract_lines,
    _quest_title,
    _speaker_token,
)


def _make_quest(
    quest_id: int,
    group_ids: list[int],
    texts: list[dict],
    *,
    main: bool = True,
) -> dict:
    return {
        "questId": quest_id,
        "isMainStoryInferred": main,
        "mainGroupIds": group_ids,
        "referencedQuestIds": [],
        "explicitLocalizationKeys": [],
        "texts": texts,
    }


def _talk(key: str, chinese: str, sound: str = "", korean: str = "") -> dict:
    return {"key": key, "kind": "talk", "chinese": chinese, "korean": korean, "sound": sound}


def _balloon(key: str, chinese: str, sound: str = "") -> dict:
    return {"key": key, "kind": "balloon", "chinese": chinese, "korean": "", "sound": sound}


def _title(key: str, chinese: str) -> dict:
    return {"key": key, "kind": "title", "chinese": chinese, "korean": "", "sound": ""}


class SpeakerTokenTests(unittest.TestCase):
    def test_extracts_npc_token(self):
        sound = "arkesia.npc_trader_que_817001_talk_01"
        self.assertEqual("npc_trader", _speaker_token(sound))

    def test_returns_empty_for_no_match(self):
        self.assertEqual("", _speaker_token("generic_sfx_001"))

    def test_returns_empty_for_empty_string(self):
        self.assertEqual("", _speaker_token(""))


class QuestTitleTests(unittest.TestCase):
    def test_returns_cleaned_title(self):
        quest = _make_quest(1, [], [_title("que.1.title", "<FONT>旅途的开始</FONT>")])
        self.assertEqual("旅途的开始", _quest_title(quest))

    def test_returns_none_when_no_title(self):
        quest = _make_quest(1, [], [_talk("que.1.talk_01", "你好")])
        self.assertIsNone(_quest_title(quest))


class ExtractLinesTests(unittest.TestCase):
    def test_extracts_talk_and_balloon(self):
        quest = _make_quest(817001, [4], [
            _talk("que.817001.talk_01", "你好，冒险者", sound="npc_guard_que_817001_talk_01"),
            _balloon("que.817001.balloon_01", "敌人来了！"),
        ])
        lines = _extract_lines(quest)
        self.assertEqual(2, len(lines))
        self.assertEqual("talk", lines[0]["kind"])
        self.assertEqual("npc_guard", lines[0]["speaker"])
        self.assertEqual("你好，冒险者", lines[0]["chinese"])
        self.assertEqual("balloon", lines[1]["kind"])

    def test_skips_empty_texts(self):
        quest = _make_quest(1, [], [
            {"key": "que.1.talk_01", "kind": "talk", "chinese": "", "korean": "", "sound": ""}
        ])
        self.assertEqual([], _extract_lines(quest))

    def test_skips_non_narrative_kinds(self):
        quest = _make_quest(1, [], [
            {"key": "que.1.title", "kind": "title", "chinese": "제목", "korean": "", "sound": ""},
            {"key": "que.1.1", "kind": "stageObjective", "chinese": "击败首领", "korean": "", "sound": ""},
        ])
        lines = _extract_lines(quest)
        self.assertEqual(0, len(lines))

    def test_cleans_game_markup(self):
        quest = _make_quest(1, [], [
            _talk("que.1.talk_01", "<FONT color='red'>危险！</FONT>")
        ])
        lines = _extract_lines(quest)
        self.assertEqual("危险！", lines[0]["chinese"])


class BuildGroupsTests(unittest.TestCase):
    def test_groups_by_first_main_group_id(self):
        quests = [
            _make_quest(1, [4], []),
            _make_quest(2, [4], []),
            _make_quest(3, [5], []),
        ]
        groups = _build_groups(quests)
        self.assertIn(4, groups)
        self.assertIn(5, groups)
        self.assertEqual(2, len(groups[4]))
        self.assertEqual(1, len(groups[5]))

    def test_unassigned_quests_use_none_key(self):
        quests = [_make_quest(99, [], [])]
        groups = _build_groups(quests)
        self.assertIn(None, groups)
        self.assertEqual(1, len(groups[None]))


class ExportDungeonDialoguesTests(unittest.TestCase):
    def _make_source(self, quests: list[dict]) -> dict:
        return {
            "schemaVersion": 1,
            "quests": quests,
        }

    def test_writes_one_file_per_group(self):
        quests = [
            _make_quest(1, [4], [_talk("que.1.talk_01", "进入副本")]),
            _make_quest(2, [5], [_talk("que.2.talk_01", "继续前进")]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "quests.json"
            output_dir = Path(tmp) / "dungeons"
            input_path.write_text(
                json.dumps(self._make_source(quests), ensure_ascii=False),
                encoding="utf-8",
            )
            counts = export_dungeon_dialogues(input_path, output_dir)

        self.assertEqual(2, counts["files"])

    def test_output_file_contains_expected_fields(self):
        quests = [
            _make_quest(817001, [4], [
                _title("que.817001.title", "旅程开始"),
                _talk("que.817001.talk_01", "欢迎来到阿卡西亚",
                      sound="npc_elder_que_817001_talk_01"),
            ])
        ]
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "quests.json"
            output_dir = Path(tmp) / "dungeons"
            input_path.write_text(
                json.dumps(self._make_source(quests), ensure_ascii=False),
                encoding="utf-8",
            )
            export_dungeon_dialogues(input_path, output_dir)
            doc = json.loads((output_dir / "group_4.json").read_text(encoding="utf-8"))

        self.assertEqual(4, doc["groupId"])
        self.assertEqual([817001], doc["questIds"])
        self.assertEqual(1, len(doc["scenes"]))
        scene = doc["scenes"][0]
        self.assertEqual(817001, scene["questId"])
        self.assertEqual("旅程开始", scene["questTitle"])
        self.assertEqual(1, len(scene["lines"]))
        line = scene["lines"][0]
        self.assertEqual("talk", line["kind"])
        self.assertEqual("npc_elder", line["speaker"])
        self.assertEqual("欢迎来到阿卡西亚", line["chinese"])

    def test_unassigned_quests_written_to_separate_file(self):
        quests = [_make_quest(99, [], [_talk("que.99.talk_01", "旁支任务")])]
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "quests.json"
            output_dir = Path(tmp) / "dungeons"
            input_path.write_text(
                json.dumps(self._make_source(quests), ensure_ascii=False),
                encoding="utf-8",
            )
            export_dungeon_dialogues(input_path, output_dir)
            self.assertTrue((output_dir / "group_unassigned.json").exists())

    def test_skips_quests_with_no_lines(self):
        quests = [
            _make_quest(1, [4], [_title("que.1.title", "纯标题任务")]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "quests.json"
            output_dir = Path(tmp) / "dungeons"
            input_path.write_text(
                json.dumps(self._make_source(quests), ensure_ascii=False),
                encoding="utf-8",
            )
            export_dungeon_dialogues(input_path, output_dir)
            doc = json.loads((output_dir / "group_4.json").read_text(encoding="utf-8"))

        self.assertEqual([], doc["scenes"])


if __name__ == "__main__":
    unittest.main()
