import { describe, expect, it, rs } from "@rstest/core";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import { CitationLink } from "@/components/workspace/citations/citation-link";
import { enUS } from "@/core/i18n/locales/en-US";

rs.mock("@/core/i18n/hooks", () => ({
  useI18n: () => ({ locale: "en-US", t: enUS }),
}));

describe("CitationLink rendering", () => {
  it("strips the citation prefix from React element arrays", () => {
    const html = renderToStaticMarkup(
      createElement(
        CitationLink,
        { href: "https://example.com/report" },
        createElement("span", { key: "prefix" }, "citation:"),
        createElement("span", { key: "title" }, "Test Source"),
      ),
    );

    expect(html).not.toContain("citation:");
    expect(html).toContain("Test Source");
  });
});
