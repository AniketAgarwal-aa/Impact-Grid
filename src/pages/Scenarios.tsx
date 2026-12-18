import { useEffect, useState } from "react";
import { api } from "@/services/api";
import { toast } from "@/components/common/Toast";
import { StatusBadge } from "@/components/common/StatusBadge";
import { useCurrencyStore } from "@/stores/currencyStore";
import { ConfirmationModal } from "@/components/common/ConfirmationModal";
import { Trash2, GitCompare, Play, SlidersHorizontal, Info, Layers, Download } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from "recharts";

interface ScenarioItem {
  id: number;
  name: string;
  project_id?: number;
  project_name?: string;
  analysis_id: number;
  created_at?: string;
  analysis_summary?: {
    risk_level: string;
    change_size: string;
    cost_increase: number;
    currency: string;
  };
}

interface SimulationOutput {
  seed: number;
  iterations: number;
  currency: string;
  disclaimer: string;
  quantiles: {
    cost_increase: { p10: number; p50: number; p80: number; p90: number; mean: number };
    time_increase_days: { p10: number; p50: number; p80: number; p90: number };
    effort_increase_hours: { p10: number; p50: number; p80: number; p90: number };
  };
  scenarios: {
    best_case: { cost_increase: number; time_increase_days: number; risk_score: number };
    expected: { cost_increase: number; time_increase_days: number; risk_score: number };
    worst_case: { cost_increase: number; time_increase_days: number; risk_score: number };
  };
  constraint_probabilities: {
    prob_exceed_budget_limit: number | null;
    prob_exceed_timeline_limit: number | null;
  };
  sensitivity: { factor: string; cost_correlation: number; duration_correlation: number }[];
  cost_distribution: { range_start: number; range_end: number; count: number }[];
}

