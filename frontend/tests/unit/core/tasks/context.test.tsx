import { renderHook, act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  SubtasksProvider,
  useSubtask,
  useSubtaskContext,
  useUpdateSubtask,
} from "@/core/tasks/context";
import type { Subtask } from "@/core/tasks/types";

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function makeTask(overrides: Partial<Subtask> = {}): Subtask {
  return {
    id: "task-1",
    status: "in_progress",
    subagent_type: "general-purpose",
    description: "Do something",
    prompt: "Please do something",
    ...overrides,
  };
}

function wrapper({ children }: { children: React.ReactNode }) {
  return <SubtasksProvider>{children}</SubtasksProvider>;
}

// ---------------------------------------------------------------------------
// SubtasksProvider
// ---------------------------------------------------------------------------

describe("SubtasksProvider", () => {
  it("renders children", () => {
    render(
      <SubtasksProvider>
        <span>child content</span>
      </SubtasksProvider>,
    );
    expect(screen.getByText("child content")).toBeInTheDocument();
  });

  it("provides an empty tasks object by default", () => {
    const { result } = renderHook(() => useSubtaskContext(), { wrapper });
    expect(result.current.tasks).toEqual({});
  });

  it("provides a setTasks function", () => {
    const { result } = renderHook(() => useSubtaskContext(), { wrapper });
    expect(typeof result.current.setTasks).toBe("function");
  });
});

// ---------------------------------------------------------------------------
// useSubtaskContext outside a Provider
// ---------------------------------------------------------------------------

describe("useSubtaskContext without a Provider", () => {
  it("throws when no Provider is present", () => {
    // The context has no default value: consuming outside a Provider is a
    // bug (silent no-op writes would lose subtask updates), so the guard
    // throws instead of returning a noop context.
    const consoleError = vi
      .spyOn(console, "error")
      .mockImplementation(() => {});
    try {
      expect(() => renderHook(() => useSubtaskContext())).toThrow(
        "useSubtaskContext must be used within a SubtaskContext.Provider",
      );
    } finally {
      consoleError.mockRestore();
    }
  });

  it("returns context value when used inside SubtasksProvider", () => {
    const { result } = renderHook(() => useSubtaskContext(), { wrapper });
    expect(result.current).toHaveProperty("tasks");
    expect(result.current).toHaveProperty("setTasks");
  });

  it("reflects tasks set via setTasks", () => {
    const task = makeTask();
    const { result } = renderHook(() => useSubtaskContext(), { wrapper });

    act(() => {
      result.current.setTasks({ [task.id]: task });
    });

    expect(result.current.tasks).toEqual({ [task.id]: task });
  });

  it("replaces the entire tasks map on setTasks", () => {
    const task1 = makeTask({ id: "t1" });
    const task2 = makeTask({ id: "t2" });
    const { result } = renderHook(() => useSubtaskContext(), { wrapper });

    act(() => {
      result.current.setTasks({ t1: task1 });
    });
    expect(Object.keys(result.current.tasks)).toEqual(["t1"]);

    act(() => {
      result.current.setTasks({ t2: task2 });
    });
    expect(Object.keys(result.current.tasks)).toEqual(["t2"]);
  });
});

// ---------------------------------------------------------------------------
// useSubtask
// ---------------------------------------------------------------------------

describe("useSubtask", () => {
  it("returns undefined for a non-existent task id", () => {
    const { result } = renderHook(() => useSubtask("missing"), { wrapper });
    expect(result.current).toBeUndefined();
  });

  it("returns the task matching the given id", () => {
    const task = makeTask({ id: "find-me" });
    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        subtask: useSubtask("find-me"),
      }),
      { wrapper },
    );

    act(() => {
      result.current.ctx.setTasks({ "find-me": task });
    });

    // After re-render the hook should pick up the new task.
    expect(result.current.subtask).toEqual(task);
  });

  it("returns undefined after tasks are cleared", () => {
    const task = makeTask({ id: "clear-me" });
    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        subtask: useSubtask("clear-me"),
      }),
      { wrapper },
    );

    act(() => {
      result.current.ctx.setTasks({ "clear-me": task });
    });
    expect(result.current.subtask).toEqual(task);

    act(() => {
      result.current.ctx.setTasks({});
    });
    expect(result.current.subtask).toBeUndefined();
  });
});

// ---------------------------------------------------------------------------
// useUpdateSubtask
// ---------------------------------------------------------------------------

