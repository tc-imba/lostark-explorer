import packageJson from "../../package.json";
import { describe, expect, it } from "vitest";

describe("E2E command boundaries", () => {
  it("keeps real-artifact E2E separate from explicit fixture builds", () => {
    expect(packageJson.scripts["test:e2e"]).not.toMatch(/build|fixture/i);
    expect(packageJson.scripts["test:e2e"]).toMatch(
      /assert-real-artifacts/,
    );
    expect(packageJson.scripts["test:e2e:fixtures:root"]).toMatch(
      /build:e2e:fixtures:root/,
    );
    expect(packageJson.scripts["test:e2e:fixtures:pages"]).toMatch(
      /build:e2e:fixtures:pages/,
    );
  });
});
