import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

import { computeNextSubtask } from "./subtask-update";
import type { Subtask } from "./types";

export interface SubtaskContextValue {
  tasks: Record<string, Subtask>;
  /**
   * Compatibility ref mirroring committed `tasks` (synced in a post-commit
   * effect, never written during render). Prefer functional `setTasks` or
   * `useUpdateSubtask` over reading or mutating this ref.
   */
  tasksRef: React.RefObject<Record<string, Subtask>>;
  setTasks: React.Dispatch<React.SetStateAction<Record<string, Subtask>>>;
}

// No default value: consuming outside a Provider is a bug (the hook throws),
// matching the `createContext<... | undefined>(undefined)` pattern used by
// auth/AuthProvider.tsx.
export const SubtaskContext = createContext<SubtaskContextValue | undefined>(
  undefined,
);

export function SubtasksProvider({ children }: { children: React.ReactNode }) {
  const [tasks, setTasks] = useState<Record<string, Subtask>>({});
  const tasksRef = useRef(tasks);
  useEffect(() => {
    tasksRef.current = tasks;
  }, [tasks]);
  const value = useMemo(() => ({ tasks, tasksRef, setTasks }), [tasks]);
  return (
    <SubtaskContext.Provider value={value}>{children}</SubtaskContext.Provider>
  );
}

export function useSubtaskContext() {
  const context = useContext(SubtaskContext);
  if (context === undefined) {
    throw new Error(
      "useSubtaskContext must be used within a SubtaskContext.Provider",
    );
  }
  return context;
}

export function useSubtask(id: string) {
  const { tasks } = useSubtaskContext();
  return tasks[id];
}

export function useUpdateSubtask() {
  const { setTasks } = useSubtaskContext();

  const updateSubtask = useCallback(
    (task: Partial<Subtask> & { id: string }) => {
      // Derive the next entry inside a functional updater so concurrent or
      // late-resolving callers (e.g. fetchSubtaskSteps backfill) always merge
      // into the latest state without mutating `prev` in place (#3779).
      // Returning `prev` when nothing materially changed lets React bail out
      // without re-rendering on idempotent re-parses.
      setTasks((prev) => {
        const { next, changed } = computeNextSubtask(prev[task.id], task);
        if (!changed) {
          return prev;
        }
        return { ...prev, [task.id]: next };
      });
    },
    [setTasks],
  );

  return updateSubtask;
}
