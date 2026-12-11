import { useCallback, useEffect, useState } from "react";
import { api } from "@/services/api";
import { toast } from "@/components/common/Toast";
import { useCurrencyStore } from "@/stores/currencyStore";
import { InteractiveDependencyGraph } from "./InteractiveDependencyGraph";
import {
  GitBranch,
  Code2,
  ClipboardCheck,
  RefreshCw,
  Plus,
  CheckCircle2,
  AlertTriangle,
  History,
  MessageSquare,
} from "lucide-react";

interface RequirementRef {
  id: number;
  title: string;
}

interface ChangeRequestRef {
  id: number;
  description: string;
  status: string;
}

interface GraphNode {
  id: string;
  label?: string;
  kind?: string;
}

interface GraphEdge {
  from: string;
  to: string;
  relation?: string;
  provenance?: string;
  weight?: number;
}

interface GraphResponse {
  nodes: GraphNode[];
  edges: GraphEdge[];
  provenance: Record<string, number> | string;
  propagation: {
    has_cycles?: boolean;
    cycles?: string[][];
    bottlenecks?: Array<{ node: string; score: number }>;
    propagation_multiplier?: number;
    combined_blast_radius?: number;
    affected_nodes_count?: number;
    requirement_graph?: {
      has_cycles?: boolean;
    };
  };
}

interface RankedTestItem {
  test_file: string;
  score: number;
  evidence_type: string;
  matched_modules?: string[];
}

interface RepoSnapshot {
  summary: {
    files_scanned: number;
    test_files_count: number;
    api_endpoints_count: number;
    modules_detected: string[];
    average_cyclomatic_complexity: number;
    ranked_tests?: RankedTestItem[];
  };
  dependency_edges: Array<{ from: string; to: string }>;
  git_churn: Record<string, number>;
  created_at?: string | null;
}

interface OutcomeItem {
  id: number;
  change_request_id: number;
  actual_effort_hours: number;
  actual_duration_days: number;
  actual_cost: number;
  currency: string;
  rework_hours: number;
  defects_count: number;
  delay_days: number;
  is_verified: boolean;
  estimated_cost_increase: number | null;
  estimated_duration_days: number | null;
  deviation_reason: string | null;
}

interface OutcomeSummary {
  total_outcomes: number;
  verified_outcomes: number;
  cost_mae: number | null;
  duration_mae_days: number | null;
  mean_actual_to_estimated_cost_ratio: number | null;
  estimation_bias: string | null;
}

interface CalibrationResponse {
  calibration_available: boolean;
  verified_sample_count: number;
  minimum_required?: number;
  recommended_effort_multiplier?: number;
  recommended_multiplier?: number;
  median_cost_ratio?: number;
  note: string;
}

