import { useEffect, useState } from "react";
import { api } from "@/services/api";
import { toast } from "@/components/common/Toast";
import {
  Brain,
  CheckCircle2,
  FlaskConical,
  Ban,
  Search,
  Play,
  ShieldCheck,
  AlertTriangle,
} from "lucide-react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";

interface RegistryModel {
  name: string;
  task: string;
  dataset?: string;
  model_name: string;
  status: string;
  artifact_path: string;
  artifact_size_kb: number;
  sha256: string;
  latency_ms?: number;
  evaluation_date?: string;
  domain_scope_note?: string;
  note?: string;
  non_applicable_uses?: string[];
  metrics: Record<string, unknown>;
}

interface EvaluationReport {
  generated_at: string;
  seed: number;
  seeds_multi_seed?: number[];
  hardware_target: string;
  task_feasibility_summary: Record<string, string>;
  experiments: {
    cocomo_nasa_effort?: {
      n_samples: number;
      cv_scheme: string;
      models_cv: Record<string, Record<string, unknown>>;
      quantile_uncertainty?: { p10_p90_coverage: number; target_coverage: number; mean_interval_width_pm: number };
    };
    jm1_defect_risk?: {
      n_samples_deduped: number;
      held_out_test_metrics: Record<string, Record<string, number>>;
      multi_seed_summary?: { roc_auc_mean: number; roc_auc_std: number; pr_auc_mean: number; pr_auc_std: number; brier_mean: number };
      ablation_hist_gb?: Record<string, Record<string, number>>;
    };
  };
}

