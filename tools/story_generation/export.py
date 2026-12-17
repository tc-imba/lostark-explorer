"""Frontend-compatible artifact export, hashing, scanning, and promotion."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from .cache import canonical_json_bytes
from .screenplay import render_block_text


class SecretLeakError(RuntimeError):
    """Raised when public artifacts contain secret material."""


_SECRET_PATTERNS = (
    re.compile(r"(?i)\bauthorization\b\s*[:=]\s*[\"']?bearer\s+\S+"),
    re.compile(r"(?i)\b(?:api[_-]?key|secret|token)\b\s*[:=]\s*[\"'][^\"']{8,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
)


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_bytes(canonical_json_bytes(value))
    os.replace(temporary, path)


def _write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(value, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def render_storyline_markdown(document: dict[str, Any]) -> str:
    storyline = document["storyline"]
    lines = [
        f"# {storyline['displayTitle']}",
        "",
        f"- 故事线：`{storyline['storylineId']}`",
        "- 语料范围：推断主线",
        "",
        "## 梗概",
        "",
        document["synopsisZh"],
        "",
        "## 剧本",
        "",
    ]
    for scene in document["scenes"]:
        lines.extend([f"### {scene['headingZh']}", ""])
        for block in scene["blocks"]:
            lines.append(f"- **{block['type']}** {render_block_text(block)}")
            adaptation = block["provenance"].get("adaptation")
            if adaptation:
                lines.append(
                    "  - 改编："
                    + "、".join(adaptation["kinds"])
                    + "；"
                    + adaptation["noteZh"]
                )
        lines.append("")
    lines.extend(["## 证据附录", ""])
    if not document["appendix"]:
        lines.append("无。")
    for entry in document["appendix"]:
        citations = " ".join(f"[Q{qid}]" for qid in entry["questIds"])
        lines.extend(
            [
                f"### {entry['appendixEntryId']} {citations}",
                "",
                f"- 原因：{entry['reason']}",
                f"- 说明：{entry['noteZh']}",
            ]
        )
        lines.extend(f"- 来源：{text}" for text in entry["sourceTextZh"])
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_main_story_markdown(document: dict[str, Any]) -> str:
    """Render a schema-v2 main screenplay with shot and character analysis."""
    lines = [
        f"# {document['storyline']['displayTitle']}",
        "",
        document.get("synopsisZh") or "",
        "",
    ]
    for scene in document.get("scenes") or []:
        lines.extend(
            [
                f"## 场景 {scene['sequence']} · {scene['headingZh']}",
                "",
            ]
        )
        for shot in scene.get("shots") or []:
            lines.extend(
                [
                    f"### 镜头 {shot['sequence']} · {shot['shotId']}",
                    "",
                ]
            )
            characters = shot.get("characters") or []
            if characters:
                rendered_characters = "、".join(
                    (
                        f"{character['displayName']}"
                        f"（{character['status']}，"
                        f"{float(character['confidence']):.2f}）"
                    )
                    for character in characters
                )
            else:
                rendered_characters = "无可见角色"
            lines.extend(
                [
                    f"**出场角色分析：** {rendered_characters}",
                    "",
                ]
            )
            for block in shot.get("blocks") or []:
                evidence_ids = (
                    (block.get("provenance") or {}).get("evidenceIds") or []
                )
                citations = " ".join(f"[{item}]" for item in evidence_ids)
                lines.extend(
                    [
                        f"**{block['type']}：** {block['textZh']}",
                        "",
                        citations,
                        "",
                    ]
                )
    return "\n".join(lines).rstrip() + "\n"


def render_side_story_markdown(document: dict[str, Any]) -> str:
    """Render every narrative side story in movie-screenplay form."""
    availability = document.get("availability") or {}
    lines = [
        f"# {document['titleZh']}",
        "",
        f"- 支线故事：`{document['sideStory']['sideStoryId']}`",
        f"- 涉及任务：{len(document.get('questIds') or [])}",
        "",
        "## 剧情摘要",
        "",
        document.get("shortSummaryZh") or "",
        "",
        document.get("fullSummaryZh") or "",
        "",
    ]
    restrictions = []
    if availability.get("classKeys"):
        restrictions.append(
            "职业限制：" + "、".join(availability["classKeys"])
        )
    if availability.get("repeatable"):
        restrictions.append("可重复任务")
    if availability.get("historicalEvent"):
        restrictions.append("历史活动内容")
    restrictions.extend(availability.get("warnings") or [])
    if restrictions:
        lines.extend(
            [
                "## 可用性",
                "",
                *[f"- {item}" for item in restrictions],
                "",
            ]
        )
    lines.extend(["## 电影剧本", ""])
    for scene in document.get("scenes") or []:
        lines.extend(
            [
                f"### 场景 {scene['sequence']} · {scene['headingZh']}",
                "",
            ]
        )
        for shot in scene.get("shots") or []:
            lines.extend(
                [
                    f"#### 镜头 {shot['sequence']} · {shot['shotId']}",
                    "",
                ]
            )
            characters = shot.get("characters") or []
            if characters:
                analysis = "、".join(
                    (
                        f"{character['displayName']}"
                        f"（{character['status']}，"
                        f"{float(character['confidence']):.2f}）"
                    )
                    for character in characters
                )
            else:
                analysis = "无可见角色"
            lines.extend([f"**出场角色分析：** {analysis}", ""])
            for block in shot.get("blocks") or []:
                evidence_ids = (
                    (block.get("provenance") or {}).get("evidenceIds") or []
                )
                citations = " ".join(f"[{item}]" for item in evidence_ids)
                lines.extend(
                    [
                        f"**{block['type']}：** {block['textZh']}",
                        "",
                        citations,
                        "",
                    ]
                )
    return "\n".join(lines).rstrip() + "\n"


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value


def _side_quest_title(quest: dict[str, Any]) -> str:
    for item in quest.get("evidence") or []:
        if item.get("kind") == "title":
            return str(
                item.get("normalizedChinese")
                or item.get("rawChinese")
                or f"任务 {quest['questId']}"
            )
    return f"任务 {quest['questId']}"


def export_side_candidate(
    root: str | Path,
    *,
    corpus: dict[str, Any],
    classifications: dict[int, Any],
    summaries: dict[int, dict[str, Any]],
    documents: dict[str, dict[str, Any]],
    matches: dict[str, list[Any]],
    audit: dict[str, Any],
    main_document_digests: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Write side stories, quest references, matches, and aggregate bundles."""
    output = Path(root)
    output.mkdir(parents=True, exist_ok=True)
    normalized_classifications = {
        int(quest_id): _jsonable(value)
        for quest_id, value in classifications.items()
    }
    normalized_matches = {
        str(side_story_id): [_jsonable(item) for item in values]
        for side_story_id, values in matches.items()
    }
    quest_to_stories: dict[int, list[str]] = {}
    manifest_stories = []
    ordered_documents = [
        documents[side_story_id]
        for side_story_id in sorted(
            documents,
            key=lambda value: (
                int(re.search(r"\d+", value).group())
                if re.search(r"\d+", value)
                else 10**18,
                value,
            ),
        )
    ]
    for document in ordered_documents:
        side_story_id = str(document["sideStory"]["sideStoryId"])
        for quest_id in document.get("questIds") or []:
            quest_to_stories.setdefault(int(quest_id), []).append(
                side_story_id
            )
        story_path = f"side/stories/{side_story_id}.json"
        json_path = f"side/downloads/{side_story_id}.json"
        markdown_path = f"side/downloads/{side_story_id}.md"
        _write_json(output / story_path, document)
        _write_json(output / json_path, document)
        _write_text(
            output / markdown_path,
            render_side_story_markdown(document),
        )
        manifest_stories.append(
            {
                "sideStoryId": side_story_id,
                "titleZh": document["titleZh"],
                "shortSummaryZh": document["shortSummaryZh"],
                "questCount": len(document.get("questIds") or []),
                "questIds": list(document.get("questIds") or []),
                "cutsceneCount": len(document.get("cutsceneIds") or []),
                "availability": document.get("availability") or {},
                "storyPath": story_path,
                "jsonPath": json_path,
                "markdownPath": markdown_path,
            }
        )

    non_main_quests = sorted(
        (
            quest
            for quest in corpus.get("quests") or []
            if quest.get("classification") == "non-main"
        ),
        key=lambda item: int(item["questId"]),
    )
    for quest in non_main_quests:
        quest_id = int(quest["questId"])
        public_source = {
            "questId": quest_id,
            "title": _side_quest_title(quest),
            "relationships": list(quest.get("relationships") or []),
            "zones": list(quest.get("zones") or []),
            "cutsceneIds": list(quest.get("cutsceneIds") or []),
            "characterIds": list(quest.get("characterIds") or []),
            "evidence": list(quest.get("evidence") or []),
        }
        _write_json(
            output / "side" / "quests" / f"Q{quest_id}.json",
            {
                "schemaVersion": 2,
                "questId": quest_id,
                "classification": normalized_classifications[quest_id],
                "summary": summaries.get(quest_id),
                "sideStoryIds": sorted(quest_to_stories.get(quest_id, [])),
                "source": public_source,
            },
        )

    by_main: dict[str, list[dict[str, Any]]] = {}
    for side_story_id, values in normalized_matches.items():
        _write_json(
            output / "matches" / "by-side" / f"{side_story_id}.json",
            {
                "schemaVersion": 2,
                "sideStoryId": side_story_id,
                "matches": values,
            },
        )
        for match in values:
            target = match.get("target") or {}
            storyline_id = str(
                target.get("storylineId")
                or target.get("storyline_id")
                or ""
            )
            if storyline_id:
                by_main.setdefault(storyline_id, []).append(match)
    for storyline_id, values in by_main.items():
        _write_json(
            output / "matches" / "by-main" / f"{storyline_id}.json",
            {
                "schemaVersion": 2,
                "storylineId": storyline_id,
                "matches": values,
            },
        )

    ordered_summaries = [
        summaries[quest_id] for quest_id in sorted(summaries)
    ]
    summaries_markdown = "\n\n".join(
        (
            f"## Q{summary['questId']}\n\n"
            f"{summary.get('shortSummaryZh') or ''}"
        )
        for summary in ordered_summaries
    )
    if summaries_markdown:
        summaries_markdown += "\n"
    _write_json(
        output / "downloads" / "all-side-summaries.json",
        {"schemaVersion": 2, "summaries": ordered_summaries},
    )
    _write_text(
        output / "downloads" / "all-side-summaries.md",
        summaries_markdown,
    )
    _write_json(
        output / "downloads" / "all-side-screenplays.json",
        {
            "schemaVersion": 2,
            "stories": ordered_documents,
            "audit": audit,
        },
    )
    _write_json(output / "side" / "audit-report.json", audit)
    manifest = {
        "schemaVersion": 2,
        "sourceDigest": corpus.get("sourceDigest"),
        "generator": "deterministic-side-v1",
        "totals": {
            "classifiedNonMainQuests": len(normalized_classifications),
            "narrativeQuestSummaries": len(summaries),
            "sideStories": len(ordered_documents),
            "matches": sum(len(values) for values in normalized_matches.values()),
        },
        "artifacts": {
            "auditReportPath": "side/audit-report.json",
            "allSummariesJsonPath": "downloads/all-side-summaries.json",
            "allSummariesMarkdownPath": "downloads/all-side-summaries.md",
            "allScreenplaysJsonPath": "downloads/all-side-screenplays.json",
            "matchesByMainRoot": "matches/by-main",
            "matchesBySideRoot": "matches/by-side",
        },
        "mainDocumentDigests": dict(
            sorted((main_document_digests or {}).items())
        ),
        "stories": manifest_stories,
    }
    _write_json(output / "side" / "manifest.json", manifest)
    return manifest


