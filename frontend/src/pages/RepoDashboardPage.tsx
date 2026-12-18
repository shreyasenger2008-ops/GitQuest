import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ExternalLink,
  GitPullRequest,
  RefreshCw,
  Scale,
  Sparkles,
} from "lucide-react";

import { api, type QuestIssue, type SyncJobStatus } from "../api/client";
import {
  LanguageDistributionBar,
  WeeklyActivityChart,
} from "../components/ActivityCharts";
import {
  CollaborationNetworkGraph,
  WeeklyContributionHeatmap,
} from "../components/CollaborationGraph";
import {
  ConfidenceBadge,
  DemoDataBadge,
  formatCompactNumber,
  formatHours,
  StatusBadge,
} from "../components/StatusBadge";

type TabKey = "overview" | "quests" | "network";

const PILLAR_LABELS: Record<string, string> = {
  maintenance_cadence: "Maintenance Cadence",
  external_pr_responsiveness: "External PR Responsiveness",
  bus_factor_diversity: "Bus Factor & Diversity",
  issue_triage_velocity: "Issue Triage Velocity",
  activity_stability: "Activity Stability",
};

const DIFFICULTY_STYLES: Record<string, string> = {
  starter: "border-emerald-200 bg-emerald-50 text-emerald-800",
  intermediate: "border-sky-200 bg-sky-50 text-sky-800",
  advanced: "border-amber-200 bg-amber-50 text-amber-800",
};

