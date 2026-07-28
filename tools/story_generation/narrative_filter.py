"""Deterministically separate narrative evidence from gameplay instructions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from tools.story_generation.corpus import clean_text


Destination = Literal[
    "narrative",
    "gameplay-only",
    "reference-only",
    "duplicate",
]

NARRATIVE_FILTER_VERSION = "narrative-filter-v2"

GAMEPLAY_LINE_RULES = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"位置查看",
        r"点击.+按钮",
        r"点击.+后",
        r"点击(?:可以)?打开.{0,12}(?:菜单|窗口|地图|界面|列表|标签|项目)",
        r"(?:再次|重新|随便|集中|连续|现在|下面)?点击"
        r"(?:一下|这里|.{0,12}(?:技能|按键|鼠标|位置|开关))",
        r"(?:在)?地图(?:中|上).{0,16}点击",
        r"(?:单击|双击).{0,12}(?:鼠标|按键|位置|这里)",
        r"按下?.{0,8}[A-Z0-9]+键",
        r"按下(?:数字键|按键|.{0,12}键|按钮|快速移动|连击技能|吟唱技能)",
        r"(?:再次|重新|连续|再)按(?:下)?.{0,12}(?:键|按钮)",
        r"快捷键",
        r"传送点",
        r"道具等级",
        r"打开(?:背包|任务窗口|地图)",
        r"申请加入.{0,8}公会",
        r"(?:搜索|查看).{0,8}公会(?:名字|信息|推荐|目录)",
        r"参加投票键",
        r"任务背包",
        r"领取(?:奖励|任务)",
        r"使用.+技能",
        r"使用.+药水类物品",
        r"装备.+道具",
        r"达到\d+级",
        r"完成\d+次",
        r"任务成功",
        r"任务失败",
    )
)

PLOT_ACTION_RULES = tuple(
    re.compile(pattern)
    for pattern in (
        r"击退",
        r"击败",
        r"取得",
        r"夺回",
        r"救出",
        r"阻止",
        r"摧毁",
        r"逃离",
        r"牺牲",
        r"死亡",
        r"抵达",
        r"赶往",
        r"离开",
        r"带着",
        r"发现",
        r"揭开",
    )
)


@dataclass(frozen=True, slots=True)
class EvidenceClassification:
    destination: Destination
    narrative_role: str | None
    retained_text_zh: str
    reason_zh: str


def _source_text(item: dict) -> str:
    for key in ("normalizedChinese", "textZh", "rawChinese"):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return clean_text(value)
    return ""


def _is_gameplay_line(line: str) -> bool:
    return any(pattern.search(line) for pattern in GAMEPLAY_LINE_RULES)


def contains_gameplay_instruction(text: str) -> bool:
    return any(
        _is_gameplay_line(line.strip())
        for line in clean_text(text).splitlines()
        if line.strip()
    )


def _retained_lines(text: str) -> tuple[list[str], int]:
    retained: list[str] = []
    removed = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if _is_gameplay_line(stripped):
            removed += 1
        else:
            retained.append(stripped)
    return retained, removed


def classify_evidence(item: dict) -> EvidenceClassification:
    """Classify one evidence item without inventing narrative actions."""
    text = _source_text(item)
    kind = str(item.get("kind") or "other")
    source_type = str(item.get("sourceType") or "quest")

    if item.get("duplicateOf"):
        return EvidenceClassification(
            destination="duplicate",
            narrative_role=None,
            retained_text_zh="",
            reason_zh="该来源与另一条已保留证据重复。",
        )
    if not text:
        return EvidenceClassification(
            destination="reference-only",
            narrative_role=None,
            retained_text_zh="",
            reason_zh="来源没有可显示的国服文本。",
        )
    if source_type == "cutscene" and kind == "dialogue":
        return EvidenceClassification(
            destination="narrative",
            narrative_role="dialogue",
            retained_text_zh=text,
            reason_zh="已确认过场对白按国服原文进入叙事候选。",
        )

    retained, removed_count = _retained_lines(text)
    retained_text = "\n".join(retained)
    if not retained:
        return EvidenceClassification(
            destination="gameplay-only",
            narrative_role=None,
            retained_text_zh="",
            reason_zh="文本仅包含 UI、按键、传送、等级或操作说明。",
        )

    if kind == "title":
        return EvidenceClassification(
            destination="reference-only",
            narrative_role=None,
            retained_text_zh=retained_text,
            reason_zh="任务标题用于定位和场景命名，不直接构成剧本内容。",
        )
    if kind == "storyNode":
        return EvidenceClassification(
            destination="reference-only",
            narrative_role=None,
            retained_text_zh=retained_text,
            reason_zh="任务目标只作为剧情参考，不能直接改写为电影动作。",
        )

    role_by_kind = {
        "dialogue": "dialogue",
        "choice": "choice",
        "visual": "visual",
        "result": "plot-action",
        "failure": "plot-result",
        "summary": "plot-action",
        "other": "fact",
    }
    narrative_role = role_by_kind.get(kind, "fact")
    if kind == "summary" and not any(
        pattern.search(retained_text) for pattern in PLOT_ACTION_RULES
    ):
        narrative_role = "fact"
    reason = "文本包含可引用的剧情事实或对白。"
    if removed_count:
        reason = "已移除混合文本中的玩法说明，保留剧情部分。"
    return EvidenceClassification(
        destination="narrative",
        narrative_role=narrative_role,
        retained_text_zh=retained_text,
        reason_zh=reason,
    )
