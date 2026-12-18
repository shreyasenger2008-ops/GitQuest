export interface EvidenceLink {
  kind: "pr" | "issue";
  number: number;
  title: string;
  url: string;
}

export interface ConfidenceInfo {
  level: "high" | "medium" | "low";
  reason: string;
}

export interface OssMetrics {
  external_prs_total: number;
  external_prs_closed_or_merged?: number;
  external_prs_merged: number;
  external_merge_rate_pct: number;
  external_merge_smoothed_pct?: number;
  first_time_prs_total?: number;
  first_time_prs_merged?: number;
  first_time_merge_rate_pct?: number;
  returning_external_prs_total?: number;
  returning_external_prs_merged?: number;
  returning_external_merge_rate_pct?: number;
  core_prs_total: number;
  core_prs_closed_or_merged?: number;
  core_prs_merged?: number;
  core_merge_rate_pct: number;
  median_external_response_hours: number | null;
  external_response_sample_n?: number;
  median_external_maintainer_response_hours?: number | null;
  external_maintainer_response_sample_n?: number;
  median_issue_response_hours: number | null;
  issue_response_sample_n?: number;
  median_issue_maintainer_response_hours?: number | null;
  issue_maintainer_response_sample_n?: number;
  starter_issues_open: number;
  commits_90d: number;
  prs_merged_90d: number;
  maintainer_bus_factor?: number;
  active_maintainers_count?: number;
  top_maintainer_share_pct?: number;
  review_concentration_pct?: number | null;
  health_confidence?: ConfidenceInfo;
  evidence_links?: EvidenceLink[];
}

export type ActivityStatus = "active" | "stable" | "at_risk" | "abandoned";

export interface RepoCard {
  id: number;
  owner: string;
  name: string;
  full_name: string;
  description: string | null;
  html_url: string;
  primary_language: string | null;
  stars: number;
  forks: number;
  open_issues_count: number;
  health_score: number;
  activity_status: ActivityStatus;
  bus_factor: number;
  oss_metrics: OssMetrics;
  is_demo?: boolean;
  last_synced_at: string | null;
}

export interface HealthPillar {
  score: number;
  max: number;
  confidence?: "high" | "medium" | "low";
  detail: string;
  explanation?: string;
}

export interface WeeklyRollup {
  week_start: string;
  commits: number;
  prs_opened: number;
  prs_merged: number;
  external_prs_opened: number;
  external_prs_merged: number;
  issues_opened: number;
  issues_closed: number;
  active_contributors: number;
  is_anomaly: boolean;
  anomaly_reason: string | null;
}

export interface RepoOverviewResponse {
  repository: RepoCard & {
    license_name: string | null;
    topics: string[];
    default_branch: string;
    latest_release_tag: string | null;
    latest_release_at: string | null;
    ai_summary: string | null;
  };
  health_breakdown: Record<string, HealthPillar>;
  languages: { name: string; bytes: number; pct: number }[];
  weekly_rollups: WeeklyRollup[];
  anomalies: { week_start: string; reason: string }[];
}

export interface QuestIssue {
  number: number;
  title: string;
  html_url: string;
  labels: string[];
  comments_count: number;
  assignees_count?: number;
  has_linked_pr?: boolean;
  maintainer_responded?: boolean;
  is_starter_friendly: boolean;
  difficulty?: "starter" | "intermediate" | "advanced";
  opportunity_score?: number;
  opportunity_reason?: string;
  created_at: string;
}

export interface ExternalPRItem {
  number: number;
  title: string;
  html_url: string;
  state: string;
  created_at: string;
  merged_at: string | null;
  response_hours: number | null;
  maintainer_response_hours?: number | null;
}

export interface RepoQuestsResponse {
  full_name: string;
  activity_status: string;
  oss_metrics: OssMetrics;
  ai_summary: string | null;
  starter_issues: QuestIssue[];
  other_open_issues: QuestIssue[];
  recent_external_prs: ExternalPRItem[];
}

export interface NetworkNode {
  id: string;
  role: "maintainer" | "historical_committer" | "external";
  avatar_url: string | null;
  weight: number;
  reviews_given: number;
  prs_merged: number;
}

export interface NetworkLink {
  source: string;
  target: string;
  weight: number;
}

export interface ContributorRow {
  id: string;
  login: string;
  avatar_url: string | null;
  role: "maintainer" | "historical_committer" | "external";
  role_method?: string;
  role_confidence?: "high" | "medium" | "low";
  is_bot: boolean;
  commits_count: number;
  prs_opened: number;
  prs_merged: number;
  reviews_given: number;
  activity_weight: number;
}

