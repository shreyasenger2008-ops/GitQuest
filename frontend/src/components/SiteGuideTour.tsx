import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { Compass, GitCompare, HelpCircle, Layers, Sparkles, X } from "lucide-react";

export interface TourStep {
  id: string;
  selector: string;
  title: string;
  description: string;
  placement?: "bottom" | "top" | "left" | "right";
  icon: "compass" | "layers" | "sparkles" | "compare" | "help";
}

const EXPLORE_STEPS: TourStep[] = [
  {
    id: "analyze-input",
    selector: '[data-tour="explore-analyze"]',
    title: "Analyze any GitHub repo",
    description:
      "Paste an owner/repo slug or GitHub URL here to run an async health, PR responsiveness, and bus-factor scan.",
    placement: "bottom",
    icon: "compass",
  },
  {
    id: "status-filters",
    selector: '[data-tour="explore-filters"]',
    title: "Filter by maintenance status",
    description:
      "Quickly separate actively maintained projects from stable libraries or stalled/abandoned repositories.",
    placement: "bottom",
    icon: "layers",
  },
  {
    id: "repo-card",
    selector: '[data-tour="explore-card"]',
    title: "OSS readiness at a glance",
    description:
      "Check Health Score, external PR merge rate, median first-reply time, and Bus Factor—then click to inspect the full dashboard.",
    placement: "right",
    icon: "sparkles",
  },
  {
    id: "compare-nav",
    selector: '[data-tour="nav-compare"]',
    title: "Compare libraries side-by-side",
    description:
      "Select 2–4 repositories with the Compare checkbox or open Compare directly to benchmark competing OSS projects.",
    placement: "bottom",
    icon: "compare",
  },
  {
    id: "auth-mode",
    selector: '[data-tour="nav-auth"]',
    title: "Public Mode vs. GitHub OAuth",
    description:
      "Browse cached repos immediately in Public Mode, or sign in with GitHub OAuth for 5,000/hr GraphQL rate limits and PR review graphs.",
    placement: "bottom",
    icon: "help",
  },
];

const DASHBOARD_STEPS: TourStep[] = [
  {
    id: "repo-kpis",
    selector: '[data-tour="repo-kpis"]',
    title: "Core OSS readiness metrics",
    description:
      "Evaluate Health Score, external PR merge rate, median first-reply speed, Bus Factor, and open starter issues in one strip.",
    placement: "bottom",
    icon: "compass",
  },
  {
    id: "repo-brief",
    selector: '[data-tour="repo-brief"]',
    title: "Contributor Brief",
    description:
      "A concise, metrics-grounded summary explaining recent momentum and where new contributors can make the biggest impact.",
    placement: "bottom",
    icon: "sparkles",
  },
  {
    id: "repo-tabs",
    selector: '[data-tour="repo-tabs"]',
    title: "Three focused analysis lenses",
    description:
      "Switch between Overview & Health, the Quest Board (starter issues & external PRs), and the D3 Collaboration Network & Heatmap.",
    placement: "bottom",
    icon: "layers",
  },
  {
    id: "repo-actions",
    selector: '[data-tour="repo-actions"]',
    title: "Compare or refresh sync",
    description:
      "Jump straight into a side-by-side comparison or force a fresh sync from GitHub APIs anytime.",
    placement: "bottom",
    icon: "compare",
  },
];

const COMPARE_STEPS: TourStep[] = [
  {
    id: "compare-picker",
    selector: '[data-tour="compare-picker"]',
    title: "Select up to 4 repositories",
    description:
      "Toggle analyzed repositories on or off to benchmark them together across health and contributor friendliness.",
    placement: "bottom",
    icon: "compare",
  },
  {
    id: "compare-table",
    selector: '[data-tour="compare-table"]',
    title: "Side-by-side health benchmark",
    description:
      "Compare status, Health Score, external PR merge rate, response speed, and Bus Factor across your shortlisted projects.",
    placement: "top",
    icon: "layers",
  },
];

function StepIcon({ kind }: { kind: TourStep["icon"] }) {
  const cls = "h-4 w-4 text-[var(--data-primary)]";
  switch (kind) {
    case "compass":
      return <Compass className={cls} />;
    case "layers":
      return <Layers className={cls} />;
    case "sparkles":
      return <Sparkles className={cls} />;
    case "compare":
      return <GitCompare className={cls} />;
    default:
      return <HelpCircle className={cls} />;
  }
}

export const TOUR_STORAGE_KEY = "gitquest_tour_seen_v1";

