import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, type RepoCard } from "../api/client";
import { ExplorePage } from "./ExplorePage";

function makeRepo(overrides: Partial<RepoCard> = {}): RepoCard {
  return {
    id: 1,
    owner: "demo-org",
    name: "active-example",
    full_name: "demo-org/active-example",
    description: "Synthetic active demo repository",
    html_url: "https://github.com/demo-org/active-example",
    primary_language: "Python",
    stars: 4200,
    forks: 310,
    open_issues_count: 18,
    health_score: 88,
    activity_status: "active",
    bus_factor: 4,
    is_demo: true,
    last_synced_at: "2026-12-01T00:00:00Z",
    oss_metrics: {
      external_prs_total: 25,
      external_prs_merged: 19,
      external_merge_rate_pct: 76,
      core_prs_total: 40,
      core_merge_rate_pct: 92,
      median_external_response_hours: 14.5,
      median_issue_response_hours: 8,
      starter_issues_open: 5,
      commits_90d: 120,
      prs_merged_90d: 35,
      health_confidence: { level: "high", reason: "Large PR and issue sample" },
    },
    ...overrides,
  };
}

function renderExplore(initialPath = "/") {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/" element={<ExplorePage />} />
          <Route path="/repo/:owner/:name" element={<div>Repo Dashboard: octocat/hello-world</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("ExplorePage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders repository cards with demo badges and supports filtering and pagination", async () => {
    const demoRepo = makeRepo({
      id: 1,
      full_name: "demo-org/active-example",
      is_demo: true,
    });
    const realRepo = makeRepo({
      id: 2,
      owner: "octocat",
      name: "hello-world",
      full_name: "octocat/hello-world",
      activity_status: "at_risk",
      health_score: 48,
      is_demo: false,
    });

    const listSpy = vi.spyOn(api, "listRepos").mockImplementation(async (params = {}) => {
      if (params.offset && params.offset > 0) {
        return {
          repositories: [realRepo],
          total: 2,
          limit: 24,
          offset: params.offset,
          available_languages: ["Python", "TypeScript"],
        };
      }
      if (params.status === "at_risk") {
        return {
          repositories: [realRepo],
          total: 1,
          limit: 24,
          offset: 0,
          available_languages: ["Python", "TypeScript"],
        };
      }
      return {
        repositories: [demoRepo],
        total: 2,
        limit: 24,
        offset: 0,
        available_languages: ["Python", "TypeScript"],
      };
    });

    renderExplore();

    expect(await screen.findByText("demo-org/active-example")).toBeInTheDocument();
    expect(screen.getByText("Synthetic demo data")).toBeInTheDocument();
    expect(screen.getByText("Load more")).toBeInTheDocument();

    // Load more fetches next page and renders non-demo repo without adding a second demo badge
    fireEvent.click(screen.getByText("Load more"));
    expect(await screen.findByText("octocat/hello-world")).toBeInTheDocument();
    expect(screen.getAllByText("Synthetic demo data")).toHaveLength(1);

    // Filter by At Risk status triggers server filter
    fireEvent.click(screen.getByRole("button", { name: "At Risk" }));
    await waitFor(() => {
      expect(listSpy).toHaveBeenCalledWith(
        expect.objectContaining({ status: "at_risk", offset: 0 })
      );
    });
    expect(await screen.findByText("octocat/hello-world")).toBeInTheDocument();
    expect(screen.queryByText("demo-org/active-example")).not.toBeInTheDocument();
  });

  it("handles async analyze flow from queued through polling to completed navigation", async () => {
    vi.spyOn(api, "listRepos").mockResolvedValue({
      repositories: [],
      total: 0,
      limit: 24,
      offset: 0,
      available_languages: [],
    });

    const analyzeSpy = vi.spyOn(api, "analyzeRepo").mockResolvedValue({
      cached: false,
      job_id: 77,
      status: "queued",
      full_name: "octocat/hello-world",
    });

    const getJobSpy = vi
      .spyOn(api, "getJob")
      .mockResolvedValueOnce({
        job_id: 77,
        repo_full_name: "octocat/hello-world",
        status: "queued",
        stage: "Fetching GitHub metadata",
        progress_pct: 25,
        error_message: null,
      })
      .mockResolvedValueOnce({
        job_id: 77,
        repo_full_name: "octocat/hello-world",
        status: "completed",
        stage: "Completed",
        progress_pct: 100,
        error_message: null,
      });

    renderExplore();

    const input = await screen.findByPlaceholderText("owner/repo or https://github.com/owner/repo");
    fireEvent.change(input, { target: { value: "octocat/hello-world" } });
    fireEvent.click(screen.getByRole("button", { name: /Analyze/i }));

    await waitFor(() => {
      expect(analyzeSpy).toHaveBeenCalledWith("octocat/hello-world");
    });

    expect(await screen.findByText(/Fetching GitHub metadata/i)).toBeInTheDocument();
    expect(screen.getByText("25%")).toBeInTheDocument();

    await waitFor(
      () => {
        expect(screen.getByText("Repo Dashboard: octocat/hello-world")).toBeInTheDocument();
      },
      { timeout: 4000 }
    );
    expect(getJobSpy).toHaveBeenCalledTimes(2);
  });
});
