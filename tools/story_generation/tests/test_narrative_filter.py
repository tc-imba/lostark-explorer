"""Tests for deterministic gameplay/narrative evidence classification."""

from __future__ import annotations

import unittest

from tools.story_generation.narrative_filter import classify_evidence


def evidence(
    kind: str,
    text: str,
    *,
    source_type: str = "quest",
    duplicate_of: str | None = None,
) -> dict:
    value = {
        "evidenceId": "Q1:test:0001",
        "kind": kind,
        "normalizedChinese": text,
        "sourceType": source_type,
    }
    if duplicate_of is not None:
        value["duplicateOf"] = duplicate_of
    return value


class NarrativeFilterTests(unittest.TestCase):
    def test_ui_and_transport_objectives_are_gameplay_only(self):
        for text in (
            "通过位置查看按钮，确认任务执行位置后点击传送点移动",
            "按Z键使用特性技能",
            "道具等级达到635级",
        ):
            with self.subTest(text):
                result = classify_evidence(evidence("storyNode", text))
                self.assertEqual("gameplay-only", result.destination)
                self.assertEqual("", result.retained_text_zh)

    def test_plot_battle_result_becomes_narrative_candidate(self):
        result = classify_evidence(
            evidence(
                "summary",
                "主角击退青爪团，并从库高身上取得命令书。",
            )
        )

        self.assertEqual("narrative", result.destination)
        self.assertEqual("plot-action", result.narrative_role)
        self.assertEqual(
            "主角击退青爪团，并从库高身上取得命令书。",
            result.retained_text_zh,
        )

    def test_mixed_summary_keeps_plot_and_removes_ui_line(self):
        result = classify_evidence(
            evidence(
                "summary",
                "艾伦带着石板赶往边境。\n"
                "点击位置查看按钮后使用传送点移动。",
            )
        )

        self.assertEqual("narrative", result.destination)
        self.assertEqual("艾伦带着石板赶往边境。", result.retained_text_zh)

    def test_forgotten_land_mixed_dialogue_drops_tutorial_lines(self):
        result = classify_evidence(
            evidence(
                "dialogue",
                "其他人已经……似乎太晚了。\n"
                "接下来还会继续发生危险的事情。\n"
                "下方的红色进度条是生命值标记，代表冒险家的健康状况。\n"
                "一旦生命力全部衰竭，就会无法继续冒险。\n"
                "我把恢复药放入快捷键中，请在危急时使用。",
            )
        )

        self.assertEqual("narrative", result.destination)
        self.assertEqual(
            "其他人已经……似乎太晚了。\n接下来还会继续发生危险的事情。",
            result.retained_text_zh,
        )

    def test_forgotten_land_map_tutorial_is_gameplay_only(self):
        for text in (
            (
                "按键打开扩展地图。\n"
                "通过地图可以查看当前所在位置与附近地形。"
            ),
            "安装炸弹后，将显示即将爆炸的破坏区域。",
            "按查看技能窗口。",
        ):
            with self.subTest(text=text):
                result = classify_evidence(evidence("visual", text))
                self.assertEqual("gameplay-only", result.destination)
                self.assertEqual("", result.retained_text_zh)

    def test_common_menu_and_skill_instructions_are_gameplay_only(self):
        for text in (
            "点击可以打开公会菜单。\n申请加入适合你的公会吧！",
            "按下数字键即可立即使用药水类物品。",
            "在地图中点击占领的据点时，可以立即移动至该位置。",
            "再次点击关闭开关技能吧。",
            "参加投票键进行申请吧。",
        ):
            with self.subTest(text=text):
                result = classify_evidence(evidence("dialogue", text))
                self.assertEqual("gameplay-only", result.destination)
                self.assertEqual("", result.retained_text_zh)

    def test_real_exported_tutorial_and_system_rows_are_gameplay_only(self):
        for kind, text in (
            ("dialogue", "你可以打开坐骑保管箱，选择心仪的马匹。"),
            ("visual", "保持按住状态，可继续向光标所指方向移动。"),
            ("result", "[完成]任务完成"),
            ("failure", "超出执行时间"),
            (
                "summary",
                "该人物不在场时，无法使用好感度行为菜单。",
            ),
            (
                "dialogue",
                "特性技能是指具有不同职业个性的特殊技能。",
            ),
            (
                "dialogue",
                "打开底部菜单里的艾芙娜委托，就可以查看委托列表。",
            ),
            ("dialogue", "请打开世界地图窗口，点击"),
            ("dialogue", "可以瞬间移动至目的地。"),
            ("dialogue", "是否打开战斗技能窗口，查看技能？"),
            (
                "summary",
                "按住引导技能会出现能量条，且到达完美区域时要放手。",
            ),
            ("dialogue", "按住滚轮按钮移动鼠标的话，可以调整画面位置。"),
            ("visual", "[01]打开游乐园管理窗口"),
            ("visual", "请在领地菜单中选择游乐园。"),
            ("dialogue", "必须时刻关注战斗技能窗口，精心管理技能。"),
            (
                "dialogue",
                "通过游乐园管理窗口，可以设置允许其他冒险家进入。",
            ),
            ("dialogue", "背包中的宝石，鼠标右击就可以佩戴。"),
            ("dialogue", "打开上下文菜单，点击佩戴。"),
            ("dialogue", "把宝石放入角色信息窗口的宝石栏。"),
            ("dialogue", "添加在宠物保管箱的宠物随时可以召唤。"),
        ):
            with self.subTest(kind=kind, text=text):
                result = classify_evidence(evidence(kind, text))
                self.assertEqual("gameplay-only", result.destination)
                self.assertEqual("", result.retained_text_zh)

    def test_system_tutorial_dialogue_is_entirely_excluded(self):
        for text in (
            (
                "你好，冒险家。\n"
                "骑着马按下可以施放移动技能，千万记住了。\n"
                "来挑选一匹满意的马吧。"
            ),
            "我记得内尔在传送点前面。\n你找他问问石板的消息吧！",
            "如果善用特性技能，可以更好地制服库高。",
            "把马登记到坐骑保管箱和快捷栏里。",
        ):
            with self.subTest(text=text):
                result = classify_evidence(evidence("dialogue", text))
                self.assertEqual("gameplay-only", result.destination)
                self.assertEqual("", result.retained_text_zh)

    def test_quest_completion_targets_remain_reference_only(self):
        result = classify_evidence(
            evidence("result", "与管理员契塔塔交谈")
        )

        self.assertEqual("reference-only", result.destination)
        self.assertEqual("", result.retained_text_zh)

    def test_physical_button_and_device_actions_remain_narrative(self):
        for text in (
            "居民按下人造物核心的特定部分，核心随即掉了下来。",
            "必须按下铜板，才能阻止水压继续飙升。",
        ):
            with self.subTest(text=text):
                result = classify_evidence(evidence("dialogue", text))
                self.assertEqual("narrative", result.destination)
                self.assertEqual(text, result.retained_text_zh)

    def test_cutscene_dialogue_is_narrative(self):
        result = classify_evidence(
            evidence(
                "dialogue",
                "艾伦：石板上记载着方舟的线索。",
                source_type="cutscene",
            )
        )

        self.assertEqual("narrative", result.destination)
        self.assertEqual("dialogue", result.narrative_role)

    def test_title_duplicate_and_plain_objective_have_non_screenplay_destinations(self):
        title = classify_evidence(evidence("title", "钥之石板"))
        duplicate = classify_evidence(
            evidence(
                "dialogue",
                "重复对白",
                duplicate_of="C1:dialogue:0001",
            )
        )
        objective = classify_evidence(
            evidence("storyNode", "与守卫交谈并前往边境")
        )

        self.assertEqual("reference-only", title.destination)
        self.assertEqual("duplicate", duplicate.destination)
        self.assertEqual("reference-only", objective.destination)


if __name__ == "__main__":
    unittest.main()