export interface HeatmapPoint {
  week_start: string;
  intensity: number;
  commits: number;
  prs_merged: number;
}

export interface RepoNetworkResponse {
  full_name: string;
  bus_factor: number;
  bottleneck_note: string | null;
  nodes: NetworkNode[];
  links: NetworkLink[];
  top_contributors: ContributorRow[];
  heatmap: HeatmapPoint[];
}

export interface CompareResponse {
  repositories: (RepoCard & {
    health_breakdown: Record<string, HealthPillar>;
    latest_release_tag: string | null;
    ai_summary: string | null;
  })[];
}

export interface SyncJobStatus {
  job_id: number;
  repo_full_name: string;
  status: "queued" | "running" | "completed" | "failed";
  stage: string;
  progress_pct: number;
  error_message: string | null;
}

export interface AuthState {
  authenticated: boolean;
  user: {
    id: number;
    login: string;
    name: string | null;
    avatar_url: string | null;
  } | null;
}

export interface SystemCapabilities {
  database_backend: "sqlite" | "postgresql";
  worker_mode: "in_process_asyncio" | "arq_redis";
  oauth_configured: boolean;
  fallback_token_configured: boolean;
  webhook_configured: boolean;
  ai_provider: "gemini" | "openai" | "deterministic";
}

export interface ListReposParams {
  q?: string;
  status?: string;
  language?: string;
  minHealth?: number;
  sort?: string;
}

const TOKEN_STORAGE_KEY = "gitquest_session_token";
const SESSION_PAT_KEY = "gitquest_session_pat";

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export function getSessionPat(): string | null {
  return sessionStorage.getItem(SESSION_PAT_KEY);
}

export function setSessionPat(pat: string | null): void {
  const cleaned = pat?.trim();
  if (cleaned) {
    sessionStorage.setItem(SESSION_PAT_KEY, cleaned);
  } else {
    sessionStorage.removeItem(SESSION_PAT_KEY);
  }
}

async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init?.headers);
  if (!headers.has("Content-Type") && init?.body) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  const resp = await fetch(path, { ...init, headers });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const body = await resp.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // ignore JSON parse error
    }
    throw new Error(detail);
  }
  return (await resp.json()) as T;
}

export const api = {
  listRepos: (opts: ListReposParams = {}) => {
    const params = new URLSearchParams();
    if (opts.q) params.set("q", opts.q);
    if (opts.status) params.set("status", opts.status);
    if (opts.language) params.set("language", opts.language);
    if (opts.minHealth !== undefined && opts.minHealth > 0) {
      params.set("min_health", String(opts.minHealth));
    }
    if (opts.sort) params.set("sort", opts.sort);
    const qs = params.toString();
    return apiFetch<{ repositories: RepoCard[]; available_languages: string[] }>(
      `/api/repos${qs ? `?${qs}` : ""}`
    );
  },
  analyzeRepo: (repo: string, force = false) =>
    apiFetch<{ cached: boolean; job_id: number | null; status: string; full_name: string }>(
      "/api/repos/analyze",
      {
        method: "POST",
        body: JSON.stringify({
          repo,
          force,
          github_token: getSessionPat() || undefined,
        }),
      }
    ),
  getCapabilities: () => apiFetch<SystemCapabilities>("/api/system/capabilities"),
  getJob: (jobId: number) => apiFetch<SyncJobStatus>(`/api/jobs/${jobId}`),
  getOverview: (owner: string, name: string) =>
    apiFetch<RepoOverviewResponse>(`/api/repos/${owner}/${name}/overview`),
  getQuests: (owner: string, name: string) =>
    apiFetch<RepoQuestsResponse>(`/api/repos/${owner}/${name}/quests`),
  getNetwork: (owner: string, name: string, includeBots = false) =>
    apiFetch<RepoNetworkResponse>(
      `/api/repos/${owner}/${name}/network?include_bots=${includeBots}`
    ),
  compareRepos: (slugs: string[]) =>
    apiFetch<CompareResponse>(`/api/compare?repos=${encodeURIComponent(slugs.join(","))}`),
  getMe: () => apiFetch<AuthState>("/api/auth/me"),
  getOAuthStatus: () => apiFetch<{ oauth_configured: boolean }>("/api/auth/github/status"),
};
