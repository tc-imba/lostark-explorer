import argparse
import html
import json
import re
from pathlib import Path


_PC_NAME_RE = re.compile(r"<\$\s*pcname\s*/?\s*>", re.IGNORECASE)
_ACTION_MACRO_RE = re.compile(r"<\$\s*macro\b[^>]*>", re.IGNORECASE)
_HOTKEY_MACRO_RE = re.compile(r"<\$\s*hotkey[^>]*>", re.IGNORECASE)
_OTHER_MACRO_RE = re.compile(r"<\$[^>]*>", re.IGNORECASE)
_BREAK_RE = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
_NEXT_RE = re.compile(r"<\s*/?\s*next\s*>", re.IGNORECASE)
_PARAGRAPH_CLOSE_RE = re.compile(r"<\s*/\s*p\s*>", re.IGNORECASE)
_IMAGE_RE = re.compile(r"<\s*img\b[^>]*>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_HORIZONTAL_SPACE_RE = re.compile(r"[^\S\r\n]+")
_SPACE_AROUND_NEWLINE_RE = re.compile(r" *\n *")
_EXCESS_NEWLINES_RE = re.compile(r"\n{3,}")
_SPEAKER_TOKEN_RE = re.compile(
    r"(?:^|\.)([^.]+?)_que_\d+_(?:talk|balloon|pop|popup)_",
    re.IGNORECASE,
)
_CHOICE_RE = re.compile(
    r"^(?:\[[^\]]*选择[^\]]*\]\s*)?"
    r"(?:询问|表示|说自己|介绍自己|答应|拒绝|出示|结束谈话|"
    r"把.+(?:交给|贴|放|递给)|关于)",
)
_UI_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"道具等级",
        r"任务成功",
        r"任务失败",
        r"混沌地牢",
        r"好感度.*增加后",
        r"打开背包",
        r"背包里",
        r"任务背包",
        r"背包窗口",
        r"快捷键",
        r"按下.+键",
        r"点击.+按钮",
        r"完成.+任务.+才能",
        r"执行.+任务期间",
        r"才能执行任务",
        r"\d+分钟后失效",
    )
)
_GENERIC_SUCCESS = {"任务成功", "任务完成", "完成任务"}


def clean_text(value: str) -> str:
    """Convert localized game markup to compact, readable Chinese plain text."""
    if not value:
        return ""

    text = html.unescape(value).replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\xa0", " ")
    text = _PC_NAME_RE.sub("主角", text)
    text = _ACTION_MACRO_RE.sub("（动作）", text)
    text = _HOTKEY_MACRO_RE.sub("", text)
    text = _OTHER_MACRO_RE.sub("", text)
    text = _IMAGE_RE.sub("", text)
    text = _NEXT_RE.sub("\n\n", text)
    text = _BREAK_RE.sub("\n", text)
    text = _PARAGRAPH_CLOSE_RE.sub("\n", text)
    text = _TAG_RE.sub("", text)
    text = _HORIZONTAL_SPACE_RE.sub(" ", text)
    text = _SPACE_AROUND_NEWLINE_RE.sub("\n", text)
    text = _EXCESS_NEWLINES_RE.sub("\n\n", text)
    return text.strip()


def _append_unique(items: list[str], value: str) -> None:
    if value and value not in items:
        items.append(value)


def _is_ui_material(raw_text: str, cleaned_text: str) -> bool:
    if re.search(r"<\$\s*hotkey", raw_text, re.IGNORECASE):
        return True
    return any(pattern.search(cleaned_text) for pattern in _UI_PATTERNS)


def _is_player_choice(text: str) -> bool:
    return bool(_CHOICE_RE.search(text))


def _clean_summary_text(raw_text: str) -> str:
    cleaned = clean_text(raw_text)
    kept_lines = []
    for line in cleaned.splitlines():
        stripped = line.strip()
        if stripped and any(pattern.search(stripped) for pattern in _UI_PATTERNS):
            continue
        kept_lines.append(stripped)

    result = "\n".join(kept_lines)
    result = _EXCESS_NEWLINES_RE.sub("\n\n", result)
    return result.strip()


