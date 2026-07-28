import type { SourceReference } from "../types";

export interface CinematicRouteSelection {
  reference?: SourceReference;
  shotId?: string;
}

export type AppRoute =
  | ({
      kind: "main";
      storylineId: string;
    } & CinematicRouteSelection)
  | ({
      kind: "side";
      sideStoryId: string;
    } & CinematicRouteSelection)
  | {
      kind: "story";
      storylineId: string;
      questId?: number;
      evidenceIds: string[];
      blockId?: string;
      returnAnchor?: string;
      appendixEntryId?: string;
    }
  | { kind: "audit" }
  | { kind: "search"; query: string };

function parseReference(params: URLSearchParams): SourceReference | undefined {
  const type = params.get("refType");
  const refId = params.get("refId");
  const itemId = params.get("item");
  if (
    !refId ||
    !itemId ||
    !["quest", "cutscene", "supplement"].includes(type ?? "")
  ) {
    return undefined;
  }
  return {
    type: type as SourceReference["type"],
    refId,
    itemId,
  };
}

export function parseHashRoute(hash: string): AppRoute {
  const routeText = hash.replace(/^#/, "") || "/story/4+19";
  const [pathname, queryText = ""] = routeText.split("?");
  const params = new URLSearchParams(queryText);

  if (pathname === "/audit") {
    return { kind: "audit" };
  }

  if (pathname === "/search") {
    return { kind: "search", query: params.get("q") ?? "" };
  }

  const mainMatch = pathname.match(/^\/main\/(.+)$/);
  if (mainMatch) {
    return {
      kind: "main",
      storylineId: decodeURIComponent(mainMatch[1] ?? "1"),
      reference: parseReference(params),
      shotId: params.get("shot") ?? undefined,
    };
  }

  const sideMatch = pathname.match(/^\/side\/(.+)$/);
  if (sideMatch) {
    return {
      kind: "side",
      sideStoryId: decodeURIComponent(sideMatch[1] ?? ""),
      reference: parseReference(params),
      shotId: params.get("shot") ?? undefined,
    };
  }

  const storylineId = decodeURIComponent(
    pathname.match(/^\/story\/(.+)$/)?.[1] ?? "4+19",
  );
  const questParam = params.get("quest");
  const questId = questParam
    ? Number(questParam.replace(/^Q/i, ""))
    : undefined;

  return {
    kind: "story",
    storylineId,
    questId: Number.isFinite(questId) ? questId : undefined,
    evidenceIds: params.getAll("evidence"),
    blockId: params.get("block") ?? undefined,
    returnAnchor: params.get("return") ?? undefined,
    appendixEntryId: params.get("appendix") ?? undefined,
  };
}

function buildCinematicHash(
  kind: "main" | "side",
  id: string,
  selection?: CinematicRouteSelection,
): string {
  const params = new URLSearchParams();
  if (selection?.reference) {
    params.set("refType", selection.reference.type);
    params.set("refId", selection.reference.refId);
    params.set("item", selection.reference.itemId);
  }
  if (selection?.shotId) {
    params.set("shot", selection.shotId);
  }
  const query = params.toString();
  return `#/${kind}/${encodeURIComponent(id)}${query ? `?${query}` : ""}`;
}

export function buildMainHash(
  storylineId: string,
  selection?: CinematicRouteSelection,
): string {
  return buildCinematicHash("main", storylineId, selection);
}

export function buildSideHash(
  sideStoryId: string,
  selection?: CinematicRouteSelection,
): string {
  return buildCinematicHash("side", sideStoryId, selection);
}

export function buildStoryHash(
  storylineId: string,
  selection?: {
    questId?: number;
    evidenceIds?: string[];
    blockId?: string;
    returnAnchor?: string;
    appendixEntryId?: string;
  },
): string {
  const params = new URLSearchParams();
  if (selection?.questId) {
    params.set("quest", `Q${selection.questId}`);
  }
  for (const evidenceId of selection?.evidenceIds ?? []) {
    params.append("evidence", evidenceId);
  }
  if (selection?.blockId) {
    params.set("block", selection.blockId);
  }
  if (selection?.returnAnchor) {
    params.set("return", selection.returnAnchor);
  }
  if (selection?.appendixEntryId) {
    params.set("appendix", selection.appendixEntryId);
  }
  const query = params.toString();
  return `#/story/${storylineId}${query ? `?${query}` : ""}`;
}
