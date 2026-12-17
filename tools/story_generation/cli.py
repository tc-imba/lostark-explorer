"""Command-line entry point for pilot, generation, validation, and auto modes."""

from __future__ import annotations

import argparse
from pathlib import Path

from .cache import DigestCache
from .client import ResponsesClient, resolve_client_config
from .corpus import (
    build_corpus,
    build_main_corpus,
    load_canonical,
    load_compact_aid,
    load_enriched_source,
)
from .pipeline import FullStoryPipeline, StoryPipeline
from .prompts import (
    build_editorial_prompt,
    editorial_source_digest,
    validate_editorial_metadata,
)


DEFAULT_CANONICAL = Path(
    r"C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp"
    r"\lostark-quests-verified.json"
)
DEFAULT_COMPACT = Path(
    r"C:\Users\ADMIN\AppData\Local\Temp\claude-agent-tmp"
    r"\lostark-story-main.zh.jsonl"
)


def _editorial_validator(storyline, quests):
    evidence_index = {
        item["evidenceId"]: item
        for quest in quests
        for item in quest["evidence"]
    }
    source_digest = editorial_source_digest(storyline, quests)
    return lambda value: validate_editorial_metadata(
        value,
        storyline["questIds"],
        evidence_index=evidence_index,
        source_digest=source_digest,
    )


def _pipeline_sensitive_values(config) -> tuple[str, ...]:
    return tuple(config.sensitive_values)


def _pipeline_secret_values(config) -> tuple[str, ...]:
    return tuple(config.secret_values)


