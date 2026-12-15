import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { api } from "../api/client";
import { formatCompactNumber, formatHours, StatusBadge } from "../components/StatusBadge";

const COMPARE_COLORS = ["#0d6efd", "#0f766e", "#d97706", "#334155"];

export function ComparePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialParam = searchParams.get("repos");

  const listQuery = useQuery({
    queryKey: ["repos-all-for-compare"],
    queryFn: () => api.listRepos(),
  });

  const [selected, setSelected] = useState<string[]>(
    initialParam ? initialParam.split(",").filter(Boolean) : []
  );

  useEffect(() => {
    if (selected.length === 0 && listQuery.data?.repositories && listQuery.data.repositories.length >= 2) {
      const defaults = listQuery.data.repositories.slice(0, 2).map((r) => r.full_name);
      setSelected(defaults);
      setSearchParams({ repos: defaults.join(",") }, { replace: true });
    }
  }, [listQuery.data, selected.length, setSearchParams]);

  const compareQuery = useQuery({
    queryKey: ["compare-repos", selected.join(",")],
    queryFn: () => api.compareRepos(selected),
    enabled: selected.length >= 1,
  });

  const toggleRepo = (fullName: string) => {
    setSelected((prev) => {
      const next = prev.includes(fullName)
        ? prev.filter((x) => x !== fullName)
        : prev.length < 4
        ? [...prev, fullName]
        : prev;
      setSearchParams(next.length ? { repos: next.join(",") } : {}, { replace: true });
      return next;
    });
  };

  const repos = compareQuery.data?.repositories ?? [];

  const pillarChartData =
    repos.length > 0
      ? [
          { key: "maintenance_cadence", label: "Cadence" },
          { key: "external_pr_responsiveness", label: "Ext PR Reply" },
          { key: "bus_factor_diversity", label: "Bus Factor" },
          { key: "issue_triage_velocity", label: "Issue Triage" },
          { key: "activity_stability", label: "Stability" },
        ].map((p) => {
          const row: Record<string, string | number> = { pillar: p.label };
          repos.forEach((r) => {
            row[r.full_name] = r.health_breakdown?.[p.key]?.score ?? 0;
          });
          return row;
        })
      : [];

  return (
    <div className="space-y-6">
      <section className="border-b border-[var(--border-hairline)] pb-5">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
          Compare OSS Repositories
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Select up to 4 analyzed repositories to benchmark health, bus factor, and maintainer
          responsiveness side-by-side.
        </p>

        <div data-tour="compare-picker" className="mt-4 flex flex-wrap gap-2">
          {(listQuery.data?.repositories ?? []).map((r) => {
            const active = selected.includes(r.full_name);
            return (
              <button
                key={r.full_name}
                type="button"
                onClick={() => toggleRepo(r.full_name)}
                className={`rounded-md border px-3 py-1.5 font-mono text-xs transition-colors ${
                  active
                    ? "border-slate-900 bg-slate-900 text-white"
                    : "border-[var(--border-hairline)] bg-white text-slate-700 hover:bg-slate-50"
                }`}
              >
                {r.full_name}
              </button>
            );
          })}
        </div>
      </section>

      {repos.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 py-12 text-center text-sm text-slate-500">
          Select at least one repository above to compare metrics.
        </div>
      ) : (
        <>
          <div
            data-tour="compare-table"
            className="overflow-x-auto rounded-lg border border-[var(--border-hairline)]"
          >
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-[var(--border-hairline)] bg-slate-50/70 text-xs text-slate-500">
                  <th className="px-4 py-3 font-medium">Metric</th>
                  {repos.map((r) => (
                    <th key={r.full_name} className="px-4 py-3 font-mono font-semibold text-slate-900">
                      <Link
                        to={`/repo/${r.owner}/${r.name}`}
                        className="hover:text-[var(--data-primary)]"
                      >
                        {r.full_name}
                      </Link>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-hairline)] text-xs">
                <tr>
                  <td className="px-4 py-3 text-slate-600">Status</td>
                  {repos.map((r) => (
                    <td key={r.full_name} className="px-4 py-3">
                      <StatusBadge status={r.activity_status} />
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Health Score</td>
                  {repos.map((r) => (
                    <td key={r.full_name} className="px-4 py-3 font-mono font-semibold text-slate-900">
                      {r.health_score}/100
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">External PR Merge Rate</td>
                  {repos.map((r) => (
                    <td key={r.full_name} className="px-4 py-3 font-mono text-slate-900">
                      {r.oss_metrics?.external_merge_rate_pct ?? 0}%
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Median External 1st Reply</td>
                  {repos.map((r) => (
                    <td key={r.full_name} className="px-4 py-3 font-mono text-slate-900">
                      {formatHours(r.oss_metrics?.median_external_response_hours ?? null)}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Bus Factor (80%)</td>
                  {repos.map((r) => (
                    <td key={r.full_name} className="px-4 py-3 font-mono text-slate-900">
                      {r.bus_factor}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Starter Issues Open</td>
                  {repos.map((r) => (
                    <td key={r.full_name} className="px-4 py-3 font-mono text-slate-900">
                      {r.oss_metrics?.starter_issues_open ?? 0}
                    </td>
                  ))}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Stars / Language</td>
                  {repos.map((r) => (
                    <td key={r.full_name} className="px-4 py-3 font-mono text-slate-700">
                      {formatCompactNumber(r.stars)} · {r.primary_language || "—"}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </div>

          <div className="rounded-lg border border-[var(--border-hairline)] p-5">
            <h2 className="mb-1 text-sm font-semibold text-slate-900">
              Health Pillar Comparison (out of 20 pts each)
            </h2>
            <p className="mb-4 text-xs text-slate-500">
              Visual breakdown across maintenance cadence, review responsiveness, bus factor,
              triage, and stability.
            </p>
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={pillarChartData} margin={{ top: 8, right: 16, left: -12, bottom: 0 }}>
                  <CartesianGrid stroke="#e2e8f0" strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="pillar" tick={{ fontSize: 11, fill: "#475569" }} tickLine={false} />
                  <YAxis domain={[0, 20]} tick={{ fontSize: 11, fill: "#64748b" }} tickLine={false} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  {repos.map((r, idx) => (
                    <Bar
                      key={r.full_name}
                      dataKey={r.full_name}
                      fill={COMPARE_COLORS[idx % COMPARE_COLORS.length]}
                      radius={[3, 3, 0, 0]}
                      maxBarSize={32}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
