import type { Layout } from "./core";

export const MODES = ["chat", "focus", "planner", "health", "study", "control", "briefing"] as const;
export const MODE_LABEL: Record<string, string> = { chat: "Chat", focus: "Focus", planner: "Plan", health: "Health", study: "Study", control: "Control", briefing: "Brief" };

/** Skeleton layouts so a bare `{mode}` renders something sensible; the brain fills data via show_panels. */
export const DEFAULTS: Record<string, Layout> = {
  chat: { mode: "chat", accent: "cyan", panels: [] },
  focus: { mode: "focus", accent: "cyan", panels: [
    { id: "f-timer", type: "metric", title: "Focus block", span: 1, data: {} },
    { id: "f-gauge", type: "gauge", title: "Block progress", span: 1, data: {} },
    { id: "f-next", type: "metric", title: "Next event", span: 1, data: {} },
    { id: "f-tasks", type: "checklist", title: "Targets", span: 2, data: {} },
    { id: "f-notes", type: "text", title: "Notes", span: 1, data: {} },
  ] },
  planner: { mode: "planner", accent: "cyan", panels: [
    { id: "pl-day", type: "timeline", title: "Today", span: 1, data: {} },
    { id: "pl-next", type: "metric", title: "Next event", span: 1, data: {} },
    { id: "pl-due", type: "list", title: "Deadlines", span: 1, data: {} },
    { id: "pl-tasks", type: "checklist", title: "Tasks", span: 2, data: {} },
  ] },
  health: { mode: "health", accent: "cyan", panels: [
    { id: "h-sleep", type: "gauge", title: "Sleep", span: 1, data: {} },
    { id: "h-batt", type: "gauge", title: "Body battery", span: 1, data: {} },
    { id: "h-hr", type: "metric", title: "Resting HR", span: 1, data: {} },
    { id: "h-trend", type: "chart", title: "7-day trend", span: 2, data: {} },
    { id: "h-steps", type: "gauge", title: "Steps", span: 1, data: {} },
  ] },
  study: { mode: "study", accent: "cyan", panels: [
    { id: "s-grades", type: "table", title: "Grades (0–100)", span: 2, data: {} },
    { id: "s-avg", type: "gauge", title: "Average", span: 1, data: {} },
    { id: "s-work", type: "checklist", title: "Assignments", span: 2, data: {} },
    { id: "s-exams", type: "list", title: "Exams", span: 1, data: {} },
  ] },
  control: { mode: "control", accent: "cyan", panels: [
    { id: "c-gst", type: "gesture", title: "Gauntlet", span: 1, data: { mappings: [] } },
    { id: "c-tools", type: "list", title: "Armed capabilities", span: 1, data: {} },
    { id: "c-log", type: "list", title: "Recent actions", span: 1, data: {} },
  ] },
  briefing: { mode: "briefing", accent: "cyan", panels: [
    { id: "b-sum", type: "text", title: "Briefing", span: 2, data: {} },
    { id: "b-next", type: "metric", title: "First event", span: 1, data: {} },
    { id: "b-day", type: "timeline", title: "Today", span: 1, data: {} },
    { id: "b-mail", type: "list", title: "Needs attention", span: 2, data: {} },
  ] },
};

export function normalizeLayout(raw: any): Layout {
  const mode = typeof raw?.mode === "string" ? raw.mode : "custom";
  const base = DEFAULTS[mode];
  const panels = Array.isArray(raw?.panels) && raw.panels.length ? raw.panels : base?.panels ?? [];
  return { mode, accent: raw?.accent ?? "cyan", panels: panels.map((p: any, i: number) => ({ ...p, id: String(p?.id ?? `p${i + 1}`), type: String(p?.type ?? "text") })) };
}