export function ProjectEngineeringInsights({
  projectId,
  projectCurrency,
  requirements,
  changeRequests,
  canManage,
  onUpdated,
}: {
  projectId: number;
  projectCurrency: string;
  requirements: RequirementRef[];
  changeRequests: ChangeRequestRef[];
  canManage: boolean;
  onUpdated: () => void;
}) {
  const { format, convert } = useCurrencyStore();
  const [tab, setTab] = useState<"graph" | "repo" | "outcomes" | "twin" | "assistant">("graph");
  const [twinSnapshots, setTwinSnapshots] = useState<Array<Record<string, unknown>>>([]);
  const [reqAudit, setReqAudit] = useState<{ average_quality_score: number; requirements: Array<Record<string, unknown>> } | null>(null);
  const [snapLabel, setSnapLabel] = useState("");
  const [assistantQ, setAssistantQ] = useState("Which modules may be affected if authentication is redesigned?");
  const [assistantAns, setAssistantAns] = useState<Record<string, unknown> | null>(null);
  const [asking, setAsking] = useState(false);
  const [graphData, setGraphData] = useState<GraphResponse | null>(null);
  const [snapshot, setSnapshot] = useState<RepoSnapshot | null>(null);
  const [outcomes, setOutcomes] = useState<OutcomeItem[]>([]);
  const [summary, setSummary] = useState<OutcomeSummary | null>(null);
  const [calibration, setCalibration] = useState<CalibrationResponse | null>(null);
  const [scanningRepo, setScanningRepo] = useState(false);
  const [ghRepoInput, setGhRepoInput] = useState("");
  const [ghConn, setGhConn] = useState<Record<string, unknown> | null>(null);
  const [ghPulls, setGhPulls] = useState<Array<Record<string, unknown>>>([]);
  const [selectedPr, setSelectedPr] = useState("");
  const [prReport, setPrReport] = useState<Record<string, unknown> | null>(null);
  const [analyzingPr, setAnalyzingPr] = useState(false);

  const [depForm, setDepForm] = useState({
    source_id: requirements[0]?.id ? String(requirements[0].id) : "",
    target_id: requirements[1]?.id ? String(requirements[1].id) : "",
    dependency_type: "depends_on",
  });

  const [outcomeForm, setOutcomeForm] = useState({
    change_request_id: changeRequests[0]?.id ? String(changeRequests[0].id) : "",
    actual_effort_hours: 16,
    actual_duration_days: 3,
    actual_cost: 25000,
    rework_hours: 2,
    defects_count: 0,
    delay_days: 0,
    deviation_reason: "",
  });

  const loadAll = useCallback(async () => {
    const [g, r, o, c] = await Promise.all([
      api.getProjectGraph(projectId).catch(() => null),
      api.getRepositorySnapshot(projectId).catch(() => null),
      api.getOutcomes(projectId).catch(() => null),
      api.getCalibration(projectId).catch(() => null),
    ]);
    if (g) setGraphData(g as unknown as GraphResponse);
    if (r && (r as { snapshot?: RepoSnapshot | null }).snapshot) {
      setSnapshot((r as { snapshot: RepoSnapshot }).snapshot);
    }
    if (o) {
      const typed = o as unknown as {
        outcomes?: OutcomeItem[];
        accuracy_summary?: OutcomeSummary | null;
      };
      setOutcomes(typed.outcomes || []);
      setSummary(typed.accuracy_summary || null);
    }
    if (c) setCalibration(c as unknown as CalibrationResponse);
    api.listProjectSnapshots(projectId).then((s) => setTwinSnapshots(s || [])).catch(() => {});
    api.auditProjectRequirements(projectId).then((a) => setReqAudit(a as unknown as { average_quality_score: number; requirements: Array<Record<string, unknown>> })).catch(() => {});
    api.getGithubConnection(projectId).then((res) => {
      setGhConn(res);
      if (res && typeof res.repo_full_name === "string") {
        setGhRepoInput(res.repo_full_name);
      }
    }).catch(() => {});
  }, [projectId]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleAddDep = async (e: React.FormEvent) => {
    e.preventDefault();
    const src = Number(depForm.source_id);
    const tgt = Number(depForm.target_id);
    if (!src || !tgt || src === tgt) {
      toast.error("Select two distinct requirements");
      return;
    }
    try {
      await api.addRequirementDependency(src, {
        depends_on_id: tgt,
        dependency_type: depForm.dependency_type,
      });
      toast.success("Dependency added");
      loadAll();
      onUpdated();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Failed to add dependency");
    }
  };

  const handleScanRepo = async () => {
    setScanningRepo(true);
    try {
      await api.analyzeRepository({ project_id: projectId });
      toast.success("Workspace repository snapshot updated");
      await loadAll();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Repository scan failed");
    } finally {
      setScanningRepo(false);
    }
  };

  const handleRecordOutcome = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!outcomeForm.change_request_id) {
      toast.error("Select a change request first");
      return;
    }
    try {
      await api.recordOutcome({
        ...outcomeForm,
        change_request_id: Number(outcomeForm.change_request_id),
        currency: projectCurrency || "INR",
      });
      toast.success("Actual outcome recorded");
      await loadAll();
      onUpdated();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Failed to record outcome");
    }
  };

  const handleVerifyOutcome = async (outcomeId: number) => {
    try {
      await api.verifyOutcome(outcomeId);
      toast.success("Outcome verified for calibration");
      await loadAll();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Verification failed");
    }
  };

  return (
    <div className="rounded-2xl border border-border bg-card overflow-hidden shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-3 px-6 py-4 border-b border-border bg-accent/10">
        <div>
          <h2 className="font-semibold text-base">Engineering Intelligence & Outcomes</h2>
          <p className="text-xs text-muted-foreground">
            Dependency graph propagation, repository structural telemetry, and empirical outcome calibration.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setTab("graph")}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors ${
              tab === "graph"
                ? "bg-primary text-primary-foreground"
                : "border border-border hover:bg-accent"
            }`}
          >
            <GitBranch className="h-3.5 w-3.5" /> Dependency Graph
          </button>
          <button
            type="button"
            onClick={() => setTab("repo")}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors ${
              tab === "repo"
                ? "bg-primary text-primary-foreground"
                : "border border-border hover:bg-accent"
            }`}
          >
            <Code2 className="h-3.5 w-3.5" /> Repo Intelligence
          </button>
          <button
            type="button"
            onClick={() => setTab("outcomes")}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors ${
              tab === "outcomes"
                ? "bg-primary text-primary-foreground"
                : "border border-border hover:bg-accent"
            }`}
          >
            <ClipboardCheck className="h-3.5 w-3.5" /> Actual Outcomes ({outcomes.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("twin")}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors ${
              tab === "twin"
                ? "bg-primary text-primary-foreground"
                : "border border-border hover:bg-accent"
            }`}
          >
            <History className="h-3.5 w-3.5" /> Digital Twin ({twinSnapshots.length})
          </button>
          <button
            type="button"
            onClick={() => setTab("assistant")}
            className={`flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs font-semibold transition-colors ${
              tab === "assistant"
                ? "bg-primary text-primary-foreground"
                : "border border-border hover:bg-accent"
            }`}
          >
            <MessageSquare className="h-3.5 w-3.5" /> Evidence Assistant
          </button>
        </div>
      </div>

      <div className="p-6">
        {tab === "graph" && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Graph Nodes</div>
                <div className="text-xl font-bold mt-0.5">{graphData?.nodes?.length ?? 0}</div>
              </div>
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Dependency Edges</div>
                <div className="text-xl font-bold mt-0.5">{graphData?.edges?.length ?? 0}</div>
              </div>
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Propagation / Blast</div>
                <div className="text-xl font-bold mt-0.5">
                  {graphData?.propagation?.combined_blast_radius ?? graphData?.propagation?.propagation_multiplier ?? 1}
                </div>
              </div>
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Graph Provenance</div>
                <div className="text-xs font-semibold mt-1 capitalize">
                  {typeof graphData?.provenance === "string"
                    ? graphData.provenance.replace(/_/g, " ")
                    : graphData?.provenance
                      ? Object.entries(graphData.provenance)
                          .map(([k, v]) => `${k}: ${v}`)
                          .join(" · ")
                      : "not computed"}
                </div>
              </div>
            </div>

            {(graphData?.propagation?.has_cycles || graphData?.propagation?.requirement_graph?.has_cycles) && (
              <div className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-600 dark:text-amber-400">
                <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5" />
                <span>
                  Cyclic requirement dependencies detected and condensed into SCC clusters so ripple propagation remains bounded.
                </span>
              </div>
            )}

            {graphData ? (
              <InteractiveDependencyGraph
                nodes={graphData.nodes || []}
                edges={graphData.edges || []}
                cycles={graphData.propagation?.cycles || []}
                bottlenecks={graphData.propagation?.bottlenecks || []}
              />
            ) : (
              <p className="text-xs text-muted-foreground">
                Loading dependency graph...
              </p>
            )}

            {canManage && requirements.length >= 2 && (
              <form onSubmit={handleAddDep} className="grid grid-cols-1 sm:grid-cols-4 gap-2 pt-2 border-t border-border">
                <select
                  value={depForm.source_id}
                  onChange={(e) => setDepForm({ ...depForm, source_id: e.target.value })}
                  className="rounded-xl border border-border bg-background px-3 py-2 text-xs"
                >
                  <option value="">Source Requirement</option>
                  {requirements.map((r) => (
                    <option key={r.id} value={r.id}>
                      #{r.id} {r.title}
                    </option>
                  ))}
                </select>
                <select
                  value={depForm.target_id}
                  onChange={(e) => setDepForm({ ...depForm, target_id: e.target.value })}
                  className="rounded-xl border border-border bg-background px-3 py-2 text-xs"
                >
                  <option value="">Depends On</option>
                  {requirements.map((r) => (
                    <option key={r.id} value={r.id}>
                      #{r.id} {r.title}
                    </option>
                  ))}
                </select>
                <select
                  value={depForm.dependency_type}
                  onChange={(e) => setDepForm({ ...depForm, dependency_type: e.target.value })}
                  className="rounded-xl border border-border bg-background px-3 py-2 text-xs"
                >
                  <option value="depends_on">Depends On</option>
                  <option value="blocks">Blocks</option>
                  <option value="relates_to">Relates To</option>
                </select>
                <button
                  type="submit"
                  className="flex items-center justify-center gap-1 rounded-xl bg-primary px-3 py-2 text-xs font-semibold text-primary-foreground hover:bg-primary/90"
                >
                  <Plus className="h-3.5 w-3.5" /> Link Dependency
                </button>
              </form>
            )}
          </div>
        )}

        {tab === "repo" && (
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-4">
              <p className="text-xs text-muted-foreground">
                Inspect Python AST imports, TypeScript references, cyclomatic complexity, and git churn.
              </p>
              {canManage && (
                <button
                  type="button"
                  onClick={handleScanRepo}
                  disabled={scanningRepo}
                  className="flex items-center gap-1.5 rounded-xl bg-primary px-3.5 py-2 text-xs font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${scanningRepo ? "animate-spin" : ""}`} />
                  {scanningRepo ? "Scanning..." : "Scan Workspace Repo"}
                </button>
              )}
            </div>

            {snapshot ? (
              <>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="rounded-xl border border-border p-3">
                    <div className="text-xs text-muted-foreground">Files Scanned</div>
                    <div className="text-xl font-bold mt-0.5">{snapshot.summary.files_scanned}</div>
                  </div>
                  <div className="rounded-xl border border-border p-3">
                    <div className="text-xs text-muted-foreground">Test Files</div>
                    <div className="text-xl font-bold mt-0.5">{snapshot.summary.test_files_count}</div>
                  </div>
                  <div className="rounded-xl border border-border p-3">
                    <div className="text-xs text-muted-foreground">API Endpoints</div>
                    <div className="text-xl font-bold mt-0.5">{snapshot.summary.api_endpoints_count}</div>
                  </div>
                  <div className="rounded-xl border border-border p-3">
                    <div className="text-xs text-muted-foreground">Avg Complexity</div>
                    <div className="text-xl font-bold mt-0.5">
                      {snapshot.summary.average_cyclomatic_complexity}
                    </div>
                  </div>
                </div>
                {snapshot.summary.modules_detected?.length > 0 && (
                  <div className="flex flex-wrap gap-1.5">
                    {snapshot.summary.modules_detected.slice(0, 12).map((mod) => (
                      <span
                        key={mod}
                        className="rounded-lg border border-border bg-accent/30 px-2.5 py-1 text-[11px] font-medium"
                      >
                        {mod}
                      </span>
                    ))}
                  </div>
                )}
                {Array.isArray(snapshot.summary.ranked_tests) && snapshot.summary.ranked_tests.length > 0 && (
                  <div className="rounded-xl border border-border p-3 space-y-2 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">
                        Ranked Test Recommendations ({snapshot.summary.ranked_tests.length})
                      </span>
                      <span className="text-[11px] text-muted-foreground">
                        Prioritized execution order (static/heuristic — not runtime failure proof)
                      </span>
                    </div>
                    <div className="space-y-1 max-h-44 overflow-y-auto">
                      {snapshot.summary.ranked_tests.slice(0, 10).map((rt) => (
                        <div key={rt.test_file} className="flex items-center justify-between gap-2 rounded-lg bg-accent/20 px-2.5 py-1.5">
                          <span className="font-mono text-[11px] truncate">{rt.test_file}</span>
                          <span className="shrink-0 rounded-full border border-border px-2 py-0.5 text-[10px]">
                            {rt.evidence_type} ({rt.score})
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            ) : (
              <div className="rounded-xl border border-dashed border-border p-6 text-center text-xs text-muted-foreground">
                No repository snapshot stored yet.
              </div>
            )}

            <div className="rounded-xl border border-border p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h4 className="text-xs font-semibold">GitHub Repository & Pull Request Intelligence</h4>
                  <p className="text-[11px] text-muted-foreground">
                    Register an authorized GitHub repository (`owner/repo`) to inspect PRs and impacted components.
                  </p>
                </div>
                {ghConn?.connected && (
                  <span className="rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 px-2.5 py-0.5 text-[11px] font-medium">
                    Connected: {String(ghConn.repo_full_name)}
                  </span>
                )}
              </div>

              {canManage && (
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    type="text"
                    value={ghRepoInput}
                    onChange={(e) => setGhRepoInput(e.target.value)}
                    placeholder="owner/repo (e.g. AniketAgarwal-aa/Impact-Grid)"
                    aria-label="GitHub repository owner/repo"
                    className="flex-1 min-w-[220px] rounded-xl border border-border bg-background px-3 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    onClick={async () => {
                      if (!ghRepoInput.trim()) return;
                      try {
                        const res = await api.registerGithubRepo({ project_id: projectId, repo_full_name: ghRepoInput.trim() });
                        setGhConn({ connected: true, ...res });
                        toast.success("GitHub repository registered");
                      } catch (err: unknown) {
                        toast.error((err as Error).message || "Failed to register GitHub repo");
                      }
                    }}
                    className="rounded-xl border border-border px-3 py-1.5 text-xs font-medium hover:bg-accent"
                  >
                    Register Repo
                  </button>
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        const res = await api.getGithubPulls(projectId);
                        const list = Array.isArray(res.pulls) ? (res.pulls as Array<Record<string, unknown>>) : [];
                        setGhPulls(list);
                        if (list[0]?.number) setSelectedPr(String(list[0].number));
                        toast.success(`Loaded ${list.length} open PR(s)`);
                      } catch (err: unknown) {
                        toast.error((err as Error).message || "Failed to load GitHub PRs");
                      }
                    }}
                    className="rounded-xl border border-border px-3 py-1.5 text-xs font-medium hover:bg-accent"
                  >
                    Load Open PRs
                  </button>
                </div>
              )}

              {ghPulls.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    value={selectedPr}
                    onChange={(e) => setSelectedPr(e.target.value)}
                    aria-label="Select GitHub Pull Request"
                    className="flex-1 min-w-[220px] rounded-xl border border-border bg-background px-3 py-1.5 text-xs"
                  >
                    {ghPulls.map((pr) => (
                      <option key={String(pr.number)} value={String(pr.number)}>
                        #{String(pr.number)} — {String(pr.title)} ({String(pr.base_ref)} ← {String(pr.head_ref)})
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={analyzingPr || !selectedPr}
                    onClick={async () => {
                      setAnalyzingPr(true);
                      try {
                        const rep = await api.analyzeGithubPr(projectId, Number(selectedPr));
                        setPrReport(rep);
                        toast.success("PR impact report generated");
                      } catch (err: unknown) {
                        toast.error((err as Error).message || "Failed to analyze PR");
                      } finally {
                        setAnalyzingPr(false);
                      }
                    }}
                    className="rounded-xl bg-primary px-3.5 py-1.5 text-xs font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
                  >
                    {analyzingPr ? "Analyzing..." : "Analyze PR"}
                  </button>
                </div>
              )}

              {prReport && (
                <div className="rounded-xl border border-border bg-accent/20 p-3 space-y-2 text-xs">
                  <div className="font-semibold">
                    PR #{String(prReport.pr_number || "")}: {String(prReport.pr_title || "")}
                  </div>
                  <div className="text-[11px] text-muted-foreground">
                    Modified: {Array.isArray(prReport.directly_modified_files) ? prReport.directly_modified_files.length : 0} file(s) ·
                    Modules: {Array.isArray(prReport.potentially_impacted_components) ? (prReport.potentially_impacted_components as string[]).join(", ") : "none"} ·
                    Tests: {Array.isArray(prReport.potentially_impacted_tests) ? prReport.potentially_impacted_tests.length : 0}
                  </div>
                  {Array.isArray(prReport.engineering_risks) && prReport.engineering_risks.length > 0 && (
                    <ul className="list-disc pl-4 text-[11px] text-amber-600 dark:text-amber-400">
                      {(prReport.engineering_risks as string[]).map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {tab === "outcomes" && (
          <div className="space-y-4">
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Verified Samples</div>
                <div className="text-xl font-bold mt-0.5">
                  {calibration?.verified_sample_count ?? 0}
                  {calibration?.minimum_required ? ` / ${calibration.minimum_required}` : ""}
                </div>
              </div>
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Calibration Multiplier</div>
                <div className="text-xl font-bold mt-0.5">
                  {calibration?.recommended_effort_multiplier ?? calibration?.recommended_multiplier ?? 1}x
                </div>
              </div>
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Cost MAE</div>
                <div className="text-xl font-bold mt-0.5">
                  {summary?.cost_mae != null ? format(convert(summary.cost_mae, projectCurrency)) : "—"}
                </div>
              </div>
              <div className="rounded-xl border border-border p-3">
                <div className="text-xs text-muted-foreground">Estimation Bias</div>
                <div className="text-xs font-semibold mt-1 capitalize">
                  {summary?.estimation_bias?.replace(/_/g, " ") || "insufficient data"}
                </div>
              </div>
            </div>

            {calibration?.note && (
              <p className="text-xs text-muted-foreground rounded-xl bg-accent/20 px-3 py-2">
                {calibration.note}
              </p>
            )}

            {outcomes.length > 0 && (
              <div className="rounded-xl border border-border divide-y divide-border/60 max-h-56 overflow-y-auto">
                {outcomes.map((o) => (
                  <div key={o.id} className="flex items-center justify-between gap-4 px-4 py-2.5 text-xs">
                    <div>
                      <span className="font-semibold">CR #{o.change_request_id}</span>
                      <span className="text-muted-foreground ml-2">
                        Actual: {o.actual_effort_hours}h · {o.actual_duration_days}d ·{" "}
                        {format(convert(o.actual_cost, o.currency || projectCurrency))}
                      </span>
                    </div>
                    {o.is_verified ? (
                      <span className="inline-flex items-center gap-1 text-emerald-500 font-semibold">
                        <CheckCircle2 className="h-3.5 w-3.5" /> Verified
                      </span>
                    ) : canManage ? (
                      <button
                        type="button"
                        onClick={() => handleVerifyOutcome(o.id)}
                        className="rounded-lg border border-border px-2.5 py-1 hover:bg-accent font-medium"
                      >
                        Verify
                      </button>
                    ) : (
                      <span className="text-muted-foreground">Unverified</span>
                    )}
                  </div>
                ))}
              </div>
            )}

            {canManage && changeRequests.length > 0 && (
              <form onSubmit={handleRecordOutcome} className="grid grid-cols-2 sm:grid-cols-5 gap-2 pt-3 border-t border-border">
                <select
                  value={outcomeForm.change_request_id}
                  onChange={(e) => setOutcomeForm({ ...outcomeForm, change_request_id: e.target.value })}
                  className="col-span-2 sm:col-span-2 rounded-xl border border-border bg-background px-3 py-2 text-xs"
                >
                  <option value="">Select Change Request</option>
                  {changeRequests.map((cr) => (
                    <option key={cr.id} value={cr.id}>
                      CR #{cr.id}: {cr.description.slice(0, 40)}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min={0}
                  step="0.5"
                  value={outcomeForm.actual_effort_hours}
                  onChange={(e) =>
                    setOutcomeForm({ ...outcomeForm, actual_effort_hours: Number(e.target.value) })
                  }
                  placeholder="Effort (hrs)"
                  className="rounded-xl border border-border bg-background px-3 py-2 text-xs"
                />
                <input
                  type="number"
                  min={0}
                  value={outcomeForm.actual_duration_days}
                  onChange={(e) =>
                    setOutcomeForm({ ...outcomeForm, actual_duration_days: Number(e.target.value) })
                  }
                  placeholder="Days"
                  className="rounded-xl border border-border bg-background px-3 py-2 text-xs"
                />
                <input
                  type="number"
                  min={0}
                  value={outcomeForm.actual_cost}
                  onChange={(e) =>
                    setOutcomeForm({ ...outcomeForm, actual_cost: Number(e.target.value) })
                  }
                  placeholder="Actual Cost"
                  className="rounded-xl border border-border bg-background px-3 py-2 text-xs"
                />
                <input
                  type="text"
                  value={outcomeForm.deviation_reason}
                  onChange={(e) =>
                    setOutcomeForm({ ...outcomeForm, deviation_reason: e.target.value })
                  }
                  placeholder="Deviation note (optional)"
                  className="col-span-2 sm:col-span-4 rounded-xl border border-border bg-background px-3 py-2 text-xs"
                />
                <button
                  type="submit"
                  className="rounded-xl bg-primary px-3 py-2 text-xs font-semibold text-primary-foreground hover:bg-primary/90"
                >
                  Record Outcome
                </button>
              </form>
            )}
          </div>
        )}

        {tab === "twin" && (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-semibold text-sm">Project Digital Twin & Time Machine</h3>
                <p className="text-muted-foreground">
                  Capture immutable project state snapshots and inspect requirement quality scores.
                </p>
              </div>
              {canManage && (
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={snapLabel}
                    onChange={(e) => setSnapLabel(e.target.value)}
                    placeholder="Snapshot label (e.g. Sprint 4 Baseline)"
                    className="rounded-xl border border-border bg-background px-3 py-1.5 text-xs w-56"
                  />
                  <button
                    type="button"
                    onClick={async () => {
                      if (!snapLabel.trim()) {
                        toast.error("Enter a snapshot label");
                        return;
                      }
                      try {
                        await api.createProjectSnapshot(projectId, { label: snapLabel.trim() });
                        setSnapLabel("");
                        toast.success("Digital Twin snapshot captured");
                        loadAll();
                      } catch (err: unknown) {
                        toast.error((err as Error).message || "Snapshot failed");
                      }
                    }}
                    className="rounded-xl bg-primary px-3 py-1.5 text-xs font-semibold text-primary-foreground hover:bg-primary/90"
                  >
                    Capture Snapshot
                  </button>
                </div>
              )}
            </div>

            {twinSnapshots.length > 0 ? (
              <div className="rounded-xl border border-border divide-y divide-border/60 max-h-48 overflow-y-auto">
                {twinSnapshots.map((s) => (
                  <div key={String(s.id)} className="flex items-center justify-between px-4 py-2.5">
                    <div>
                      <span className="font-semibold">{String(s.label)}</span>
                      <span className="ml-2 text-muted-foreground">({String(s.requirements_count)} reqs · {String(s.dependencies_count)} deps)</span>
                    </div>
                    <span className="font-mono text-[11px] text-muted-foreground">{String(s.state_hash).slice(0, 12)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-muted-foreground">No snapshots captured yet.</p>
            )}

            {reqAudit && (
              <div className="rounded-xl border border-border p-4 space-y-2">
                <div className="flex justify-between font-semibold">
                  <span>Requirement Quality Audit</span>
                  <span className="text-primary">Avg Score: {reqAudit.average_quality_score}/100</span>
                </div>
                <div className="space-y-1.5 max-h-40 overflow-y-auto">
                  {reqAudit.requirements.map((r) => (
                    <div key={String(r.requirement_id)} className="flex justify-between rounded bg-muted/40 px-2.5 py-1.5">
                      <span className="truncate pr-2">{String(r.title)}</span>
                      <span className="font-mono shrink-0">{String(r.quality_score)}/100</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {tab === "assistant" && (
          <div className="space-y-4 text-xs">
            <div>
              <h3 className="font-semibold text-sm">Evidence-Backed Engineering Assistant (Read-Only)</h3>
              <p className="text-muted-foreground">
                Queries authorized project requirements, dependency graphs, impact analyses, and historical outcomes with citations.
              </p>
            </div>
            <div className="flex gap-2">
              <input
                type="text"
                value={assistantQ}
                onChange={(e) => setAssistantQ(e.target.value)}
                placeholder="Ask about dependencies, cost drivers, or similar changes..."
                className="flex-1 rounded-xl border border-border bg-background px-3 py-2 text-xs"
              />
              <button
                type="button"
                disabled={asking}
                onClick={async () => {
                  if (!assistantQ.trim()) return;
                  setAsking(true);
                  try {
                    const res = await api.askAssistant(projectId, assistantQ);
                    setAssistantAns(res);
                  } catch (err: unknown) {
                    toast.error((err as Error).message || "Assistant query failed");
                  } finally {
                    setAsking(false);
                  }
                }}
                className="rounded-xl bg-primary px-4 py-2 text-xs font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
              >
                {asking ? "Querying..." : "Ask"}
              </button>
            </div>
            {assistantAns && (
              <div className="rounded-xl border border-border bg-muted/30 p-4 space-y-2">
                <p className="leading-relaxed text-foreground">{String(assistantAns.answer || "")}</p>
                {Array.isArray(assistantAns.citations) && assistantAns.citations.length > 0 && (
                  <div className="pt-2 border-t border-border/60">
                    <div className="font-semibold mb-1">Evidence Citations</div>
                    <ul className="space-y-0.5 text-muted-foreground">
                      {(assistantAns.citations as Array<Record<string, unknown>>).map((c, idx) => (
                        <li key={idx}>• [{String(c.type)}] {String(c.label)}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
