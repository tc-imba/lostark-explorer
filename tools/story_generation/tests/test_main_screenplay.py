"""Tests for deterministic cinematic main document construction."""

from __future__ import annotations

import unittest

from tools.story_generation.main_contracts import validate_main_document
from tools.story_generation.main_screenplay import (
    build_main_document,
    index_main_evidence,
)


def quest_fixtures() -> list[dict]:
    return [
        {
            "questId": 202001,
            "title": "石板的线索",
            "evidence": [
                {
                    "evidenceId": "Q202001:summary:0001",
                    "kind": "summary",
                    "normalizedChinese": "艾伦与主角找到刻有方舟线索的石板。",
                },
                {
                    "evidenceId": "Q202001:dialogue:0001",
                    "kind": "dialogue",
                    "normalizedChinese": "这块石板也许能指引我们。",
                },
                {
                    "evidenceId": "Q202001:storyNode:0001",
                    "kind": "storyNode",
                    "normalizedChinese": "点击位置查看按钮后使用传送点移动。",
                },
            ],
        },
        {
            "questId": 202002,
            "title": "边境警报",
            "evidence": [
                {
                    "evidenceId": "Q202002:dialogue:0001",
                    "kind": "dialogue",
                    "normalizedChinese": "边境的灾祸正在逼近。",
                }
            ],
        },
    ]


def cutscene_fixtures() -> list[dict]:
    return [
        {
            "cutsceneId": "C1000104",
            "status": "confirmed",
            "questIds": [202001],
            "entries": [
                {
                    "evidenceId": "C1000104:dialogue:0001",
                    "sequence": 1,
                    "localizationKey": "cin.10201_03_01",
                    "textZh": "<FONT>石板上写着。</FONT>",
                    "sound": "armen_01",
                },
                {
                    "evidenceId": "C1000104:dialogue:0002",
                    "sequence": 2,
                    "localizationKey": "cin.10201_03_02",
                    "textZh": "方舟就在前方。",
                    "sound": "armen_02",
                },
            ],
        }
    ]


def assembly_fixture() -> dict:
    return {
        "titleZh": "钥之石板与边境灾祸",
        "synopsisFacts": [
            {
                "textZh": "艾伦和主角从石板得知方舟线索。",
                "evidenceIds": ["Q202001:summary:0001"],
            }
        ],
        "scenes": [
            {
                "sceneId": "scene-1-001",
                "headingZh": "内景 · 石板密室 · 夜",
                "evidenceIds": ["Q202001:summary:0001"],
                "shots": [
                    {
                        "shotId": "shot-1-001",
                        "evidenceIds": [
                            "Q202001:summary:0001",
                            "Q202001:dialogue:0001",
                            "Q202002:dialogue:0001",
                            "C1000104:dialogue:0001",
                            "C1000104:dialogue:0002",
                        ],
                        "characterProposals": [
                            {
                                "characterId": "CHR00010091",
                                "displayName": "艾伦",
                                "status": "inferred",
                                "confidence": 0.82,
                                "evidenceIds": [
                                    "Q202001:dialogue:0001",
                                    "C1000104:dialogue:0001",
                                ],
                                "signalKinds": [
                                    "sound-token",
                                    "scene-actor",
                                ],
                                "rationaleZh": "任务与过场信号一致。",
                            }
                        ],
                        "adaptation": {
                            "kinds": ["compression"],
                            "noteZh": "合并两条普通任务对白。",
                        },
                        "blocks": [
                            {
                                "type": "action",
                                "textZh": "艾伦与主角找到刻有方舟线索的石板。",
                                "speakerZh": None,
                                "mode": "verbatim",
                                "evidenceIds": ["Q202001:summary:0001"],
                            },
                            {
                                "type": "dialogue",
                                "textZh": (
                                    "这块石板也许能指引我们。 / "
                                    "边境的灾祸正在逼近。"
                                ),
                                "speakerZh": "艾伦",
                                "mode": "adapted",
                                "evidenceIds": [
                                    "Q202001:dialogue:0001",
                                    "Q202002:dialogue:0001",
                                ],
                                "adaptation": {
                                    "kinds": ["compression"],
                                    "noteZh": "合并两条普通任务对白。",
                                },
                            },
                            {
                                "type": "dialogue",
                                "textZh": "石板上写着。",
                                "speakerZh": "艾伦",
                                "mode": "normalized",
                                "evidenceIds": ["C1000104:dialogue:0001"],
                            },
                            {
                                "type": "dialogue",
                                "textZh": "方舟就在前方。",
                                "speakerZh": "艾伦",
                                "mode": "normalized",
                                "evidenceIds": ["C1000104:dialogue:0002"],
                            },
                        ],
                    }
                ],
            }
        ],
    }


def cliff_rescue_quests() -> list[dict]:
    return [
        {
            "questId": 201002,
            "title": "针对艾伦的阴谋",
            "evidence": [
                {
                    "evidenceId": "Q201002:stageObjective:0002",
                    "kind": "stageObjective",
                    "normalizedChinese": "营救挂在悬崖上的艾伦",
                },
                {
                    "evidenceId": "Q201002:talk:0004",
                    "kind": "talk",
                    "normalizedChinese": "到达大殿堂后就来找我吧。",
                },
            ],
        },
        {
            "questId": 201003,
            "title": "救命恩人",
            "evidence": [
                {
                    "evidenceId": "Q201003:summary:0001",
                    "kind": "summary",
                    "normalizedChinese": (
                        "马车险些坠落桥下，冒险家把挂在悬崖上的艾伦拉了上来，"
                        "并击退了潜伏者。"
                    ),
                }
            ],
        },
    ]