export function RepoDashboardPage() {
  const { owner = "", name = "" } = useParams();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState<TabKey>("overview");
  const [includeBots, setIncludeBots] = useState(false);
  const [syncJobId, setSyncJobId] = useState<number | null>(null);
  const [syncError, setSyncError] = useState<string | null>(null);

  const overviewQuery = useQuery({
    queryKey: ["repo-overview", owner, name],
    queryFn: () => api.getOverview(owner, name),
    enabled: Boolean(owner && name),
  });

  const questsQuery = useQuery({
    queryKey: ["repo-quests", owner, name],
    queryFn: () => api.getQuests(owner, name),
    enabled: Boolean(owner && name) && activeTab === "quests",
  });

  const networkQuery = useQuery({
    queryKey: ["repo-network", owner, name, includeBots],
    queryFn: () => api.getNetwork(owner, name, includeBots),
    enabled: Boolean(owner && name) && activeTab === "network",
  });

  const jobQuery = useQuery<SyncJobStatus>({
    queryKey: ["resync-job", syncJobId],
    queryFn: () => api.getJob(syncJobId!),
    enabled: syncJobId !== null,
    refetchInterval: (q) => {
      const d = q.state.data;
      if (!d || (d.status !== "completed" && d.status !== "failed")) return 1200;
      return false;
    },
  });

  useEffect(() => {
    setActiveTab("overview");
    setSyncJobId(null);
    setSyncError(null);
  }, [owner, name]);

  useEffect(() => {
    if (jobQuery.isError) {
      setSyncError(
        jobQuery.error instanceof Error ? jobQuery.error.message : "Failed to poll re-sync status."
      );
      setSyncJobId(null);
      return;
    }
    const job = jobQuery.data;
    if (!job) return;
    if (job.status === "completed") {
      setSyncJobId(null);
      queryClient.invalidateQueries({ queryKey: ["repo-overview", owner, name] });
      queryClient.invalidateQueries({ queryKey: ["repo-quests", owner, name] });
      queryClient.invalidateQueries({ queryKey: ["repo-network", owner, name] });
    } else if (job.status === "failed") {
      setSyncError(job.error_message || "Re-sync failed.");
      setSyncJobId(null);
    }
  }, [jobQuery.data, jobQuery.isError, jobQuery.error, name, owner, queryClient]);

  const handleForceResync = async () => {
    setSyncError(null);
    try {
      const res = await api.analyzeRepo(`${owner}/${name}`, true);
      if (res.job_id) setSyncJobId(res.job_id);
    } catch (err) {
      setSyncError(err instanceof Error ? err.message : "Failed to trigger re-sync.");
    }
  };

  if (overviewQuery.isLoading) {
    return (
      <div className="space-y-4">
        <div className="h-24 animate-pulse rounded-lg bg-slate-100" />
        <div className="h-72 animate-pulse rounded-lg bg-slate-100" />
      </div>
    );
  }

  if (overviewQuery.error || !overviewQuery.data) {
    return (
      <div className="rounded-lg border border-red-200 bg-red-50 p-6">
        <h2 className="text-base font-semibold text-red-900">Repository not available</h2>
        <p className="mt-1 text-sm text-red-700">
          {overviewQuery.error instanceof Error
            ? overviewQuery.error.message
            : "Could not load repository data."}
        </p>
        <Link
          to={`/?analyze=${encodeURIComponent(`${owner}/${name}`)}`}
          className="mt-4 inline-block rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white"
        >
          Analyze {owner}/{name} now
        </Link>
      </div>
    );
  }

  const { repository: repo, health_breakdown, languages, weekly_rollups, anomalies } =
    overviewQuery.data;
  const oss = repo.oss_metrics;
  const confidence = oss?.health_confidence;
  const evidenceLinks = oss?.evidence_links ?? [];

  return (
    <div className="space-y-6">
      <section className="flex flex-col justify-between gap-4 border-b border-[var(--border-hairline)] pb-5 lg:flex-row lg:items-start">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="font-mono text-xl font-semibold text-slate-900">{repo.full_name}</h1>
            <StatusBadge status={repo.activity_status} />
            {repo.is_demo && <DemoDataBadge />}
            {confidence && (
              <ConfidenceBadge level={confidence.level} reason={confidence.reason} />
            )}
            {repo.license_name && (
              <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-600">
                {repo.license_name}
              </span>
            )}
            {repo.latest_release_tag && (
              <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-600">
                {repo.latest_release_tag}
              </span>
            )}
          </div>
          <p className="max-w-3xl text-sm text-slate-600">
            {repo.description || "No description provided."}
          </p>
          <div className="flex flex-wrap items-center gap-4 text-xs text-slate-500">
            <span className="font-mono">{formatCompactNumber(repo.stars)} stars</span>
            <span className="font-mono">{formatCompactNumber(repo.forks)} forks</span>
            <span className="font-mono">{repo.open_issues_count} open issues</span>
            <a
              href={repo.html_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-slate-700 hover:text-[var(--data-primary)]"
            >
              View on GitHub <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>

        <div data-tour="repo-actions" className="flex flex-wrap items-center gap-2">
          <Link
            to={`/compare?repos=${encodeURIComponent(repo.full_name)}`}
            className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Scale className="h-3.5 w-3.5" />
            Compare
          </Link>
          <button
            type="button"
            onClick={handleForceResync}
            disabled={syncJobId !== null}
            className="inline-flex items-center gap-1.5 rounded-md border border-[var(--border-hairline)] bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${syncJobId !== null ? "animate-spin" : ""}`} />
            {syncJobId !== null ? `Syncing ${jobQuery.data?.progress_pct ?? 0}%` : "Refresh Sync"}
          </button>
        </div>
      </section>

      {syncError && (
        <div className="rounded-md border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-800">
          {syncError}
        </div>
      )}

      {repo.is_demo && (
        <div className="rounded-md border border-violet-200 bg-violet-50/70 px-4 py-2.5 text-xs text-violet-900">
          <strong>Synthetic demo data:</strong> Metrics on this showcase repository are
          generated locally for demonstration. Enter any real public{" "}
          <span className="font-mono">owner/repo</span> in the analyze bar above to inspect live
          GitHub data.
        </div>
      )}

      <section
        data-tour="repo-kpis"
        className="grid grid-cols-2 gap-4 border-b border-[var(--border-hairline)] pb-6 sm:grid-cols-3 lg:grid-cols-5"
      >
        <div>
          <div className="text-xs text-slate-500">Health Score</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900">
            {repo.health_score}
            <span className="text-sm font-normal text-slate-400">/100</span>
          </div>
        </div>
        <div>
          <div className="text-xs text-slate-500">External PR Merge Rate</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900">
            {oss?.external_merge_rate_pct ?? 0}%
            <span className="ml-1.5 text-xs font-normal text-slate-500">
              ({oss?.external_prs_merged ?? 0}/
              {oss?.external_prs_closed_or_merged ?? oss?.external_prs_total ?? 0})
            </span>
          </div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Median Maintainer Reply</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900">
            {formatHours(
              oss?.median_external_maintainer_response_hours ??
                oss?.median_external_response_hours ??
                null
            )}
            {(oss?.external_maintainer_response_sample_n || oss?.external_response_sample_n) ? (
              <span className="ml-1.5 text-xs font-normal text-slate-500">
                (n={oss.external_maintainer_response_sample_n ?? oss.external_response_sample_n})
              </span>
            ) : null}
          </div>
          {oss?.median_external_maintainer_response_hours != null &&
            oss?.median_external_response_hours != null && (
              <div className="mt-0.5 font-mono text-[11px] text-slate-400">
                1st human: {formatHours(oss.median_external_response_hours)}
              </div>
            )}
        </div>
        <div>
          <div className="text-xs text-slate-500">Bus Factor (80%)</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900">
            {repo.bus_factor}
            <span className="ml-1 text-xs font-normal text-slate-500">
              {oss?.top_maintainer_share_pct !== undefined
                ? `(${oss.top_maintainer_share_pct}% top)`
                : repo.bus_factor === 1
                ? "contributor"
                : "contributors"}
            </span>
          </div>
        </div>
        <div>
          <div className="text-xs text-slate-500">Starter Issues Open</div>
          <div className="mt-1 font-mono text-2xl font-semibold text-slate-900">
            {oss?.starter_issues_open ?? 0}
          </div>
        </div>
      </section>

      {repo.ai_summary && (
        <section
          data-tour="repo-brief"
          className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-4 py-3.5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-slate-600">
              <Sparkles className="h-3.5 w-3.5 text-[var(--data-primary)]" />
              Contributor Brief
            </div>
            {confidence && (
              <span className="text-[11px] text-slate-500">{confidence.reason}</span>
            )}
          </div>
          <p className="mt-1.5 text-sm leading-relaxed text-slate-800">{repo.ai_summary}</p>
          {evidenceLinks.length > 0 && (
            <div className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-slate-200/70 pt-2.5">
              <span className="text-[11px] font-medium text-slate-500">Supporting evidence:</span>
              {evidenceLinks.map((ev) => (
                <a
                  key={`${ev.kind}-${ev.number}`}
                  href={ev.url}
                  target="_blank"
                  rel="noreferrer"
                  title={ev.title}
                  className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-700 hover:border-[var(--data-primary)] hover:text-[var(--data-primary)]"
                >
                  {ev.kind === "pr" ? "PR" : "Issue"} #{ev.number}
                  <ExternalLink className="h-2.5 w-2.5" />
                </a>
              ))}
            </div>
          )}
        </section>
      )}

      <div
        data-tour="repo-tabs"
        className="flex items-center gap-1 border-b border-[var(--border-hairline)]"
      >
        {(
          [
            { key: "overview", label: "Overview & Health" },
            { key: "quests", label: "Quest Board (OSS Readiness)" },
            { key: "network", label: "Collaboration & Heatmap" },
          ] as { key: TabKey; label: string }[]
        ).map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setActiveTab(tab.key)}
            className={`border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
              activeTab === tab.key
                ? "border-[var(--data-primary)] text-slate-900"
                : "border-transparent text-slate-500 hover:text-slate-800"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === "overview" && (
        <div className="grid gap-6 lg:grid-cols-12">
          <div className="space-y-6 lg:col-span-7">
            <div className="rounded-lg border border-[var(--border-hairline)] p-5">
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">
                    26-Week Commit &amp; PR Velocity
                  </h2>
                  <p className="text-xs text-slate-500">
                    Non-bot PR merges alongside weekly commits; amber dots mark z-score spikes.
                  </p>
                </div>
              </div>
              <WeeklyActivityChart rollups={weekly_rollups} />
              {anomalies.length > 0 && (
                <div className="mt-4 space-y-1.5 border-t border-[var(--border-hairline)] pt-3">
                  {anomalies.slice(-3).map((a) => (
                    <div
                      key={a.week_start}
                      className="flex items-center gap-2 text-xs text-amber-800"
                    >
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-600" />
                      <span>
                        <strong className="font-mono">{a.week_start}</strong>: {a.reason}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>

            <div className="rounded-lg border border-[var(--border-hairline)] p-5">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">Language Distribution</h2>
              <LanguageDistributionBar languages={languages} />
            </div>
          </div>

          <div className="lg:col-span-5">
            <div className="rounded-lg border border-[var(--border-hairline)] p-5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-slate-900">Health Score Breakdown</h2>
                {confidence && (
                  <ConfidenceBadge level={confidence.level} reason={confidence.reason} />
                )}
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                Five weighted dimensions (20 pts each) explaining the {repo.health_score}/100 score.
              </p>

              <div className="mt-5 space-y-4">
                {Object.entries(health_breakdown).map(([key, pillar]) => {
                  const pct = Math.min(100, Math.round((pillar.score / pillar.max) * 100));
                  return (
                    <div key={key} className="space-y-1.5">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-slate-800">
                            {PILLAR_LABELS[key] ?? key}
                          </span>
                          {pillar.confidence && <ConfidenceBadge level={pillar.confidence} />}
                        </div>
                        <span className="font-mono font-semibold text-slate-900">
                          {pillar.score}/{pillar.max}
                        </span>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                        <div
                          className="h-full rounded-full bg-[var(--data-primary)]"
                          style={{ width: `${pct}%` }}
                        />
                      </div>
                      <p className="text-[11px] font-medium text-slate-700">{pillar.detail}</p>
                      {pillar.explanation && (
                        <p className="text-[11px] leading-snug text-slate-500">
                          {pillar.explanation}
                        </p>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        </div>
      )}

      {activeTab === "quests" && (
        <div className="space-y-6">
          {questsQuery.isLoading ? (
            <div className="h-64 animate-pulse rounded-lg bg-slate-100" />
          ) : questsQuery.data ? (
            <>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-lg border border-[var(--border-hairline)] p-4">
                  <div className="text-xs text-slate-500">First-Time Contributor PRs</div>
                  <div className="mt-1.5 font-mono text-lg font-semibold text-slate-900">
                    {questsQuery.data.oss_metrics.first_time_merge_rate_pct ?? 0}%{" "}
                    <span className="text-xs font-normal text-slate-500">
                      ({questsQuery.data.oss_metrics.first_time_prs_merged ?? 0}/
                      {questsQuery.data.oss_metrics.first_time_prs_total ?? 0} PRs)
                    </span>
                  </div>
                </div>
                <div className="rounded-lg border border-[var(--border-hairline)] p-4">
                  <div className="text-xs text-slate-500">Returning External PRs</div>
                  <div className="mt-1.5 font-mono text-lg font-semibold text-slate-900">
                    {questsQuery.data.oss_metrics.returning_external_merge_rate_pct ?? 0}%{" "}
                    <span className="text-xs font-normal text-slate-500">
                      ({questsQuery.data.oss_metrics.returning_external_prs_merged ?? 0}/
                      {questsQuery.data.oss_metrics.returning_external_prs_total ?? 0} PRs)
                    </span>
                  </div>
                </div>
                <div className="rounded-lg border border-[var(--border-hairline)] p-4">
                  <div className="text-xs text-slate-500">Core vs. External Merge</div>
                  <div className="mt-1.5 font-mono text-lg font-semibold text-slate-900">
                    {questsQuery.data.oss_metrics.core_merge_rate_pct}%{" "}
                    <span className="text-xs font-normal text-slate-500">
                      core · {questsQuery.data.oss_metrics.external_merge_rate_pct}% ext
                    </span>
                  </div>
                </div>
                <div className="rounded-lg border border-[var(--border-hairline)] p-4">
                  <div className="text-xs text-slate-500">Median Issue Response</div>
                  <div className="mt-1.5 font-mono text-lg font-semibold text-slate-900">
                    {formatHours(questsQuery.data.oss_metrics.median_issue_response_hours)}
                  </div>
                </div>
              </div>

              <div className="grid gap-6 lg:grid-cols-12">
                <div className="space-y-5 rounded-lg border border-[var(--border-hairline)] p-5 lg:col-span-7">
                  <div>
                    <h2 className="text-sm font-semibold text-slate-900">
                      Ranked Contribution Opportunities
                    </h2>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Open issues ranked by opportunity score (labels, recency, and low comment
                      contention).
                    </p>
                  </div>

                  {questsQuery.data.starter_issues.length > 0 ? (
                    <IssueQuestList issues={questsQuery.data.starter_issues} />
                  ) : (
                    <p className="rounded-md border border-dashed border-slate-200 p-3 text-xs text-slate-500">
                      No open starter-labeled issues found. Showing ranked general open issues
                      below.
                    </p>
                  )}

                  {questsQuery.data.other_open_issues.length > 0 && (
                    <div className="border-t border-[var(--border-hairline)] pt-4">
                      <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Other Open Issues
                      </h3>
                      <IssueQuestList issues={questsQuery.data.other_open_issues.slice(0, 6)} />
                    </div>
                  )}
                </div>

                <div className="rounded-lg border border-[var(--border-hairline)] p-5 lg:col-span-5">
                  <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
                    <GitPullRequest className="h-4 w-4 text-slate-500" />
                    Recent External PR Outcomes
                  </h2>
                  <div className="mt-4 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-[var(--border-hairline)] text-slate-500">
                          <th className="pb-2 font-medium">PR</th>
                          <th className="pb-2 font-medium">State</th>
                          <th className="pb-2 text-right font-medium">Maintainer / Human</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-[var(--border-hairline)]">
                        {questsQuery.data.recent_external_prs.map((pr) => (
                          <tr key={pr.number}>
                            <td className="py-2.5 pr-2">
                              <a
                                href={pr.html_url}
                                target="_blank"
                                rel="noreferrer"
                                className="line-clamp-1 font-medium text-slate-800 hover:text-[var(--data-primary)]"
                              >
                                #{pr.number} {pr.title}
                              </a>
                            </td>
                            <td className="py-2.5 font-mono uppercase text-slate-600">
                              {pr.state}
                            </td>
                            <td className="py-2.5 text-right font-mono text-slate-700">
                              {formatHours(pr.maintainer_response_hours ?? null)}{" "}
                              <span className="text-slate-400">
                                / {formatHours(pr.response_hours)}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>
            </>
          ) : null}
        </div>
      )}

      {activeTab === "network" && (
        <div className="space-y-6">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                PR Author ↔ Reviewer Collaboration Graph
              </h2>
              <p className="text-xs text-slate-500">
                Inspect who reviews whom and whether review load is concentrated on one maintainer.
              </p>
            </div>
            <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={includeBots}
                onChange={(e) => setIncludeBots(e.target.checked)}
                className="rounded border-slate-300"
              />
              Include bot accounts
            </label>
          </div>

          {networkQuery.isLoading ? (
            <div className="h-80 animate-pulse rounded-lg bg-slate-100" />
          ) : networkQuery.data ? (
            <>
              {networkQuery.data.bottleneck_note && (
                <div className="rounded-md border border-amber-200 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
                  <strong>Review Concentration:</strong> {networkQuery.data.bottleneck_note}
                </div>
              )}

              <CollaborationNetworkGraph
                nodes={networkQuery.data.nodes}
                links={networkQuery.data.links}
              />

              <div className="rounded-lg border border-[var(--border-hairline)] p-5">
                <h3 className="mb-3 text-sm font-semibold text-slate-900">
                  52-Week Contribution Heatmap
                </h3>
                <WeeklyContributionHeatmap heatmap={networkQuery.data.heatmap} />
              </div>

              <div className="rounded-lg border border-[var(--border-hairline)] p-5">
                <h3 className="mb-3 text-sm font-semibold text-slate-900">
                  Top Maintainers &amp; Contributors
                </h3>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead>
                      <tr className="border-b border-[var(--border-hairline)] text-slate-500">
                        <th className="pb-2 font-medium">Contributor</th>
                        <th className="pb-2 font-medium">Role &amp; Evidence</th>
                        <th className="pb-2 text-right font-medium">Commits</th>
                        <th className="pb-2 text-right font-medium">PRs Merged</th>
                        <th className="pb-2 text-right font-medium">Reviews Given</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[var(--border-hairline)]">
                      {networkQuery.data.top_contributors.map((c) => (
                        <tr key={c.login}>
                          <td className="py-2.5 font-mono font-medium text-slate-900">
                            @{c.login}
                          </td>
                          <td className="py-2.5">
                            <span className="capitalize text-slate-700">
                              {c.role.replace("_", " ")}
                            </span>
                            {c.role_method && (
                              <span className="ml-1.5 font-mono text-[10px] text-slate-400">
                                ({c.role_method.replace(/_/g, " ")} · {c.role_confidence ?? "med"})
                              </span>
                            )}
                          </td>
                          <td className="py-2.5 text-right font-mono text-slate-800">
                            {c.commits_count}
                          </td>
                          <td className="py-2.5 text-right font-mono text-slate-800">
                            {c.prs_merged}
                          </td>
                          <td className="py-2.5 text-right font-mono text-slate-800">
                            {c.reviews_given}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : null}
        </div>
      )}
    </div>
  );
}

function IssueQuestList({ issues }: { issues: QuestIssue[] }) {
  return (
    <ul className="divide-y divide-[var(--border-hairline)]">
      {issues.map((iss) => {
        const diff = iss.difficulty ?? (iss.is_starter_friendly ? "starter" : "intermediate");
        return (
          <li key={iss.number} className="py-3">
            <div className="flex items-start justify-between gap-3">
              <a
                href={iss.html_url}
                target="_blank"
                rel="noreferrer"
                className="text-sm font-medium text-slate-900 hover:text-[var(--data-primary)]"
              >
                <span className="mr-2 font-mono text-xs text-slate-400">#{iss.number}</span>
                {iss.title}
              </a>
              {iss.opportunity_score !== undefined && (
                <span
                  title={iss.opportunity_reason}
                  className="shrink-0 rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-slate-700"
                >
                  Opp {iss.opportunity_score}
                </span>
              )}
            </div>
            <div className="mt-1.5 flex flex-wrap items-center gap-2">
              <span
                className={`rounded border px-2 py-0.5 text-[11px] font-medium capitalize ${
                  DIFFICULTY_STYLES[diff] ?? DIFFICULTY_STYLES.intermediate
                }`}
              >
                {diff}
              </span>
              {iss.assignees_count !== undefined && iss.assignees_count > 0 && (
                <span className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                  Assigned
                </span>
              )}
              {iss.has_linked_pr && (
                <span className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                  PR Open
                </span>
              )}
              {iss.maintainer_responded && (
                <span className="rounded border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-800">
                  Maintainer Replied
                </span>
              )}
              {iss.labels.slice(0, 3).map((lbl) => (
                <span
                  key={lbl}
                  className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-700"
                >
                  {lbl}
                </span>
              ))}
              <span className="font-mono text-[11px] text-slate-400">
                {iss.comments_count} {iss.comments_count === 1 ? "comment" : "comments"}
              </span>
              {iss.opportunity_reason && (
                <span className="text-[11px] text-slate-400">· {iss.opportunity_reason}</span>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
