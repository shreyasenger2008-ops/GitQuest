import { FormEvent, ReactNode, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { GitBranch, HelpCircle, LogOut, Search } from "lucide-react";

import { api, getSessionPat } from "../api/client";
import { CapabilitiesModal } from "./CapabilitiesModal";
import { SiteGuideTour, TOUR_STORAGE_KEY } from "./SiteGuideTour";

function GitQuestMark() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <rect x="2" y="2" width="20" height="20" rx="5" stroke="#0f172a" strokeWidth="1.75" />
      <circle cx="8" cy="8" r="2" fill="#0d6efd" />
      <circle cx="16" cy="8" r="2" fill="#0f172a" />
      <circle cx="12" cy="16" r="2.2" fill="#0f766e" />
      <path d="M8 10V12C8 14 12 13.5 12 13.8M16 10V12C16 14 12 13.5 12 13.8" stroke="#475569" strokeWidth="1.5" strokeLinecap="round" />
    </svg>
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const [quickRepo, setQuickRepo] = useState("");
  const [tourOpen, setTourOpen] = useState(false);
  const [tourRunKey, setTourRunKey] = useState(0);
  const [capsOpen, setCapsOpen] = useState(false);
  const [hasSessionPat, setHasSessionPat] = useState(() => Boolean(getSessionPat()));
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    if (localStorage.getItem(TOUR_STORAGE_KEY) !== "1") {
      const timer = window.setTimeout(() => setTourOpen(true), 600);
      return () => window.clearTimeout(timer);
    }
  }, []);

  const handleOpenTour = () => {
    setTourRunKey((k) => k + 1);
    setTourOpen(true);
  };

  const handleCloseTour = () => {
    localStorage.setItem(TOUR_STORAGE_KEY, "1");
    setTourOpen(false);
  };

  const authQuery = useQuery({
    queryKey: ["auth-me"],
    queryFn: api.getMe,
    retry: false,
  });

  const oauthStatusQuery = useQuery({
    queryKey: ["oauth-status"],
    queryFn: api.getOAuthStatus,
    retry: false,
  });

  const handleAnalyzeSubmit = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = quickRepo.trim();
    if (!trimmed) return;
    navigate(`/?analyze=${encodeURIComponent(trimmed)}`);
    setQuickRepo("");
  };

  const handleLogout = async () => {
    try {
      await api.logout();
    } finally {
      await authQuery.refetch();
    }
  };

  const isExplore = location.pathname === "/" || location.pathname.startsWith("/repo/");
  const isCompare = location.pathname.startsWith("/compare");

  return (
    <div className="min-h-screen bg-[var(--bg-frame)] p-2 sm:p-3">
      <div className="mx-auto max-w-[1440px] rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-sheet)]">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-[var(--border-hairline)] px-5 py-3">
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2.5 text-slate-900 no-underline">
              <GitQuestMark />
              <span className="text-base font-semibold tracking-tight">GitQuest</span>
              <span className="hidden rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-500 sm:inline">
                OSS Intelligence
              </span>
            </Link>

            <nav className="flex items-center gap-1">
              <Link
                to="/"
                className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                  isExplore
                    ? "bg-slate-100 text-slate-900"
                    : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                }`}
              >
                Explore
              </Link>
              <Link
                to="/compare"
                data-tour="nav-compare"
                className={`rounded-md px-3 py-1.5 text-sm font-medium transition-colors ${
                  isCompare
                    ? "bg-slate-100 text-slate-900"
                    : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                }`}
              >
                Compare
              </Link>
              <button
                type="button"
                onClick={handleOpenTour}
                className="inline-flex items-center gap-1 rounded-md px-2.5 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-50 hover:text-slate-900"
              >
                <HelpCircle className="h-3.5 w-3.5" />
                Guide
              </button>
            </nav>
          </div>

          <div className="flex flex-1 items-center justify-end gap-3">
            <form onSubmit={handleAnalyzeSubmit} className="relative hidden w-full max-w-xs md:block">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
              <input
                type="text"
                value={quickRepo}
                onChange={(e) => setQuickRepo(e.target.value)}
                placeholder="Analyze owner/repo..."
                className="w-full rounded-md border border-[var(--border-hairline)] bg-slate-50 py-1.5 pl-8 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-[var(--data-primary)] focus:bg-white focus:outline-none"
              />
            </form>

            <div data-tour="nav-auth">
              {authQuery.data?.authenticated && authQuery.data.user ? (
                <div className="flex items-center gap-2 rounded-md border border-[var(--border-hairline)] bg-slate-50 px-2.5 py-1">
                  {authQuery.data.user.avatar_url && (
                    <img
                      src={authQuery.data.user.avatar_url}
                      alt={authQuery.data.user.login}
                      className="h-5 w-5 rounded-full"
                    />
                  )}
                  <span className="font-mono text-xs text-slate-700">
                    @{authQuery.data.user.login}
                  </span>
                  <button
                    type="button"
                    onClick={handleLogout}
                    title="Sign out"
                    className="ml-1 text-slate-400 hover:text-slate-700"
                  >
                    <LogOut className="h-3.5 w-3.5" />
                  </button>
                </div>
              ) : oauthStatusQuery.data?.oauth_configured ? (
                <a
                  href="/api/auth/github/login"
                  className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 hover:bg-slate-50"
                >
                  <GitBranch className="h-3.5 w-3.5" />
                  Sign in with GitHub
                </a>
              ) : (
                <button
                  type="button"
                  onClick={() => setCapsOpen(true)}
                  title="View backend capabilities or add a session GitHub PAT"
                  className={`whitespace-nowrap rounded-md border px-2.5 py-1 font-mono text-[11px] transition-colors ${
                    hasSessionPat
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                      : "border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100"
                  }`}
                >
                  {hasSessionPat ? "GraphQL PAT Active" : "Public Mode"}
                </button>
              )}
            </div>
          </div>
        </header>

        <main className="px-5 py-6 sm:px-7">{children}</main>
      </div>
      <CapabilitiesModal
        open={capsOpen}
        onClose={() => setCapsOpen(false)}
        onPatChange={() => setHasSessionPat(Boolean(getSessionPat()))}
      />
      <SiteGuideTour key={tourRunKey} open={tourOpen} onClose={handleCloseTour} />
    </div>
  );
}
