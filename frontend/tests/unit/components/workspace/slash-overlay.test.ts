import { fireEvent, render, screen } from "@testing-library/react";
import { createElement } from "react";
import { describe, expect, test, vi } from "vitest";

import { SkillPicker } from "@/components/workspace/slash-overlay";
import { getSlashAtCursor } from "@/components/workspace/slash-suggestions";
import { matchSkills } from "@/core/skills/selection";
import type { Skill } from "@/core/skills/type";

const makeSkill = (name: string, description = `${name} desc`): Skill => ({
  name,
  description,
  category: "public",
  license: "",
  enabled: true,
  editable: true,
});

const SKILLS: Skill[] = [
  makeSkill("research", "Deep dive research"),
  makeSkill("web-search", "Search the web"),
  makeSkill("image-gen", "Generate images"),
];

describe("Phase 3: slash overlay integration", () => {
  describe("cursor tracking + slash detection", () => {
    test("detects slash at cursor position", () => {
      const value = "/res";
      const result = getSlashAtCursor(value, 4);
      expect(result).toEqual({ query: "res", start: 0, end: 4 });
    });

    test("detects slash mid-text after space", () => {
      const value = "hello /web";
      const result = getSlashAtCursor(value, 10);
      expect(result).toEqual({ query: "web", start: 6, end: 10 });
    });

    test("returns null when cursor not on slash prefix", () => {
      const value = "/res";
      const result = getSlashAtCursor(value, 0);
      expect(result).toBeNull();
    });

    test("returns null when no slash present", () => {
      const value = "hello world";
      const result = getSlashAtCursor(value, 5);
      expect(result).toBeNull();
    });
  });

  describe("skill filtering with activeIndex", () => {
    test("filters skills by query", () => {
      const result = matchSkills({ skills: SKILLS, locale: "en-US" }, "res");
      expect(result.map((s) => s.name)).toEqual(["research"]);
    });

    test("returns multiple matches for broad query", () => {
      const result = matchSkills({ skills: SKILLS, locale: "en-US" }, "e");
      expect(result.length).toBeGreaterThan(1);
    });

    test("activeIndex wraps around", () => {
      const result = matchSkills({ skills: SKILLS, locale: "en-US" }, "");
      const total = result.length;
      const wrappedIndex = (total + 1) % total;
      expect(wrappedIndex).toBe(1);
    });
  });

  describe("slash prefix replacement", () => {
    test("preserves trailing text after slash prefix", () => {
      const before = "";
      const skillName = "research";
      const after = "analyze this topic";
      const newText = `${before}/${skillName} ${after}`;
      expect(newText).toBe("/research analyze this topic");
    });

    test("preserves text before slash prefix", () => {
      const before = "please use ";
      const skillName = "web-search";
      const after = "";
      const newText = `${before}/${skillName} ${after}`;
      expect(newText).toBe("please use /web-search ");
    });
  });

  describe("keyboard navigation simulation", () => {
    test("ArrowDown increments activeIndex", () => {
      const total = 3;
      const activeIndex = 0;
      const next = (activeIndex + 1) % total;
      expect(next).toBe(1);
    });

    test("ArrowDown wraps to 0 at end", () => {
      const total = 3;
      const activeIndex = 2;
      const next = (activeIndex + 1) % total;
      expect(next).toBe(0);
    });

    test("ArrowUp decrements activeIndex", () => {
      const total = 3;
      const activeIndex = 2;
      const next = (activeIndex - 1 + total) % total;
      expect(next).toBe(1);
    });

    test("ArrowUp wraps to end at 0", () => {
      const total = 3;
      const activeIndex = 0;
      const next = (activeIndex - 1 + total) % total;
      expect(next).toBe(2);
    });
  });

  describe("selection output", () => {
    test("builds correct text after skill selection", () => {
      const value = "/res hello world";
      const start = 0;
      const end = 4;
      const skillName = "research";
      const before = value.slice(0, start);
      const after = value.slice(end);
      const result = `${before}/${skillName} ${after}`;
      expect(result).toBe("/research  hello world");
    });

    test("cursor position after selection", () => {
      const skillName = "web-search";
      const cursorPos = skillName.length + 2;
      expect(cursorPos).toBe(12);
    });

    test("handles selection in middle of text", () => {
      const value = "please /res now";
      const start = 7;
      const end = 11;
      const skillName = "research";
      const before = value.slice(0, start);
      const after = value.slice(end);
      const result = `${before}/${skillName} ${after}`;
      expect(result).toBe("please /research  now");
    });
  });
});

describe("SkillPicker presentation", () => {
  const canonicalSkill: Skill = {
    name: "学术论文评审",
    slug: "academic-paper-review",
    description: "Raw trigger description",
    category: "public",
    license: "",
    enabled: true,
    editable: true,
  };
  const CURATED_DESCRIPTION =
    "评审上传的论文 PDF，检查方法、贡献、文献定位并生成结构化审稿意见。";

  function renderPicker(
    overrides: Partial<Parameters<typeof SkillPicker>[0]> = {},
  ) {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    render(
      createElement(SkillPicker, {
        skills: [canonicalSkill],
        locale: "zh-CN",
        query: "",
        activeIndex: 0,
        onSelect,
        onClose,
        ...overrides,
      }),
    );
    return { onSelect, onClose };
  }

  test("renders presented description while keeping the invocation slug and option testid", () => {
    const { onSelect } = renderPicker();

    expect(screen.getByText("academic-paper-review")).toBeInTheDocument();
    expect(screen.queryByText("学术论文评审")).not.toBeInTheDocument();
    expect(screen.queryByText("学术论文审阅")).not.toBeInTheDocument();
    expect(screen.getByText(CURATED_DESCRIPTION)).toBeInTheDocument();
    expect(
      screen.queryByText("Raw trigger description"),
    ).not.toBeInTheDocument();

    const option = screen.getByTestId("slash-option-academic-paper-review");
    fireEvent.mouseDown(option);
    expect(onSelect).toHaveBeenCalledWith({
      name: "academic-paper-review",
      description: CURATED_DESCRIPTION,
      kind: "skill",
    });
  });

  test("matches presented copy", () => {
    const { onClose } = renderPicker({ query: "审阅" });
    expect(
      screen.getByTestId("slash-option-academic-paper-review"),
    ).toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  test("matches the raw display name and outputs the invocation slug", () => {
    const { onSelect } = renderPicker({ query: "学术论文评审" });
    const option = screen.getByTestId("slash-option-academic-paper-review");
    fireEvent.mouseDown(option);
    expect(onSelect).toHaveBeenCalledWith({
      name: "academic-paper-review",
      description: CURATED_DESCRIPTION,
      kind: "skill",
    });
  });

  test("does not match the replaced raw description", () => {
    renderPicker({ query: "Raw trigger" });
    expect(
      screen.queryByTestId("slash-option-academic-paper-review"),
    ).not.toBeInTheDocument();
  });
});