def _public_quest(quest: dict[str, Any]) -> dict[str, Any]:
    evidence = []
    for item in quest["evidence"]:
        evidence.append(
            {
                key: value
                for key, value in item.items()
                if key != "soundEvent"
            }
        )
    return {
        "questId": quest["questId"],
        "title": quest["title"],
        "inferredMainStory": True,
        "fullArcCombination": quest["fullArcCombination"],
        "referencedQuestIds": quest["referencedQuestIds"],
        "evidence": evidence,
    }


def _search_results(
    document: dict[str, Any],
    quest_index: dict[int, dict[str, Any]],
) -> list[dict[str, Any]]:
    storyline_id = document["storyline"]["storylineId"]
    results = []
    synopsis = document.get("synopsisProvenance") or []
    if synopsis:
        first = synopsis[0]
        results.append(
            {
                "id": f"search-{document['storyline']['slug']}-synopsis",
                "storylineId": storyline_id,
                "kind": "screenplay",
                "titleZh": document["storyline"]["displayTitle"],
                "textZh": document["synopsisZh"],
                "questId": first["questIds"][0],
                "evidenceId": first["evidenceIds"][0],
            }
        )
    for scene in document["scenes"]:
        for block in scene["blocks"]:
            quest_id = block["provenance"]["questIds"][0]
            additions = []
            if block.get("character"):
                additions.extend(
                    [
                        block["character"]["displayName"],
                        block["character"]["rationaleZh"],
                    ]
                )
            adaptation = block["provenance"].get("adaptation")
            if adaptation:
                additions.extend(
                    [
                        " ".join(adaptation["kinds"]),
                        adaptation["noteZh"],
                    ]
                )
            results.append(
                {
                    "id": f"search-block-{block['blockId']}",
                    "storylineId": storyline_id,
                    "kind": "screenplay",
                    "titleZh": quest_index[quest_id]["title"],
                    "textZh": " ".join(
                        [
                            block["textZh"],
                            f"Q{quest_id}",
                            *[item for item in additions if item],
                        ]
                    ),
                    "questId": quest_id,
                    "evidenceId": (
                        block["provenance"]["evidenceIds"][0]
                        if block["provenance"]["evidenceIds"]
                        else None
                    ),
                    "blockId": block["blockId"],
                }
            )
    for entry in document["appendix"]:
        quest_id = entry["questIds"][0]
        results.append(
            {
                "id": f"search-appendix-{entry['appendixEntryId']}",
                "storylineId": storyline_id,
                "kind": "appendix",
                "titleZh": f"证据附录 · {entry['reason']}",
                "textZh": " ".join(
                    [
                        *entry["sourceTextZh"],
                        entry["noteZh"],
                        entry["reason"],
                        f"Q{quest_id}",
                    ]
                ),
                "questId": quest_id,
                "evidenceId": entry["evidenceIds"][0],
            }
        )
    return results


