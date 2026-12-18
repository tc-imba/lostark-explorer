import json
import tempfile
import unittest
from pathlib import Path

from scripts.story_data.transform_quests import (
    clean_text,
    to_minimal_record,
    to_writing_record,
    transform_file,
)


class CleanTextTests(unittest.TestCase):
    def test_removes_game_markup_and_preserves_paragraphs(self):
        source = (
            "<FONT color='#D4FF88'>洛恒戴尔</FONT><br>魔力"
            "</next><P align='center'>暴走</P><img src='warning'>"
        )

        self.assertEqual("洛恒戴尔\n魔力\n\n暴走", clean_text(source))

    def test_replaces_story_placeholders_and_removes_ui_macros(self):
        source = (
            "<FONT><$PCname/></FONT>&nbsp;&amp;&nbsp;阿文 "
            "<$MACRO CommonAction 62019 /> "
            "<$HOTKEY_EMOTICON Menu_Inventory 0 0 />"
        )

        self.assertEqual("主角 & 阿文 （动作）", clean_text(source))

    def test_normalizes_horizontal_and_vertical_whitespace(self):
        source = "  第一行  \r\n \r\n \r\n 第二行   文本  "

        self.assertEqual("第一行\n\n第二行 文本", clean_text(source))


class RecordConversionTests(unittest.TestCase):
    def setUp(self):
        self.quest = {
            "questId": 105001,
            "sourcePath": "data1/Common_Extra/XMLData/Quest/105001.loa",
            "isMainStoryInferred": True,
            "mainGroupIds": [10],
            "referencedQuestIds": [105002],
            "explicitLocalizationKeys": ["que.105001.title"],
            "texts": [
                {
                    "key": "que.105001.title",
                    "kind": "title",
                    "chinese": "洛恒戴尔港口",
                    "korean": "로헨델의 항구",
                    "sound": "",
                },
                {
                    "key": "que.105001.summary",
                    "kind": "summary",
                    "chinese": "剧情<FONT color='#fff'>摘要</FONT>",
                    "korean": "줄거리",
                    "sound": "",
                },
                {
                    "key": "que.105001.01",
                    "kind": "stageObjective",
                    "chinese": "调查<FONT color='{0}'>魔力</FONT>",
                    "korean": "마력 조사",
                    "sound": "",
                    "explicitlyReferenced": True,
                },
                {
                    "key": "que.105001.01_01",
                    "kind": "stageObjective",
                    "chinese": "调查魔力",
                    "korean": "마력 조사",
                    "sound": "",
                    "explicitlyReferenced": False,
                },
                {
                    "key": "que.105001.talk_01",
                    "kind": "talk",
                    "chinese": "你好，<$PCname/>。",
                    "korean": "안녕.",
                    "sound": "S_Dialog_RohandelAP.Aben_que_105001_talk_01",
                },
                {
                    "key": "que.105001.talk_02",
                    "kind": "talk",
                    "chinese": "我会帮你。",
                    "korean": "도와줄게.",
                    "sound": "S_Dialog_RohandelAP.Aben_que_105001_talk_02",
                },
                {
                    "key": "que.105001.talk_03",
                    "kind": "talk",
                    "chinese": "询问<FONT color='#fff'>方舟</FONT>。",
                    "korean": "아크를 묻는다.",
                    "sound": "",
                },
                {
                    "key": "que.105001.selection_01",
                    "kind": "choice",
                    "chinese": "打起精神",
                    "korean": "기운을 내",
                    "sound": "",
                },
                {
                    "key": "que.105001.balloon_01",
                    "kind": "balloon",
                    "chinese": "快看！",
                    "korean": "봐!",
                    "sound": "S_Dialog_RohandelAP.Turan_que_105001_balloon_01",
                },
                {
                    "key": "que.105001.pop_01",
                    "kind": "popup",
                    "chinese": "魔力球<FONT color='#fff'>裂开</FONT>。",
                    "korean": "마력구가 갈라졌다.",
                    "sound": "",
                },
                {
                    "key": "que.105001.pop_02",
                    "kind": "popup",
                    "chinese": "道具等级达到635级后才能进行此任务。",
                    "korean": "아이템 레벨 안내",
                    "sound": "",
                },
                {
                    "key": "que.105001.success",
                    "kind": "success",
                    "chinese": "获得<FONT color='{0}'>入港许可证</FONT>",
                    "korean": "입항 허가증 획득",
                    "sound": "",
                },
            ],
        }

    def test_builds_compact_all_quest_record(self):
        actual = to_minimal_record(self.quest)

        self.assertEqual(
            {
                "id": 105001,
                "main": True,
                "groups": [10],
                "next": [105002],
                "title": "洛恒戴尔港口",
                "summary": "剧情摘要",
                "beats": ["调查魔力"],
                "dialogue": ["你好，主角。", "我会帮你。", "快看！"],
                "choices": ["询问方舟。", "打起精神"],
                "visuals": ["魔力球裂开。"],
                "outcome": "获得入港许可证",
            },
            actual,
        )

    def test_builds_main_story_writing_record_with_local_speaker_aliases(self):
        actual = to_writing_record(self.quest)

        self.assertEqual(105001, actual["id"])
        self.assertEqual([10], actual["arc"])
        self.assertEqual("剧情摘要", actual["premise"])
        self.assertEqual(["调查魔力"], actual["plot"])
        self.assertEqual(
            [
                {"type": "对白", "speaker": "角色1", "text": "你好，主角。"},
                {"type": "对白", "speaker": "角色1", "text": "我会帮你。"},
                {"type": "环境对白", "speaker": "角色2", "text": "快看！"},
            ],
            actual["script"],
        )
        self.assertEqual(["询问方舟。", "打起精神"], actual["choices"])
        self.assertEqual(["魔力球裂开。"], actual["visuals"])
        self.assertEqual("获得入港许可证", actual["outcome"])

        serialized = json.dumps(actual, ensure_ascii=False)
        for unwanted in (
            "로헨델",
            "sourcePath",
            "explicitLocalizationKeys",
            "que.105001",
            "S_Dialog_",
            "Aben",
            "Turan",
        ):
            self.assertNotIn(unwanted, serialized)

    def test_omits_generic_success_ui_notices_and_empty_optional_fields(self):
        quest = {
            "questId": 7,
            "isMainStoryInferred": False,
            "mainGroupIds": [],
            "referencedQuestIds": [],
            "texts": [
                {"kind": "success", "chinese": "任务成功", "sound": ""},
                {
                    "kind": "popup",
                    "chinese": "<$HOTKEY_EMOTICON Menu_Inventory/>打开背包里的药水。",
                    "sound": "",
                },
                {
                    "kind": "talk",
                    "chinese": "（艾达琳的好感度增加后，也许能听到更多详情）",
                    "sound": "",
                },
            ],
        }

        self.assertEqual({"id": 7, "main": False}, to_minimal_record(quest))

    def test_keeps_narrative_prefix_when_summary_ends_with_ui_instructions(self):
        quest = {
            "questId": 8,
            "isMainStoryInferred": False,
            "texts": [
                {
                    "kind": "summary",
                    "chinese": (
                        "玛丽娜始终不肯相信奥斯菲尔。\n"
                        "<img src='warning'><FONT color='#f00'>"
                        "执行世界任务期间，可能无法执行部分普通任务。</FONT>\n"
                        "完成罗温世界全部任务后，才能执行任务。"
                    ),
                    "sound": "",
                }
            ],
        }

        self.assertEqual(
            "玛丽娜始终不肯相信奥斯菲尔。",
            to_minimal_record(quest)["summary"],
        )