describe("useUpdateSubtask", () => {
  it("creates a new task entry when none exists", () => {
    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    act(() => {
      result.current.update({
        id: "new-task",
        status: "in_progress",
        subagent_type: "general-purpose",
        description: "brand new",
        prompt: "go",
        latestMessage: { content: "started" } as any,
      });
    });

    expect(result.current.ctx.tasks["new-task"]).toBeDefined();
    expect(result.current.ctx.tasks["new-task"]!.id).toBe("new-task");
    expect(result.current.ctx.tasks["new-task"]!.status).toBe("in_progress");
    expect(result.current.ctx.tasks["new-task"]!.description).toBe("brand new");
  });

  it("merges partial updates into an existing task", () => {
    const existing = makeTask({
      id: "merge-me",
      description: "original",
      status: "in_progress",
    });

    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    // Seed the task.
    act(() => {
      result.current.ctx.setTasks({ "merge-me": existing });
    });

    // Update with a partial (latestMessage triggers re-render).
    act(() => {
      result.current.update({
        id: "merge-me",
        status: "completed",
        result: "done",
        latestMessage: { content: "finished" } as any,
      });
    });

    const updated = result.current.ctx.tasks["merge-me"];
    expect(updated!.status).toBe("completed");
    expect(updated!.result).toBe("done");
    // Fields not provided in the partial should survive from the original.
    expect(updated!.description).toBe("original");
    expect(updated!.prompt).toBe("Please do something");
  });

  it("triggers a state update (re-render) when latestMessage is present", () => {
    const existing = makeTask({ id: "rerender" });
    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    act(() => {
      result.current.ctx.setTasks({ rerender: existing });
    });

    const tasksBefore = result.current.ctx.tasks;

    act(() => {
      result.current.update({
        id: "rerender",
        description: "updated",
        latestMessage: { content: "msg" } as any,
      });
    });

    // Reference equality should break because setTasks creates a new object.
    expect(result.current.ctx.tasks).not.toBe(tasksBefore);
    expect(result.current.ctx.tasks.rerender!.description).toBe("updated");
  });

  it("immutably updates a task without mutating previous state even when latestMessage is absent", () => {
    const existing = Object.freeze(makeTask({ id: "immutable-update" }));
    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    const initialMap = Object.freeze({ "immutable-update": existing });
    act(() => {
      result.current.ctx.setTasks(initialMap);
    });

    const tasksBefore = result.current.ctx.tasks;

    act(() => {
      result.current.update({
        id: "immutable-update",
        description: "updated immutably",
      });
    });

    expect(result.current.ctx.tasks).not.toBe(tasksBefore);
    expect(tasksBefore["immutable-update"]!.description).toBe("Do something");
    expect(result.current.ctx.tasks["immutable-update"]!.description).toBe(
      "updated immutably",
    );
  });

  it("returns the exact same tasks reference and skips re-render on no-op updates", () => {
    const existing = Object.freeze(
      makeTask({
        id: "noop-task",
        status: "completed",
        result: "done",
        modelName: "opus",
        usage: { inputTokens: 100, outputTokens: 20, totalTokens: 120 },
      }),
    );

    let renderCount = 0;
    const { result } = renderHook(
      () => {
        renderCount += 1;
        return {
          ctx: useSubtaskContext(),
          update: useUpdateSubtask(),
        };
      },
      { wrapper },
    );

    act(() => {
      result.current.ctx.setTasks(Object.freeze({ "noop-task": existing }));
    });

    const tasksBefore = result.current.ctx.tasks;
    const rendersBefore = renderCount;

    act(() => {
      result.current.update({
        id: "noop-task",
        status: "completed",
        result: "done",
        modelName: "opus",
        usage: { inputTokens: 100, outputTokens: 20, totalTokens: 120 },
      });
    });

    expect(result.current.ctx.tasks).toBe(tasksBefore);
    expect(renderCount).toBe(rendersBefore);
  });

  it("merges concurrent/consecutive batched updates without mutating previous state", () => {
    const existing = Object.freeze(makeTask({ id: "t1", description: "init" }));
    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    const initialMap = Object.freeze({ t1: existing });
    act(() => {
      result.current.ctx.setTasks(initialMap);
    });

    const tasksBefore = result.current.ctx.tasks;

    act(() => {
      result.current.update({
        id: "t1",
        steps: [
          {
            kind: "tool",
            message_index: 1,
            text: "step 1",
            truncated: false,
          },
        ],
      });
      result.current.update({
        id: "t1",
        steps: [
          {
            kind: "tool",
            message_index: 2,
            text: "step 2",
            truncated: false,
          },
        ],
        usage: { inputTokens: 50, outputTokens: 10, totalTokens: 60 },
      });
      result.current.update({
        id: "t2",
        status: "in_progress",
        subagent_type: "general-purpose",
        description: "sibling task",
        prompt: "run sibling",
      });
    });

    expect(tasksBefore).toEqual({ t1: existing });
    expect("t2" in tasksBefore).toBe(false);
    expect(
      result.current.ctx.tasks.t1!.steps?.map((s) => s.message_index),
    ).toEqual([1, 2]);
    expect(result.current.ctx.tasks.t1!.usage).toEqual({
      inputTokens: 50,
      outputTokens: 10,
      totalTokens: 60,
    });
    expect(result.current.ctx.tasks.t2!.description).toBe("sibling task");
  });

  it("keeps SubtasksProvider context value reference stable across parent re-renders", () => {
    const seenValues: Array<ReturnType<typeof useSubtaskContext>> = [];

    function Consumer() {
      const ctx = useSubtaskContext();
      seenValues.push(ctx);
      return null;
    }

    const { rerender } = render(
      <SubtasksProvider>
        <Consumer />
      </SubtasksProvider>,
    );

    rerender(
      <SubtasksProvider>
        <Consumer />
      </SubtasksProvider>,
    );

    expect(seenValues.length).toBeGreaterThanOrEqual(2);
    expect(seenValues[1]).toBe(seenValues[0]);
  });

  it("preserves existing latestMessage when updating other fields", () => {
    const existing = makeTask({
      id: "preserve-msg",
      latestMessage: { content: "original-msg" } as any,
    });

    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    act(() => {
      result.current.ctx.setTasks({ "preserve-msg": existing });
    });

    act(() => {
      result.current.update({
        id: "preserve-msg",
        status: "completed",
        // no latestMessage in the partial, so the existing one is kept
      });
    });

    // The original latestMessage should survive because the partial doesn't
    // include one, and the spread keeps the old value.
    expect(result.current.ctx.tasks["preserve-msg"]!.latestMessage).toEqual({
      content: "original-msg",
    });
    expect(result.current.ctx.tasks["preserve-msg"]!.status).toBe("completed");
  });

  it("overwrites latestMessage when a new one is provided", () => {
    const existing = makeTask({
      id: "overwrite-msg",
      latestMessage: { content: "old" } as any,
    });

    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    act(() => {
      result.current.ctx.setTasks({ "overwrite-msg": existing });
    });

    act(() => {
      result.current.update({
        id: "overwrite-msg",
        latestMessage: { content: "new" } as any,
      });
    });

    expect(result.current.ctx.tasks["overwrite-msg"]!.latestMessage).toEqual({
      content: "new",
    });
  });

  it("handles updating multiple different tasks", () => {
    const { result } = renderHook(
      () => ({
        ctx: useSubtaskContext(),
        update: useUpdateSubtask(),
      }),
      { wrapper },
    );

    act(() => {
      result.current.update({
        id: "a",
        status: "in_progress",
        subagent_type: "general-purpose",
        description: "task A",
        prompt: "a",
        latestMessage: { content: "a-start" } as any,
      });
    });

    act(() => {
      result.current.update({
        id: "b",
        status: "in_progress",
        subagent_type: "general-purpose",
        description: "task B",
        prompt: "b",
        latestMessage: { content: "b-start" } as any,
      });
    });

    expect(result.current.ctx.tasks.a!.description).toBe("task A");
    expect(result.current.ctx.tasks.b!.description).toBe("task B");
    expect(Object.keys(result.current.ctx.tasks)).toHaveLength(2);
  });
});