def export_candidate(
    root: str | Path,
    corpus: dict[str, Any],
    documents: dict[str, dict[str, Any]],
    audit: dict[str, Any],
    *,
    audit_report_digest: str | None = None,
    production_build_digest: str | None = None,
) -> dict[str, Any]:
    """Write the exact static artifact shape consumed by the React frontend."""
    output = Path(root)
    output.mkdir(parents=True, exist_ok=True)
    quest_index = {quest["questId"]: quest for quest in corpus["quests"]}
    ordered_documents = [
        documents[storyline["storylineId"]]
        for storyline in corpus["storylines"]
        if storyline["storylineId"] in documents
    ]
    selected_quests = [
        quest_id
        for document in ordered_documents
        for quest_id in document["questIds"]
    ]
    search_results = []
    manifest_storylines = []
    for document in ordered_documents:
        definition = document["storyline"]
        slug = definition["slug"]
        story_path = f"storylines/{slug}.json"
        markdown_path = f"downloads/{slug}.md"
        json_path = f"downloads/{slug}.json"
        _write_json(output / story_path, document)
        _write_json(output / json_path, document)
        _write_text(output / markdown_path, render_storyline_markdown(document))
        search_results.extend(_search_results(document, quest_index))
        manifest_storylines.append(
            {
                "storylineId": definition["storylineId"],
                "groupIds": definition["groupIds"],
                "slug": slug,
                "displayTitle": definition["displayTitle"],
                "questCount": len(document["questIds"]),
                "questIds": document["questIds"],
                "storyPath": story_path,
                "markdownPath": markdown_path,
                "jsonPath": json_path,
            }
        )

    for quest_id in selected_quests:
        quest = quest_index[quest_id]
        _write_json(output / "evidence" / f"Q{quest_id}.json", _public_quest(quest))
        storyline_id = "+".join(
            str(value) for value in quest["fullArcCombination"]
        )
        for item in quest["evidence"]:
            search_results.append(
                {
                    "id": f"search-evidence-{item['evidenceId'].replace(':', '-')}",
                    "storylineId": storyline_id,
                    "kind": "evidence",
                    "titleZh": f"任务证据 Q{quest_id} · {quest['title']}",
                    "textZh": (
                        f"{item['normalizedChinese']} Q{quest_id} "
                        f"{item['evidenceId']} {quest['title']}"
                    ),
                    "questId": quest_id,
                    "evidenceId": item["evidenceId"],
                }
            )

    all_json = {
        "schemaVersion": 1,
        "storylines": ordered_documents,
        "audit": audit,
    }
    all_markdown = "\n\n---\n\n".join(
        render_storyline_markdown(document).rstrip()
        for document in ordered_documents
    ) + "\n"
    _write_json(output / "downloads" / "all.json", all_json)
    _write_text(output / "downloads" / "all.md", all_markdown)
    _write_json(
        output / "search-index.json",
        {"schemaVersion": 1, "results": search_results},
    )
    _write_json(output / "audit-report.json", audit)
    artifacts = {
        "searchIndexPath": "search-index.json",
        "auditReportPath": "audit-report.json",
        "releaseAttestationPath": "release-attestation.json",
        "allMarkdownPath": "downloads/all.md",
        "allJsonPath": "downloads/all.json",
    }
    if audit_report_digest is not None:
        artifacts["auditReportDigest"] = audit_report_digest
    if production_build_digest is not None:
        artifacts["productionBuildDigest"] = production_build_digest
    coverage = audit["coverage"]
    manifest = {
        "schemaVersion": 1,
        "generatedAtUtc": audit.get("generatedAtUtc")
        or datetime.now(timezone.utc).isoformat(),
        "sourceDigest": audit["sourceDigest"],
        "model": audit["model"],
        "totals": {
            "coveredMainQuests": coverage["coveredMainQuests"],
            "totalMainQuests": coverage["totalMainQuests"],
            "validStorylines": coverage["validStorylines"],
            "totalStorylines": coverage["totalStorylines"],
        },
        "artifacts": artifacts,
        "storylines": manifest_storylines,
    }
    _write_json(output / "manifest.json", manifest)
    return manifest


