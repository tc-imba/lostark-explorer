const baseUrl = import.meta.env.BASE_URL;

export function storyDataUrl(relativePath: string): string {
  const normalizedBase = baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`;
  const normalizedPath = relativePath.replace(/^\/+/, "");
  return `${normalizedBase}story-data/${normalizedPath}`;
}

export async function loadStaticJson<T>(relativePath: string): Promise<T> {
  const response = await fetch(storyDataUrl(relativePath), {
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    throw new Error(`无法读取静态剧情资料：${relativePath}`);
  }

  return (await response.json()) as T;
}

export async function loadOptionalStaticJson<T>(
  relativePath: string | undefined,
): Promise<T | null> {
  if (!relativePath) {
    return null;
  }

  const response = await fetch(storyDataUrl(relativePath), {
    headers: { Accept: "application/json" },
  });

  if (response.status === 404) {
    return null;
  }

  if (!response.ok) {
    throw new Error(`无法读取静态剧情资料：${relativePath}`);
  }

  return (await response.json()) as T;
}
