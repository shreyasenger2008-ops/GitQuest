import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api, type CompareResponse, type OssMetrics, type RepoCard } from "../api/client";
import { ComparePage } from "./ComparePage";

function makeMetrics(overrides: Partial<OssMetrics> = {}): OssMetrics {
  return {
    external_prs_total: 20,
    external_prs_merged: 14,
    external_merge_rate_pct: 72,
    core_prs_total: 30,
    core_merge_rate_pct: 90,
    median_external_response_hours: 12,
    median_issue_response_hours: 9,
    starter_issues_open: 4,
    commits_90d: 85,
    prs_merged_90d: 24,
    ...overrides,
  };
}

function makeCard(overrides: Partial<RepoCard> = {}): RepoCard {
  return {
    id: 1,
    owner: "demo-org",
    name: "active-example",
    full_name: "demo-org/active-example",
    description: "Demo repo",
    html_url: "https://github.com/demo-org/active-example",
    primary_language: "Python",
    stars: 3000,
    forks: 200,
    open_issues_count: 10,
    health_score: 85,
    activity_status: "active",
    bus_factor: 4,
    is_demo: true,
    last_synced_at: "2026-12-01T00:00:00Z",
    oss_metrics: makeMetrics(),
    ...overrides,
  };
}

function renderCompare(initialPath = "/compare") {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <Routes>
          <Route path="/compare" element={<ComparePage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("ComparePage", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders empty prompt when no repositories are selected", async () => {
    vi.spyOn(api, "listRepos").mockResolvedValue({
      repositories: [],
      total: 0,
      limit: 24,
      offset: 0,
      available_languages: [],
    });

    renderCompare();

    expect(
      await screen.findByText("Select at least one repository above to compare metrics.")
    ).toBeInTheDocument();
  });

  it("renders side-by-side comparison metrics and demo badge when repositories are selected", async () => {
    const activeRepo: CompareResponse["repositories"][number] = {
      ...makeCard({
        id: 1,
        owner: "demo-org",
        name: "active-example",
        full_name: "demo-org/active-example",
        health_score: 91,
        is_demo: true,
      }),
      latest_release_tag: "v1.2.0",
      ai_summary: null,
      health_breakdown: {
        maintenance_cadence: { score: 18, max: 20, detail: "Steady commits" },
        external_pr_responsiveness: { score: 19, max: 20, detail: "Fast replies" },
        bus_factor_diversity: { score: 17, max: 20, detail: "Multiple reviewers" },
        issue_triage_velocity: { score: 18, max: 20, detail: "Quick triage" },
        activity_stability: { score: 19, max: 20, detail: "Consistent cadence" },
      },
    };
    const realRepo: CompareResponse["repositories"][number] = {
      ...makeCard({
        id: 2,
        owner: "octocat",
        name: "hello-world",
        full_name: "octocat/hello-world",
        health_score: 64,
        activity_status: "stable",
        is_demo: false,
        oss_metrics: makeMetrics({
          external_merge_rate_pct: 55,
          median_external_response_hours: 36,
          starter_issues_open: 2,
        }),
      }),
      latest_release_tag: "v0.9.0",
      ai_summary: null,
      health_breakdown: {
        maintenance_cadence: { score: 12, max: 20, detail: "Moderate cadence" },
        external_pr_responsiveness: { score: 13, max: 20, detail: "Moderate replies" },
        bus_factor_diversity: { score: 12, max: 20, detail: "Small maintainer core" },
        issue_triage_velocity: { score: 13, max: 20, detail: "Steady triage" },
        activity_stability: { score: 14, max: 20, detail: "Low variance" },
      },
    };

    vi.spyOn(api, "listRepos").mockResolvedValue({
      repositories: [activeRepo, realRepo],
      total: 2,
      limit: 24,
      offset: 0,
      available_languages: ["Python"],
    });
    const allCompare = [activeRepo, realRepo];
    const compareSpy = vi.spyOn(api, "compareRepos").mockImplementation(async (slugs) => ({
      repositories: allCompare.filter((r) => slugs.includes(r.full_name)),
    }));

    renderCompare("/compare?repos=demo-org/active-example,octocat/hello-world");

    await waitFor(() => {
      expect(compareSpy).toHaveBeenCalledWith([
        "demo-org/active-example",
        "octocat/hello-world",
      ]);
    });

    expect(await screen.findByText("Health Score")).toBeInTheDocument();
    expect(screen.getByText("Synthetic demo data")).toBeInTheDocument();
    expect(screen.getByText("91/100")).toBeInTheDocument();
    expect(screen.getByText("64/100")).toBeInTheDocument();

    // Deselecting one repo updates comparison selection cleanly
    fireEvent.click(screen.getByRole("button", { name: "octocat/hello-world" }));
    await waitFor(() => {
      expect(compareSpy).toHaveBeenCalledWith(["demo-org/active-example"]);
    });
    expect(await screen.findByText("91/100")).toBeInTheDocument();
    expect(screen.queryByText("64/100")).not.toBeInTheDocument();
  });
});