def export_main_candidate(
    root: str | Path,
    corpus: dict[str, Any],
    documents: dict[str, dict[str, Any]],
    audit: dict[str, Any],
) -> dict[str, Any]:
    """Write main-v2 artifacts without changing any v1 public files."""
    output = Path(root)
    ordered_definitions = sorted(
        (
            storyline
            for storyline in corpus.get("storylines") or []
            if storyline["storylineId"] in documents
        ),
        key=lambda item: tuple(
            int(part) for part in str(item["storylineId"]).split("+")
        ),
    )
    ordered_documents = [
        documents[item["storylineId"]] for item in ordered_definitions
    ]
    manifest_storylines = []
    for definition, document in zip(ordered_definitions, ordered_documents):
        slug = str(
            definition.get("slug")
            or str(definition["storylineId"]).replace("+", "-")
        )
        story_path = f"main/storylines/{slug}.json"
        json_path = f"main/downloads/{slug}.json"
        markdown_path = f"main/downloads/{slug}.md"
        _write_json(output / story_path, document)
        _write_json(output / json_path, document)
        _write_text(
            output / markdown_path,
            render_main_story_markdown(document),
        )
        manifest_storylines.append(
            {
                "storylineId": str(definition["storylineId"]),
                "groupIds": list(definition.get("groupIds") or []),
                "slug": slug,
                "displayTitle": document["storyline"]["displayTitle"],
                "questCount": len(document.get("questIds") or []),
                "questIds": list(document.get("questIds") or []),
                "cutsceneCount": len(document.get("cutsceneIds") or []),
                "storyPath": story_path,
                "jsonPath": json_path,
                "markdownPath": markdown_path,
            }
        )

    all_json = {
        "schemaVersion": 2,
        "storylines": ordered_documents,
        "audit": audit,
    }
    all_markdown = "\n\n---\n\n".join(
        render_main_story_markdown(document).rstrip()
        for document in ordered_documents
    )
    if all_markdown:
        all_markdown += "\n"
    _write_json(output / "downloads" / "all-main.json", all_json)
    _write_text(output / "downloads" / "all-main.md", all_markdown)
    _write_json(output / "main" / "audit-report.json", audit)
    manifest = {
        "schemaVersion": 2,
        "sourceDigest": corpus.get("sourceDigest"),
        "generator": "deterministic-main-v2",
        "totals": {
            "mainQuests": audit["coverage"]["mainQuests"],
            "mainStorylines": audit["coverage"]["mainStorylines"],
        },
        "artifacts": {
            "auditReportPath": "main/audit-report.json",
            "allJsonPath": "downloads/all-main.json",
            "allMarkdownPath": "downloads/all-main.md",
        },
        "storylines": manifest_storylines,
    }
    _write_json(output / "main" / "manifest.json", manifest)
    return manifest


_PUBLIC_EVIDENCE_FIELDS = (
    "evidenceId",
    "questId",
    "localizationKey",
    "kind",
    "rawChinese",
    "normalizedChinese",
    "explicitlyReferenced",
    "sourceOrder",
    "soundEvent",
    "duplicateOf",
)
_PUBLIC_CUTSCENE_FIELDS = (
    "cutsceneId",
    "status",
    "questIds",
    "characterIds",
    "sceneReplayId",
    "zoneIds",
    "triggerUnitIds",
    "warnings",
)
_PUBLIC_CUTSCENE_ENTRY_FIELDS = (
    "evidenceId",
    "sequence",
    "localizationKey",
    "textZh",
    "characterId",
    "duplicateOf",
)
_PRIVATE_METADATA_KEYS = {
    "sourcepath",
    "localpath",
    "filepath",
    "rawbinaryoffset",
    "binaryoffset",
    "byteoffset",
    "prompt",
    "rawprompt",
    "rawresponse",
    "modelresponse",
    "responsebody",
    "endpoint",
    "endpointurl",
    "apiendpoint",
    "bearertoken",
    "apikey",
    "credential",
    "credentials",
    "secretvalue",
}


def _full_story_sort_key(value: str) -> tuple[int, ...]:
    parts = re.findall(r"\d+", value)
    return tuple(int(part) for part in parts) or (10**18,)


def _public_nested_projection(value: Any) -> Any:
    if is_dataclass(value):
        value = asdict(value)
    if isinstance(value, dict):
        public = {}
        for key, item in value.items():
            normalized_key = re.sub(r"[^a-z0-9]", "", str(key).lower())
            if normalized_key in _PRIVATE_METADATA_KEYS:
                continue
            public[str(key)] = _public_nested_projection(item)
        return public
    if isinstance(value, (list, tuple)):
        return [_public_nested_projection(item) for item in value]
    return value


def _public_evidence(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: _jsonable(item[key])
        for key in _PUBLIC_EVIDENCE_FIELDS
        if key in item
    }


def _public_full_quest(
    quest: dict[str, Any],
    *,
    summary: dict[str, Any] | None,
    side_story_ids: list[str],
) -> dict[str, Any]:
    title = str(quest.get("title") or "").strip()
    if not title:
        title = _side_quest_title(quest)
    return {
        "schemaVersion": 2,
        "questId": int(quest["questId"]),
        "title": title,
        "classification": quest.get("classification"),
        "isMainStoryInferred": bool(
            quest.get("isMainStoryInferred")
            or quest.get("inferredMainStory")
        ),
        "mainGroupIds": list(
            quest.get("mainGroupIds")
            or quest.get("fullArcCombination")
            or []
        ),
        "referencedQuestIds": list(
            quest.get("referencedQuestIds") or []
        ),
        "relationships": _jsonable(quest.get("relationships") or []),
        "zones": list(quest.get("zones") or []),
        "cutsceneIds": list(quest.get("cutsceneIds") or []),
        "characterIds": list(quest.get("characterIds") or []),
        "summary": (
            _public_nested_projection(summary)
            if summary is not None
            else None
        ),
        "classificationDetail": _public_nested_projection(
            quest.get("sideClassification")
        ),
        "sideStoryIds": side_story_ids,
        "evidence": [
            _public_evidence(item)
            for item in quest.get("evidence") or []
            if isinstance(item, dict)
        ],
    }


def _public_cutscene(cutscene: dict[str, Any]) -> dict[str, Any]:
    public = {
        key: _public_nested_projection(cutscene[key])
        for key in _PUBLIC_CUTSCENE_FIELDS
        if key in cutscene
    }
    public["schemaVersion"] = 2
    public["entries"] = [
        {
            key: _public_nested_projection(entry[key])
            for key in _PUBLIC_CUTSCENE_ENTRY_FIELDS
            if key in entry
        }
        for entry in cutscene.get("entries") or []
        if isinstance(entry, dict)
    ]
    for key in ("shots", "cameraShots", "shotData"):
        if key in cutscene:
            public[key] = _public_nested_projection(cutscene[key])
    return public


