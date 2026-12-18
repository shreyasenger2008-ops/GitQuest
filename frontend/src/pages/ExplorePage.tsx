import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, GitFork, RefreshCw, Scale, Star } from "lucide-react";

import { api, type RepoCard, type SyncJobStatus } from "../api/client";
import {
  ConfidenceBadge,
  DemoDataBadge,
  formatCompactNumber,
  formatHours,
  StatusBadge,
} from "../components/StatusBadge";

const STATUS_FILTERS = [
  { key: "", label: "All Repositories" },
  { key: "active", label: "Active" },
  { key: "stable", label: "Stable" },
  { key: "at_risk", label: "At Risk" },
  { key: "abandoned", label: "Abandoned" },
];

const PAGE_SIZE = 24;

export function ExplorePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [repoInput, setRepoInput] = useState("");
  const [filterText, setFilterText] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [languageFilter, setLanguageFilter] = useState("");
  const [minHealth, setMinHealth] = useState(0);
  const [sortBy, setSortBy] = useState("health");
  const [extraRepos, setExtraRepos] = useState<RepoCard[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [activeJobId, setActiveJobId] = useState<number | null>(null);
  const [analyzeError, setAnalyzeError] = useState<string | null>(null);
  const [selectedForCompare, setSelectedForCompare] = useState<string[]>([]);

  const reposQuery = useQuery({
    queryKey: ["repos", filterText, statusFilter, languageFilter, minHealth, sortBy],
    queryFn: () =>
      api.listRepos({
        q: filterText || undefined,
        status: statusFilter || undefined,
        language: languageFilter || undefined,
        minHealth: minHealth > 0 ? minHealth : undefined,
        sort: sortBy,
        limit: PAGE_SIZE,
        offset: 0,
      }),
  });

  useEffect(() => {
    setExtraRepos([]);
  }, [filterText, statusFilter, languageFilter, minHealth, sortBy]);

  const jobQuery = useQuery<SyncJobStatus>({
    queryKey: ["sync-job", activeJobId],
    queryFn: () => api.getJob(activeJobId!),
    enabled: activeJobId !== null,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return 1200;
      if (data.status === "completed" || data.status === "failed") return false;
      return 1200;
    },
  });

  useEffect(() => {
    const queryAnalyze = searchParams.get("analyze");
    if (queryAnalyze) {
      setRepoInput(queryAnalyze);
      setSearchParams({}, { replace: true });
      void startAnalysis(queryAnalyze);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  useEffect(() => {
    if (jobQuery.isError) {
      setAnalyzeError(
        jobQuery.error instanceof Error ? jobQuery.error.message : "Failed to poll sync status."
      );
      setActiveJobId(null);
      return;
    }
    const job = jobQuery.data;
    if (!job) return;
    if (job.status === "completed") {
      queryClient.invalidateQueries({ queryKey: ["repos"] });
      const [owner, name] = job.repo_full_name.split("/");
      setActiveJobId(null);
      navigate(`/repo/${owner}/${name}`);
    } else if (job.status === "failed") {
      setAnalyzeError(job.error_message || "Repository analysis failed.");
      setActiveJobId(null);
    }
  }, [jobQuery.data, jobQuery.isError, jobQuery.error, navigate, queryClient]);

  async function startAnalysis(target: string) {
    setAnalyzeError(null);
    try {
      const res = await api.analyzeRepo(target);
      if (res.cached || !res.job_id) {
        const [owner, name] = res.full_name.split("/");
        navigate(`/repo/${owner}/${name}`);
      } else {
        setActiveJobId(res.job_id);
      }
    } catch (err) {
      setAnalyzeError(err instanceof Error ? err.message : "Failed to start analysis.");
    }
  }

  const handleAnalyzeSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!repoInput.trim()) return;
    void startAnalysis(repoInput.trim());
  };

  const toggleCompare = (fullName: string) => {
    setSelectedForCompare((prev) => {
      if (prev.includes(fullName)) {
        return prev.filter((item) => item !== fullName);
      }
      if (prev.length >= 4) return prev;
      return [...prev, fullName];
    });
  };

  const firstPage = reposQuery.data?.repositories ?? [];
  const seenIds = new Set(firstPage.map((r) => r.id));
  const repos = [...firstPage, ...extraRepos.filter((r) => !seenIds.has(r.id))];
  const totalRepos = reposQuery.data?.total ?? repos.length;
  const hasMore = repos.length < totalRepos;
  const availableLanguages = reposQuery.data?.available_languages ?? [];

  const handleLoadMore = async () => {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    try {
      const next = await api.listRepos({
        q: filterText || undefined,
        status: statusFilter || undefined,
        language: languageFilter || undefined,
        minHealth: minHealth > 0 ? minHealth : undefined,
        sort: sortBy,
        limit: PAGE_SIZE,
        offset: repos.length,
      });
      setExtraRepos((prev) => {
        const existing = new Set([...firstPage.map((r) => r.id), ...prev.map((r) => r.id)]);
        return [...prev, ...next.repositories.filter((r) => !existing.has(r.id))];
      });
    } finally {
      setLoadingMore(false);
    }
  };

  return (
    <div className="space-y-6">
      <section className="flex flex-col justify-between gap-5 border-b border-[var(--border-hairline)] pb-6 lg:flex-row lg:items-end">
        <div className="max-w-2xl space-y-1.5">
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">
            Evaluate any open-source repository before you contribute
          </h1>
          <p className="text-sm text-slate-600">
            Inspect maintainer responsiveness to external PRs, bus factor risk, collaboration
            networks, and starter-friendly issues in one view.
          </p>
        </div>

        <form
          onSubmit={handleAnalyzeSubmit}
          data-tour="explore-analyze"
          className="flex w-full max-w-lg gap-2"
        >
          <input
            type="text"
            value={repoInput}
            onChange={(e) => setRepoInput(e.target.value)}
            placeholder="owner/repo or https://github.com/owner/repo"
            className="flex-1 rounded-md border border-[var(--border-strong)] bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-[var(--data-primary)] focus:outline-none"
          />
          <button
            type="submit"
            disabled={activeJobId !== null}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            {activeJobId !== null ? (
              <>
                <RefreshCw className="h-4 w-4 animate-spin" />
                Syncing
              </>
            ) : (
              <>
                Analyze
                <ArrowRight className="h-4 w-4" />
              </>
            )}
          </button>
        </form>
      </section>

      {activeJobId !== null && jobQuery.data && (
        <div className="rounded-lg border border-blue-200 bg-blue-50/70 p-4">
          <div className="flex items-center justify-between text-sm">
            <span className="font-medium text-slate-900">
              Analyzing <span className="font-mono">{jobQuery.data.repo_full_name}</span> —{" "}
              {jobQuery.data.stage}
            </span>
            <span className="font-mono text-xs text-slate-600">
              {jobQuery.data.progress_pct}%
            </span>
          </div>
          <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-blue-100">
            <div
              className="h-full bg-[var(--data-primary)] transition-all duration-300"
              style={{ width: `${jobQuery.data.progress_pct}%` }}
            />
          </div>
        </div>
      )}

      {analyzeError && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          {analyzeError}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div data-tour="explore-filters" className="flex flex-wrap items-center gap-1.5">
          {STATUS_FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              onClick={() => setStatusFilter(f.key)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
                statusFilter === f.key
                  ? "bg-slate-900 text-white"
                  : "border border-[var(--border-hairline)] bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by language"
            value={languageFilter}
            onChange={(e) => setLanguageFilter(e.target.value)}
            className="rounded-md border border-[var(--border-hairline)] bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-slate-400 focus:outline-none"
          >
            <option value="">All Languages</option>
            {availableLanguages.map((lang) => (
              <option key={lang} value={lang}>
                {lang}
              </option>
            ))}
          </select>

          <select
            aria-label="Minimum health score"
            value={minHealth}
            onChange={(e) => setMinHealth(Number(e.target.value))}
            className="rounded-md border border-[var(--border-hairline)] bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-slate-400 focus:outline-none"
          >
            <option value={0}>Any Health</option>
            <option value={75}>Health 75+</option>
            <option value={50}>Health 50+</option>
          </select>

          <select
            aria-label="Sort repositories"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value)}
            className="rounded-md border border-[var(--border-hairline)] bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:border-slate-400 focus:outline-none"
          >
            <option value="health">Sort: Health Score</option>
            <option value="stars">Sort: Stars</option>
            <option value="response_time">Sort: Fastest Reply</option>
            <option value="synced">Sort: Recently Synced</option>
          </select>

          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Search name, topic, text..."
            className="rounded-md border border-[var(--border-hairline)] bg-white px-3 py-1.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-slate-400 focus:outline-none"
          />

          {selectedForCompare.length >= 2 && (
            <Link
              to={`/compare?repos=${encodeURIComponent(selectedForCompare.join(","))}`}
              className="inline-flex items-center gap-1.5 rounded-md bg-[var(--data-primary)] px-3 py-1.5 text-xs font-medium text-white hover:opacity-90"
            >
              <Scale className="h-3.5 w-3.5" />
              Compare ({selectedForCompare.length})
            </Link>
          )}
        </div>
      </div>

      {reposQuery.isLoading ? (
        <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
          {[1, 2, 3].map((i) => (
            <div
              key={i}
              className="h-52 animate-pulse rounded-lg border border-[var(--border-hairline)] bg-slate-50"
            />
          ))}
        </div>
      ) : repos.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-300 py-14 text-center">
          <p className="text-sm font-medium text-slate-700">No analyzed repositories match.</p>
          <p className="mt-1 text-xs text-slate-500">
            Adjust filters or enter any public GitHub repository above to run an intelligence scan.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {repos.map((repo, idx) => (
              <RepoShowcaseCard
                key={repo.id}
                repo={repo}
                isFirst={idx === 0}
                selected={selectedForCompare.includes(repo.full_name)}
                onToggleCompare={() => toggleCompare(repo.full_name)}
              />
            ))}
          </div>
          {hasMore && (
            <div className="flex flex-col items-center gap-2 pt-2">
              <p className="text-xs text-slate-500">
                Showing {repos.length} of {totalRepos} repositories
              </p>
              <button
                type="button"
                onClick={() => void handleLoadMore()}
                disabled={loadingMore}
                className="rounded-md border border-[var(--border-strong)] bg-white px-4 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
              >
                {loadingMore ? "Loading..." : "Load more"}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function RepoShowcaseCard({
  repo,
  isFirst,
  selected,
  onToggleCompare,
}: {
  repo: RepoCard;
  isFirst?: boolean;
  selected: boolean;
  onToggleCompare: () => void;
}) {
  const oss = repo.oss_metrics;

  return (
    <div
      data-tour={isFirst ? "explore-card" : undefined}
      className="flex flex-col justify-between rounded-lg border border-[var(--border-hairline)] bg-white p-5 transition-colors hover:border-slate-300"
    >
      <div>
        <div className="flex items-start justify-between gap-2">
          <div>
            <Link
              to={`/repo/${repo.owner}/${repo.name}`}
              className="font-mono text-sm font-semibold text-slate-900 hover:text-[var(--data-primary)]"
            >
              {repo.full_name}
            </Link>
            <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
              {repo.primary_language && <span>{repo.primary_language}</span>}
              <span className="inline-flex items-center gap-1 font-mono">
                <Star className="h-3 w-3" />
                {formatCompactNumber(repo.stars)}
              </span>
              <span className="inline-flex items-center gap-1 font-mono">
                <GitFork className="h-3 w-3" />
                {formatCompactNumber(repo.forks)}
              </span>
            </div>
          </div>
          <div className="flex flex-col items-end gap-1">
            <StatusBadge status={repo.activity_status} />
            {repo.is_demo && <DemoDataBadge />}
          </div>
        </div>

        <p className="mt-3 line-clamp-2 text-xs leading-relaxed text-slate-600">
          {repo.description || "No repository description provided."}
        </p>
      </div>

      <div className="mt-5 border-t border-[var(--border-hairline)] pt-4">
        <div className="grid grid-cols-4 gap-2 text-left">
          <div>
            <div className="text-[11px] text-slate-500">Health</div>
            <div className="font-mono text-sm font-semibold text-slate-900">
              {repo.health_score}
              <span className="text-[11px] font-normal text-slate-400">/100</span>
            </div>
          </div>
          <div>
            <div className="text-[11px] text-slate-500">Ext Merge</div>
            <div className="font-mono text-sm font-semibold text-slate-900">
              {oss?.external_merge_rate_pct ?? 0}%
            </div>
          </div>
          <div>
            <div className="text-[11px] text-slate-500">1st Reply</div>
            <div className="font-mono text-sm font-semibold text-slate-900">
              {formatHours(oss?.median_external_response_hours ?? null)}
            </div>
          </div>
          <div>
            <div className="text-[11px] text-slate-500">Bus Factor</div>
            <div className="font-mono text-sm font-semibold text-slate-900">
              {repo.bus_factor}
            </div>
          </div>
        </div>

        <div className="mt-4 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={selected}
                onChange={onToggleCompare}
                className="rounded border-slate-300"
              />
              Compare
            </label>
            {oss?.health_confidence && (
              <ConfidenceBadge
                level={oss.health_confidence.level}
                reason={oss.health_confidence.reason}
              />
            )}
          </div>
          <Link
            to={`/repo/${repo.owner}/${repo.name}`}
            className="inline-flex items-center gap-1 text-xs font-medium text-[var(--data-primary)] hover:underline"
          >
            Inspect Dashboard
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      </div>
    </div>
  );
}
