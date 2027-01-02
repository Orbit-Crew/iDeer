import { afterEach, describe, expect, it, rs } from "@rstest/core";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

import RootError from "@/app/error";
import GlobalError from "@/app/global-error";
import WorkspaceError from "@/app/workspace/error";

const SECRET_MESSAGE = "SECRET_DB_PASSWORD_LEAK";
const SECRET_STACK =
  "Error: SECRET_DB_PASSWORD_LEAK\n    at secretFrame (leak.ts:1:1)";

function secretError() {
  const error = new Error(SECRET_MESSAGE);
  error.stack = SECRET_STACK;
  return error;
}

function renderGlobalError(reset: () => void) {
  // GlobalError replaces the root layout and renders <html>/<body>; mount into
  // document directly so React 19 treats them as document singletons without
  // warning about <html> inside a <div>.
  render(<GlobalError error={secretError()} reset={reset} />, {
    container: document as unknown as HTMLElement,
    baseElement: document.body,
  });
}

afterEach(() => {
  cleanup();
  rs.clearAllMocks();
});

describe("global-error boundary", () => {
  it("renders a safe fallback with its own html/body and hides error details", () => {
    renderGlobalError(rs.fn());

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      /something went wrong/i,
    );
    expect(screen.getByText(/please try again/i)).toBeInTheDocument();
    expect(document.body.textContent).not.toContain(SECRET_MESSAGE);
    expect(document.body.textContent).not.toContain("secretFrame");
  });

  it("calls reset when the retry button is clicked", () => {
    const reset = rs.fn();
    renderGlobalError(reset);

    fireEvent.click(screen.getByRole("button", { name: /try again/i }));

    expect(reset).toHaveBeenCalledTimes(1);
  });
});

describe("root error boundary", () => {
  it("renders a safe fallback with a home link and hides error details", () => {
    render(<RootError error={secretError()} reset={rs.fn()} />);

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      /something went wrong/i,
    );
    expect(document.body.textContent).not.toContain(SECRET_MESSAGE);
    expect(document.body.textContent).not.toContain("secretFrame");
    expect(screen.getByRole("link", { name: /back to home/i })).toHaveAttribute(
      "href",
      "/",
    );
  });

  it("calls reset when the retry button is clicked", () => {
    const reset = rs.fn();
    render(<RootError error={secretError()} reset={reset} />);

    fireEvent.click(screen.getByRole("button", { name: /try again/i }));

    expect(reset).toHaveBeenCalledTimes(1);
  });
});

describe("workspace error boundary", () => {
  it("renders a safe fallback with a workspace link and hides error details", () => {
    render(<WorkspaceError error={secretError()} reset={rs.fn()} />);

    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      /something went wrong/i,
    );
    expect(document.body.textContent).not.toContain(SECRET_MESSAGE);
    expect(document.body.textContent).not.toContain("secretFrame");
    expect(
      screen.getByRole("link", { name: /back to workspace/i }),
    ).toHaveAttribute("href", "/workspace");
  });

  it("calls reset when the retry button is clicked", () => {
    const reset = rs.fn();
    render(<WorkspaceError error={secretError()} reset={reset} />);

    fireEvent.click(screen.getByRole("button", { name: /try again/i }));

    expect(reset).toHaveBeenCalledTimes(1);
  });
});