def _cinematic_search_results(
    main_documents: list[dict[str, Any]],
    side_documents: list[dict[str, Any]],
    quest_shards: dict[int, dict[str, Any]],
    cutscene_shards: dict[str, dict[str, Any]],
    matches: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    evidence_targets: dict[str, dict[str, Any]] = {}
    quest_targets: dict[int, tuple[str, str, str | None]] = {}

    def add_document(
        document: dict[str, Any],
        *,
        story_kind: str,
        story_id: str,
        title: str,
        synopsis: str,
    ) -> None:
        results.append(
            {
                "id": f"{story_kind}-{story_id}",
                "kind": f"{story_kind}-screenplay",
                "titleZh": title,
                "textZh": synopsis,
                "storyKind": story_kind,
                "storyId": story_id,
            }
        )
        for scene in document.get("scenes") or []:
            for shot in scene.get("shots") or []:
                shot_id = str(shot.get("shotId") or "")
                for quest_id in scene.get("questIds") or []:
                    quest_targets.setdefault(
                        int(quest_id),
                        (story_kind, story_id, shot_id or None),
                    )
                for block in shot.get("blocks") or []:
                    evidence_ids = list(
                        (block.get("provenance") or {}).get("evidenceIds")
                        or []
                    )
                    reference = None
                    if evidence_ids:
                        evidence_id = str(evidence_ids[0])
                        reference_type = (
                            "cutscene"
                            if evidence_id.startswith("C")
                            else "quest"
                        )
                        ref_id = evidence_id.split(":", 1)[0]
                        reference = {
                            "type": reference_type,
                            "refId": ref_id,
                            "itemId": evidence_id,
                        }
                    results.append(
                        {
                            "id": f"block-{block.get('blockId')}",
                            "kind": f"{story_kind}-screenplay",
                            "titleZh": title,
                            "textZh": str(block.get("textZh") or ""),
                            "storyKind": story_kind,
                            "storyId": story_id,
                            "shotId": shot_id or None,
                            **(
                                {"reference": reference}
                                if reference is not None
                                else {}
                            ),
                        }
                    )
                    for evidence_id in evidence_ids:
                        evidence_targets.setdefault(
                            str(evidence_id),
                            {
                                "storyKind": story_kind,
                                "storyId": story_id,
                                "shotId": shot_id or None,
                            },
                        )

    for document in main_documents:
        storyline = document.get("storyline") or {}
        add_document(
            document,
            story_kind="main",
            story_id=str(storyline.get("storylineId") or ""),
            title=str(
                document.get("titleZh")
                or storyline.get("displayTitle")
                or ""
            ),
            synopsis=str(document.get("synopsisZh") or ""),
        )
    for document in side_documents:
        definition = document.get("sideStory") or {}
        add_document(
            document,
            story_kind="side",
            story_id=str(definition.get("sideStoryId") or ""),
            title=str(document.get("titleZh") or ""),
            synopsis=" ".join(
                str(value)
                for value in (
                    document.get("shortSummaryZh"),
                    document.get("fullSummaryZh"),
                )
                if value
            ),
        )

    for quest_id, quest in sorted(quest_shards.items()):
        target = quest_targets.get(quest_id)
        if target is None:
            continue
        story_kind, story_id, shot_id = target
        for item in quest.get("evidence") or []:
            evidence_id = str(item.get("evidenceId") or "")
            if not evidence_id:
                continue
            exact_target = evidence_targets.get(evidence_id) or {
                "storyKind": story_kind,
                "storyId": story_id,
                "shotId": shot_id,
            }
            results.append(
                {
                    "id": f"quest-{evidence_id.replace(':', '-')}",
                    "kind": "quest-evidence",
                    "titleZh": f"任务 Q{quest_id} · {quest.get('title') or ''}",
                    "textZh": str(
                        item.get("normalizedChinese")
                        or item.get("rawChinese")
                        or ""
                    ),
                    **exact_target,
                    "reference": {
                        "type": "quest",
                        "refId": f"Q{quest_id}",
                        "itemId": evidence_id,
                    },
                }
            )

    for cutscene_id, cutscene in sorted(cutscene_shards.items()):
        for entry in cutscene.get("entries") or []:
            evidence_id = str(entry.get("evidenceId") or "")
            target = evidence_targets.get(evidence_id)
            if not evidence_id or target is None:
                continue
            results.append(
                {
                    "id": f"cutscene-{evidence_id.replace(':', '-')}",
                    "kind": "cutscene-evidence",
                    "titleZh": f"过场 {cutscene_id}",
                    "textZh": str(entry.get("textZh") or ""),
                    **target,
                    "reference": {
                        "type": "cutscene",
                        "refId": cutscene_id,
                        "itemId": evidence_id,
                    },
                }
            )

    for side_story_id, values in sorted(matches.items()):
        for index, match in enumerate(values, 1):
            target = match.get("target") or {}
            storyline_id = str(target.get("storylineId") or "")
            if not storyline_id:
                continue
            results.append(
                {
                    "id": f"supplement-{side_story_id}-{index}",
                    "kind": "supplement",
                    "titleZh": f"支线补充 {side_story_id}",
                    "textZh": str(match.get("explanationZh") or ""),
                    "storyKind": "main",
                    "storyId": storyline_id,
                    "shotId": target.get("shotId"),
                    "reference": {
                        "type": "supplement",
                        "refId": side_story_id,
                        "itemId": (
                            f"match-{side_story_id}-"
                            f"{target.get('shotId') or index}"
                        ),
                    },
                }
            )
    return results


def export_full_candidate(
    root: str | Path,
    *,
    source: dict[str, Any],
    main_documents: dict[str, dict[str, Any]] | list[dict[str, Any]],
    side_documents: dict[str, dict[str, Any]] | list[dict[str, Any]],
    quest_summaries: dict[int, dict[str, Any]],
    cutscenes: list[dict[str, Any]] | dict[str, dict[str, Any]],
    matches: dict[str, list[Any]],
    audit: dict[str, Any],
) -> dict[str, Any]:
    """Export one complete schema-v2 tree using only public projections."""
    output = Path(root)
    output.mkdir(parents=True, exist_ok=True)
    main_map = (
        dict(main_documents)
        if isinstance(main_documents, dict)
        else {
            str((document.get("storyline") or {}).get("storylineId") or ""):
            document
            for document in main_documents
        }
    )
    side_map = (
        dict(side_documents)
        if isinstance(side_documents, dict)
        else {
            str((document.get("sideStory") or {}).get("sideStoryId") or ""):
            document
            for document in side_documents
        }
    )
    ordered_main = [
        main_map[key]
        for key in sorted(main_map, key=_full_story_sort_key)
    ]
    ordered_side = [
        side_map[key]
        for key in sorted(side_map, key=_full_story_sort_key)
    ]

    main_corpus = {
        "schemaVersion": 2,
        "sourceDigest": source.get("sourceDigest"),
        "storylines": [
            {
                **dict(document.get("storyline") or {}),
                "questIds": list(document.get("questIds") or []),
            }
            for document in ordered_main
        ],
    }
    main_manifest = export_main_candidate(
        output,
        main_corpus,
        main_map,
        audit,
    )

    normalized_matches = {
        str(side_story_id): [
            _public_nested_projection(item) for item in values
        ]
        for side_story_id, values in matches.items()
    }
    quest_to_side_stories: dict[int, list[str]] = {}
    side_entries: list[dict[str, Any]] = []
    by_main: dict[str, list[dict[str, Any]]] = {}
    for document in ordered_side:
        definition = document.get("sideStory") or {}
        side_story_id = str(definition.get("sideStoryId") or "")
        for quest_id in document.get("questIds") or []:
            quest_to_side_stories.setdefault(int(quest_id), []).append(
                side_story_id
            )
        story_path = f"side/stories/{side_story_id}.json"
        json_path = f"side/downloads/{side_story_id}.json"
        markdown_path = f"side/downloads/{side_story_id}.md"
        _write_json(output / story_path, document)
        _write_json(output / json_path, document)
        _write_text(
            output / markdown_path,
            render_side_story_markdown(document),
        )
        story_matches = normalized_matches.get(side_story_id, [])
        matched_main_ids = sorted(
            {
                str((match.get("target") or {}).get("storylineId") or "")
                for match in story_matches
                if (match.get("target") or {}).get("storylineId")
            },
            key=_full_story_sort_key,
        )
        side_entries.append(
            {
                "sideStoryId": side_story_id,
                "titleZh": document.get("titleZh") or side_story_id,
                "shortSummaryZh": document.get("shortSummaryZh") or "",
                "questCount": len(document.get("questIds") or []),
                "questIds": list(document.get("questIds") or []),
                "cutsceneCount": len(document.get("cutsceneIds") or []),
                "availability": document.get("availability") or {},
                "categories": list(document.get("categories") or []),
                "regions": list(document.get("regions") or []),
                "matchedMainStorylineIds": matched_main_ids,
                "storyPath": story_path,
                "jsonPath": json_path,
                "markdownPath": markdown_path,
            }
        )
        _write_json(
            output / "matches" / "by-side" / f"{side_story_id}.json",
            {
                "schemaVersion": 2,
                "sideStoryId": side_story_id,
                "matches": story_matches,
            },
        )
        for match in story_matches:
            storyline_id = str(
                (match.get("target") or {}).get("storylineId") or ""
            )
            if storyline_id:
                by_main.setdefault(storyline_id, []).append(match)
    for storyline_id, values in by_main.items():
        _write_json(
            output / "matches" / "by-main" / f"{storyline_id}.json",
            {
                "schemaVersion": 2,
                "storylineId": storyline_id,
                "matches": values,
            },
        )

    main_digests = {
        str((document.get("storyline") or {}).get("storylineId") or ""):
        hashlib.sha256(canonical_json_bytes(document)).hexdigest()
        for document in ordered_main
    }
    side_manifest = {
        "schemaVersion": 2,
        "sourceDigest": source.get("sourceDigest"),
        "totals": {
            "classifiedNonMainQuests": sum(
                quest.get("classification") == "non-main"
                for quest in source.get("quests") or []
                if isinstance(quest, dict)
            ),
            "narrativeQuestSummaries": len(quest_summaries),
            "sideStories": len(ordered_side),
            "matches": sum(
                len(values) for values in normalized_matches.values()
            ),
        },
        "artifacts": {
            "allSummariesJsonPath": "downloads/all-side-summaries.json",
            "allSummariesMarkdownPath": "downloads/all-side-summaries.md",
            "allScreenplaysJsonPath": "downloads/all-side-screenplays.json",
            "matchesByMainRoot": "matches/by-main",
            "matchesBySideRoot": "matches/by-side",
        },
        "mainDocumentDigests": dict(sorted(main_digests.items())),
        "stories": side_entries,
    }
    _write_json(output / "side" / "manifest.json", side_manifest)

    ordered_summaries = [
        _public_nested_projection(quest_summaries[key])
        for key in sorted(quest_summaries)
    ]
    summaries_markdown = "\n\n".join(
        f"## Q{summary['questId']}\n\n"
        f"{summary.get('shortSummaryZh') or ''}"
        for summary in ordered_summaries
    )
    if summaries_markdown:
        summaries_markdown += "\n"
    _write_json(
        output / "downloads" / "all-side-summaries.json",
        {"schemaVersion": 2, "summaries": ordered_summaries},
    )
    _write_text(
        output / "downloads" / "all-side-summaries.md",
        summaries_markdown,
    )
    _write_json(
        output / "downloads" / "all-side-screenplays.json",
        {"schemaVersion": 2, "stories": ordered_side},
    )

    quest_shards: dict[int, dict[str, Any]] = {}
    for quest in sorted(
        (
            item
            for item in source.get("quests") or []
            if isinstance(item, dict) and "questId" in item
        ),
        key=lambda item: int(item["questId"]),
    ):
        quest_id = int(quest["questId"])
        shard = _public_full_quest(
            quest,
            summary=quest_summaries.get(quest_id),
            side_story_ids=sorted(
                quest_to_side_stories.get(quest_id, []),
                key=_full_story_sort_key,
            ),
        )
        quest_shards[quest_id] = shard
        _write_json(output / "quests" / f"Q{quest_id}.json", shard)

    raw_cutscenes = (
        list(cutscenes.values())
        if isinstance(cutscenes, dict)
        else list(cutscenes)
    )
    cutscene_shards: dict[str, dict[str, Any]] = {}
    for cutscene in raw_cutscenes:
        cutscene_id = str(cutscene.get("cutsceneId") or "")
        if not cutscene_id:
            continue
        shard = _public_cutscene(cutscene)
        cutscene_shards[cutscene_id] = shard
        _write_json(output / "cutscenes" / f"{cutscene_id}.json", shard)

    search_results = _cinematic_search_results(
        ordered_main,
        ordered_side,
        quest_shards,
        cutscene_shards,
        normalized_matches,
    )
    _write_json(
        output / "search-index.json",
        {"schemaVersion": 2, "results": search_results},
    )
    _write_json(output / "audit-report.json", audit)

    classifications = [
        quest.get("classification")
        for quest in source.get("quests") or []
        if isinstance(quest, dict)
    ]
    manifest = {
        "schemaVersion": 2,
        "generatedAtUtc": (
            audit.get("generatedAtUtc")
            or source.get("generatedAtUtc")
            or datetime.now(timezone.utc).isoformat()
        ),
        "sourceDigest": source.get("sourceDigest"),
        "counts": {
            "quests": len(quest_shards),
            "mainQuests": sum(value == "main" for value in classifications),
            "nonMainQuests": sum(
                value == "non-main" for value in classifications
            ),
            "mainStorylines": len(ordered_main),
            "narrativeSideQuests": len(ordered_summaries),
            "sideStories": len(ordered_side),
            "cutscenes": len(cutscene_shards),
            "matches": sum(
                len(values) for values in normalized_matches.values()
            ),
        },
        "main": {
            "manifestPath": "main/manifest.json",
            "storylineCount": len(ordered_main),
            "questCount": len(
                {
                    int(quest_id)
                    for document in ordered_main
                    for quest_id in document.get("questIds") or []
                }
            ),
        },
        "side": {
            "manifestPath": "side/manifest.json",
            "storyCount": len(ordered_side),
            "classifiedNonMainQuestCount": sum(
                value == "non-main" for value in classifications
            ),
            "narrativeQuestCount": len(ordered_summaries),
        },
        "artifacts": {
            "questRoot": "quests",
            "cutsceneRoot": "cutscenes",
            "matchByMainRoot": "matches/by-main",
            "matchBySideRoot": "matches/by-side",
            "searchIndexPath": "search-index.json",
            "auditReportPath": "audit-report.json",
            "allMainJsonPath": "downloads/all-main.json",
            "allMainMarkdownPath": "downloads/all-main.md",
            "allSideSummariesJsonPath": "downloads/all-side-summaries.json",
            "allSideSummariesMarkdownPath": "downloads/all-side-summaries.md",
            "allSideScreenplaysJsonPath": (
                "downloads/all-side-screenplays.json"
            ),
        },
    }
    _write_json(output / "manifest.json", manifest)
    return manifest


def scan_for_secrets(
    roots: Iterable[str | Path],
    *,
    excluded_paths: Iterable[str | Path] = (),
    registered_values: Iterable[str] = (),
) -> None:
    exact = sorted(
        {value.encode("utf-8") for value in registered_values if value},
        key=len,
        reverse=True,
    )
    excluded = {Path(path).resolve() for path in excluded_paths}
    files_by_resolved_path: dict[Path, Path] = {}
    for root_value in roots:
        root = Path(root_value)
        files = (
            [root]
            if root.is_file()
            else sorted(path for path in root.rglob("*") if path.is_file())
        )
        for path in files:
            resolved = path.resolve()
            if resolved not in excluded:
                files_by_resolved_path.setdefault(resolved, path)
    for resolved in sorted(files_by_resolved_path, key=lambda item: str(item)):
        path = files_by_resolved_path[resolved]
        _scan_secret_bytes(path.read_bytes(), path.name, exact)


def _scan_secret_bytes(
    data: bytes,
    label: str,
    exact: Iterable[bytes],
) -> None:
    if any(value in data for value in exact):
        raise SecretLeakError(f"registered secret found in {label}")
    text = data.decode("utf-8", errors="ignore")
    if any(pattern.search(text) for pattern in _SECRET_PATTERNS):
        raise SecretLeakError(f"secret-like material found in {label}")


def scan_bytes_for_secrets(
    data: bytes,
    *,
    label: str,
    registered_values: Iterable[str] = (),
) -> None:
    exact = sorted(
        {value.encode("utf-8") for value in registered_values if value},
        key=len,
        reverse=True,
    )
    _scan_secret_bytes(data, label, exact)


def tree_digest(root: str | Path) -> str:
    hasher = hashlib.sha256()
    root_path = Path(root)
    for path in sorted(item for item in root_path.rglob("*") if item.is_file()):
        hasher.update(path.relative_to(root_path).as_posix().encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(path.read_bytes())
        hasher.update(b"\0")
    return hasher.hexdigest()


def file_digest(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


_JSON_WHITESPACE = b" \t\r\n"
_CANDIDATE_DIGEST_PROJECTION_PATHS = {
    "manifest.json": {
        ("artifacts", "candidateArtifactDigest"),
        ("artifacts", "auditReportDigest"),
        ("artifacts", "productionBuildDigest"),
    },
    "story-data/manifest.json": {
        ("artifacts", "candidateArtifactDigest"),
        ("artifacts", "auditReportDigest"),
        ("artifacts", "productionBuildDigest"),
    },
    "downloads/all.json": {
        ("audit", "candidateArtifactDigest"),
    },
    "story-data/downloads/all.json": {
        ("audit", "candidateArtifactDigest"),
    },
}
_PRODUCTION_DIGEST_PROJECTION_PATHS = {
    "manifest.json": {
        ("artifacts", "productionBuildDigest"),
    },
    "story-data/manifest.json": {
        ("artifacts", "productionBuildDigest"),
    },
}
_CANDIDATE_DIGEST_EXCLUSIONS = {
    "audit-report.json",
    "release-attestation.json",
    "story-data/audit-report.json",
    "story-data/release-attestation.json",
}
_PRODUCTION_DIGEST_EXCLUSIONS = {
    "release-attestation.json",
    "story-data/release-attestation.json",
}


def _skip_json_whitespace(data: bytes, index: int) -> int:
    while index < len(data) and data[index] in _JSON_WHITESPACE:
        index += 1
    return index


def _parse_json_string(data: bytes, index: int) -> tuple[int, str]:
    if index >= len(data) or data[index] != ord('"'):
        raise ValueError("expected JSON string")
    start = index
    index += 1
    while index < len(data):
        byte = data[index]
        if byte == ord("\\"):
            index += 2
            continue
        if byte == ord('"'):
            end = index + 1
            return end, json.loads(data[start:end].decode("utf-8"))
        index += 1
    raise ValueError("unterminated JSON string")


def _json_projection_spans(
    data: bytes,
    target_paths: set[tuple[str, ...]],
) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []

    def parse_value(index: int, path: tuple[str, ...]) -> int:
        index = _skip_json_whitespace(data, index)
        if index >= len(data):
            raise ValueError("missing JSON value")
        byte = data[index]
        if byte == ord('"'):
            return _parse_json_string(data, index)[0]
        if byte == ord("{"):
            index += 1
            index = _skip_json_whitespace(data, index)
            if index < len(data) and data[index] == ord("}"):
                return index + 1
            while True:
                index, key = _parse_json_string(data, index)
                index = _skip_json_whitespace(data, index)
                if index >= len(data) or data[index] != ord(":"):
                    raise ValueError("missing JSON object colon")
                value_start = _skip_json_whitespace(data, index + 1)
                child_path = (*path, key)
                value_end = parse_value(value_start, child_path)
                if child_path in target_paths:
                    spans.append((value_start, value_end))
                index = _skip_json_whitespace(data, value_end)
                if index >= len(data):
                    raise ValueError("unterminated JSON object")
                if data[index] == ord("}"):
                    return index + 1
                if data[index] != ord(","):
                    raise ValueError("missing JSON object comma")
                index = _skip_json_whitespace(data, index + 1)
        if byte == ord("["):
            index += 1
            index = _skip_json_whitespace(data, index)
            if index < len(data) and data[index] == ord("]"):
                return index + 1
            while True:
                index = parse_value(index, (*path, "[]"))
                index = _skip_json_whitespace(data, index)
                if index >= len(data):
                    raise ValueError("unterminated JSON array")
                if data[index] == ord("]"):
                    return index + 1
                if data[index] != ord(","):
                    raise ValueError("missing JSON array comma")
                index = _skip_json_whitespace(data, index + 1)
        end = index
        while end < len(data) and data[end] not in b",]} \t\r\n":
            end += 1
        if end == index:
            raise ValueError("invalid JSON scalar")
        return end

    end = _skip_json_whitespace(data, parse_value(0, ()))
    if end != len(data):
        raise ValueError("trailing JSON data")
    return spans


def _project_digest_bytes(
    relative: str,
    data: bytes,
    projection_paths: dict[str, set[tuple[str, ...]]],
) -> bytes:
    target_paths = projection_paths.get(relative)
    if not target_paths:
        return data
    try:
        spans = _json_projection_spans(data, target_paths)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return data
    projected = data
    for start, end in sorted(spans, reverse=True):
        projected = projected[:start] + b'""' + projected[end:]
    return projected


def _release_tree_digest(
    root: str | Path,
    *,
    excluded_paths: set[str],
    projection_paths: dict[str, set[tuple[str, ...]]],
) -> str:
    hasher = hashlib.sha256()
    root_path = Path(root)
    for path in sorted(item for item in root_path.rglob("*") if item.is_file()):
        relative = path.relative_to(root_path).as_posix()
        if relative in excluded_paths:
            continue
        data = _project_digest_bytes(
            relative,
            path.read_bytes(),
            projection_paths,
        )
        hasher.update(relative.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(data)
        hasher.update(b"\0")
    return hasher.hexdigest()


def candidate_tree_digest(root: str | Path) -> str:
    """Digest candidate content, excluding audit and release attestation."""
    return _release_tree_digest(
        root,
        excluded_paths=_CANDIDATE_DIGEST_EXCLUSIONS,
        projection_paths=_CANDIDATE_DIGEST_PROJECTION_PATHS,
    )


def production_tree_digest(root: str | Path) -> str:
    """Digest production bytes, excluding release attestation circularity."""
    return _release_tree_digest(
        root,
        excluded_paths=_PRODUCTION_DIGEST_EXCLUSIONS,
        projection_paths=_PRODUCTION_DIGEST_PROJECTION_PATHS,
    )


def atomic_promote_many(
    promotions: Iterable[tuple[str | Path, str | Path]],
    *,
    validate: Callable[[], None] | None = None,
) -> None:
    resolved = [
        (Path(staging).resolve(), Path(target).resolve())
        for staging, target in promotions
    ]
    if not resolved:
        raise ValueError("at least one promotion is required")
    targets = [target for _, target in resolved]
    if len(set(targets)) != len(targets):
        raise ValueError("promotion targets must be unique")
    for staging, target in resolved:
        if staging == target or not staging.is_dir():
            raise ValueError(
                "staging must be an existing directory distinct from target"
            )
        target.parent.mkdir(parents=True, exist_ok=True)

    backups = [
        target.with_name(
            f".{target.name}.backup-{os.getpid()}-{index}"
        )
        for index, (_, target) in enumerate(resolved)
    ]
    for (_, target), backup in zip(resolved, backups):
        if backup.parent != target.parent:
            raise ValueError("unsafe backup path")
        if backup.exists():
            shutil.rmtree(backup)

    backed_up: list[tuple[Path, Path]] = []
    promoted: list[tuple[Path, Path]] = []
    try:
        for (_, target), backup in zip(resolved, backups):
            if target.exists():
                os.replace(target, backup)
                backed_up.append((target, backup))
        for staging, target in resolved:
            os.replace(staging, target)
            promoted.append((staging, target))
        if validate is not None:
            validate()
    except BaseException:
        for staging, target in reversed(promoted):
            if target.exists():
                if staging.exists():
                    shutil.rmtree(staging)
                os.replace(target, staging)
        for target, backup in reversed(backed_up):
            if target.exists():
                shutil.rmtree(target)
            if backup.exists():
                os.replace(backup, target)
        raise
    else:
        for backup in backups:
            if backup.exists():
                try:
                    shutil.rmtree(backup)
                except OSError:
                    pass


def atomic_promote(staging: str | Path, target: str | Path) -> None:
    atomic_promote_many(((staging, target),))


def publication_release_lock_path(
    public_root: str | Path,
    dist_root: str | Path,
) -> Path:
    identity = canonical_json_bytes(
        {
            "distRoot": os.path.normcase(str(Path(dist_root).resolve())),
            "publicRoot": os.path.normcase(str(Path(public_root).resolve())),
        }
    )
    digest = hashlib.sha256(identity).hexdigest()
    return (
        Path(tempfile.gettempdir()).resolve()
        / "lostark-explorer-release-locks"
        / f"{digest}.lock"
    )


@contextmanager
def repository_release_lock(path: str | Path) -> Iterator[None]:
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = lock_path.open("a+b")
    acquired = False
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(
                    handle.fileno(),
                    fcntl.LOCK_EX | fcntl.LOCK_NB,
                )
        except OSError as error:
            raise RuntimeError(
                "story release lock is already held"
            ) from error
        acquired = True
        yield
    finally:
        if acquired:
            handle.seek(0)
            try:
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()
