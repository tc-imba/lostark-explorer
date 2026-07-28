import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const dist = path.join(root, "dist");
const required = [
  path.join(dist, "index.html"),
  path.join(dist, "story-data", "manifest.json"),
];

for (const file of required) {
  if (!fs.existsSync(file)) {
    console.error(
      `Real-artifact E2E requires an existing production build: missing ${path.relative(root, file)}`,
    );
    process.exit(1);
  }
}

const fixtureMarker = path.join(
  dist,
  "story-data",
  "fixture-build.json",
);
if (fs.existsSync(fixtureMarker)) {
  console.error(
    "Real-artifact E2E refuses a fixture build. Use test:e2e:fixtures:root or test:e2e:fixtures:pages.",
  );
  process.exit(1);
}

const manifest = JSON.parse(
  fs.readFileSync(path.join(dist, "story-data", "manifest.json"), "utf8"),
);
if (manifest.sourceDigest === "source-fixture") {
  console.error(
    "Real-artifact E2E refuses the known app fixture manifest. Use test:e2e:fixtures:root or test:e2e:fixtures:pages.",
  );
  process.exit(1);
}
