import fs from "node:fs";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

function fixtureAssetsPlugin(fixtureRoot: string): Plugin {
  return {
    name: "story-explorer-fixture-assets",
    apply: "build",
    generateBundle() {
      const emitDirectory = (directory: string) => {
        for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
          const absolutePath = path.join(directory, entry.name);
          if (entry.isDirectory()) {
            emitDirectory(absolutePath);
            continue;
          }

          const relativePath = path
            .relative(fixtureRoot, absolutePath)
            .split(path.sep)
            .join("/");

          this.emitFile({
            type: "asset",
            fileName: `story-data/${relativePath}`,
            source: fs.readFileSync(absolutePath),
          });
        }
      };

      emitDirectory(fixtureRoot);
      this.emitFile({
        type: "asset",
        fileName: "story-data/fixture-build.json",
        source: JSON.stringify({
          fixture: true,
          generatedBy: "story-explorer fixture build",
        }),
      });
    },
  };
}

export default defineConfig(({ mode }) => {
  const fixtureRoot = path.resolve(
    __dirname,
    "tests/fixtures",
    mode.startsWith("test-fixtures")
      ? "story-data-v2"
      : "story-data",
  );
  return {
  base:
    process.env.STORY_EXPLORER_BASE ||
    (mode === "test-fixtures-pages" ? "/lostark-explorer/" : "/"),
  plugins: [
    react(),
    ...(mode.startsWith("test-fixtures")
      ? [fixtureAssetsPlugin(fixtureRoot)]
      : []),
  ],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test-setup.ts",
    css: true,
    include: ["src/**/*.test.{ts,tsx}"],
    exclude: ["tests/e2e/**", "node_modules/**", "dist/**"],
  },
  };
});
