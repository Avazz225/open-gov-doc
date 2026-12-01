// Shared class names of the import area (P105-S6) - the same tokens as the
// transfer console, gathered so the three import views look alike.

export const BADGE_BASE =
  "badge-hc-border inline-block rounded-full px-2 py-[0.1rem] text-xs whitespace-nowrap";

export const secondaryBtn =
  "rounded-md border border-border bg-hover-bg px-3 py-1 text-fg transition-colors hover:bg-accent-bg disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
export const primaryBtn =
  "rounded-md border-0 bg-accent px-3 py-1 text-accent-fg transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
export const dangerBtn =
  "rounded-md border border-danger bg-danger-bg px-3 py-1 text-danger transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50 whitespace-nowrap";
export const fieldInput =
  "box-border w-full rounded-md border border-border bg-bg px-2 py-1.5 text-fg outline-none transition-colors focus:border-accent focus:ring-2 focus:ring-accent-bg";
export const fieldLabel = "text-sm font-medium text-fg";
export const th = "border-b border-border px-2 py-2 text-left text-sm font-semibold";
export const td = "border-b border-border px-2 py-2 text-left align-top";
export const card = "rounded-md border border-border p-3";

const SUCCESS = new Set(["completed", "validated", "discarded"]);
const WARN = new Set(["completed_with_errors", "awaiting_approval"]);
const DANGER = new Set(["failed"]);

export function stateBadgeClass(state: string): string {
  if (DANGER.has(state)) return `${BADGE_BASE} bg-danger-bg text-danger`;
  if (WARN.has(state)) return `${BADGE_BASE} bg-accent-bg-strong text-fg`;
  if (SUCCESS.has(state)) return `${BADGE_BASE} bg-success-bg text-success`;
  return `${BADGE_BASE} bg-accent-bg text-accent`;
}

export function itemBadgeClass(state: string): string {
  if (state === "invalid" || state === "failed") return `${BADGE_BASE} bg-danger-bg text-danger`;
  if (state === "skipped") return `${BADGE_BASE} bg-accent-bg-strong text-fg`;
  if (state === "loaded" || state === "valid" || state === "unchanged")
    return `${BADGE_BASE} bg-success-bg text-success`;
  return `${BADGE_BASE} bg-accent-bg text-accent`;
}

export function formatBytes(bytes: number | undefined): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toLocaleString("de-DE", { maximumFractionDigits: unit ? 1 : 0 })} ${units[unit]}`;
}

export function sum(record: Record<string, number> | undefined): number {
  return Object.values(record ?? {}).reduce((a, b) => a + b, 0);
}