export default function Scenarios() {
  const [scenarios, setScenarios] = useState<ScenarioItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [deleteId, setDeleteId] = useState<number | null>(null);
  const [selected, setSelected] = useState<number[]>([]);
  const { format, convert } = useCurrencyStore();
  const navigate = useNavigate();

  // Monte Carlo simulator state
  const [simParams, setSimParams] = useState({
    analysis_id: "" as string,
    seed: 42,
    n_iterations: 1000,
    scope_multiplier: 1.0,
    approval_delay_days: 0,
    dependency_failure_prob: 0.1,
    testing_overhead_mult: 1.0,
    infra_cost_mult: 1.0,
    budget_limit: "",
    timeline_limit_days: "",
  });
  const [simResult, setSimResult] = useState<SimulationOutput | null>(null);
  const [simulating, setSimulating] = useState(false);

  // Multi-change simultaneous simulation state
  const [projects, setProjects] = useState<Array<{ id: number; name: string }>>([]);
  const [multiProjectId, setMultiProjectId] = useState<string>("");
  const [projectCrs, setProjectCrs] = useState<Array<{ id: number; description?: string; change_type?: string; status?: string }>>([]);
  const [selectedCrIds, setSelectedCrIds] = useState<number[]>([]);
  const [multiResult, setMultiResult] = useState<Record<string, unknown> | null>(null);
  const [runningMulti, setRunningMulti] = useState(false);
  const [cpmResult, setCpmResult] = useState<Record<string, unknown> | null>(null);
  const [runningCpm, setRunningCpm] = useState(false);
  const [maxParallel, setMaxParallel] = useState<number>(2);

  useEffect(() => {
    api
      .getScenarios()
      .then((d) => setScenarios(d as unknown as ScenarioItem[]))
      .catch(() => {});
    api
      .getProjects()
      .then((ps) => {
        const list = (ps as unknown as Array<{ id: number; name: string }>) || [];
        setProjects(list);
        if (list[0]?.id) setMultiProjectId(String(list[0].id));
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    if (!multiProjectId) return;
    api
      .getChangeRequests({ project_id: Number(multiProjectId) })
      .then((crs) => {
        setProjectCrs((crs as unknown as Array<{ id: number; description?: string; change_type?: string; status?: string }>) || []);
        setSelectedCrIds([]);
        setMultiResult(null);
      })
      .catch(() => setProjectCrs([]));
  }, [multiProjectId]);

  const runMultiSimulation = async () => {
    if (!multiProjectId || selectedCrIds.length < 2) {
      toast.error("Select at least 2 change requests to simulate combined impact");
      return;
    }
    setRunningMulti(true);
    try {
      const res = await api.simulateMultiple(Number(multiProjectId), selectedCrIds);
      setMultiResult(res);
      toast.success("Combined multi-change simulation completed");
    } catch (err: unknown) {
      toast.error((err as Error).message || "Multi-change simulation failed");
    } finally {
      setRunningMulti(false);
    }
  };

  const runCpmSchedule = async () => {
    if (!multiProjectId || selectedCrIds.length < 1) {
      toast.error("Select at least 1 change request to compute Critical Path schedule");
      return;
    }
    setRunningCpm(true);
    try {
      const tasks = selectedCrIds.map((id, idx) => ({
        id: `CR-${id}`,
        duration_hours: 16 + (idx % 3) * 8,
        depends_on: idx > 0 && idx % 2 === 0 ? [`CR-${selectedCrIds[idx - 1]}`] : [],
      }));
      const [cpmRes, rcpspRes] = await Promise.all([
        api.computeCpmSchedule(Number(multiProjectId), tasks),
        api.computeRcpspSchedule(Number(multiProjectId), tasks, maxParallel, 0),
      ]);
      setCpmResult({ ...cpmRes, rcpsp: rcpspRes });
      toast.success("Critical Path & capacity-constrained schedules computed");
    } catch (err: unknown) {
      toast.error((err as Error).message || "Failed to compute Critical Path schedule");
    } finally {
      setRunningCpm(false);
    }
  };

  const handleDelete = async () => {
    if (!deleteId) return;
    try {
      await api.deleteScenario(deleteId);
      toast.success("Deleted");
      setScenarios((s) => s.filter((x) => x.id !== deleteId));
      setDeleteId(null);
    } catch (err: unknown) {
      toast.error((err as Error).message);
    }
  };

  const toggleSelect = (id: number) =>
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));

  const runMonteCarlo = async () => {
    setSimulating(true);
    try {
      const payload: Record<string, unknown> = {
        seed: Number(simParams.seed) || 42,
        n_iterations: Number(simParams.n_iterations) || 1000,
        scope_multiplier: Number(simParams.scope_multiplier),
        approval_delay_days: Number(simParams.approval_delay_days),
        dependency_failure_prob: Number(simParams.dependency_failure_prob),
        testing_overhead_mult: Number(simParams.testing_overhead_mult),
        infra_cost_mult: Number(simParams.infra_cost_mult),
      };
      if (simParams.analysis_id) payload.analysis_id = Number(simParams.analysis_id);
      if (simParams.budget_limit) payload.budget_limit = Number(simParams.budget_limit);
      if (simParams.timeline_limit_days) payload.timeline_limit_days = Number(simParams.timeline_limit_days);
      const res = await api.runSimulation(payload);
      setSimResult(res as unknown as SimulationOutput);
      toast.success("Monte Carlo simulation completed");
    } catch (err: unknown) {
      toast.error((err as Error).message || "Simulation failed");
    } finally {
      setSimulating(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Scenarios & Monte Carlo Simulator</h1>
          <p className="text-muted-foreground">{scenarios.length} saved scenarios</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => api.exportScenariosCsv().catch((err: unknown) => toast.error((err as Error).message || "Export failed"))}
            className="flex items-center gap-2 rounded-xl border border-border px-4 py-2.5 text-sm font-medium hover:bg-accent"
          >
            <Download className="h-4 w-4" /> Export CSV
          </button>
          {selected.length >= 2 && (
            <button
              onClick={() => navigate(`/compare?ids=${selected.join(",")}`)}
              className="flex items-center gap-2 rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-primary-foreground"
            >
              <GitCompare className="h-4 w-4" /> Compare & Pareto ({selected.length})
            </button>
          )}
        </div>
      </div>

      {/* Monte Carlo Simulation Panel */}
      <div className="rounded-2xl border border-border bg-card p-6 space-y-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold text-lg flex items-center gap-2">
              <SlidersHorizontal className="h-5 w-5 text-primary" /> Monte Carlo Sensitivity & Risk Simulator
            </h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              Seeded, reproducible correlated simulation producing P10 (Best), P50 (Expected), P80, and P90 (Worst) quantiles.
            </p>
          </div>
          <button
            onClick={runMonteCarlo}
            disabled={simulating}
            className="flex items-center gap-2 rounded-xl bg-primary px-5 py-2.5 text-sm font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            <Play className="h-4 w-4" /> {simulating ? "Running..." : "Run Simulation"}
          </button>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Base Scenario</label>
            <select
              value={simParams.analysis_id}
              onChange={(e) => setSimParams({ ...simParams, analysis_id: e.target.value })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="">Default baseline</option>
              {scenarios.map((s) => (
                <option key={s.id} value={String(s.analysis_id)}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Scope Multiplier</label>
            <input
              type="number"
              step="0.1"
              min="0.5"
              max="3.0"
              value={simParams.scope_multiplier}
              onChange={(e) => setSimParams({ ...simParams, scope_multiplier: Number(e.target.value) })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Approval Delay (days)</label>
            <input
              type="number"
              min="0"
              max="90"
              value={simParams.approval_delay_days}
              onChange={(e) => setSimParams({ ...simParams, approval_delay_days: Number(e.target.value) })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Dep. Failure Prob (0-0.95)</label>
            <input
              type="number"
              step="0.05"
              min="0"
              max="0.95"
              value={simParams.dependency_failure_prob}
              onChange={(e) => setSimParams({ ...simParams, dependency_failure_prob: Number(e.target.value) })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Testing Overhead Mult</label>
            <input
              type="number"
              step="0.1"
              min="0.5"
              max="2.5"
              value={simParams.testing_overhead_mult}
              onChange={(e) => setSimParams({ ...simParams, testing_overhead_mult: Number(e.target.value) })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Budget Ceiling (optional)</label>
            <input
              type="number"
              placeholder="e.g. 100000"
              value={simParams.budget_limit}
              onChange={(e) => setSimParams({ ...simParams, budget_limit: e.target.value })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Iterations</label>
            <input
              type="number"
              min="100"
              max="5000"
              step="100"
              value={simParams.n_iterations}
              onChange={(e) => setSimParams({ ...simParams, n_iterations: Number(e.target.value) })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="text-xs text-muted-foreground block mb-1">Random Seed</label>
            <input
              type="number"
              value={simParams.seed}
              onChange={(e) => setSimParams({ ...simParams, seed: Number(e.target.value) })}
              className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
            />
          </div>
        </div>

        {simResult && (
          <div className="space-y-4 pt-3 border-t border-border">
            <div className="flex items-start gap-2 rounded-xl bg-amber-500/10 border border-amber-500/20 px-4 py-2.5 text-xs text-amber-700 dark:text-amber-300">
              <Info className="h-4 w-4 shrink-0 mt-0.5" />
              <span>{simResult.disclaimer}</span>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
              {[
                ["Best Case (P10)", simResult.scenarios.best_case, "border-emerald-500/30"],
                ["Expected (P50)", simResult.scenarios.expected, "border-primary/40"],
                ["Worst Case (P90)", simResult.scenarios.worst_case, "border-red-500/30"],
              ].map(([label, sc, borderCls]) => {
                const s = sc as { cost_increase: number; time_increase_days: number; risk_score: number };
                return (
                  <div key={String(label)} className={`rounded-xl border ${borderCls} bg-accent/20 p-4`}>
                    <div className="text-xs font-semibold text-muted-foreground">{String(label)}</div>
                    <div className="text-lg font-bold mt-1">
                      {format(convert(s.cost_increase, simResult.currency))}
                    </div>
                    <div className="text-xs text-muted-foreground mt-1">
                      +{s.time_increase_days} days · Risk {s.risk_score}/100
                    </div>
                  </div>
                );
              })}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">
                  Cost Distribution ({simResult.iterations} runs, seed={simResult.seed})
                </h4>
                <ResponsiveContainer width="100%" height={200}>
                  <BarChart
                    data={simResult.cost_distribution.map((b) => ({
                      bin: `${Math.round(convert(b.range_start, simResult.currency))}`,
                      count: b.count,
                    }))}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="hsl(var(--border))" />
                    <XAxis dataKey="bin" fontSize={10} />
                    <YAxis fontSize={10} />
                    <Tooltip />
                    <Bar dataKey="count" fill="#6366f1" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div>
                <h4 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground mb-2">
                  Sensitivity Drivers (Spearman Correlation)
                </h4>
                <div className="space-y-2">
                  {simResult.sensitivity.map((item) => (
                    <div key={item.factor} className="flex items-center justify-between text-xs rounded-lg bg-accent/30 px-3 py-2">
                      <span className="capitalize">{item.factor.replace(/_/g, " ")}</span>
                      <span className="font-mono font-semibold">
                        Cost ρ={item.cost_correlation.toFixed(2)} · Time ρ={item.duration_correlation.toFixed(2)}
                      </span>
                    </div>
                  ))}
                  {simResult.constraint_probabilities.prob_exceed_budget_limit !== null && (
                    <div className="rounded-lg bg-red-500/10 px-3 py-2 text-xs font-semibold text-red-600 dark:text-red-400">
                      Probability of exceeding budget ceiling:{" "}
                      {(simResult.constraint_probabilities.prob_exceed_budget_limit * 100).toFixed(1)}%
                    </div>
                  )}
                </div>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Multi-Change Simultaneous Simulation Panel */}
      <div className="rounded-2xl border border-border bg-card p-6 space-y-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold text-lg flex items-center gap-2">
              <Layers className="h-5 w-5 text-primary" /> Multi-Change Simultaneous Impact & Deduplication
            </h2>
            <p className="text-xs text-muted-foreground mt-0.5">
              Select 2+ change requests in a project to compare naive summed effort vs deduplicated combined execution.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={runMultiSimulation}
              disabled={runningMulti || selectedCrIds.length < 2}
              className="flex items-center gap-2 rounded-xl bg-primary px-4 py-2 text-sm font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
            >
              <Play className="h-4 w-4" /> {runningMulti ? "Simulating..." : `Simulate Combined (${selectedCrIds.length})`}
            </button>
            <label className="flex items-center gap-1.5 text-xs text-muted-foreground">
              Max Parallel:
              <input
                type="number"
                min={1}
                max={20}
                value={maxParallel}
                onChange={(e) => setMaxParallel(Math.max(1, Number(e.target.value) || 1))}
                aria-label="Max parallel tasks"
                className="w-14 rounded-lg border border-border bg-background px-2 py-1 text-xs text-foreground"
              />
            </label>
            <button
              type="button"
              onClick={runCpmSchedule}
              disabled={runningCpm || selectedCrIds.length < 1}
              className="flex items-center gap-2 rounded-xl border border-border px-4 py-2 text-sm font-semibold hover:bg-accent disabled:opacity-50"
            >
              {runningCpm ? "Computing CPM..." : "Compute Critical Path"}
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            value={multiProjectId}
            onChange={(e) => setMultiProjectId(e.target.value)}
            aria-label="Select project for multi-change simulation"
            className="rounded-xl border border-border bg-background px-3 py-2 text-sm"
          >
            {projects.map((p) => (
              <option key={p.id} value={String(p.id)}>
                {p.name}
              </option>
            ))}
          </select>
          <span className="text-xs text-muted-foreground">
            {projectCrs.length} change request(s) available
          </span>
        </div>

        {projectCrs.length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 max-h-44 overflow-y-auto pr-1">
            {projectCrs.map((cr) => {
              const checked = selectedCrIds.includes(cr.id);
              return (
                <label
                  key={cr.id}
                  className={`flex items-start gap-2.5 rounded-xl border p-2.5 text-xs cursor-pointer ${checked ? "border-primary bg-primary/5" : "border-border"}`}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      setSelectedCrIds((prev) =>
                        prev.includes(cr.id) ? prev.filter((x) => x !== cr.id) : [...prev, cr.id],
                      )
                    }
                    className="mt-0.5 rounded"
                  />
                  <div>
                    <div className="font-medium">CR #{cr.id} ({cr.change_type || "change"})</div>
                    <div className="text-muted-foreground line-clamp-1">{cr.description || "No description"}</div>
                  </div>
                </label>
              );
            })}
          </div>
        )}

        {multiResult && (
          <div className="space-y-3">
            <div className="rounded-xl border border-border bg-accent/20 p-4 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div>
                <div className="text-muted-foreground">Naive Sum Effort</div>
                <div className="text-base font-bold">
                  {String((multiResult.naive_sum as Record<string, unknown>)?.effort_increase_hours ?? 0)} hrs
                </div>
              </div>
              <div>
                <div className="text-muted-foreground">Combined Deduplicated</div>
                <div className="text-base font-bold text-primary">
                  {String((multiResult.deduplicated_combined as Record<string, unknown>)?.effort_increase_hours ?? 0)} hrs
                </div>
              </div>
              <div>
                <div className="text-muted-foreground">Shared-Work Savings</div>
                <div className="text-base font-bold text-emerald-600 dark:text-emerald-400">
                  {String((multiResult.deduplicated_combined as Record<string, unknown>)?.deduplication_savings_hours ?? 0)} hrs
                </div>
              </div>
              <div>
                <div className="text-muted-foreground">Shared Modules</div>
                <div className="font-medium mt-0.5">
                  {Array.isArray(multiResult.deduplicated_shared_modules) && multiResult.deduplicated_shared_modules.length > 0
                    ? (multiResult.deduplicated_shared_modules as string[]).join(", ")
                    : "None"}
                </div>
              </div>
            </div>

            {Array.isArray(multiResult.conflicts) && multiResult.conflicts.length > 0 && (
              <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 space-y-1.5 text-xs">
                <div className="font-semibold text-amber-700 dark:text-amber-300">
                  Overlap & Potential Conflict Intelligence ({multiResult.conflicts.length})
                </div>
                {(multiResult.conflicts as Array<Record<string, unknown>>).map((c, idx) => (
                  <div key={idx} className="flex flex-wrap items-center justify-between gap-2 text-muted-foreground">
                    <span>
                      [{String(c.severity).toUpperCase()}] Shared:{" "}
                      {Array.isArray(c.shared_modules) ? (c.shared_modules as string[]).join(", ") : ""} —{" "}
                      {String(c.recommendation || "")}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {cpmResult && (
          <div className="rounded-xl border border-border bg-accent/15 p-4 space-y-2 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold">
                Critical Path Schedule (Duration: {String(cpmResult.project_duration_hours ?? 0)} hrs)
              </span>
              <span className="text-muted-foreground">
                Critical Path:{" "}
                {Array.isArray(cpmResult.critical_path) ? (cpmResult.critical_path as string[]).join(" → ") : "—"}
                {Boolean((cpmResult.rcpsp as Record<string, unknown> | undefined)?.constrained_duration_hours) &&
                  ` · Capacity-Constrained (${String((cpmResult.rcpsp as Record<string, unknown>).max_parallel_tasks)} parallel): ${String((cpmResult.rcpsp as Record<string, unknown>).constrained_duration_hours)} hrs`}
              </span>
            </div>
            {Array.isArray(cpmResult.tasks) && (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground">
                      <th className="py-1 pr-3">Task</th>
                      <th className="py-1 pr-3">Dur (h)</th>
                      <th className="py-1 pr-3">ES</th>
                      <th className="py-1 pr-3">EF</th>
                      <th className="py-1 pr-3">LS</th>
                      <th className="py-1 pr-3">LF</th>
                      <th className="py-1 pr-3">Slack</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(cpmResult.tasks as Array<Record<string, unknown>>).map((t) => (
                      <tr key={String(t.id)} className="border-b border-border/40">
                        <td className="py-1 pr-3 font-medium">
                          {String(t.id)} {t.is_critical ? "★" : ""}
                        </td>
                        <td className="py-1 pr-3">{String(t.duration_hours)}</td>
                        <td className="py-1 pr-3">{String(t.earliest_start)}</td>
                        <td className="py-1 pr-3">{String(t.earliest_finish)}</td>
                        <td className="py-1 pr-3">{String(t.latest_start)}</td>
                        <td className="py-1 pr-3">{String(t.latest_finish)}</td>
                        <td className="py-1 pr-3">{String(t.slack_hours)}h</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Saved Scenarios List */}
      {loading ? (
        <p className="text-center py-12 text-muted-foreground">Loading...</p>
      ) : scenarios.length === 0 ? (
        <div className="text-center py-12">
          <GitCompare className="h-12 w-12 mx-auto mb-3 text-muted-foreground/50" />
          <p className="text-muted-foreground">No scenarios saved yet. Run an analysis and save it!</p>
        </div>
      ) : (
        <div className="space-y-3">
          {scenarios.map((s) => (
            <div
              key={s.id}
              className={`rounded-2xl border bg-card p-5 transition-all hover:shadow-md cursor-pointer ${selected.includes(s.id) ? "border-primary bg-primary/5" : "border-border"}`}
              onClick={() => toggleSelect(s.id)}
            >
              <div className="flex items-center justify-between gap-4">
                <div className="flex items-center gap-3">
                  <input
                    type="checkbox"
                    aria-label={`Select ${s.name}`}
                    checked={selected.includes(s.id)}
                    readOnly
                    className="rounded"
                  />
                  <div>
                    <h3 className="font-semibold">{s.name}</h3>
                    <p className="text-sm text-muted-foreground">
                      {s.project_name || "Project"} ·{" "}
                      {s.created_at ? new Date(s.created_at).toLocaleDateString() : ""}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  {s.analysis_summary && (
                    <>
                      <StatusBadge status={s.analysis_summary.risk_level} />
                      <span className="text-sm font-medium hidden sm:inline">
                        {s.analysis_summary.change_size}
                      </span>
                      <span className="text-sm text-muted-foreground">
                        {format(convert(s.analysis_summary.cost_increase, s.analysis_summary.currency))}
                      </span>
                    </>
                  )}
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      setDeleteId(s.id);
                    }}
                    aria-label={`Delete ${s.name}`}
                    className="text-red-500 hover:bg-red-500/10 rounded-lg p-1.5"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <ConfirmationModal
        open={deleteId !== null}
        onClose={() => setDeleteId(null)}
        onConfirm={handleDelete}
        title="Delete Scenario"
        message="Are you sure you want to delete this saved scenario?"
        confirmText="Delete"
        danger
      />
    </div>
  );
}
