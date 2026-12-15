import { FormEvent, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, KeyRound, Server, X } from "lucide-react";

import { api, getSessionPat, setSessionPat } from "../api/client";

export function CapabilitiesModal({
  open,
  onClose,
  onPatChange,
}: {
  open: boolean;
  onClose: () => void;
  onPatChange: () => void;
}) {
  const [patInput, setPatInput] = useState(getSessionPat() ?? "");
  const [savedNotice, setSavedNotice] = useState(false);

  const capsQuery = useQuery({
    queryKey: ["system-capabilities"],
    queryFn: api.getCapabilities,
    enabled: open,
  });

  if (!open) return null;

  const handleSavePat = (e: FormEvent) => {
    e.preventDefault();
    setSessionPat(patInput || null);
    setSavedNotice(true);
    onPatChange();
    window.setTimeout(() => setSavedNotice(false), 2000);
  };

  const handleClearPat = () => {
    setPatInput("");
    setSessionPat(null);
    onPatChange();
  };

  const caps = capsQuery.data;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Runtime Capabilities and GitHub Token"
    >
      <div className="w-full max-w-md rounded-xl border border-slate-200 bg-white p-5 shadow-xl">
        <div className="flex items-center justify-between border-b border-slate-200 pb-3">
          <div className="flex items-center gap-2">
            <Server className="h-4 w-4 text-[var(--data-primary)]" />
            <h2 className="text-sm font-semibold text-slate-900">
              Runtime &amp; GitHub API Settings
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close settings"
            className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-2 text-xs">
          <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">
            Active Backend Capabilities
          </div>
          {caps ? (
            <div className="grid grid-cols-2 gap-2 rounded-lg border border-slate-200 bg-slate-50 p-3">
              <div>
                <span className="text-slate-500">Database:</span>{" "}
                <span className="font-mono font-medium text-slate-900">
                  {caps.database_backend}
                </span>
              </div>
              <div>
                <span className="text-slate-500">Worker:</span>{" "}
                <span className="font-mono font-medium text-slate-900">{caps.worker_mode}</span>
              </div>
              <div>
                <span className="text-slate-500">AI Brief:</span>{" "}
                <span className="font-mono font-medium text-slate-900">{caps.ai_provider}</span>
              </div>
              <div>
                <span className="text-slate-500">OAuth:</span>{" "}
                <span className="font-mono font-medium text-slate-900">
                  {caps.oauth_configured ? "enabled" : "off"}
                </span>
              </div>
            </div>
          ) : (
            <div className="h-16 animate-pulse rounded-lg bg-slate-100" />
          )}
        </div>

        <form onSubmit={handleSavePat} className="mt-5 space-y-2.5 border-t border-slate-200 pt-4">
          <label className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
            <KeyRound className="h-3.5 w-3.5 text-[var(--data-primary)]" />
            Session GitHub Token (Optional)
          </label>
          <p className="text-[11px] leading-relaxed text-slate-500">
            Paste a read-only GitHub PAT (stored only in your browser tab&apos;s sessionStorage)
            to unlock 5,000 req/hr GraphQL syncs with full PR review networks and first-reply
            timing.
          </p>
          <input
            type="password"
            value={patInput}
            onChange={(e) => setPatInput(e.target.value)}
            placeholder="ghp_... or github_pat_..."
            className="w-full rounded-md border border-slate-300 px-3 py-1.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-[var(--data-primary)] focus:outline-none"
          />

          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              onClick={handleClearPat}
              className="text-xs text-slate-500 hover:text-slate-800"
            >
              Clear token
            </button>
            <div className="flex items-center gap-2">
              {savedNotice && (
                <span className="inline-flex items-center gap-1 text-xs text-emerald-700">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Saved
                </span>
              )}
              <button
                type="submit"
                className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
              >
                Save for Session
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
