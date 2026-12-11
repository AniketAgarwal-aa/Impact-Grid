import { useMemo, useState } from "react";
import {
  ZoomIn,
  ZoomOut,
  RotateCcw,
  Search,
  Table2,
  GitBranch,
  AlertTriangle,
  Info,
} from "lucide-react";

export interface GraphNodeItem {
  id: string;
  label?: string;
  kind?: string;
}

export interface GraphEdgeItem {
  from: string;
  to: string;
  relation?: string;
  provenance?: string;
  weight?: number;
}

interface InteractiveDependencyGraphProps {
  nodes: GraphNodeItem[];
  edges: GraphEdgeItem[];
  cycles?: string[][];
  bottlenecks?: Array<{ node: string; score: number }>;
  highlightedNodes?: string[];
}

export function InteractiveDependencyGraph({
  nodes,
  edges,
  cycles = [],
  bottlenecks = [],
  highlightedNodes = [],
}: InteractiveDependencyGraphProps) {
  const [viewMode, setViewMode] = useState<"graph" | "table">("graph");
  const [search, setSearch] = useState("");
  const [kindFilter, setKindFilter] = useState<"all" | "requirement" | "module">("all");
  const [provFilter, setProvFilter] = useState<"all" | "confirmed" | "inferred">("all");
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  const [dragging, setDragging] = useState<{ x: number; y: number } | null>(null);

  const cycleNodeSet = useMemo(() => {
    const s = new Set<string>();
    cycles.forEach((c) => c.forEach((n) => s.add(n)));
    return s;
  }, [cycles]);

  const bottleneckMap = useMemo(() => {
    const m = new Map<string, number>();
    bottlenecks.forEach((b) => m.set(b.node, b.score));
    return m;
  }, [bottlenecks]);

  const highlightSet = useMemo(() => new Set(highlightedNodes), [highlightedNodes]);

  const filteredNodes = useMemo(() => {
    const q = search.trim().toLowerCase();
    return nodes.filter((n) => {
      const kind = n.kind || (n.id.startsWith("req:") ? "requirement" : "module");
      if (kindFilter !== "all" && kind !== kindFilter) return false;
      if (q && !(n.label || n.id).toLowerCase().includes(q) && !n.id.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [nodes, search, kindFilter]);

  const visibleNodeIds = useMemo(() => new Set(filteredNodes.map((n) => n.id)), [filteredNodes]);

  const filteredEdges = useMemo(() => {
    return edges.filter((e) => {
      if (!visibleNodeIds.has(e.from) || !visibleNodeIds.has(e.to)) return false;
      const isExplicit = (e.provenance || "explicit") === "explicit";
      if (provFilter === "confirmed" && !isExplicit) return false;
      if (provFilter === "inferred" && isExplicit) return false;
      return true;
    });
  }, [edges, visibleNodeIds, provFilter]);

  // Deterministic two-column / grid layout so nodes never overlap
  const layout = useMemo(() => {
    const reqNodes = filteredNodes.filter((n) => (n.kind || (n.id.startsWith("req:") ? "requirement" : "module")) === "requirement");
    const modNodes = filteredNodes.filter((n) => (n.kind || (n.id.startsWith("req:") ? "requirement" : "module")) !== "requirement");

    const pos = new Map<string, { x: number; y: number }>();
    const rowGap = 72;
    const placeColumn = (list: GraphNodeItem[], xBase: number, cols: number) => {
      list.forEach((n, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        pos.set(n.id, { x: xBase + col * 190, y: 60 + row * rowGap });
      });
    };

    if (reqNodes.length > 0 && modNodes.length > 0) {
      placeColumn(reqNodes, 90, 2);
      placeColumn(modNodes, 500, 2);
    } else {
      placeColumn(filteredNodes, 110, 3);
    }

    const maxY = Math.max(320, ...Array.from(pos.values()).map((p) => p.y + 80));
    const maxX = Math.max(760, ...Array.from(pos.values()).map((p) => p.x + 160));
    return { pos, width: maxX, height: maxY };
  }, [filteredNodes]);

  const selectedNode = filteredNodes.find((n) => n.id === selectedNodeId) || null;
  const selectedIncoming = filteredEdges.filter((e) => e.to === selectedNodeId);
  const selectedOutgoing = filteredEdges.filter((e) => e.from === selectedNodeId);

  if (nodes.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-border p-6 text-center text-xs text-muted-foreground">
        No graph nodes available yet. Add requirements or link dependencies to inspect propagation paths.
      </div>
    );
  }

  return (
    <div className="space-y-3">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="h-3.5 w-3.5 text-muted-foreground absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search nodes..."
              aria-label="Search dependency graph nodes"
              className="rounded-lg border border-border bg-background pl-8 pr-3 py-1.5 text-xs w-44 focus:outline-none focus:ring-2 focus:ring-primary/40"
            />
          </div>
          <select
            value={kindFilter}
            onChange={(e) => setKindFilter(e.target.value as "all" | "requirement" | "module")}
            aria-label="Filter by node kind"
            className="rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs"
          >
            <option value="all">All Entities ({nodes.length})</option>
            <option value="requirement">Requirements</option>
            <option value="module">Modules</option>
          </select>
          <select
            value={provFilter}
            onChange={(e) => setProvFilter(e.target.value as "all" | "confirmed" | "inferred")}
            aria-label="Filter by edge provenance"
            className="rounded-lg border border-border bg-background px-2.5 py-1.5 text-xs"
          >
            <option value="all">All Edges ({edges.length})</option>
            <option value="confirmed">Confirmed Only</option>
            <option value="inferred">Inferred / Fallback</option>
          </select>
        </div>

        <div className="flex items-center gap-1.5">
          {viewMode === "graph" && (
            <>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.min(2, Number((z + 0.15).toFixed(2))))}
                aria-label="Zoom in graph"
                className="rounded-lg border border-border p-1.5 hover:bg-accent"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => setZoom((z) => Math.max(0.5, Number((z - 0.15).toFixed(2))))}
                aria-label="Zoom out graph"
                className="rounded-lg border border-border p-1.5 hover:bg-accent"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => {
                  setZoom(1);
                  setPan({ x: 0, y: 0 });
                }}
                aria-label="Reset graph view"
                className="rounded-lg border border-border p-1.5 hover:bg-accent"
              >
                <RotateCcw className="h-3.5 w-3.5" />
              </button>
            </>
          )}
          <button
            type="button"
            onClick={() => setViewMode((m) => (m === "graph" ? "table" : "graph"))}
            className="flex items-center gap-1.5 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium hover:bg-accent"
          >
            {viewMode === "graph" ? (
              <>
                <Table2 className="h-3.5 w-3.5" /> Accessible Table
              </>
            ) : (
              <>
                <GitBranch className="h-3.5 w-3.5" /> Interactive Graph
              </>
            )}
          </button>
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center gap-4 text-[11px] text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-primary inline-block" /> Requirement
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-emerald-500 inline-block" /> Module
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-amber-500 inline-block" /> SCC Cycle Member
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-full bg-rose-500 inline-block" /> Bottleneck / Blast Target
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-5 border-t-2 border-slate-400 inline-block" /> Confirmed
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="w-5 border-t-2 border-dashed border-slate-400 inline-block" /> Inferred
        </span>
      </div>

      {viewMode === "graph" ? (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
          <div
            className="lg:col-span-2 rounded-xl border border-border bg-muted/20 overflow-hidden relative select-none cursor-grab active:cursor-grabbing"
            style={{ height: 340 }}
            onMouseDown={(e) => setDragging({ x: e.clientX - pan.x, y: e.clientY - pan.y })}
            onMouseMove={(e) => {
              if (dragging) setPan({ x: e.clientX - dragging.x, y: e.clientY - dragging.y });
            }}
            onMouseUp={() => setDragging(null)}
            onMouseLeave={() => setDragging(null)}
          >
            <svg
              width="100%"
              height="100%"
              viewBox={`0 0 ${layout.width} ${layout.height}`}
              role="img"
              aria-label="Interactive dependency propagation graph"
            >
              <defs>
                <marker
                  id="ig-arrow"
                  viewBox="0 0 10 10"
                  refX="8"
                  refY="5"
                  markerWidth="6"
                  markerHeight="6"
                  orient="auto-start-reverse"
                >
                  <path d="M 0 1 L 10 5 L 0 9 z" fill="currentColor" className="text-muted-foreground" />
                </marker>
              </defs>
              <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                {filteredEdges.map((e, i) => {
                  const p1 = layout.pos.get(e.from);
                  const p2 = layout.pos.get(e.to);
                  if (!p1 || !p2) return null;
                  const isSelectedEdge = selectedNodeId === e.from || selectedNodeId === e.to;
                  const isInferred = (e.provenance || "explicit") !== "explicit";
                  return (
                    <line
                      key={`${e.from}-${e.to}-${i}`}
                      x1={p1.x}
                      y1={p1.y}
                      x2={p2.x}
                      y2={p2.y}
                      stroke={isSelectedEdge ? "#6366f1" : "#94a3b8"}
                      strokeWidth={isSelectedEdge ? 2.4 : 1.4}
                      strokeDasharray={isInferred ? "5 4" : undefined}
                      opacity={selectedNodeId && !isSelectedEdge ? 0.25 : 0.85}
                      markerEnd="url(#ig-arrow)"
                    />
                  );
                })}

                {filteredNodes.map((n) => {
                  const p = layout.pos.get(n.id);
                  if (!p) return null;
                  const isReq = (n.kind || (n.id.startsWith("req:") ? "requirement" : "module")) === "requirement";
                  const inCycle = cycleNodeSet.has(n.id);
                  const isBottleneck = bottleneckMap.has(n.id) || highlightSet.has(n.id);
                  const isSelected = selectedNodeId === n.id;

                  const fill = isBottleneck
                    ? "#f43f5e"
                    : inCycle
                      ? "#f59e0b"
                      : isReq
                        ? "#6366f1"
                        : "#10b981";
                  const label = (n.label || n.id).slice(0, 20);

                  return (
                    <g
                      key={n.id}
                      transform={`translate(${p.x}, ${p.y})`}
                      onClick={(ev) => {
                        ev.stopPropagation();
                        setSelectedNodeId(isSelected ? null : n.id);
                      }}
                      className="cursor-pointer"
                    >
                      <rect
                        x={-72}
                        y={-18}
                        width={144}
                        height={36}
                        rx={10}
                        fill="var(--card, #ffffff)"
                        stroke={isSelected ? "#4f46e5" : fill}
                        strokeWidth={isSelected ? 2.8 : 1.6}
                      />
                      <circle cx={-54} cy={0} r={5} fill={fill} />
                      <text
                        x={-42}
                        y={4}
                        fontSize={11}
                        fontWeight={isSelected ? 700 : 500}
                        fill="currentColor"
                      >
                        {label}
                      </text>
                    </g>
                  );
                })}
              </g>
            </svg>
          </div>

          {/* Node Inspector */}
          <div className="rounded-xl border border-border p-4 bg-background/60 flex flex-col justify-between text-xs space-y-3">
            {selectedNode ? (
              <div className="space-y-3">
                <div>
                  <div className="text-[11px] uppercase tracking-wider text-muted-foreground">
                    Selected Node
                  </div>
                  <div className="font-semibold text-sm mt-0.5 break-all">
                    {selectedNode.label || selectedNode.id}
                  </div>
                  <div className="text-muted-foreground font-mono text-[11px] mt-0.5">
                    ID: {selectedNode.id}
                  </div>
                </div>

                {cycleNodeSet.has(selectedNode.id) && (
                  <div className="flex items-center gap-1.5 text-amber-600 dark:text-amber-400 bg-amber-500/10 rounded-lg p-2">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                    <span>Part of an SCC dependency cycle</span>
                  </div>
                )}

                {bottleneckMap.has(selectedNode.id) && (
                  <div className="flex items-center gap-1.5 text-rose-600 dark:text-rose-400 bg-rose-500/10 rounded-lg p-2">
                    <Info className="h-3.5 w-3.5 shrink-0" />
                    <span>Bottleneck centrality: {bottleneckMap.get(selectedNode.id)?.toFixed(3)}</span>
                  </div>
                )}

                <div>
                  <div className="font-semibold mb-1">Depends On ({selectedOutgoing.length})</div>
                  {selectedOutgoing.length === 0 ? (
                    <p className="text-muted-foreground">None</p>
                  ) : (
                    <ul className="space-y-1 max-h-24 overflow-y-auto">
                      {selectedOutgoing.map((e, i) => (
                        <li key={i} className="font-mono text-[11px] truncate">
                          → {e.to} ({e.relation || "depends_on"})
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <div className="font-semibold mb-1">Impacted By ({selectedIncoming.length})</div>
                  {selectedIncoming.length === 0 ? (
                    <p className="text-muted-foreground">None</p>
                  ) : (
                    <ul className="space-y-1 max-h-24 overflow-y-auto">
                      {selectedIncoming.map((e, i) => (
                        <li key={i} className="font-mono text-[11px] truncate">
                          ← {e.from} ({e.provenance || "explicit"})
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
            ) : (
              <div className="text-muted-foreground space-y-2">
                <p className="font-medium text-foreground">Graph Inspector</p>
                <p>Click any node in the graph to inspect its incoming impact paths, outgoing dependencies, cycle membership, and bottleneck score.</p>
                <p>Drag to pan, or use the zoom controls above.</p>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="rounded-xl border border-border overflow-x-auto max-h-72">
          <table className="w-full text-xs">
            <thead className="bg-muted/50 text-left">
              <tr>
                <th className="px-3 py-2 font-semibold">Source</th>
                <th className="px-3 py-2 font-semibold">Target</th>
                <th className="px-3 py-2 font-semibold">Relation</th>
                <th className="px-3 py-2 font-semibold">Provenance</th>
                <th className="px-3 py-2 font-semibold">Weight</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border/60">
              {filteredEdges.map((e, idx) => (
                <tr key={`${e.from}-${e.to}-${idx}`} className="hover:bg-accent/30">
                  <td className="px-3 py-2 font-mono">{e.from}</td>
                  <td className="px-3 py-2 font-mono">{e.to}</td>
                  <td className="px-3 py-2 capitalize">{e.relation || "depends_on"}</td>
                  <td className="px-3 py-2 capitalize">{e.provenance || "explicit"}</td>
                  <td className="px-3 py-2">{e.weight ?? 1.0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
