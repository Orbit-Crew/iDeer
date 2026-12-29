import { existsSync, readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "@rstest/core";

import { CURATED_CAPABILITY_COPY } from "@/core/capabilities/curated-copy";

// The merged tree ships skills from two roots: the upstream public set
// (skills/public) and the local bundled catalog (resources/skills). Curated
// presentation metadata may cover either, so staleness is judged against the
// union.
const skillRoots = [
  join(process.cwd(), "../skills/public"),
  join(process.cwd(), "../resources/skills"),
];
const skillCatalogNames = skillRoots.flatMap((root) =>
  readdirSync(root).filter((name) => existsSync(join(root, name, "SKILL.md"))),
);
const bundled = JSON.parse(
  readFileSync(join(process.cwd(), "../bundled-resources.json"), "utf8"),
) as { resources: Array<{ type: string; slug: string }> };
const agentCatalogSlugs = bundled.resources
  .filter((resource) => resource.type === "agent")
  .map((resource) => resource.slug);

const curatedEntries = Object.entries(CURATED_CAPABILITY_COPY);

describe("curated capability copy catalog", () => {
  it("only defines skill title/icon metadata for existing catalog skills", () => {
    expect(skillCatalogNames.length).toBeGreaterThan(0);
    const skillPresentationKeys = curatedEntries
      .filter(([, entry]) => entry.title !== undefined || entry.icon)
      .map(([key]) => key);

    expect(skillPresentationKeys).toHaveLength(10);
    expect(
      skillPresentationKeys.filter((key) => !skillCatalogNames.includes(key)),
    ).toEqual([]);
  });

  it("only defines agent curated copy for bundled agent slugs", () => {
    expect(agentCatalogSlugs.length).toBeGreaterThan(0);
    const agentCuratedKeys = curatedEntries
      .filter(
        ([, entry]) =>
          entry.appliesTo === "agent" || entry.appliesTo === "both",
      )
      .map(([key]) => key);

    expect(agentCuratedKeys).toHaveLength(16);
    expect(
      agentCuratedKeys.filter((key) => !agentCatalogSlugs.includes(key)),
    ).toEqual([]);
  });

  it("keeps every curated key inside the known capability catalogs", () => {
    const knownSlugs = new Set([...skillCatalogNames, ...agentCatalogSlugs]);
    const staleKeys = curatedEntries
      .map(([key]) => key)
      .filter((key) => !knownSlugs.has(key));

    expect(staleKeys).toEqual([]);
  });

  it("provides non-empty zh-CN copy for every curated entry", () => {
    const emptyCopy = curatedEntries
      .filter(([, entry]) => !entry.description?.["zh-CN"]?.trim())
      .map(([key]) => key);

    expect(emptyCopy).toEqual([]);
  });

  it.each([
    [
      "backend builtin.json",
      join(
        process.cwd(),
        "../backend/packages/harness/deerflow/capabilities/builtin.json",
      ),
    ],
    [
      "frontend builtin.demo.json",
      join(process.cwd(), "src/core/capabilities/builtin.demo.json"),
    ],
  ])(
    "%s setup copy (en-US and zh-CN) never names the upstream brand DeerFlow",
    (label, catalogPath) => {
      const catalog = JSON.parse(readFileSync(catalogPath, "utf8")) as Array<{
        id: string;
        setup?: Partial<Record<string, string>>;
      }>;
      expect(catalog.length).toBeGreaterThan(0);
      // Every builtin entry carries localized setup copy; requiring it here
      // keeps the brand check from passing vacuously if setup fields vanish.
      const missingSetup = catalog
        .filter(
          (entry) =>
            !entry.setup?.["en-US"]?.trim() || !entry.setup?.["zh-CN"]?.trim(),
        )
        .map((entry) => entry.id);
      expect(missingSetup).toEqual([]);
      const offending = catalog.flatMap((entry) =>
        (["en-US", "zh-CN"] as const)
          .filter((locale) => entry.setup?.[locale]?.includes("DeerFlow"))
          .map((locale) => `${label}:${entry.id}:${locale}`),
      );
      expect(offending).toEqual([]);
    },
  );

  it("builtin.demo.json does not expose upstream deer-flow GitHub source URLs", () => {
    const demoCatalog = JSON.parse(
      readFileSync(
        join(process.cwd(), "src/core/capabilities/builtin.demo.json"),
        "utf8",
      ),
    ) as Array<{ id: string; source?: string }>;
    const offending = demoCatalog
      .filter((entry) =>
        (entry.source ?? "").includes("github.com/bytedance/deer-flow"),
      )
      .map((entry) => entry.id);

    expect(offending).toEqual([]);
  });
});