def _apply_full_invalidations(
    pipeline: FullStoryPipeline,
    invalidations: list[str],
) -> None:
    for invalidation in invalidations:
        prefix, separator, value = invalidation.partition(":")
        if not separator or not value:
            raise RuntimeError(
                "full cache invalidation requires a typed prefix and value"
            )
        if prefix == "main":
            pipeline.invalidate_main_storyline_cache(value)
        elif prefix == "side-quest":
            try:
                quest_id = int(value)
            except ValueError as error:
                raise RuntimeError(
                    "full cache invalidation requires a numeric side quest ID"
                ) from error
            pipeline.invalidate_side_quest_cache(quest_id)
        elif prefix == "side-story":
            pipeline.invalidate_side_story_cache(value)
        elif prefix == "side-match":
            pipeline.invalidate_side_match_cache(value)
        else:
            raise RuntimeError(
                "full cache invalidation requires one of "
                "main, side-quest, side-story, or side-match"
            )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lostark-story",
        description="Generate and validate audited Lost Ark story artifacts.",
    )
    parser.add_argument(
        "mode",
        choices=(
            "pilot",
            "generate",
            "validate",
            "auto",
            "generate-main",
            "validate-main",
            "generate-side",
            "validate-side",
            "source",
            "generate-full",
            "validate-full",
            "auto-full",
        ),
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_CANONICAL)
    parser.add_argument("--compact-aid", type=Path, default=DEFAULT_COMPACT)
    parser.add_argument(
        "--source",
        type=Path,
        default=Path(".story-work/story-sources.json"),
    )
    parser.add_argument("--efgame", type=Path)
    parser.add_argument(
        "--source-output",
        type=Path,
        default=Path(".story-work/story-sources.json"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("apps/story-explorer/public/story-data"),
    )
    parser.add_argument(
        "--main-root",
        type=Path,
        default=Path(".story-work/main-candidate"),
    )
    parser.add_argument("--work-dir", type=Path, default=Path(".story-work"))
    parser.add_argument("--cache-dir", type=Path, default=Path(".story-cache"))
    parser.add_argument("--auth-file", type=Path)
    parser.add_argument("--codex-home", type=Path)
    parser.add_argument("--allow-remote-proxy", action="store_true")
    parser.add_argument("--no-cache", action="store_true")
    parser.add_argument("--storyline")
    parser.add_argument("--invalidate", action="append", default=[])
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.mode == "source":
        if args.efgame is None:
            raise RuntimeError("source mode requires --efgame")
        from scripts.story_data.enrich_story_sources import (
            enrich_story_sources,
        )

        result = enrich_story_sources(
            args.input,
            args.efgame,
            args.source_output,
        )
        counts = result.get("counts") or {}
        print(
            "enriched story source; "
            f"quests={counts.get('quests', 0)}/4006"
        )
        return 0

    full_mode = args.mode in {
        "generate-full",
        "validate-full",
        "auto-full",
    }
    if full_mode:
        source_path = args.source
        if args.mode != "validate-full" and args.efgame is not None:
            from scripts.story_data.enrich_story_sources import (
                enrich_story_sources,
            )

            source_path = args.source_output
            enrich_story_sources(args.input, args.efgame, source_path)
        source = load_enriched_source(source_path)
        sensitive_values = ()
        secret_values = ()
        pipeline = FullStoryPipeline(
            source=source,
            cache=DigestCache(args.cache_dir),
            work_root=args.work_dir,
            public_root=args.output,
            main_root=args.main_root,
            sensitive_values=sensitive_values,
            secret_values=secret_values,
            no_cache=args.no_cache,
            progress=lambda stage: print(f"[full] {stage}"),
        )
        _apply_full_invalidations(pipeline, args.invalidate)
        result = pipeline.run(args.mode)
        if args.mode == "validate-full":
            print(
                "validated full story corpus; "
                f"candidate="
                f"{str(result['candidateContentPassed']).lower()}"
            )
            return 0 if result["candidateContentPassed"] else 1
        coverage = result["audit"]["coverage"]
        print(
            f"quests={coverage['quests']}; "
            f"main={coverage['mainQuests']}; "
            f"storylines={coverage['mainStorylines']}; "
            f"nonMainClassified="
            f"{coverage['classifiedNonMainQuests']}; "
            f"candidate="
            f"{str(result['audit']['candidateContentPassed']).lower()}; "
            f"promoted={str(result['promoted']).lower()}"
        )
        return 0

    main_mode = args.mode in {"generate-main", "validate-main"}
    side_mode = args.mode in {"generate-side", "validate-side"}
    if main_mode:
        corpus = build_main_corpus(load_enriched_source(args.source))
    elif side_mode:
        corpus = load_enriched_source(args.source)
    else:
        corpus = build_corpus(
            load_canonical(args.input),
            load_compact_aid(args.compact_aid),
        )
    sensitive_values = []
    secret_values = []
    if args.mode in {"validate", "validate-main", "validate-side"}:
        def unavailable_generator(storyline, quests):
            raise RuntimeError("validate mode performs no model calls")

        generator = unavailable_generator
    elif not main_mode and not side_mode:
        config = resolve_client_config(
            auth_file=args.auth_file,
            codex_home=args.codex_home,
            allow_remote_proxy=args.allow_remote_proxy,
        )
        sensitive_values = _pipeline_sensitive_values(config)
        secret_values = _pipeline_secret_values(config)
        client = ResponsesClient(config)

        def generator(storyline, quests):
            prompt = build_editorial_prompt(storyline, quests)
            return client.generate_json(
                prompt,
                validator=_editorial_validator(storyline, quests),
            )
    else:
        def generator(storyline, quests):
            raise RuntimeError(
                "cinematic v2 uses its deterministic assembly path"
            )

    pipeline = StoryPipeline(
        corpus=corpus,
        metadata_generator=generator,
        cache=DigestCache(args.cache_dir),
        work_root=args.work_dir,
        public_root=args.output,
        sensitive_values=sensitive_values,
        secret_values=secret_values,
    )
    for invalidation in args.invalidate:
        if invalidation.startswith("side-quest:"):
            if not side_mode:
                raise RuntimeError(
                    "side quest invalidation requires a side mode"
                )
            pipeline.invalidate_side_quest_cache(
                int(invalidation.split(":", 1)[1])
            )
        elif invalidation.startswith("side-story:"):
            if not side_mode:
                raise RuntimeError(
                    "side story invalidation requires a side mode"
                )
            pipeline.invalidate_side_story_cache(
                invalidation.split(":", 1)[1]
            )
        elif invalidation.startswith("side-match:"):
            if not side_mode:
                raise RuntimeError(
                    "side match invalidation requires a side mode"
                )
            pipeline.invalidate_side_match_cache(
                invalidation.split(":", 1)[1],
                main_root=args.main_root,
            )
        elif invalidation.startswith("main:"):
            pipeline.invalidate_main_storyline_cache(
                invalidation.split(":", 1)[1]
            )
        elif main_mode or side_mode:
            raise RuntimeError(
                "cinematic cache invalidation requires a typed prefix"
            )
        else:
            pipeline.invalidate_storyline_cache(invalidation)
    if args.mode == "generate-main":
        result = pipeline.run_main(
            no_cache=args.no_cache,
            storyline_id=args.storyline,
        )
        print(
            f"generated {len(result['documents'])} main storylines; "
            f"candidate="
            f"{str(result['audit']['candidateContentPassed']).lower()}"
        )
        return 0 if result["audit"]["candidateContentPassed"] else 1
    if args.mode == "validate-main":
        result = pipeline.validate_main(storyline_id=args.storyline)
        print(
            "validated main screenplay candidate; "
            f"candidate={str(result['candidateContentPassed']).lower()}"
        )
        return 0 if result["candidateContentPassed"] else 1
    if args.mode == "generate-side":
        result = pipeline.run_side(
            main_root=args.main_root,
            no_cache=args.no_cache,
        )
        print(
            f"generated {len(result['documents'])} side stories; "
            f"candidate="
            f"{str(result['audit']['candidateContentPassed']).lower()}"
        )
        return 0 if result["audit"]["candidateContentPassed"] else 1
    if args.mode == "validate-side":
        result = pipeline.validate_side(main_root=args.main_root)
        print(
            "validated side screenplay candidate; "
            f"candidate={str(result['candidateContentPassed']).lower()}"
        )
        return 0 if result["candidateContentPassed"] else 1
    result = pipeline.run(
        args.mode,
        no_cache=args.no_cache,
        storyline_id=args.storyline,
    )
    if args.mode == "validate":
        print(
            f"validated {result['validStorylines']}/{result['totalStorylines']} storylines"
        )
        return 0 if result["candidateContentPassed"] else 1
    print(
        f"generated {len(result['documents'])} storylines; "
        f"candidate={str(result['audit']['candidateContentPassed']).lower()}; "
        f"promoted={str(result['promoted']).lower()}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
