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
import {
  DemoDataBadge,
  formatCompactNumber,
  formatHours,
  StatusBadge,
} from "../components/StatusBadge";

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

  // Pick initial defaults once when entering /compare without query params
  useEffect(() => {
    if (
      selected.length === 0 &&
      !initialParam &&
      listQuery.data?.repositories &&
      listQuery.data.repositories.length >= 2
    ) {
      setSelected(listQuery.data.repositories.slice(0, 2).map((r) => r.full_name));
    }
  }, [initialParam, listQuery.data, selected.length]);

  // Sync URL query params cleanly after render, avoiding setState-in-render warnings
  useEffect(() => {
    const target = selected.join(",");
    const current = searchParams.get("repos") || "";
    if (target !== current) {
      setSearchParams(target ? { repos: target } : {}, { replace: true });
    }
  }, [selected, searchParams, setSearchParams]);

  const compareQuery = useQuery({
    queryKey: ["compare-repos", selected.join(",")],
    queryFn: () => api.compareRepos(selected),
    enabled: selected.length >= 1,
  });

  const toggleRepo = (fullName: string) => {
    setSelected((prev) => {
      if (prev.includes(fullName)) {
        return prev.filter((x) => x !== fullName);
      }
      if (prev.length >= 4) return prev;
      return [...prev, fullName];
    });
  };

  const repos = compareQuery.data?.repositories ?? [];

  const maxHealth = Math.max(...repos.map((r) => r.health_score), -1);
  const maxExtMerge = Math.max(
    ...repos.map((r) => r.oss_metrics?.external_merge_rate_pct ?? 0),
    -1
  );
  const replyTimes = repos
    .map((r) => r.oss_metrics?.median_external_response_hours)
    .filter((v): v is number => v !== null && v !== undefined);
  const minReply = replyTimes.length > 0 ? Math.min(...replyTimes) : null;
  const maxBus = Math.max(...repos.map((r) => r.bus_factor), -1);
  const maxStarter = Math.max(
    ...repos.map((r) => r.oss_metrics?.starter_issues_open ?? 0),
    -1
  );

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

      {selected.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 py-12 text-center text-sm text-slate-500">
          Select at least one repository above to compare metrics.
        </div>
      ) : compareQuery.isLoading ? (
        <div className="space-y-4">
          <div className="h-64 animate-pulse rounded-lg bg-slate-100" />
          <div className="h-72 animate-pulse rounded-lg bg-slate-100" />
        </div>
      ) : repos.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 py-12 text-center text-sm text-slate-500">
          Could not load selected repositories for comparison.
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
                    <th
                      key={r.full_name}
                      className="px-4 py-3 font-mono font-semibold text-slate-900"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Link
                          to={`/repo/${r.owner}/${r.name}`}
                          className="hover:text-[var(--data-primary)]"
                        >
                          {r.full_name}
                        </Link>
                        {r.is_demo && <DemoDataBadge />}
                      </div>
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
                  {repos.map((r) => {
                    const isBest = repos.length > 1 && r.health_score === maxHealth;
                    return (
                      <td
                        key={r.full_name}
                        className={`px-4 py-3 ${isBest ? "bg-emerald-50/50" : ""}`}
                      >
                        <div className="flex items-center gap-2 font-mono font-semibold text-slate-900">
                          <span>{r.health_score}/100</span>
                          {isBest && <BestTag />}
                        </div>
                        <div className="mt-1.5 h-1.5 w-28 overflow-hidden rounded-full bg-slate-100">
                          <div
                            className="h-full rounded-full bg-[var(--data-primary)]"
                            style={{ width: `${Math.min(100, r.health_score)}%` }}
                          />
                        </div>
                      </td>
                    );
                  })}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">External PR Merge Rate</td>
                  {repos.map((r) => {
                    const val = r.oss_metrics?.external_merge_rate_pct ?? 0;
                    const isBest = repos.length > 1 && val === maxExtMerge && val > 0;
                    return (
                      <td
                        key={r.full_name}
                        className={`px-4 py-3 font-mono text-slate-900 ${
                          isBest ? "bg-emerald-50/50 font-semibold" : ""
                        }`}
                      >
                        <span className="inline-flex items-center gap-2">
                          {val}%{isBest && <BestTag />}
                        </span>
                      </td>
                    );
                  })}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Median External 1st Reply</td>
                  {repos.map((r) => {
                    const val = r.oss_metrics?.median_external_response_hours ?? null;
                    const isBest =
                      repos.length > 1 && minReply !== null && val !== null && val === minReply;
                    return (
                      <td
                        key={r.full_name}
                        className={`px-4 py-3 font-mono text-slate-900 ${
                          isBest ? "bg-emerald-50/50 font-semibold" : ""
                        }`}
                      >
                        <span className="inline-flex items-center gap-2">
                          {formatHours(val)}
                          {isBest && <BestTag />}
                        </span>
                      </td>
                    );
                  })}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Bus Factor (80%)</td>
                  {repos.map((r) => {
                    const isBest = repos.length > 1 && r.bus_factor === maxBus && maxBus > 0;
                    return (
                      <td
                        key={r.full_name}
                        className={`px-4 py-3 font-mono text-slate-900 ${
                          isBest ? "bg-emerald-50/50 font-semibold" : ""
                        }`}
                      >
                        <span className="inline-flex items-center gap-2">
                          {r.bus_factor}
                          {isBest && <BestTag />}
                        </span>
                      </td>
                    );
                  })}
                </tr>
                <tr>
                  <td className="px-4 py-3 text-slate-600">Starter Issues Open</td>
                  {repos.map((r) => {
                    const val = r.oss_metrics?.starter_issues_open ?? 0;
                    const isBest = repos.length > 1 && val === maxStarter && maxStarter > 0;
                    return (
                      <td
                        key={r.full_name}
                        className={`px-4 py-3 font-mono text-slate-900 ${
                          isBest ? "bg-emerald-50/50 font-semibold" : ""
                        }`}
                      >
                        <span className="inline-flex items-center gap-2">
                          {val}
                          {isBest && <BestTag />}
                        </span>
                      </td>
                    );
                  })}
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

function BestTag() {
  return (
    <span className="rounded border border-emerald-200 bg-emerald-100 px-1.5 py-0.5 font-sans text-[10px] font-semibold uppercase text-emerald-800">
      Best
    </span>
  );
}
