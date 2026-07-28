"""Parse .loa quest binary files to extract stage structure.

LOA binary format (little-endian):
  [0x00]  float32  = 1.0  (format version sentinel)
  [0x04]  uint32   = 1    (reserved)
  [0x08]  uint32   = quest ID
  [0x0C]  uint32   = total sequencer block count (StageStart + StageStep*N + StageEnd)

  Body: a flat sequence of length-prefixed C-strings (CEF class names) interleaved with
  opaque binary data.  The scanner ignores the binary payloads and uses class-name
  offsets as structural anchors.

Extracted per quest:
  - questId           (int)
  - stageCount        (int, number of StageStep blocks = hdr[12] - 2)
  - stages[]          ordered list of stage descriptors
      - index         (1-based)
      - endCondition  (str)   CEFQuestOption_End_* type name, short form
      - offers        (list)  CEFQuestOption_Offer_* / Remove_* type names
      - failCondition (str)   CEFQuestOption_Fail_* type name if present
      - locKeys       (list)  que.<id>.NN_NN objective keys in file order
  - titleKey          (str)  que.<id>.title
  - summaryKey        (str)  que.<id>.summary
  - successKey        (str)  que.<id>.success
  - startConditions   (list) CEFQuestStartCondition_* type names
  - referencedQuestIds (list[int]) from the file tail (320-byte window)
"""

from __future__ import annotations

import struct
from pathlib import Path
from typing import Any

from scripts.story_data.loa_tokens import BinaryCursor, scan_length_prefixed_ascii


# ── Constants ─────────────────────────────────────────────────────────────────

_HEADER_SIZE = 16
_REF_TAIL_BYTES = 320
_MIN_STR_LEN = 4
_MAX_STR_LEN = 120

RELATION_TYPES = {
    "CEFQuestStartCondition_PrecedeQuest": "precede",
    "CEFQuestStartCondition_ChoicePrecedeQuest": "choice-precede",
    "CEFQuestStartCondition_ProgressQuest": "progress",
    "CEFQuestStartCondition_NoneProgressQuest": "none-progress",
    "CEFQuestStartCondition_IncompleteQuest": "incomplete",
    "CEFQuestStartCondition_ExclusiveQuest": "exclusive",
}


# ── Low-level scanner ─────────────────────────────────────────────────────────

def _scan_tokens(data: bytes) -> list[tuple[int, str]]:
    """Return sorted (offset, string) for every CEF class name and que.* key."""
    return [
        (int(token["offset"]), str(token["text"]))
        for token in scan_length_prefixed_ascii(
            data,
            prefixes=("CEF", "que."),
            min_length=_MIN_STR_LEN,
            max_length=_MAX_STR_LEN,
        )
    ]


def _scan_tail_references(data: bytes, self_id: int, known_ids: set[int]) -> list[int]:
    """Scan last 320 bytes for int32 values that are valid quest IDs."""
    tail_start = max(_HEADER_SIZE, len(data) - _REF_TAIL_BYTES)
    refs: set[int] = set()
    for offset in range(tail_start, len(data) - 3):
        candidate = struct.unpack_from("<i", data, offset)[0]
        if candidate != self_id and candidate in known_ids:
            refs.add(candidate)
    return sorted(refs)


def _parse_relationships(
    data: bytes,
    tokens: list[tuple[int, str]],
    known_quest_ids: set[int],
) -> list[dict[str, Any]]:
    """Parse quest IDs owned by recognized typed start-condition blocks."""
    cursor = BinaryCursor(data)
    relationships: list[dict[str, Any]] = []

    for index, (offset, class_name) in enumerate(tokens):
        relation_type = RELATION_TYPES.get(class_name)
        if relation_type is None:
            continue

        declared_length = cursor.read_u32(offset)
        payload_start = offset + 4 + declared_length
        block_end = tokens[index + 1][0] if index + 1 < len(tokens) else len(data)
        if payload_start > block_end:
            continue

        quest_ids: list[int] = []
        for candidate_offset in range(payload_start, block_end - 3, 4):
            candidate = cursor.read_u32(candidate_offset)
            if candidate in known_quest_ids and candidate not in quest_ids:
                quest_ids.append(candidate)

        if quest_ids:
            relationships.append(
                {
                    "type": relation_type,
                    "className": class_name,
                    "questIds": quest_ids,
                    "offset": offset,
                    "confidence": "typed",
                }
            )

    return relationships


# ── Stage builder ─────────────────────────────────────────────────────────────

_SHORT_PREFIX_MAP = {
    "CEFQuestOption_End_": "",
    "CEFQuestOption_Offer_": "Offer_",
    "CEFQuestOption_Remove_": "Remove_",
    "CEFQuestOption_Fail_": "",
    "CEFQuestOption_Group": "Group",
    "CEFQuestStartCondition_": "Cond_",
    "CEFQuestGatherPointCondition_": "Gather_",
}


def _shorten(name: str) -> str:
    for prefix, replacement in _SHORT_PREFIX_MAP.items():
        if name.startswith(prefix):
            return replacement + name[len(prefix):]
    return name


