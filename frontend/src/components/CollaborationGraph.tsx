import { useEffect, useRef, useState } from "react";
import * as d3 from "d3";

import type { HeatmapPoint, NetworkLink, NetworkNode } from "../api/client";

interface SimNode extends d3.SimulationNodeDatum, NetworkNode {}
interface SimLink extends d3.SimulationLinkDatum<SimNode> {
  weight: number;
}

export function CollaborationNetworkGraph({
  nodes,
  links,
}: {
  nodes: NetworkNode[];
  links: NetworkLink[];
}) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const [hovered, setHovered] = useState<NetworkNode | null>(null);

  useEffect(() => {
    const svgEl = svgRef.current;
    if (!svgEl || nodes.length === 0) return;

    const width = 680;
    const height = 380;

    const svg = d3.select(svgEl);
    svg.selectAll("*").remove();

    const simNodes: SimNode[] = nodes.map((n) => ({ ...n }));
    const simLinks: SimLink[] = links.map((l) => ({
      source: l.source,
      target: l.target,
      weight: l.weight,
    }));

    const simulation = d3
      .forceSimulation<SimNode>(simNodes)
      .force(
        "link",
        d3
          .forceLink<SimNode, SimLink>(simLinks)
          .id((d) => d.id)
          .distance(76)
      )
      .force("charge", d3.forceManyBody().strength(-270))
      .force("center", d3.forceCenter(width / 2, height / 2))
      .force(
        "collide",
        d3.forceCollide<SimNode>().radius((d) => 34 + Math.min(Math.sqrt(d.weight), 14))
      );

    const linkSelection = svg
      .append("g")
      .attr("stroke", "#cbd5e1")
      .attr("stroke-opacity", 0.75)
      .selectAll("line")
      .data(simLinks)
      .join("line")
      .attr("stroke-width", (d) => Math.min(1 + Math.sqrt(d.weight) * 0.9, 5));

    const nodeGroup = svg
      .append("g")
      .selectAll("g")
      .data(simNodes)
      .join("g")
      .style("cursor", "grab")
      .on("mouseenter", (_, d) => setHovered(d))
      .on("mouseleave", () => setHovered(null))
      .call(
        d3
          .drag<SVGGElement, SimNode>()
          .on("start", (event, d) => {
            if (!event.active) simulation.alphaTarget(0.3).restart();
            d.fx = d.x;
            d.fy = d.y;
          })
          .on("drag", (event, d) => {
            d.fx = event.x;
            d.fy = event.y;
          })
          .on("end", (event, d) => {
            if (!event.active) simulation.alphaTarget(0);
            d.fx = null;
            d.fy = null;
          }) as unknown as (selection: d3.Selection<d3.BaseType | SVGGElement, SimNode, SVGGElement, unknown>) => void
      );

    nodeGroup
      .append("circle")
      .attr("r", (d) => 7 + Math.min(Math.sqrt(d.weight) * 1.1, 13))
      .attr("fill", (d) => (d.role === "maintainer" ? "#0d6efd" : "#0f766e"))
      .attr("stroke", "#ffffff")
      .attr("stroke-width", 2);

    nodeGroup
      .append("text")
      .text((d) => `@${d.id}`)
      .attr("x", 12)
      .attr("y", 4)
      .attr("font-size", "10.5px")
      .attr("font-family", "JetBrains Mono, monospace")
      .attr("fill", "#334155");

    simulation.on("tick", () => {
      linkSelection
        .attr("x1", (d) => (d.source as SimNode).x ?? width / 2)
        .attr("y1", (d) => (d.source as SimNode).y ?? height / 2)
        .attr("x2", (d) => (d.target as SimNode).x ?? width / 2)
        .attr("y2", (d) => (d.target as SimNode).y ?? height / 2);

      nodeGroup.attr("transform", (d) => {
        const x = Math.max(32, Math.min(width - 110, d.x ?? width / 2));
        const y = Math.max(32, Math.min(height - 32, d.y ?? height / 2));
        d.x = x;
        d.y = y;
        return `translate(${x},${y})`;
      });
    });

    return () => {
      simulation.stop();
    };
  }, [nodes, links]);

  if (nodes.length === 0) {
    return (
      <div className="flex h-80 items-center justify-center border border-dashed border-slate-200 text-sm text-slate-400">
        No PR review edges observed in this sync window.
      </div>
    );
  }

  return (
    <div className="relative rounded-lg border border-[var(--border-hairline)] bg-slate-50/50">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-hairline)] bg-white px-4 py-2.5 text-xs">
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-1.5 text-slate-700">
            <span className="h-2.5 w-2.5 rounded-full bg-[#0d6efd]" />
            Maintainer
          </span>
          <span className="inline-flex items-center gap-1.5 text-slate-700">
            <span className="h-2.5 w-2.5 rounded-full bg-[#0f766e]" />
            External Contributor
          </span>
        </div>
        <span className="text-slate-500">
          {hovered
            ? `@${hovered.id} · ${hovered.reviews_given} reviews · ${hovered.prs_merged} PRs merged`
            : "Drag nodes to inspect PR review relationships"}
        </span>
      </div>
      <svg
        ref={svgRef}
        viewBox="0 0 680 380"
        className="h-[380px] w-full select-none"
        role="img"
        aria-label="Pull request author and reviewer collaboration network"
      />
    </div>
  );
}

export function WeeklyContributionHeatmap({ heatmap }: { heatmap: HeatmapPoint[] }) {
  if (heatmap.length === 0) {
    return null;
  }

  const maxVal = Math.max(...heatmap.map((h) => h.intensity), 1);

  const cellColor = (val: number) => {
    if (val === 0) return "bg-slate-100";
    const ratio = val / maxVal;
    if (ratio < 0.25) return "bg-sky-200";
    if (ratio < 0.5) return "bg-sky-400";
    if (ratio < 0.75) return "bg-blue-600";
    return "bg-blue-800";
  };

  return (
    <div>
      <div className="grid grid-cols-13 gap-1.5 sm:grid-cols-26">
        {heatmap.slice(-52).map((pt) => (
          <div
            key={pt.week_start}
            title={`Week of ${pt.week_start}: ${pt.commits} commits, ${pt.prs_merged} PRs merged`}
            className={`h-4 rounded-[3px] border border-black/5 ${cellColor(pt.intensity)}`}
          />
        ))}
      </div>
      <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
        <span>52 weeks ago</span>
        <div className="flex items-center gap-1">
          <span>Less</span>
          <span className="h-2.5 w-2.5 rounded-[2px] bg-slate-100" />
          <span className="h-2.5 w-2.5 rounded-[2px] bg-sky-200" />
          <span className="h-2.5 w-2.5 rounded-[2px] bg-sky-400" />
          <span className="h-2.5 w-2.5 rounded-[2px] bg-blue-600" />
          <span className="h-2.5 w-2.5 rounded-[2px] bg-blue-800" />
          <span>More</span>
        </div>
        <span>Current week</span>
      </div>
    </div>
  );
}
