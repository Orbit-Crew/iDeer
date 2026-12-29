"use client";

import { SafeStreamdown } from "@/components/streamdown/safe-streamdown";

import { aboutMarkdown } from "./about-content";

export function AboutSettingsPage() {
  return <SafeStreamdown>{aboutMarkdown}</SafeStreamdown>;
}