def _build_stages(
    tokens: list[tuple[int, str]],
    stage_count_from_header: int,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """
    Group tokens into stages.
    Returns (stages, post_loc_keys, start_conditions).
    """
    step_offsets = [off for off, txt in tokens if txt == "CEFQuestSeq_StageStep"]
    end_offset = next(
        (off for off, txt in tokens if txt == "CEFQuestSeq_StageEnd"), len(tokens) * 100_000
    )

    # Tokens sorted by offset
    opt_tokens = [
        (off, txt) for off, txt in tokens
        if txt.startswith("CEFQuestOption_") or
           txt.startswith("CEFQuestGatherPointCondition_")
    ]
    start_tokens = [
        (off, txt) for off, txt in tokens
        if txt.startswith("CEFQuestStartCondition_")
    ]
    loc_tokens = [
        (off, txt) for off, txt in tokens
        if txt.startswith("que.")
    ]

    stages: list[dict[str, Any]] = []
    for i, step_off in enumerate(step_offsets):
        next_off = step_offsets[i + 1] if i + 1 < len(step_offsets) else end_offset

        stage_opts = [txt for off, txt in opt_tokens if step_off < off < next_off]
        stage_locs = [txt for off, txt in loc_tokens if step_off < off < next_off]

        end_cond: str | None = None
        offers: list[str] = []
        fail_cond: str | None = None

        for txt in stage_opts:
            short = _shorten(txt)
            if txt.startswith("CEFQuestOption_End_"):
                end_cond = short
            elif txt.startswith("CEFQuestOption_Fail_"):
                fail_cond = short
            elif txt.startswith("CEFQuestOption_Offer_") or txt.startswith("CEFQuestOption_Remove_"):
                offers.append(short)
            # Group / Gather are implicitly captured in loc keys

        stage: dict[str, Any] = {
            "index": i + 1,
            "endCondition": end_cond,
            "locKeys": stage_locs,
        }
        if offers:
            stage["offers"] = offers
        if fail_cond:
            stage["failCondition"] = fail_cond

        stages.append(stage)

    # After StageEnd: title/summary/success keys + start conditions
    post_locs = [txt for off, txt in loc_tokens if off > end_offset]
    start_conds = [_shorten(txt) for off, txt in start_tokens if off > end_offset]

    return stages, post_locs, start_conds


# ── Public API ────────────────────────────────────────────────────────────────

class LoaParseError(ValueError):
    pass


def parse_loa_bytes(data: bytes, known_quest_ids: set[int] | None = None) -> dict[str, Any]:
    """Parse raw LOA bytes and return a structured dict."""
    if len(data) < _HEADER_SIZE + 4:
        raise LoaParseError("LOA payload too short")

    format_version = struct.unpack_from("<f", data, 0)[0]
    if abs(format_version - 1.0) > 1e-3:
        raise LoaParseError(f"Unexpected LOA format version: {format_version}")

    quest_id = struct.unpack_from("<I", data, 8)[0]
    seq_block_count = struct.unpack_from("<I", data, 12)[0]
    stage_count = max(0, seq_block_count - 2)  # subtract StageStart + StageEnd

    tokens = _scan_tokens(data)

    stages, post_locs, start_conds = _build_stages(tokens, seq_block_count)

    # Metadata keys (title, summary, success)
    title_key = next((k for k in post_locs if k.endswith(".title")), None)
    summary_key = next((k for k in post_locs if k.endswith(".summary")), None)
    success_key = next((k for k in post_locs if k.endswith(".success")), None)

    # Referenced quest IDs
    if known_quest_ids is None:
        known_quest_ids = set()
    ref_ids = _scan_tail_references(data, quest_id, known_quest_ids)
    relationships = _parse_relationships(data, tokens, known_quest_ids)

    return {
        "questId": quest_id,
        "stageCount": stage_count,
        "stages": stages,
        "titleKey": title_key,
        "summaryKey": summary_key,
        "successKey": success_key,
        "startConditions": start_conds,
        "referencedQuestIds": ref_ids,
        "relationships": relationships,
    }


def parse_loa_file(path: str | Path, known_quest_ids: set[int] | None = None) -> dict[str, Any]:
    """Read a .loa file from disk and parse it."""
    p = Path(path)
    if not p.suffix.lower() == ".loa":
        raise LoaParseError(f"Not a .loa file: {p}")
    return parse_loa_bytes(p.read_bytes(), known_quest_ids)


def scan_quest_directory(directory: str | Path) -> list[dict[str, Any]]:
    """
    Parse all numeric .loa files in a directory.
    Returns a list of parsed quest dicts sorted by questId.
    """
    directory = Path(directory)
    loa_files = [
        f for f in directory.glob("*.loa")
        if f.stem.isdigit()
    ]
    known_ids = {int(f.stem) for f in loa_files}

    results: list[dict[str, Any]] = []
    errors: list[str] = []
    for f in sorted(loa_files, key=lambda p: int(p.stem)):
        try:
            result = parse_loa_bytes(f.read_bytes(), known_ids)
            results.append(result)
        except LoaParseError as e:
            errors.append(f"{f.name}: {e}")

    if errors:
        import warnings
        warnings.warn(f"LOA parse errors ({len(errors)}): " + "; ".join(errors[:5]))

    return results