class ExportIntegrationTests(unittest.TestCase):
    def test_writes_all_quests_and_only_inferred_main_quests_as_compact_jsonl(self):
        source = {
            "schemaVersion": 1,
            "quests": [
                {
                    "questId": 1,
                    "isMainStoryInferred": True,
                    "mainGroupIds": [9],
                    "referencedQuestIds": [2],
                    "texts": [
                        {"kind": "title", "chinese": "主线任务", "sound": ""},
                        {"kind": "talk", "chinese": "出发吧。", "sound": ""},
                    ],
                },
                {
                    "questId": 2,
                    "isMainStoryInferred": False,
                    "mainGroupIds": [],
                    "referencedQuestIds": [],
                    "texts": [
                        {"kind": "title", "chinese": "支线任务", "sound": ""},
                    ],
                },
            ],
        }

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "input.json"
            all_path = root / "all.jsonl"
            main_path = root / "main.jsonl"
            input_path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")

            counts = transform_file(input_path, all_path, main_path)

            self.assertEqual({"all": 2, "main": 1}, counts)
            all_lines = all_path.read_text(encoding="utf-8").splitlines()
            main_lines = main_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(2, len(all_lines))
            self.assertEqual(1, len(main_lines))
            self.assertEqual([1, 2], [json.loads(line)["id"] for line in all_lines])
            self.assertEqual(1, json.loads(main_lines[0])["id"])
            self.assertIn("主线任务".encode("utf-8"), all_path.read_bytes())
            self.assertNotIn(b"\\u4e3b", all_path.read_bytes())
            self.assertTrue(all(": " not in line for line in all_lines + main_lines))
            self.assertFalse((root / "all.jsonl.tmp").exists())
            self.assertFalse((root / "main.jsonl.tmp").exists())


if __name__ == "__main__":
    unittest.main()