// ---------------------------------------------------------------------------
// Integration: multiple hooks sharing the same provider
// ---------------------------------------------------------------------------

describe("integration: shared provider state", () => {
  it("useSubtask reflects updates made via useUpdateSubtask", () => {
    const { result } = renderHook(
      () => ({
        update: useUpdateSubtask(),
        task: useSubtask("shared"),
      }),
      { wrapper },
    );

    act(() => {
      result.current.update({
        id: "shared",
        status: "in_progress",
        subagent_type: "general-purpose",
        description: "shared task",
        prompt: "go",
        latestMessage: { content: "hello" } as any,
      });
    });

    expect(result.current.task).toBeDefined();
    expect(result.current.task!.description).toBe("shared task");
    expect(result.current.task!.status).toBe("in_progress");
  });

  it("useSubtask returns updated status after useUpdateSubtask marks it completed", () => {
    const { result, rerender } = renderHook(
      () => ({
        update: useUpdateSubtask(),
        task: useSubtask("lifecycle"),
      }),
      { wrapper },
    );

    // Create
    act(() => {
      result.current.update({
        id: "lifecycle",
        status: "in_progress",
        subagent_type: "general-purpose",
        description: "lifecycle test",
        prompt: "run",
        latestMessage: { content: "started" } as any,
      });
    });
    expect(result.current.task!.status).toBe("in_progress");

    // Complete — terminal transitions publish after the next render
    // (subtaskNotification "deferred": setTasks must not run mid-render while
    // MessageList parses the terminal ToolMessage).
    act(() => {
      result.current.update({
        id: "lifecycle",
        status: "completed",
        result: "all good",
        latestMessage: { content: "finished" } as any,
      });
    });
    act(() => {
      rerender();
    });
    expect(result.current.task!.status).toBe("completed");
    expect(result.current.task!.result).toBe("all good");
  });

  it("useSubtask returns updated status after useUpdateSubtask marks it failed", () => {
    const { result, rerender } = renderHook(
      () => ({
        update: useUpdateSubtask(),
        task: useSubtask("fail-lifecycle"),
      }),
      { wrapper },
    );

    act(() => {
      result.current.update({
        id: "fail-lifecycle",
        status: "in_progress",
        subagent_type: "general-purpose",
        description: "will fail",
        prompt: "run",
        latestMessage: { content: "started" } as any,
      });
    });

    // Deferred terminal publish (see the completed-status test above).
    act(() => {
      result.current.update({
        id: "fail-lifecycle",
        status: "failed",
        error: "something broke",
        latestMessage: { content: "error" } as any,
      });
    });
    act(() => {
      rerender();
    });

    expect(result.current.task!.status).toBe("failed");
    expect(result.current.task!.error).toBe("something broke");
  });
});
