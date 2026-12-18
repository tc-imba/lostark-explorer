"""Tests for row-first classification of every non-main quest."""

from __future__ import annotations

import unittest

from tools.story_generation.side_classification import classify_side_quest


def side_quest_fixture(
    *,
    quest_id: int = 105103,
    title: str = "银色港湾的异动",
    summary: str = "",
    dialogue: list[str] | None = None,
    stage_objectives: list[str] | None = None,
    start_conditions: list[str] | None = None,
    class_keys: list[str] | None = None,
    historical_event: bool = False,
    alternate_group_ids: list[int] | None = None,
    policy_overrides: dict | None = None,
) -> dict:
    evidence = [
        {
            "evidenceId": f"Q{quest_id}:title:0001",
            "kind": "title",
            "rawChinese": title,
        }
    ]
    if summary:
        evidence.append(
            {
                "evidenceId": f"Q{quest_id}:summary:0001",
                "kind": "summary",
                "rawChinese": summary,
            }
        )
    for index, text in enumerate(dialogue or [], 1):
        evidence.append(
            {
                "evidenceId": f"Q{quest_id}:talk:{index:04d}",
                "kind": "talk",
                "rawChinese": text,
            }
        )
    for index, text in enumerate(stage_objectives or [], 1):
        evidence.append(
            {
                "evidenceId": f"Q{quest_id}:stageObjective:{index:04d}",
                "kind": "stageObjective",
                "rawChinese": text,
            }
        )
    policy = {
        "startConditions": start_conditions or [],
        "classKeys": class_keys or [],
        "historicalEvent": historical_event,
    }
    policy.update(policy_overrides or {})
    return {
        "questId": quest_id,
        "classification": "non-main",
        "alternateGroupIds": alternate_group_ids or [],
        "policy": policy,
        "evidence": evidence,
    }


class SideClassificationTests(unittest.TestCase):
    def test_repeatable_condition_does_not_hide_independent_story(self):
        quest = side_quest_fixture(
            title="每日洗衣工",
            start_conditions=["Cond_RepeatOnceADay"],
            summary="居民讲述战争后缺少衣物的生活。",
            dialogue=["我们只是想让孩子穿上干净的衣服。"],
        )

        result = classify_side_quest(quest)

        self.assertEqual("narrative-world", result.category)
        self.assertTrue(result.repeatable)
        self.assertGreaterEqual(result.confidence, 0.75)
        self.assertIn("Q105103:summary:0001", result.evidence_ids)

    def test_pure_button_tutorial_is_gameplay_guide(self):
        result = classify_side_quest(
            side_quest_fixture(
                title="[指引]通过精炼锻炼装备！",
                summary="点击精炼按钮强化装备。",
                stage_objectives=["打开装备精炼界面。"],
            )
        )

        self.assertEqual("gameplay-guide", result.category)
        self.assertFalse(result.narrative)

    def test_explicit_guide_title_stays_non_narrative_despite_lore_flavor(self):
        result = classify_side_quest(
            side_quest_fixture(
                title="[指引]加入公会，一同冒险！",
                summary="冒险家公会起初只是培养冒险家的小团体。",
                dialogue=["加入公会后可以领取活动奖励。"],
            )
        )

        self.assertEqual("gameplay-guide", result.category)
        self.assertFalse(result.narrative)

    def test_class_mechanics_tutorial_title_is_gameplay_guide(self):
        for title in (
            "特性：狂战士",
            "快速移动！移动技能",
            "对准完美区域吧！引导技能",
            "修行者之路：特性",
        ):
            with self.subTest(title=title):
                result = classify_side_quest(
                    side_quest_fixture(
                        title=title,
                        summary="狂战士会在攻击时积蓄愤怒能量。",
                        dialogue=["力量正在你的身体里涌动。"],
                    )
                )

                self.assertEqual("gameplay-guide", result.category)
                self.assertFalse(result.narrative)

    def test_specialized_narrative_categories_use_structural_attributes(self):
        cases = (
            (
                "narrative-character",
                side_quest_fixture(
                    title="[角色]艾伦的往事",
                    summary="艾伦回忆与克劳迪娅共同生活的日子。",
                ),
            ),
            (
                "narrative-journey",
                side_quest_fixture(
                    title="[旅程]远海的歌声",
                    summary="船员们踏上寻找失踪同伴的远航。",
                ),
            ),
            (
                "narrative-affinity",
                side_quest_fixture(
                    title="信赖的证明",
                    summary="同伴终于说出一直隐瞒的心事。",
                    start_conditions=["Cond_AffinityRank"],
                ),
            ),
            (
                "narrative-class",
                side_quest_fixture(
                    title="枪术师的誓言",
                    summary="师父讲述枪术师一脉守护安忆谷的责任。",
                    class_keys=["lancemaster"],
                ),
            ),
            (
                "narrative-event",
                side_quest_fixture(
                    title="五周年庆典",
                    summary="居民追忆五年前共同守住城市的夜晚。",
                    historical_event=True,
                ),
            ),
        )
        for expected, quest in cases:
            with self.subTest(expected):
                self.assertEqual(
                    expected,
                    classify_side_quest(quest).category,
                )

    def test_non_narrative_repeatable_and_system_tasks_remain_audited(self):
        repeatable = classify_side_quest(
            side_quest_fixture(
                title="每日协作",
                stage_objectives=["完成3次合作任务并领取奖励。"],
                start_conditions=["Cond_RepeatOnceADay"],
            )
        )
        system = classify_side_quest(
            side_quest_fixture(
                title="开启邮件系统",
                stage_objectives=["点击邮箱按钮打开邮件。"],
            )
        )

        self.assertEqual("repeatable", repeatable.category)
        self.assertEqual("system-only", system.category)

    def test_explicit_disable_date_marks_historical_event_story(self):
        result = classify_side_quest(
            side_quest_fixture(
                title="夏日庆典的最后一夜",
                summary="居民回忆共同点亮庆典灯火的夜晚。",
                policy_overrides={
                    "disable_year": 2025,
                    "disable_month": 8,
                    "disable_day": 20,
                },
            )
        )

        self.assertTrue(result.historical_event)
        self.assertEqual("narrative-event", result.category)

    def test_alternate_and_unresolved_are_explicit(self):
        alternate = classify_side_quest(
            side_quest_fixture(
                title="另一种选择",
                summary="另一名同伴选择留下守护村庄。",
                alternate_group_ids=[7001],
            )
        )
        unresolved = classify_side_quest(
            {
                "questId": 999999,
                "classification": "non-main",
                "alternateGroupIds": [],
                "policy": {},
                "evidence": [],
            }
        )

        self.assertEqual("alternate", alternate.category)
        self.assertEqual("unresolved", unresolved.category)
        self.assertLess(unresolved.confidence, 0.75)

    def test_mixed_gameplay_row_is_removed_but_plot_rows_are_retained(self):
        result = classify_side_quest(
            side_quest_fixture(
                summary=(
                    "点击位置查看按钮后使用传送点。\n"
                    "魔法师发现港湾的魔力正在失控。"
                ),
                dialogue=["如果不阻止它，整座港口都会陷入危险。"],
            )
        )

        self.assertEqual("narrative-world", result.category)
        destinations = {
            item["evidenceId"]: item["destination"]
            for item in result.row_dispositions
        }
        self.assertEqual(
            "narrative",
            destinations["Q105103:summary:0001"],
        )
        self.assertEqual(
            "narrative",
            destinations["Q105103:talk:0001"],
        )


if __name__ == "__main__":
    unittest.main()