def _speaker_token(sound: str) -> str:
    if not sound:
        return ""
    match = _SPEAKER_TOKEN_RE.search(sound)
    return match.group(1).casefold() if match else ""


def _extract_material(quest: dict) -> dict:
    material = {
        "title": "",
        "summary": "",
        "beats": [],
        "dialogue": [],
        "choices": [],
        "visuals": [],
        "outcome": "",
        "script": [],
    }
    speaker_aliases: dict[str, str] = {}
    script_seen: set[tuple[str, str, str]] = set()

    for row in quest.get("texts") or []:
        raw_text = row.get("chinese") or ""
        text = clean_text(raw_text)
        if not text:
            continue

        kind = row.get("kind") or ""
        if kind == "summary":
            summary = _clean_summary_text(raw_text)
            if summary and not material["summary"]:
                material["summary"] = summary
            continue
        if _is_ui_material(raw_text, text):
            continue

        if kind == "title":
            if not material["title"]:
                material["title"] = text
            continue
        if kind == "stageObjective":
            _append_unique(material["beats"], text)
            continue
        if kind == "success":
            if text not in _GENERIC_SUCCESS and not material["outcome"]:
                material["outcome"] = text
            continue
        if kind == "choice" or (kind == "talk" and _is_player_choice(text)):
            _append_unique(material["choices"], text)
            continue
        if kind in {"talk", "balloon"}:
            _append_unique(material["dialogue"], text)
            script_type = "对白" if kind == "talk" else "环境对白"
            speaker = ""
            token = _speaker_token(row.get("sound") or "")
            if token:
                if token not in speaker_aliases:
                    speaker_aliases[token] = f"角色{len(speaker_aliases) + 1}"
                speaker = speaker_aliases[token]
            signature = (script_type, speaker, text)
            if signature not in script_seen:
                entry = {"type": script_type}
                if speaker:
                    entry["speaker"] = speaker
                entry["text"] = text
                material["script"].append(entry)
                script_seen.add(signature)
            continue
        if kind in {"popup", "other"}:
            _append_unique(material["visuals"], text)

    return material


def to_minimal_record(quest: dict) -> dict:
    """Create a compact Chinese-only record suitable for retrieval and RAG."""
    material = _extract_material(quest)
    record = {
        "id": quest["questId"],
        "main": bool(quest.get("isMainStoryInferred")),
    }
    optional_values = (
        ("groups", quest.get("mainGroupIds") or []),
        ("next", quest.get("referencedQuestIds") or []),
        ("title", material["title"]),
        ("summary", material["summary"]),
        ("beats", material["beats"]),
        ("dialogue", material["dialogue"]),
        ("choices", material["choices"]),
        ("visuals", material["visuals"]),
        ("outcome", material["outcome"]),
    )
    for key, value in optional_values:
        if value:
            record[key] = value
    return record


def to_writing_record(quest: dict) -> dict:
    """Create a main-story record organized for screenwriting and shot planning."""
    material = _extract_material(quest)
    record = {"id": quest["questId"]}
    optional_values = (
        ("arc", quest.get("mainGroupIds") or []),
        ("next", quest.get("referencedQuestIds") or []),
        ("title", material["title"]),
        ("premise", material["summary"]),
        ("plot", material["beats"]),
        ("script", material["script"]),
        ("choices", material["choices"]),
        ("visuals", material["visuals"]),
        ("outcome", material["outcome"]),
    )
    for key, value in optional_values:
        if value:
            record[key] = value
    return record


def _write_jsonl(path: Path, records) -> int:
    count = 0
    with path.open("w", encoding="utf-8", newline="\n") as output:
        for record in records:
            output.write(
                json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            )
            output.write("\n")
            count += 1
    return count