export default function MLResearch() {
  const [models, setModels] = useState<RegistryModel[]>([]);
  const [evalReport, setEvalReport] = useState<EvaluationReport | null>(null);
  const [loading, setLoading] = useState(true);

  const [simQuery, setSimQuery] = useState("authentication oauth token refresh security");
  const [simResults, setSimResults] = useState<Array<Record<string, unknown>>>([]);
  const [searching, setSearching] = useState(false);

  const [hybridKloc, setHybridKloc] = useState("15");
  const [hybridDesc, setHybridDesc] = useState("Add OAuth2 PKCE authentication and audit logging");
  const [hybridResult, setHybridResult] = useState<Record<string, unknown> | null>(null);
  const [predicting, setPredicting] = useState(false);

  useEffect(() => {
    Promise.all([
      api.getMLModels().catch(() => null),
      api.getMLEvaluation().catch(() => null),
    ])
      .then(([m, e]) => {
        if (m && Array.isArray((m as { models?: RegistryModel[] }).models)) {
          setModels((m as { models: RegistryModel[] }).models);
        }
        if (e) setEvalReport(e as unknown as EvaluationReport);
      })
      .finally(() => setLoading(false));
  }, []);

  const runSimilarity = async () => {
    if (!simQuery.trim()) return;
    setSearching(true);
    try {
      const res = (await api.searchSimilarChanges(simQuery, 5)) as { matches?: Array<Record<string, unknown>> };
      setSimResults(res.matches || []);
    } catch (err: unknown) {
      toast.error((err as Error).message || "Similarity search failed");
    } finally {
      setSearching(false);
    }
  };

  const runHybrid = async () => {
    setPredicting(true);
    try {
      const klocVal = Number(hybridKloc);
      const res = await api.predictHybrid({
        team_size: 5,
        total_budget: 500000,
        timeline_days: 30,
        stage: "mid",
        currency: "INR",
        change_type: "modification",
        priority: "high",
        affected_modules: ["authentication", "api", "security"],
        description: hybridDesc,
        kloc: Number.isFinite(klocVal) && klocVal > 0 ? klocVal : undefined,
      });
      setHybridResult(res);
      toast.success("Hybrid prediction computed");
    } catch (err: unknown) {
      toast.error((err as Error).message || "Hybrid prediction failed");
    } finally {
      setPredicting(false);
    }
  };

  const cocomoChartData = evalReport?.experiments.cocomo_nasa_effort?.models_cv
    ? Object.entries(evalReport.experiments.cocomo_nasa_effort.models_cv).map(([name, m]) => ({
        name: name.replace(/_/g, " "),
        mae: Number(m.mae || 0),
      }))
    : [];

  const jm1AblationData = evalReport?.experiments.jm1_defect_risk?.ablation_hist_gb
    ? Object.entries(evalReport.experiments.jm1_defect_risk.ablation_hist_gb).map(([name, m]) => ({
        name: name.replace(/_/g, " "),
        roc_auc: Number(m.roc_auc || 0),
        pr_auc: Number(m.pr_auc || 0),
      }))
    : [];

  if (loading) {
    return (
      <div className="p-8 text-center text-sm text-muted-foreground">
        Loading ML Research Registry & Evaluation Report...
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Brain className="h-6 w-6 text-primary" />
            ML Research & Model Governance
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            SHA-256 verified model registry, leakage-free evaluation metrics, and explicit scientific scope boundaries.
          </p>
        </div>
        {evalReport && (
          <div className="rounded-xl border border-border bg-card px-4 py-2 text-xs text-muted-foreground">
            Target: <span className="font-semibold text-foreground">{evalReport.hardware_target}</span>
          </div>
        )}
      </div>

      {/* Task Feasibility Summary */}
      {evalReport && (
        <div className="rounded-2xl border border-border bg-card p-5 space-y-3">
          <h2 className="font-semibold text-base">Research Task Feasibility Matrix</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {Object.entries(evalReport.task_feasibility_summary).map(([task, status]) => {
              const isApproved = status === "approved" || status.includes("active");
              const isBlocked = status.includes("blocked");
              return (
                <div key={task} className="rounded-xl border border-border p-3 text-xs space-y-1">
                  <div className="font-mono text-[11px] text-muted-foreground break-all">{task}</div>
                  <div className="flex items-center gap-1.5 font-semibold">
                    {isApproved ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500 shrink-0" />
                    ) : isBlocked ? (
                      <Ban className="h-3.5 w-3.5 text-rose-500 shrink-0" />
                    ) : (
                      <FlaskConical className="h-3.5 w-3.5 text-amber-500 shrink-0" />
                    )}
                    <span className="capitalize">{status.replace(/_/g, " ")}</span>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Registered Models */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        {models.map((m) => (
          <div key={m.name} className="rounded-2xl border border-border bg-card p-5 flex flex-col justify-between space-y-4">
            <div className="space-y-3">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <h3 className="font-semibold text-base">{m.name}</h3>
                  <div className="text-xs font-mono text-muted-foreground">{m.task}</div>
                </div>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                    m.status === "approved"
                      ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                      : "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                  }`}
                >
                  {m.status === "approved" ? <ShieldCheck className="h-3 w-3" /> : <FlaskConical className="h-3 w-3" />}
                  {m.status.toUpperCase()}
                </span>
              </div>

              <div className="text-xs space-y-1 text-muted-foreground">
                <div>Architecture: <span className="text-foreground font-medium">{m.model_name}</span></div>
                {m.dataset && <div>Dataset: <span className="text-foreground">{m.dataset}</span></div>}
                <div>Size: <span className="text-foreground">{m.artifact_size_kb} KB</span> {m.latency_ms ? `· Latency: ${m.latency_ms} ms` : ""}</div>
                <div className="font-mono text-[10px] truncate" title={m.sha256}>SHA-256: {m.sha256}</div>
              </div>

              <div className="rounded-xl bg-muted/40 p-3 text-xs space-y-1">
                <div className="font-semibold text-foreground">Metrics</div>
                <div className="grid grid-cols-2 gap-1">
                  {Object.entries(m.metrics).map(([k, v]) => (
                    <div key={k} className="flex justify-between pr-2">
                      <span className="text-muted-foreground">{k}:</span>
                      <span className="font-mono">{Array.isArray(v) ? `[${v.join(", ")}]` : String(v)}</span>
                    </div>
                  ))}
                </div>
              </div>

              <p className="text-xs text-muted-foreground leading-relaxed">
                {m.domain_scope_note || m.note}
              </p>

              {m.non_applicable_uses && m.non_applicable_uses.length > 0 && (
                <div className="rounded-xl border border-amber-500/30 bg-amber-500/5 p-2.5 text-[11px] text-amber-700 dark:text-amber-300 space-y-1">
                  <div className="font-semibold flex items-center gap-1">
                    <AlertTriangle className="h-3 w-3" /> Scope Guardrails
                  </div>
                  {m.non_applicable_uses.map((u, idx) => (
                    <div key={idx}>• {u}</div>
                  ))}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>

      {/* Benchmark & Ablation Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {cocomoChartData.length > 0 && (
          <div className="rounded-2xl border border-border bg-card p-5 space-y-3">
            <div>
              <h3 className="font-semibold text-sm">COCOMO81 + NASA93 Effort (5-Fold GroupKFold MAE)</h3>
              <p className="text-xs text-muted-foreground">Lower person-month MAE is better; grouped by project_group to prevent leakage.</p>
            </div>
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={cocomoChartData}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 10 }} />
                  <Tooltip />
                  <Bar dataKey="mae" fill="#6366f1" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {jm1AblationData.length > 0 && (
          <div className="rounded-2xl border border-border bg-card p-5 space-y-3">
            <div>
              <h3 className="font-semibold text-sm">NASA JM1 Defect Prediction Ablation</h3>
              <p className="text-xs text-muted-foreground">Held-out ROC-AUC & PR-AUC across LOC-only, McCabe, and Full Halstead+McCabe.</p>
            </div>
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={jm1AblationData}>
                  <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                  <XAxis dataKey="name" tick={{ fontSize: 10 }} />
                  <YAxis domain={[0, 1]} tick={{ fontSize: 10 }} />
                  <Tooltip />
                  <Bar dataKey="roc_auc" name="ROC-AUC" fill="#10b981" radius={[6, 6, 0, 0]} />
                  <Bar dataKey="pr_auc" name="PR-AUC" fill="#f59e0b" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}
      </div>

      {/* Interactive Hybrid Prediction & Historical Similarity Sandbox */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="rounded-2xl border border-border bg-card p-5 space-y-3">
          <h3 className="font-semibold text-base">Hybrid Prediction & Schema-Guard Sandbox</h3>
          <p className="text-xs text-muted-foreground">
            Tests deterministic v6.0 PERT + optional COCOMO project-level advisory + strict JM1 schema validation.
          </p>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
            <input
              type="text"
              value={hybridDesc}
              onChange={(e) => setHybridDesc(e.target.value)}
              placeholder="Change description"
              className="sm:col-span-2 rounded-xl border border-border bg-background px-3 py-2 text-xs"
            />
            <input
              type="number"
              value={hybridKloc}
              onChange={(e) => setHybridKloc(e.target.value)}
              placeholder="KLOC (optional)"
              className="rounded-xl border border-border bg-background px-3 py-2 text-xs"
            />
          </div>
          <button
            type="button"
            onClick={runHybrid}
            disabled={predicting}
            className="inline-flex items-center gap-1.5 rounded-xl bg-primary px-4 py-2 text-xs font-semibold text-primary-foreground hover:bg-primary/90 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> {predicting ? "Running..." : "Run Hybrid Prediction"}
          </button>
          {hybridResult && (
            <pre className="rounded-xl bg-muted/50 p-3 text-[11px] overflow-x-auto max-h-60">
              {JSON.stringify(
                {
                  ml_advisory: hybridResult.ml_advisory,
                  explanation: hybridResult.explanation,
                },
                null,
                2,
              )}
            </pre>
          )}
        </div>

        <div className="rounded-2xl border border-border bg-card p-5 space-y-3">
          <h3 className="font-semibold text-base">Historical Change Similarity (TF-IDF)</h3>
          <p className="text-xs text-muted-foreground">
            Retrieves tenant-scoped historical change requests and recorded actual outcomes.
          </p>
          <div className="flex gap-2">
            <input
              type="text"
              value={simQuery}
              onChange={(e) => setSimQuery(e.target.value)}
              placeholder="Search historical changes..."
              className="flex-1 rounded-xl border border-border bg-background px-3 py-2 text-xs"
            />
            <button
              type="button"
              onClick={runSimilarity}
              disabled={searching}
              className="inline-flex items-center gap-1.5 rounded-xl border border-border px-4 py-2 text-xs font-semibold hover:bg-accent disabled:opacity-50"
            >
              <Search className="h-3.5 w-3.5" /> {searching ? "Searching..." : "Search"}
            </button>
          </div>
          {simResults.length > 0 ? (
            <div className="space-y-2 max-h-60 overflow-y-auto">
              {simResults.map((r, i) => (
                <div key={i} className="rounded-xl border border-border p-3 text-xs space-y-1">
                  <div className="flex justify-between font-semibold">
                    <span>{String(r.requirement_title || "Change Request")}</span>
                    <span className="text-primary">Sim: {String(r.similarity_score)}</span>
                  </div>
                  <p className="text-muted-foreground">{String(r.description || "")}</p>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">Run a query to inspect matching historical change requests.</p>
          )}
        </div>
      </div>
    </div>
  );
}
