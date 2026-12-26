"use client";

import { SafeStreamdown } from "@/components/ai-elements/safe-streamdown";

import { aboutMarkdown } from "./about-content";

export function AboutSettingsPage() {
  return <SafeStreamdown>{aboutMarkdown}</SafeStreamdown>;
}