def transform_file(input_path, all_output_path, main_output_path) -> dict[str, int]:
    """Transform a verified quest JSON export into two deterministic JSONL files."""
    input_path = Path(input_path).resolve()
    all_output_path = Path(all_output_path).resolve()
    main_output_path = Path(main_output_path).resolve()
    if len({input_path, all_output_path, main_output_path}) != 3:
        raise ValueError("输入文件与两个输出文件必须使用不同路径")

    with input_path.open("r", encoding="utf-8-sig") as source_file:
        source = json.load(source_file)
    if not isinstance(source, dict) or not isinstance(source.get("quests"), list):
        raise ValueError("输入 JSON 必须包含 quests 数组")

    quests = source["quests"]
    for quest in quests:
        if not isinstance(quest, dict) or "questId" not in quest:
            raise ValueError("每个任务必须是包含 questId 的对象")

    all_output_path.parent.mkdir(parents=True, exist_ok=True)
    main_output_path.parent.mkdir(parents=True, exist_ok=True)
    all_temp_path = all_output_path.with_name(all_output_path.name + ".tmp")
    main_temp_path = main_output_path.with_name(main_output_path.name + ".tmp")

    try:
        all_count = _write_jsonl(
            all_temp_path, (to_minimal_record(quest) for quest in quests)
        )
        main_count = _write_jsonl(
            main_temp_path,
            (
                to_writing_record(quest)
                for quest in quests
                if quest.get("isMainStoryInferred")
            ),
        )
        all_temp_path.replace(all_output_path)
        main_temp_path.replace(main_output_path)
    except BaseException:
        all_temp_path.unlink(missing_ok=True)
        main_temp_path.unlink(missing_ok=True)
        raise

    return {"all": all_count, "main": main_count}


def write_readme(path, counts: dict[str, int]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    content = f"""# 《失落的方舟》中文剧情数据集

本目录包含两份 UTF-8 JSONL 数据。每行是一个完整任务对象，可逐行读取、切块、建立向量索引，避免一次加载整个数据集。

## 文件

- `lostark-story-all.zh.jsonl`：全部 {counts['all']} 个任务。用于剧情检索、世界观查询和支线素材挖掘。
- `lostark-story-main.zh.jsonl`：{counts['main']} 个推断主线任务。用于长篇故事、剧集分集、对白改写和视频镜头规划。

## 完整任务字段

- `id`：任务编号。
- `main`：是否属于推断主线。
- `groups`：主线篇章编号；为空时省略。
- `next`：源任务引用的后续任务编号；它是关系线索，不保证都是严格的下一幕。
- `title`、`summary`：标题与剧情摘要。
- `beats`：按本地化键顺序排列的任务目标，可作为剧情节点。
- `dialogue`：去除技术信息后的对白文本。
- `choices`：玩家询问、回答或动作选择。
- `visuals`：旁白、文件、环境描述等可视化素材。
- `outcome`：非通用的任务结果。

## 主线写作字段

- `arc`：主线篇章编号。
- `premise`：本任务的故事前提。
- `plot`：可用于场景拆分的剧情节点。
- `script`：结构化对白；`type` 为“对白”或“环境对白”。
- `speaker`：仅在音频标识可可靠区分角色时生成“角色1、角色2……”；编号只在当前任务内有效，不代表真实角色名。
- `choices`、`visuals`、`outcome`：分别用于互动改编、视觉提示和场景收束。

## 清洗规则与限制

- 已移除韩文、源路径、本地化键、音频事件名、引用标记、空字段和通用“任务成功”。
- 已清理颜色、段落、图片、快捷键等游戏标签；玩家名统一为“主角”。
- 已过滤明显的等级、背包、按钮、好感度等玩法提示。
- `main` 来自任务引用关系推断，并非游戏内官方主线标签。
- 任务目标、对白和环境文本在源文件中按类别与键排序，不能视为完整可靠的镜头时间线。创作时以 `summary/premise` 和 `beats/plot` 决定顺序，再从对白与视觉素材中选取内容。
"""
    path.write_text(content, encoding="utf-8", newline="\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="将任务导出转换为中文剧情写作 JSONL 数据集"
    )
    parser.add_argument("--input", required=True, help="原始任务 JSON")
    parser.add_argument("--all-output", required=True, help="全部任务 JSONL")
    parser.add_argument("--main-output", required=True, help="主线写作 JSONL")
    parser.add_argument("--readme-output", required=True, help="中文格式说明")
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    counts = transform_file(args.input, args.all_output, args.main_output)
    write_readme(args.readme_output, counts)
    print(f"全部任务：{counts['all']}；推断主线：{counts['main']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