def cliff_rescue_assembly() -> dict:
    return {
        "titleZh": "钥之石板与边境灾祸",
        "synopsisFacts": [
            {
                "textZh": "冒险家救下艾伦，两人继续赶往莱恩哈特。",
                "evidenceIds": ["Q201003:summary:0001"],
            }
        ],
        "scenes": [
            {
                "sceneId": "scene-1-001",
                "headingZh": "外景 · 通往莱恩哈特的山路 · 夜",
                "evidenceIds": [
                    "Q201002:stageObjective:0002",
                    "Q201003:summary:0001",
                ],
                "shots": [
                    {
                        "shotId": "shot-1-001",
                        "evidenceIds": [
                            "Q201002:stageObjective:0002",
                            "Q201003:summary:0001",
                        ],
                        "characterProposals": [],
                        "blocks": [
                            {
                                "type": "action",
                                "textZh": (
                                    "马车冲出山路，艾伦悬在悬崖边。冒险家扑上前，"
                                    "一把将他拽了上来。"
                                ),
                                "speakerZh": None,
                                "mode": "adapted",
                                "evidenceIds": [
                                    "Q201002:stageObjective:0002",
                                    "Q201003:summary:0001",
                                ],
                            }
                        ],
                    }
                ],
            },
            {
                "sceneId": "scene-1-002",
                "headingZh": "内景 · 莱恩哈特大殿堂 · 夜",
                "evidenceIds": ["Q201002:talk:0004"],
                "transition": {
                    "status": "continuous",
                    "textZh": "脱险后，两人沿山路继续赶往莱恩哈特。",
                    "evidenceIds": [
                        "Q201003:summary:0001",
                        "Q201002:talk:0004",
                    ],
                    "reasons": ["cause-effect-text"],
                },
                "shots": [
                    {
                        "shotId": "shot-1-002",
                        "evidenceIds": ["Q201002:talk:0004"],
                        "characterProposals": [],
                        "blocks": [
                            {
                                "type": "action",
                                "textZh": "大殿堂的灯火出现在他们面前。",
                                "speakerZh": None,
                                "mode": "adapted",
                                "evidenceIds": ["Q201002:talk:0004"],
                            }
                        ],
                    }
                ],
            },
        ],
    }


def chronology_place_quests() -> list[dict]:
    return [
        {
            "questId": 201001,
            "title": "奇怪的袭击",
            "evidence": [
                {
                    "evidenceId": "Q201001:stageObjective:0001",
                    "kind": "stageObjective",
                    "normalizedChinese": "沿罗纳道前往莱恩哈特",
                },
                {
                    "evidenceId": "Q201001:summary:0001",
                    "kind": "summary",
                    "normalizedChinese": (
                        "你跟随光晕，最终抵达古老的圣疗殿堂内部。"
                        "你忘却此前神奇的遭遇，决定按照贝拉的话行动。"
                    ),
                },
            ],
        },
        {
            "questId": 203005,
            "title": "古老圣疗殿堂",
            "evidence": [
                {
                    "evidenceId": "Q203005:stageObjective:0001",
                    "kind": "stageObjective",
                    "normalizedChinese": "游览古老圣疗殿堂",
                }
            ],
        },
        {
            "questId": 203002,
            "title": "圣疗殿堂的不速之客",
            "evidence": [
                {
                    "evidenceId": "Q203002:summary:0001",
                    "kind": "summary",
                    "normalizedChinese": (
                        "进入古老圣疗殿堂后，发现里面正在进行激烈的战斗。"
                    ),
                }
            ],
        },
    ]


def redirected_q201001_disposition() -> dict[str, dict]:
    return {
        "Q201001:summary:0001": {
            "destination": "reference-only",
            "reasonZh": "来源时序将该证据重定向至序幕。",
            "chronologyStatus": "redirected-to-chapter-0",
        }
    }


