import {
  CartesianGrid,
  ComposedChart,
  Line,
  Bar,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { WeeklyRollup } from "../api/client";

const LANG_COLORS = [
  "#0d6efd",
  "#0f766e",
  "#334155",
  "#d97706",
  "#6366f1",
  "#64748b",
];

export function WeeklyActivityChart({ rollups }: { rollups: WeeklyRollup[] }) {
  const recent = rollups.slice(-26).map((r) => ({
    ...r,
    label: r.week_start.slice(5),
  }));

  if (recent.length === 0) {
    return (
      <div className="flex h-64 items-center justify-center border border-dashed border-slate-200 text-sm text-slate-400">
        No weekly activity recorded in window.
      </div>
    );
  }

  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={recent} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
          <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" vertical={false} />
          <XAxis
            dataKey="label"
            tick={{ fontSize: 11, fill: "#64748b" }}
            tickLine={false}
            axisLine={{ stroke: "#e2e8f0" }}
            interval={3}
          />
          <YAxis
            tick={{ fontSize: 11, fill: "#64748b" }}
            tickLine={false}
            axisLine={false}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: "#ffffff",
              border: "1px solid #cbd5e1",
              borderRadius: "6px",
              fontSize: "12px",
            }}
          />
          <Bar
            dataKey="commits"
            name="Commits"
            fill="#cbd5e1"
            radius={[2, 2, 0, 0]}
            maxBarSize={16}
          />
          <Line
            type="monotone"
            dataKey="prs_merged"
            name="PRs Merged"
            stroke="#0d6efd"
            strokeWidth={2}
            dot={(props: { cx?: number; cy?: number; payload?: WeeklyRollup; index?: number }) => {
              if (!props.payload?.is_anomaly || props.cx === undefined || props.cy === undefined) {
                return <g key={`dot-${props.index}`} />;
              }
              return (
                <circle
                  key={`anomaly-${props.index}`}
                  cx={props.cx}
                  cy={props.cy}
                  r={5}
                  fill="#d97706"
                  stroke="#ffffff"
                  strokeWidth={1.5}
                />
              );
            }}
          />
          <Line
            type="monotone"
            dataKey="external_prs_merged"
            name="External PRs Merged"
            stroke="#0f766e"
            strokeWidth={1.75}
            dot={false}
          />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

export function LanguageDistributionBar({
  languages,
}: {
  languages: { name: string; bytes: number; pct: number }[];
}) {
  if (languages.length === 0) {
    return <p className="text-sm text-slate-400">No language breakdown reported.</p>;
  }

  return (
    <div className="space-y-3">
      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100">
        {languages.map((lang, idx) => (
          <div
            key={lang.name}
            style={{
              width: `${Math.max(lang.pct, 1.5)}%`,
              backgroundColor: LANG_COLORS[idx % LANG_COLORS.length],
            }}
            title={`${lang.name}: ${lang.pct}%`}
          />
        ))}
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-1.5">
        {languages.map((lang, idx) => (
          <div key={lang.name} className="flex items-center gap-1.5 text-xs">
            <span
              className="h-2 w-2 rounded-full"
              style={{ backgroundColor: LANG_COLORS[idx % LANG_COLORS.length] }}
            />
            <span className="font-medium text-slate-800">{lang.name}</span>
            <span className="font-mono text-slate-500">{lang.pct}%</span>
          </div>
        ))}
      </div>
    </div>
  );
}
