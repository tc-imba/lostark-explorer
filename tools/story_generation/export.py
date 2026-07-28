"""Frontend-compatible artifact export, hashing, scanning, and promotion."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from contextlib import contextmanager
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
        ("artifacts", "auditReportDigest"),
        ("artifacts", "productionBuildDigest"),
    },
    "story-data/manifest.json": {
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
