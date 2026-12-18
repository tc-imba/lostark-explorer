"""Export per-dungeon dialogue and voice data from a quest-export JSON.

Groups quests by main-group (story arc / dungeon chapter) and writes one JSON
file per group to the output directory.  Quests that belong to no main group
are collected into a separate ``group_unassigned.json`` file.

Usage::

    python -m scripts.story_data.export_dungeon_dialogues \\
        --input quests.json \\
        --output-dir dungeons/

Output layout::

    dungeons/
        group_4.json
        group_5.json
        ...
        group_unassigned.json   # side/misc quests

Each file schema::

    {
      "groupId": 4,             # null for unassigned
      "questIds": [817001, ...],
      "scenes": [
        {
          "questId": 817001,
          "questTitle": "string | null",
          "lines": [
            {
              "key": "que.817001.talk_01_01",
              "kind": "talk",          # talk | balloon | popup | choice | other
              "speaker": "npc_token",  # empty string if not derivable from sound
              "chinese": "string | null",
              "korean": "string | null",
              "sound": "string"        # Wwise event name, empty if absent
            }
          ]
        }
      ]
    }
"""

from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from scripts.story_data.transform_quests import clean_text


_SPEAKER_TOKEN_RE = re.compile(
    r"(?:^|\.)([^.]+?)_que_\d+_(?:talk|balloon|pop|popup)_",
    re.IGNORECASE,
)

_NARRATIVE_KINDS = {"talk", "balloon", "popup", "choice", "other"}


def _speaker_token(sound: str) -> str:
    if not sound:
        return ""
    match = _SPEAKER_TOKEN_RE.search(sound)
    return match.group(1).casefold() if match else ""


def _quest_title(quest: dict[str, Any]) -> str | None:
    for text in quest.get("texts") or []:
        if text.get("kind") == "title":
            chinese = text.get("chinese") or ""
            cleaned = clean_text(chinese)
            if cleaned:
                return cleaned
    return None


def _extract_lines(quest: dict[str, Any]) -> list[dict[str, Any]]:
    lines = []
    for text in quest.get("texts") or []:
        kind = (text.get("kind") or "other").lower()
        if kind not in _NARRATIVE_KINDS:
            continue

        chinese_raw = text.get("chinese") or ""
        korean_raw = text.get("korean") or ""
        sound = text.get("sound") or ""

        chinese = clean_text(chinese_raw) if chinese_raw else None
        korean = korean_raw.strip() if korean_raw else None

        if not chinese and not korean:
            continue

        lines.append({
            "key": text["key"],
            "kind": kind,
            "speaker": _speaker_token(sound),
            "chinese": chinese,
            "korean": korean,
            "sound": sound,
        })
    return lines


def _build_groups(quests: list[dict[str, Any]]) -> dict[int | None, list[dict[str, Any]]]:
    """Map each quest to its first main-group ID (None = unassigned)."""
    groups: dict[int | None, list[dict[str, Any]]] = defaultdict(list)
    for quest in quests:
        group_ids = quest.get("mainGroupIds") or []
        group_key: int | None = group_ids[0] if group_ids else None
        groups[group_key].append(quest)
    return groups


def _build_group_document(
    group_id: int | None,
    quests: list[dict[str, Any]],
) -> dict[str, Any]:
    scenes = []
    for quest in quests:
        lines = _extract_lines(quest)
        if not lines:
            continue
        scenes.append({
            "questId": quest["questId"],
            "questTitle": _quest_title(quest),
            "lines": lines,
        })

    return {
        "groupId": group_id,
        "questIds": [q["questId"] for q in quests],
        "scenes": scenes,
    }


def _output_filename(group_id: int | None) -> str:
    return f"group_{group_id}.json" if group_id is not None else "group_unassigned.json"


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
            newline="\n",
        )
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def export_dungeon_dialogues(
    input_path: Path,
    output_dir: Path,
) -> dict[str, int]:
    with input_path.open("r", encoding="utf-8-sig") as f:
        source = json.load(f)

    if not isinstance(source.get("quests"), list):
        raise ValueError("输入 JSON 必须包含 quests 数组")

    quests = source["quests"]
    groups = _build_groups(quests)

    files_written = 0
    total_scenes = 0
    total_lines = 0

    for group_id, group_quests in sorted(
        groups.items(), key=lambda kv: (kv[0] is None, kv[0])
    ):
        doc = _build_group_document(group_id, group_quests)
        out_path = output_dir / _output_filename(group_id)
        _write_json_atomic(out_path, doc)
        files_written += 1
        total_scenes += len(doc["scenes"])
        total_lines += sum(len(s["lines"]) for s in doc["scenes"])

    return {
        "files": files_written,
        "scenes": total_scenes,
        "lines": total_lines,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="按副本/主线篇章导出台词和配音数据"
    )
    parser.add_argument("--input", required=True, help="quest-export 生成的 JSON 文件")
    parser.add_argument("--output-dir", required=True, help="输出文件夹（每个副本一个 JSON）")
    return parser


def main() -> int:
    args = _build_parser().parse_args()
    input_path = Path(args.input).resolve()
    output_dir = Path(args.output_dir).resolve()

    if not input_path.exists():
        print(f"错误：输入文件不存在：{input_path}")
        return 1

    counts = export_dungeon_dialogues(input_path, output_dir)
    print(
        f"完成：{counts['files']} 个副本文件，"
        f"{counts['scenes']} 个场景，"
        f"{counts['lines']} 条台词"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
