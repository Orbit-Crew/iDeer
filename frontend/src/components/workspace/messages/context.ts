import type { BaseStream } from "@langchain/langgraph-sdk/react";
import { createContext, useContext } from "react";

import type { AgentThreadState } from "@/core/threads";

export interface ThreadContextType {
  thread: BaseStream<AgentThreadState>;
  isMock?: boolean;
}

export interface ThreadActionsContextType {
  stop: BaseStream<AgentThreadState>["stop"];
  submit: BaseStream<AgentThreadState>["submit"];
  isMock?: boolean;
}

export interface ThreadStateContextType {
  messages: BaseStream<AgentThreadState>["messages"];
  values: BaseStream<AgentThreadState>["values"];
  isLoading: BaseStream<AgentThreadState>["isLoading"];
  error?: BaseStream<AgentThreadState>["error"];
}

export const ThreadContext = createContext<ThreadContextType | undefined>(
  undefined,
);

export const ThreadActionsContext = createContext<
  ThreadActionsContextType | undefined
>(undefined);

export const ThreadStateContext = createContext<
  ThreadStateContextType | undefined
>(undefined);

export function useThread() {
  const context = useContext(ThreadContext);
  if (context === undefined) {
    throw new Error("useThread must be used within a ThreadContext");
  }
  return context;
}

export function useThreadActions() {
  const context = useContext(ThreadActionsContext);
  if (context === undefined) {
    throw new Error(
      "useThreadActions must be used within a ThreadActionsContext",
    );
  }
  return context;
}

export function useThreadState() {
  const context = useContext(ThreadStateContext);
  if (context === undefined) {
    throw new Error("useThreadState must be used within a ThreadStateContext");
  }
  return context;
}
