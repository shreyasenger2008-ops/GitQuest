import type { ActivityStatus } from "../api/client";

const STATUS_STYLES: Record<
  ActivityStatus,
  { label: string; dot: string; bg: string; text: string }
> = {
  active: {
    label: "Active",
    dot: "bg-emerald-600",
    bg: "bg-emerald-50 border-emerald-200",
    text: "text-emerald-800",
  },
  stable: {
    label: "Stable",
    dot: "bg-sky-600",
    bg: "bg-sky-50 border-sky-200",
    text: "text-sky-800",
  },
  at_risk: {
    label: "At Risk",
    dot: "bg-amber-600",
    bg: "bg-amber-50 border-amber-200",
    text: "text-amber-800",
  },
  abandoned: {
    label: "Abandoned",
    dot: "bg-red-600",
    bg: "bg-red-50 border-red-200",
    text: "text-red-800",
  },
};

export function StatusBadge({ status }: { status: ActivityStatus }) {
  const cfg = STATUS_STYLES[status] ?? STATUS_STYLES.stable;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cfg.bg} ${cfg.text}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${cfg.dot}`} />
      {cfg.label}
    </span>
  );
}

const CONFIDENCE_STYLES: Record<"high" | "medium" | "low", string> = {
  high: "border-emerald-200 bg-emerald-50 text-emerald-800",
  medium: "border-amber-200 bg-amber-50 text-amber-800",
  low: "border-slate-200 bg-slate-100 text-slate-600",
};

export function ConfidenceBadge({
  level,
  reason,
}: {
  level: "high" | "medium" | "low";
  reason?: string;
}) {
  return (
    <span
      title={reason}
      className={`inline-flex items-center rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium uppercase ${CONFIDENCE_STYLES[level]}`}
    >
      {level} conf.
    </span>
  );
}

export function DemoDataBadge() {
  return (
    <span
      title="Synthetic demo repository seeded for exploration — analyze any real public GitHub repo via the search bar"
      className="inline-flex items-center rounded border border-violet-200 bg-violet-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-violet-800"
    >
      Synthetic demo data
    </span>
  );
}

export function formatCompactNumber(n: number): string {
  if (n >= 1000) {
    return `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k`;
  }
  return String(n);
}

export function formatHours(hours: number | null): string {
  if (hours === null || hours === undefined) return "—";
  if (hours < 24) return `${hours.toFixed(1)}h`;
  return `${(hours / 24).toFixed(1)}d`;
}