export function SiteGuideTour({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const location = useLocation();
  const [stepIdx, setStepIdx] = useState(0);
  const [rect, setRect] = useState<DOMRect | null>(null);

  const rawSteps = location.pathname.startsWith("/repo/")
    ? DASHBOARD_STEPS
    : location.pathname.startsWith("/compare")
    ? COMPARE_STEPS
    : EXPLORE_STEPS;

  // Keep only steps whose target element currently exists in the DOM
  const activeSteps = rawSteps.filter((s) => document.querySelector(s.selector) !== null);
  const currentStep = activeSteps[stepIdx] ?? activeSteps[0] ?? null;

  useEffect(() => {
    setStepIdx(0);
  }, [open, location.pathname]);

  const measureTarget = useCallback(() => {
    if (!open || !currentStep) {
      setRect(null);
      return;
    }
    const el = document.querySelector(currentStep.selector);
    if (!el) {
      setRect(null);
      return;
    }
    setRect(el.getBoundingClientRect());
  }, [open, currentStep]);

  useLayoutEffect(() => {
    if (!open || !currentStep) return;
    const el = document.querySelector(currentStep.selector);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center", inline: "nearest" });
    }
    const timer = window.setTimeout(measureTarget, 180);
    measureTarget();

    window.addEventListener("resize", measureTarget);
    window.addEventListener("scroll", measureTarget, true);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("resize", measureTarget);
      window.removeEventListener("scroll", measureTarget, true);
    };
  }, [open, currentStep, measureTarget]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowRight") {
        if (stepIdx < activeSteps.length - 1) setStepIdx((i) => i + 1);
        else onClose();
      }
      if (e.key === "ArrowLeft" && stepIdx > 0) {
        setStepIdx((i) => i - 1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, stepIdx, activeSteps.length, onClose]);

  if (!open || !currentStep || !rect) return null;

  const pad = 6;
  const spotX = Math.max(4, rect.left - pad);
  const spotY = Math.max(4, rect.top - pad);
  const spotW = rect.width + pad * 2;
  const spotH = rect.height + pad * 2;

  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const cardWidth = Math.min(340, vw - 24);
  const cardHeightEstimate = 178;

  let popLeft = spotX;
  let popTop = spotY + spotH + 12;

  if (currentStep.placement === "right" && spotX + spotW + cardWidth + 20 < vw) {
    popLeft = spotX + spotW + 14;
    popTop = Math.max(12, Math.min(vh - cardHeightEstimate - 12, spotY));
  } else if (currentStep.placement === "top" && spotY - cardHeightEstimate - 16 > 0) {
    popTop = spotY - cardHeightEstimate - 12;
  } else if (popTop + cardHeightEstimate > vh - 12) {
    popTop = Math.max(12, spotY - cardHeightEstimate - 12);
  }

  popLeft = Math.max(12, Math.min(vw - cardWidth - 12, popLeft));

  const isLast = stepIdx >= activeSteps.length - 1;

  return (
    <div className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-label="Site Guide">
      {/* Backdrop with rounded spotlight cutout */}
      <svg className="pointer-events-auto fixed inset-0 h-full w-full" onClick={onClose}>
        <defs>
          <mask id="gitquest-tour-mask">
            <rect x="0" y="0" width="100%" height="100%" fill="white" />
            <rect x={spotX} y={spotY} width={spotW} height={spotH} rx="10" fill="black" />
          </mask>
        </defs>
        <rect
          x="0"
          y="0"
          width="100%"
          height="100%"
          fill="rgba(15, 23, 42, 0.56)"
          mask="url(#gitquest-tour-mask)"
        />
        <rect
          x={spotX}
          y={spotY}
          width={spotW}
          height={spotH}
          rx="10"
          fill="none"
          stroke="#0d6efd"
          strokeWidth="2.5"
        />
      </svg>

      {/* Floating Tour Popover Card */}
      <div
        style={{ left: popLeft, top: popTop, width: cardWidth }}
        className="fixed z-50 rounded-xl border border-slate-200 bg-white p-4 shadow-xl"
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <StepIcon kind={currentStep.icon} />
            <h3 className="text-sm font-semibold text-slate-900">{currentStep.title}</h3>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close guide"
            className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-2 text-xs leading-relaxed text-slate-600">{currentStep.description}</p>

        <div className="mt-4 flex items-center justify-between">
          <span className="font-mono text-[11px] text-slate-400">
            {stepIdx + 1}/{activeSteps.length}
          </span>

          <div className="flex items-center gap-2">
            {!isLast && (
              <button
                type="button"
                onClick={onClose}
                className="rounded-md px-2.5 py-1 text-xs font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800"
              >
                Skip
              </button>
            )}
            {stepIdx > 0 && (
              <button
                type="button"
                onClick={() => setStepIdx((i) => i - 1)}
                className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Back
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                if (isLast) onClose();
                else setStepIdx((i) => i + 1);
              }}
              className="rounded-md bg-[var(--data-primary)] px-3 py-1 text-xs font-medium text-white hover:opacity-90"
            >
              {isLast ? "Done" : "Next"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