class MainScreenplayTests(unittest.TestCase):
    def test_copies_prologue_chapter_type_into_storyline_metadata(self):
        document = build_main_document(
            storyline={
                "storylineId": "0",
                "chapterType": "prologue",
                "groupIds": [],
                "slug": "0",
                "displayTitle": "序幕：遗忘之地",
                "questIds": [202001],
            },
            quests=quest_fixtures()[:1],
            cutscenes=[],
            assembly={
                "titleZh": "序幕：遗忘之地",
                "synopsisFacts": [
                    {
                        "textZh": "艾伦与主角找到刻有方舟线索的石板。",
                        "evidenceIds": ["Q202001:summary:0001"],
                    }
                ],
                "scenes": [
                    {
                        "sceneId": "scene-0-001",
                        "headingZh": "内景 · 神秘空间 · 日",
                        "evidenceIds": ["Q202001:summary:0001"],
                        "shots": [
                            {
                                "shotId": "shot-0-001",
                                "evidenceIds": ["Q202001:summary:0001"],
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": (
                                            "艾伦与主角找到刻有方舟线索的石板。"
                                        ),
                                        "speakerZh": None,
                                        "mode": "verbatim",
                                        "evidenceIds": [
                                            "Q202001:summary:0001"
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            },
        )

        self.assertEqual(
            "prologue",
            document["storyline"]["chapterType"],
        )

    def test_conflicting_chronology_is_reference_only_without_shots(self):
        quests = [
            {
                "questId": 1,
                "title": "冲突证据",
                "evidence": [
                    {
                        "evidenceId": "Q1:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "冒险家沿道路前行。",
                    },
                    {
                        "evidenceId": "Q1:dialogue:0001",
                        "kind": "dialogue",
                        "normalizedChinese": "这条台词与更强证据冲突。",
                    },
                ],
            }
        ]
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "冲突证据",
                "questIds": [1],
            },
            quests=quests,
            cutscenes=[],
            assembly={
                "titleZh": "冲突证据",
                "synopsisFacts": [
                    {
                        "textZh": "冒险家沿道路前行。",
                        "evidenceIds": ["Q1:summary:0001"],
                    }
                ],
                "scenes": [
                    {
                        "sceneId": "scene-1-001",
                        "headingZh": "外景 · 道路 · 日",
                        "evidenceIds": ["Q1:summary:0001"],
                        "shots": [
                            {
                                "shotId": "shot-1-001",
                                "evidenceIds": ["Q1:summary:0001"],
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家沿道路前行。",
                                        "speakerZh": None,
                                        "mode": "verbatim",
                                        "evidenceIds": [
                                            "Q1:summary:0001"
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            },
            chronology_dispositions={
                "Q1:dialogue:0001": {
                    "destination": "reference-only",
                    "reasonZh": (
                        "来源时序与更强证据冲突，未进入可见剧本。"
                    ),
                    "chronologyStatus": "source-chronology-conflict",
                }
            },
        )
        dispositions = {
            item["evidenceId"]: item
            for item in document["dispositions"]
        }

        self.assertEqual(
            {
                "evidenceId": "Q1:dialogue:0001",
                "destination": "reference-only",
                "shotIds": [],
                "reasonZh": "来源时序与更强证据冲突，未进入可见剧本。",
                "chronologyStatus": "source-chronology-conflict",
            },
            dispositions["Q1:dialogue:0001"],
        )
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_excluded_chronology_cannot_contaminate_synopsis_or_headings(self):
        quests = [
            {
                "questId": 1,
                "title": "防御性过滤",
                "evidence": [
                    {
                        "evidenceId": "Q1:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "冒险家沿罗纳道前行。",
                    },
                    {
                        "evidenceId": "Q1:summary:0002",
                        "kind": "summary",
                        "normalizedChinese": (
                            "冒险家跟随光晕进入虚假的古老圣疗殿堂。"
                        ),
                    },
                ],
            }
        ]
        assembly = {
            "titleZh": "防御性过滤",
            "synopsisFacts": [
                {
                    "textZh": "冒险家沿罗纳道前行。",
                    "evidenceIds": ["Q1:summary:0001"],
                },
                {
                    "textZh": "冒险家进入虚假的古老圣疗殿堂。",
                    "evidenceIds": ["Q1:summary:0002"],
                },
            ],
            "scenes": [
                {
                    "sceneId": "scene-1-001",
                    "headingZh": "外景 · 罗纳道 · 日",
                    "evidenceIds": ["Q1:summary:0001"],
                    "shots": [
                        {
                            "shotId": "shot-1-001",
                            "evidenceIds": ["Q1:summary:0001"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action",
                                    "textZh": "冒险家沿罗纳道前行。",
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q1:summary:0001"],
                                }
                            ],
                        }
                    ],
                },
                {
                    "sceneId": "scene-1-002",
                    "headingZh": "内景 · 虚假的古老圣疗殿堂 · 日",
                    "evidenceIds": ["Q1:summary:0002"],
                    "transition": {
                        "status": "inferred",
                        "textZh": "错误时序把故事带进虚假殿堂。",
                        "evidenceIds": ["Q1:summary:0002"],
                        "reasons": ["main-group-order"],
                    },
                    "shots": [
                        {
                            "shotId": "shot-1-002",
                            "evidenceIds": ["Q1:summary:0002"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action",
                                    "textZh": (
                                        "冒险家跟随光晕进入虚假的"
                                        "古老圣疗殿堂。"
                                    ),
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q1:summary:0002"],
                                }
                            ],
                        }
                    ],
                },
            ],
        }
        chronology_dispositions = {
            "Q1:summary:0002": {
                "destination": "reference-only",
                "reasonZh": "来源时序将该证据重定向至序幕。",
                "chronologyStatus": "redirected-to-chapter-0",
            }
        }

        try:
            document = build_main_document(
                storyline={
                    "storylineId": "1",
                    "groupIds": [1],
                    "slug": "1",
                    "displayTitle": "防御性过滤",
                    "questIds": [1],
                },
                quests=quests,
                cutscenes=[],
                assembly=assembly,
                chronology_dispositions=chronology_dispositions,
            )
        except ValueError as error:
            self.fail(
                "chronology-contaminated facts and scenes should be removed "
                f"while preserving dispositions: {error}"
            )

        disposition = next(
            item
            for item in document["dispositions"]
            if item["evidenceId"] == "Q1:summary:0002"
        )
        self.assertNotIn("虚假", document["synopsisZh"])
        self.assertTrue(
            all(
                "虚假" not in scene["headingZh"]
                for scene in document["scenes"]
            )
        )
        self.assertEqual(1, len(document["scenes"]))
        self.assertEqual("reference-only", disposition["destination"])
        self.assertEqual([], disposition["shotIds"])
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_miscited_excluded_text_is_removed_from_all_visible_fields(self):
        quests = [
            {
                "questId": 1,
                "title": "错误引证过滤",
                "evidence": [
                    {
                        "evidenceId": "Q1:stageObjective:0001",
                        "kind": "stageObjective",
                        "normalizedChinese": "沿罗纳道前往莱恩哈特",
                    },
                    {
                        "evidenceId": "Q1:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": (
                            "光。冒险家跟随光晕，最终抵达了不知位于何处的，"
                            "古老的圣疗殿堂内部。冒险家忘却此前神奇的遭遇，"
                            "决定按照贝拉的话行动。"
                        ),
                    },
                ],
            }
        ]
        allowed_evidence = ["Q1:stageObjective:0001"]
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "错误引证过滤",
                "questIds": [1],
            },
            quests=quests,
            cutscenes=[],
            assembly={
                "titleZh": "错误引证过滤",
                "synopsisFacts": [
                    {
                        "textZh": "冒险家跟随光晕。",
                        "evidenceIds": allowed_evidence,
                    },
                    {
                        "textZh": "阳光照在罗纳道上，冒险家前往莱恩哈特。",
                        "evidenceIds": allowed_evidence,
                    },
                ],
                "scenes": [
                    {
                        "sceneId": "scene-1-001",
                        "headingZh": "外景 · 罗纳道 · 日",
                        "evidenceIds": allowed_evidence,
                        "shots": [
                            {
                                "shotId": "shot-1-001",
                                "evidenceIds": allowed_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家跟随光晕。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": allowed_evidence,
                                    }
                                ],
                            },
                            {
                                "shotId": "shot-1-002",
                                "evidenceIds": allowed_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": (
                                            "阳光照在罗纳道上，冒险家继续前行。"
                                        ),
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": allowed_evidence,
                                    },
                                ],
                            }
                        ],
                    },
                    {
                        "sceneId": "scene-1-002",
                        "headingZh": "内景 · 古老的圣疗殿堂内部 · 日",
                        "evidenceIds": allowed_evidence,
                        "transition": {
                            "status": "continuous",
                            "textZh": "冒险家继续前行。",
                            "evidenceIds": allowed_evidence,
                            "reasons": ["cause-effect-text"],
                        },
                        "shots": [
                            {
                                "shotId": "shot-1-002",
                                "evidenceIds": allowed_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家沿罗纳道前行。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": allowed_evidence,
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            chronology_dispositions={
                "Q1:summary:0001": {
                    "destination": "reference-only",
                    "reasonZh": "来源时序将该证据重定向至序幕。",
                    "chronologyStatus": "redirected-to-chapter-0",
                }
            },
        )

        visible_text = "\n".join(
            [
                document["synopsisZh"],
                *[
                    scene["headingZh"]
                    for scene in document["scenes"]
                ],
                *[
                    block["textZh"]
                    for scene in document["scenes"]
                    for shot in scene["shots"]
                    for block in shot["blocks"]
                ],
            ]
        )
        disposition = next(
            item
            for item in document["dispositions"]
            if item["evidenceId"] == "Q1:summary:0001"
        )

        self.assertNotIn("跟随光晕", visible_text)
        self.assertNotIn("古老的圣疗殿堂内部", visible_text)
        self.assertIn("阳光照在罗纳道上", visible_text)
        self.assertEqual(1, len(document["scenes"]))
        self.assertEqual(1, len(document["scenes"][0]["shots"][0]["blocks"]))
        self.assertEqual(1, document["scenes"][0]["shots"][0]["sequence"])
        self.assertEqual("reference-only", disposition["destination"])
        self.assertEqual([], disposition["shotIds"])
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_multi_shot_scene_keeps_evidence_on_its_own_shot(self):
        quests = [
            {
                "questId": 1,
                "title": "罗纳道",
                "evidence": [
                    {
                        "evidenceId": "Q1:stageObjective:0001",
                        "kind": "stageObjective",
                        "normalizedChinese": "沿罗纳道前往莱恩哈特",
                    }
                ],
            },
            {
                "questId": 2,
                "title": "过场对白",
                "evidence": [
                    {
                        "evidenceId": "Q2:dialogue:0001",
                        "kind": "dialogue",
                        "normalizedChinese": "前方就是莱恩哈特。",
                    }
                ],
            },
        ]
        cutscenes = [
            {
                "cutsceneId": "C2000001",
                "status": "confirmed",
                "questIds": [2],
                "entries": [
                    {
                        "evidenceId": "C2000001:dialogue:0001",
                        "sequence": 1,
                        "textZh": "我们快到了。",
                    },
                    {
                        "evidenceId": "C2000001:dialogue:0002",
                        "sequence": 2,
                        "textZh": "小心前面的路。",
                    },
                ],
            }
        ]
        scene_evidence = [
            "Q1:stageObjective:0001",
            "Q2:dialogue:0001",
            "C2000001:dialogue:0001",
            "C2000001:dialogue:0002",
        ]
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "多镜头证据隔离",
                "questIds": [1, 2],
            },
            quests=quests,
            cutscenes=cutscenes,
            assembly={
                "titleZh": "多镜头证据隔离",
                "synopsisFacts": [
                    {
                        "textZh": "冒险家沿罗纳道前行。",
                        "evidenceIds": ["Q1:stageObjective:0001"],
                    }
                ],
                "scenes": [
                    {
                        "sceneId": "scene-1-001",
                        "headingZh": "外景 · 罗纳道 · 日",
                        "evidenceIds": scene_evidence,
                        "shots": [
                            {
                                "shotId": "shot-1-001",
                                "evidenceIds": [
                                    "Q1:stageObjective:0001"
                                ],
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家沿罗纳道前行。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": [
                                            "Q1:stageObjective:0001"
                                        ],
                                    }
                                ],
                            },
                            {
                                "shotId": "shot-1-002",
                                "evidenceIds": [
                                    "Q2:dialogue:0001",
                                    "C2000001:dialogue:0001",
                                    "C2000001:dialogue:0002",
                                ],
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "dialogue",
                                        "textZh": "前方就是莱恩哈特。",
                                        "speakerZh": "未知角色",
                                        "mode": "verbatim",
                                        "evidenceIds": [
                                            "Q2:dialogue:0001"
                                        ],
                                    },
                                    {
                                        "type": "dialogue",
                                        "textZh": "我们快到了。",
                                        "speakerZh": "未知角色",
                                        "mode": "normalized",
                                        "evidenceIds": [
                                            "C2000001:dialogue:0001"
                                        ],
                                    },
                                    {
                                        "type": "dialogue",
                                        "textZh": "小心前面的路。",
                                        "speakerZh": "未知角色",
                                        "mode": "normalized",
                                        "evidenceIds": [
                                            "C2000001:dialogue:0002"
                                        ],
                                    },
                                ],
                            },
                        ],
                    }
                ],
            },
        )

        first_shot, second_shot = document["scenes"][0]["shots"]
        dispositions = {
            item["evidenceId"]: item
            for item in document["dispositions"]
        }

        self.assertEqual(
            ["Q1:stageObjective:0001"],
            first_shot["provenance"]["questEvidenceIds"],
        )
        self.assertEqual(
            [],
            first_shot["provenance"]["cutsceneEvidenceIds"],
        )
        self.assertEqual(
            ["Q2:dialogue:0001"],
            second_shot["provenance"]["questEvidenceIds"],
        )
        self.assertEqual(
            [
                "C2000001:dialogue:0001",
                "C2000001:dialogue:0002",
            ],
            second_shot["provenance"]["cutsceneEvidenceIds"],
        )
        self.assertEqual(
            ["shot-1-002"],
            dispositions["C2000001:dialogue:0001"]["shotIds"],
        )
        self.assertEqual(
            ["shot-1-002"],
            dispositions["C2000001:dialogue:0002"]["shotIds"],
        )
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(
                    quests,
                    cutscenes,
                ),
            ),
        )

    def test_miscited_excluded_text_removes_contaminated_transition_scene(self):
        quests = chronology_place_quests()[:1]
        road_evidence = ["Q201001:stageObjective:0001"]
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "转场过滤",
                "questIds": [201001],
            },
            quests=quests,
            cutscenes=[],
            assembly={
                "titleZh": "转场过滤",
                "synopsisFacts": [
                    {
                        "textZh": "冒险家沿罗纳道前往莱恩哈特。",
                        "evidenceIds": road_evidence,
                    }
                ],
                "scenes": [
                    {
                        "sceneId": "scene-1-001",
                        "headingZh": "外景 · 罗纳道 · 日",
                        "evidenceIds": road_evidence,
                        "shots": [
                            {
                                "shotId": "shot-1-001",
                                "evidenceIds": road_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家沿罗纳道前行。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": road_evidence,
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "sceneId": "scene-1-002",
                        "headingZh": "外景 · 莱恩哈特 · 日",
                        "evidenceIds": road_evidence,
                        "transition": {
                            "status": "continuous",
                            "textZh": "跟随光晕后，冒险家抵达莱恩哈特。",
                            "evidenceIds": road_evidence,
                            "reasons": ["cause-effect-text"],
                        },
                        "shots": [
                            {
                                "shotId": "shot-1-002",
                                "evidenceIds": road_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家抵达莱恩哈特。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": road_evidence,
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            chronology_dispositions=redirected_q201001_disposition(),
        )

        transition_text = "\n".join(
            scene.get("transition", {}).get("textZh", "")
            for scene in document["scenes"]
        )
        disposition = next(
            item
            for item in document["dispositions"]
            if item["evidenceId"] == "Q201001:summary:0001"
        )

        self.assertNotIn("跟随光晕", transition_text)
        self.assertEqual(1, len(document["scenes"]))
        self.assertEqual("reference-only", disposition["destination"])
        self.assertEqual([], disposition["shotIds"])
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_removed_middle_scene_repairs_surviving_transition(self):
        quests = [
            {
                "questId": 1,
                "title": "道路",
                "evidence": [
                    {
                        "evidenceId": "Q1:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "冒险家沿罗纳道前行。",
                    }
                ],
            },
            {
                "questId": 2,
                "title": "冲突场景",
                "evidence": [
                    {
                        "evidenceId": "Q2:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "虚假的时序冲突场景发生在殿堂。",
                    }
                ],
            },
            {
                "questId": 3,
                "title": "抵达村庄",
                "evidence": [
                    {
                        "evidenceId": "Q3:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "冒险家抵达莱恩哈特。",
                    }
                ],
            },
        ]
        assembly = {
            "titleZh": "道路与村庄",
            "synopsisFacts": [
                {
                    "textZh": "冒险家沿罗纳道抵达莱恩哈特。",
                    "evidenceIds": [
                        "Q1:summary:0001",
                        "Q3:summary:0001",
                    ],
                }
            ],
            "scenes": [
                {
                    "sceneId": "scene-1-001",
                    "headingZh": "外景 · 罗纳道 · 日",
                    "evidenceIds": ["Q1:summary:0001"],
                    "shots": [
                        {
                            "shotId": "shot-1-001",
                            "evidenceIds": ["Q1:summary:0001"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action",
                                    "textZh": "冒险家沿罗纳道前行。",
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q1:summary:0001"],
                                }
                            ],
                        }
                    ],
                },
                {
                    "sceneId": "scene-1-002",
                    "headingZh": "内景 · 虚假殿堂 · 日",
                    "evidenceIds": ["Q2:summary:0001"],
                    "transition": {
                        "status": "inferred",
                        "textZh": "故事转入冲突场景。",
                        "evidenceIds": [
                            "Q1:summary:0001",
                            "Q2:summary:0001",
                        ],
                        "reasons": ["main-group-order"],
                    },
                    "shots": [
                        {
                            "shotId": "shot-1-002",
                            "evidenceIds": ["Q2:summary:0001"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action",
                                    "textZh": "虚假的时序冲突场景发生在殿堂。",
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q2:summary:0001"],
                                }
                            ],
                        }
                    ],
                },
                {
                    "sceneId": "scene-1-003",
                    "headingZh": "外景 · 莱恩哈特 · 日",
                    "evidenceIds": ["Q3:summary:0001"],
                    "transition": {
                        "status": "continuous",
                        "textZh": "冲突场景后，冒险家直接抵达莱恩哈特。",
                        "evidenceIds": [
                            "Q2:summary:0001",
                            "Q3:summary:0001",
                        ],
                        "reasons": ["cause-effect-text"],
                    },
                    "shots": [
                        {
                            "shotId": "shot-1-003",
                            "evidenceIds": ["Q3:summary:0001"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action",
                                    "textZh": "冒险家抵达莱恩哈特。",
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q3:summary:0001"],
                                }
                            ],
                        }
                    ],
                },
            ],
        }
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "道路与村庄",
                "questIds": [1, 2, 3],
            },
            quests=quests,
            cutscenes=[],
            assembly=assembly,
            chronology_dispositions={
                "Q2:summary:0001": {
                    "destination": "reference-only",
                    "reasonZh": "该场景与更强来源时序冲突。",
                    "chronologyStatus": "source-chronology-conflict",
                }
            },
        )

        self.assertEqual(
            ["scene-1-001", "scene-1-003"],
            [scene["sceneId"] for scene in document["scenes"]],
        )
        transition = document["scenes"][1]["transition"]
        self.assertEqual("discontinuous", transition["status"])
        self.assertEqual(["main-group-order"], transition["reasons"])
        self.assertEqual(
            ["Q1:summary:0001", "Q3:summary:0001"],
            transition["evidenceIds"],
        )
        self.assertIn("未通过叙事证据校验", transition["textZh"])
        self.assertEqual(
            "discontinuity",
            document["scenes"][1]["shots"][0]["blocks"][0]["type"],
        )
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_actionless_removed_scene_uses_neutral_repair_wording(self):
        quests = [
            {
                "questId": 1,
                "title": "道路",
                "evidence": [
                    {
                        "evidenceId": "Q1:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "冒险家沿罗纳道前行。",
                    }
                ],
            },
            {
                "questId": 2,
                "title": "中间标题",
                "evidence": [
                    {
                        "evidenceId": "Q2:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "中间标题。",
                    }
                ],
            },
            {
                "questId": 3,
                "title": "抵达村庄",
                "evidence": [
                    {
                        "evidenceId": "Q3:summary:0001",
                        "kind": "summary",
                        "normalizedChinese": "冒险家抵达莱恩哈特。",
                    }
                ],
            },
        ]
        assembly = {
            "titleZh": "道路与村庄",
            "synopsisFacts": [
                {
                    "textZh": "冒险家沿罗纳道抵达莱恩哈特。",
                    "evidenceIds": [
                        "Q1:summary:0001",
                        "Q3:summary:0001",
                    ],
                }
            ],
            "scenes": [
                {
                    "sceneId": "scene-1-001",
                    "headingZh": "外景 · 罗纳道 · 日",
                    "evidenceIds": ["Q1:summary:0001"],
                    "shots": [
                        {
                            "shotId": "shot-1-001",
                            "evidenceIds": ["Q1:summary:0001"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action",
                                    "textZh": "冒险家沿罗纳道前行。",
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q1:summary:0001"],
                                }
                            ],
                        }
                    ],
                },
                {
                    "sceneId": "scene-1-002",
                    "headingZh": "场景 · 中间标题 · 日",
                    "evidenceIds": ["Q2:summary:0001"],
                    "transition": {
                        "status": "inferred",
                        "textZh": "故事转入中间标题。",
                        "evidenceIds": [
                            "Q1:summary:0001",
                            "Q2:summary:0001",
                        ],
                        "reasons": ["main-group-order"],
                    },
                    "shots": [
                        {
                            "shotId": "shot-1-002",
                            "evidenceIds": ["Q2:summary:0001"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "fact",
                                    "textZh": "中间标题。",
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q2:summary:0001"],
                                }
                            ],
                        }
                    ],
                },
                {
                    "sceneId": "scene-1-003",
                    "headingZh": "外景 · 莱恩哈特 · 日",
                    "evidenceIds": ["Q3:summary:0001"],
                    "transition": {
                        "status": "continuous",
                        "textZh": "中间标题后，冒险家抵达莱恩哈特。",
                        "evidenceIds": [
                            "Q2:summary:0001",
                            "Q3:summary:0001",
                        ],
                        "reasons": ["cause-effect-text"],
                    },
                    "shots": [
                        {
                            "shotId": "shot-1-003",
                            "evidenceIds": ["Q3:summary:0001"],
                            "characterProposals": [],
                            "blocks": [
                                {
                                    "type": "action",
                                    "textZh": "冒险家抵达莱恩哈特。",
                                    "speakerZh": None,
                                    "mode": "verbatim",
                                    "evidenceIds": ["Q3:summary:0001"],
                                }
                            ],
                        }
                    ],
                },
            ],
        }

        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "道路与村庄",
                "questIds": [1, 2, 3],
            },
            quests=quests,
            cutscenes=[],
            assembly=assembly,
        )

        transition = document["scenes"][1]["transition"]
        marker = document["scenes"][1]["shots"][0]["blocks"][0]
        self.assertIn("未通过叙事证据校验", transition["textZh"])
        self.assertNotIn("时序冲突", transition["textZh"])
        self.assertNotIn(
            "时序冲突",
            marker["provenance"]["adaptation"]["noteZh"],
        )
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_adjacent_transition_citing_excluded_evidence_is_filtered(self):
        quests = chronology_place_quests()[:1]
        road_evidence = ["Q201001:stageObjective:0001"]
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "转场证据过滤",
                "questIds": [201001],
            },
            quests=quests,
            cutscenes=[],
            assembly={
                "titleZh": "转场证据过滤",
                "synopsisFacts": [
                    {
                        "textZh": "冒险家沿罗纳道前往莱恩哈特。",
                        "evidenceIds": road_evidence,
                    }
                ],
                "scenes": [
                    {
                        "sceneId": "scene-1-001",
                        "headingZh": "外景 · 罗纳道 · 日",
                        "evidenceIds": road_evidence,
                        "shots": [
                            {
                                "shotId": "shot-1-001",
                                "evidenceIds": road_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家沿罗纳道前行。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": road_evidence,
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "sceneId": "scene-1-002",
                        "headingZh": "外景 · 莱恩哈特 · 日",
                        "evidenceIds": road_evidence,
                        "transition": {
                            "status": "continuous",
                            "textZh": "冒险家抵达莱恩哈特。",
                            "evidenceIds": [
                                "Q201001:summary:0001",
                                *road_evidence,
                            ],
                            "reasons": ["cause-effect-text"],
                        },
                        "shots": [
                            {
                                "shotId": "shot-1-002",
                                "evidenceIds": road_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家抵达莱恩哈特。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": road_evidence,
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            chronology_dispositions=redirected_q201001_disposition(),
        )

        self.assertEqual(1, len(document["scenes"]))

    def test_unsupported_partial_excluded_place_removes_malformed_heading(self):
        quests = chronology_place_quests()[:1]
        road_evidence = ["Q201001:stageObjective:0001"]
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "地点过滤",
                "questIds": [201001],
            },
            quests=quests,
            cutscenes=[],
            assembly={
                "titleZh": "地点过滤",
                "synopsisFacts": [
                    {
                        "textZh": "冒险家沿罗纳道前行。",
                        "evidenceIds": road_evidence,
                    }
                ],
                "scenes": [
                    {
                        "sceneId": "scene-1-001",
                        "headingZh": "外景 · 罗纳道 · 日",
                        "evidenceIds": road_evidence,
                        "shots": [
                            {
                                "shotId": "shot-1-001",
                                "evidenceIds": road_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家沿罗纳道前行。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": road_evidence,
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "sceneId": "scene-1-002",
                        "headingZh": "内景 · 古老的圣疗殿堂内部 · 日",
                        "evidenceIds": road_evidence,
                        "transition": {
                            "status": "continuous",
                            "textZh": "冒险家继续前行。",
                            "evidenceIds": road_evidence,
                            "reasons": ["cause-effect-text"],
                        },
                        "shots": [
                            {
                                "shotId": "shot-1-002",
                                "evidenceIds": road_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家继续沿道路前行。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": road_evidence,
                                    }
                                ],
                            }
                        ],
                    },
                ],
            },
            chronology_dispositions=redirected_q201001_disposition(),
        )

        headings = [scene["headingZh"] for scene in document["scenes"]]
        self.assertNotIn("内景 · 古老的圣疗殿堂内部 · 日", headings)
        self.assertEqual(["外景 · 罗纳道 · 日"], headings)
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_allowed_evidence_preserves_legitimate_later_cathedral_text(self):
        quests = chronology_place_quests()
        place_evidence = [
            "Q203005:stageObjective:0001",
            "Q203002:summary:0001",
        ]
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "合法地点保留",
                "questIds": [201001, 203005, 203002],
            },
            quests=quests,
            cutscenes=[],
            assembly={
                "titleZh": "合法地点保留",
                "synopsisFacts": [
                    {
                        "textZh": "冒险家前往古老圣疗殿堂。",
                        "evidenceIds": ["Q203005:stageObjective:0001"],
                    }
                ],
                "scenes": [
                    {
                        "sceneId": "scene-1-001",
                        "headingZh": "外景 · 罗纳道 · 日",
                        "evidenceIds": [
                            "Q201001:stageObjective:0001"
                        ],
                        "shots": [
                            {
                                "shotId": "shot-1-001",
                                "evidenceIds": [
                                    "Q201001:stageObjective:0001"
                                ],
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": "冒险家沿罗纳道前行。",
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": [
                                            "Q201001:stageObjective:0001"
                                        ],
                                    }
                                ],
                            }
                        ],
                    },
                    {
                        "sceneId": "scene-1-002",
                        "headingZh": "内景 · 古老圣疗殿堂 · 日",
                        "evidenceIds": place_evidence,
                        "transition": {
                            "status": "continuous",
                            "textZh": "冒险家沿山路抵达圣疗殿堂。",
                            "evidenceIds": [
                                "Q201001:stageObjective:0001",
                                "Q203005:stageObjective:0001"
                            ],
                            "reasons": ["cause-effect-text"],
                        },
                        "shots": [
                            {
                                "shotId": "shot-1-002",
                                "evidenceIds": place_evidence,
                                "characterProposals": [],
                                "blocks": [
                                    {
                                        "type": "action",
                                        "textZh": (
                                            "冒险家进入古老圣疗殿堂，"
                                            "发现青爪团正在战斗。"
                                        ),
                                        "speakerZh": None,
                                        "mode": "adapted",
                                        "evidenceIds": [
                                            "Q203002:summary:0001"
                                        ],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            },
            chronology_dispositions=redirected_q201001_disposition(),
        )

        visible_text = "\n".join(
            [
                document["synopsisZh"],
                *[
                    scene["headingZh"]
                    for scene in document["scenes"]
                ],
                *[
                    block["textZh"]
                    for scene in document["scenes"]
                    for shot in scene["shots"]
                    for block in shot["blocks"]
                ],
            ]
        )
        self.assertIn("内景 · 古老圣疗殿堂 · 日", visible_text)
        self.assertIn("冒险家进入古老圣疗殿堂", visible_text)
        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=index_main_evidence(quests, []),
            ),
        )

    def test_builds_continuous_cliff_rescue_as_authored_screenplay(self):
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "钥之石板与边境灾祸",
                "questIds": [201002, 201003],
            },
            quests=cliff_rescue_quests(),
            cutscenes=[],
            assembly=cliff_rescue_assembly(),
        )
        text = "\n".join(
            block["textZh"]
            for scene in document["scenes"]
            for shot in scene["shots"]
            for block in shot["blocks"]
        )

        self.assertIn("悬崖", text)
        self.assertIn("拽", text)
        self.assertIn("大殿堂", text)
        self.assertNotIn("点击", text)
        self.assertEqual(
            "continuous",
            document["scenes"][1]["transition"]["status"],
        )
        self.assertEqual(
            ["cause-effect-text"],
            document["scenes"][1]["transition"]["reasons"],
        )

    def test_builds_merged_scene_with_cn_character_and_no_gameplay_text(self):
        quests = quest_fixtures()
        cutscenes = cutscene_fixtures()
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "钥之石板与边境灾祸",
                "questIds": [202001, 202002],
            },
            quests=quests,
            cutscenes=cutscenes,
            assembly=assembly_fixture(),
        )

        self.assertLess(len(document["scenes"]), len(document["questIds"]))
        shot = document["scenes"][0]["shots"][0]
        self.assertEqual("艾伦", shot["characters"][0]["displayName"])
        self.assertTrue(
            all(
                "点击" not in block["textZh"]
                and "传送点" not in block["textZh"]
                for block in shot["blocks"]
            )
        )

    def test_preserves_cutscene_order_and_marks_quest_compression(self):
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "钥之石板与边境灾祸",
                "questIds": [202001, 202002],
            },
            quests=quest_fixtures(),
            cutscenes=cutscene_fixtures(),
            assembly=assembly_fixture(),
        )
        blocks = document["scenes"][0]["shots"][0]["blocks"]
        cutscene_blocks = [
            block
            for block in blocks
            if block["provenance"]["evidenceIds"][0].startswith("C")
        ]
        compressed = next(
            block
            for block in blocks
            if set(block["provenance"]["evidenceIds"])
            == {
                "Q202001:dialogue:0001",
                "Q202002:dialogue:0001",
            }
        )

        self.assertEqual(
            ["石板上写着。", "方舟就在前方。"],
            [block["textZh"] for block in cutscene_blocks],
        )
        self.assertEqual("adapted", compressed["provenance"]["mode"])
        self.assertEqual(
            ["compression"],
            compressed["provenance"]["adaptation"]["kinds"],
        )

    def test_document_passes_main_contract_with_full_dispositions(self):
        quests = quest_fixtures()
        cutscenes = cutscene_fixtures()
        document = build_main_document(
            storyline={
                "storylineId": "1",
                "groupIds": [1],
                "slug": "1",
                "displayTitle": "钥之石板与边境灾祸",
                "questIds": [202001, 202002],
            },
            quests=quests,
            cutscenes=cutscenes,
            assembly=assembly_fixture(),
        )
        evidence_index = index_main_evidence(quests, cutscenes)

        self.assertEqual(
            [],
            validate_main_document(
                document,
                evidence_index=evidence_index,
            ),
        )


if __name__ == "__main__":
    unittest.main()
