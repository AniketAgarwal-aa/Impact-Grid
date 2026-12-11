/**
 * NewAnalysis — Submit change request linked to project + requirement
 */
import { useState, useEffect } from "react";
import { useNavigate, useSearchParams, Link } from "react-router-dom";
import { api } from "@/services/api";
import { useAuthStore } from "@/stores/authStore";
import { toast } from "@/components/common/Toast";
import { Zap, ArrowLeft, ArrowRight, BarChart3 } from "lucide-react";

const MODULES = [
  "Auth", "Database", "API", "Frontend", "Backend", "Reports",
  "Notification", "Payment", "Security", "Infrastructure", "Testing", "Analytics",
];

interface ProjectOption {
  id: number;
  name: string;
  team_size: number;
  total_budget?: number;
  budget?: number;
  timeline_days?: number;
  initial_duration?: number;
  stage: string;
  currency: string;
}

interface RequirementOption {
  id: number;
  title: string;
  complexity?: string;
}

export default function NewAnalysis() {
  const { user } = useAuthStore();
  const [searchParams] = useSearchParams();
  const [step, setStep] = useState(1);
  const [projects, setProjects] = useState<ProjectOption[]>([]);
  const [requirements, setRequirements] = useState<RequirementOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [preview, setPreview] = useState<Record<string, unknown> | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [klocInput, setKlocInput] = useState("");
  const navigate = useNavigate();

  const preProjectId = searchParams.get("project_id");
  const preRequirementId = searchParams.get("requirement_id");

  const [form, setForm] = useState({
    project_id: preProjectId ? parseInt(preProjectId) : null as number | null,
    project_name: "",
    team_size: 5,
    total_budget: 500000,
    timeline_days: 30,
    stage: "mid",
    currency: "INR",
    requirement_id: preRequirementId ? parseInt(preRequirementId) : null as number | null,
    change_type: "modification",
    change_priority: "medium",
    affected_modules: [] as string[],
    change_description: "",
    justification: "",
  });

  useEffect(() => {
    if (!user) return;
    api.getProjects().then((list) => {
      const typed = list as unknown as ProjectOption[];
      setProjects(typed);
      if (preProjectId) {
        const p = typed.find((x) => Number(x.id) === parseInt(preProjectId));
        if (p) handleProjectSelect(p);
      }
    }).catch(() => { });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user, preProjectId]);

  const loadRequirements = async (projectId: number) => {
    try {
      const proj = (await api.getProject(projectId)) as { requirements?: RequirementOption[] };
      setRequirements(proj.requirements || []);
      if (preRequirementId) {
        const rid = parseInt(preRequirementId);
        if (proj.requirements?.some((r) => r.id === rid)) {
          setForm((f) => ({ ...f, requirement_id: rid }));
        }
      }
    } catch {
      setRequirements([]);
    }
  };

  const handleProjectSelect = (p: {
    id: number; name: string; team_size: number;
    total_budget?: number; budget?: number;
    timeline_days?: number; initial_duration?: number;
    stage: string; currency: string;
  }) => {
    setForm((f) => ({
      ...f,
      project_id: p.id,
      project_name: p.name,
      team_size: p.team_size,
      total_budget: p.total_budget || p.budget || 500000,
      timeline_days: p.timeline_days || p.initial_duration || 30,
      stage: p.stage,
      currency: p.currency,
      requirement_id: preRequirementId && parseInt(preProjectId || "0") === p.id
        ? parseInt(preRequirementId)
        : f.requirement_id,
    }));
    loadRequirements(p.id);
  };

  const toggleModule = (m: string) => {
    setForm({
      ...form,
      affected_modules: form.affected_modules.includes(m)
        ? form.affected_modules.filter((x) => x !== m)
        : [...form.affected_modules, m],
    });
  };

  const loadStudioPreview = async () => {
    if (!form.project_id) return;
    setPreviewLoading(true);
    try {
      const klocNum = Number(klocInput);
      const res = await api.predictHybrid({
        project_id: form.project_id,
        team_size: form.team_size,
        total_budget: form.total_budget,
        timeline_days: form.timeline_days,
        stage: form.stage,
        currency: form.currency,
        requirement_id: form.requirement_id,
        change_type: form.change_type,
        priority: form.change_priority,
        affected_modules: form.affected_modules,
        description: form.change_description,
        kloc: Number.isFinite(klocNum) && klocNum > 0 ? klocNum : undefined,
      });
      setPreview(res);
    } catch {
      setPreview(null);
    } finally {
      setPreviewLoading(false);
    }
  };

  useEffect(() => {
    if (step === 3 && form.project_id) {
      loadStudioPreview();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  const handleSubmit = async () => {
    if (!form.change_description) {
      toast.error("Please describe the change");
      return;
    }
    if (!form.project_id) {
      toast.error("Please select a project");
      return;
    }
    setLoading(true);
    try {
      const result = await api.runAnalysis(form) as { id: number; project_id: number };
      toast.success("Change request analyzed — view your charts now!");
      navigate(`/results/${result.id}?from=submit&project_id=${result.project_id}`);
    } catch (err: unknown) {
      toast.error((err as Error).message);
    } finally {
      setLoading(false);
    }
  };

  const canNextStep1 = form.project_id != null;
  const canNextStep2 = form.change_description.trim().length > 0;

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold">Submit Change Request</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Complexity is calculated automatically. You'll see full charts immediately after submit.
          </p>
        </div>
        {form.project_id && (
          <Link
            to={`/projects/${form.project_id}`}
            className="text-sm text-primary hover:underline shrink-0"
          >
            ← Back to project
          </Link>
        )}
      </div>

      <div className="flex items-center gap-2">
        {[1, 2, 3].map((s) => (
          <div key={s} className={`h-2 flex-1 rounded-full transition-colors ${step >= s ? "bg-primary" : "bg-muted"}`} />
        ))}
      </div>

      <div className="rounded-2xl border border-border bg-card p-6 shadow-sm">
        {step === 1 && (
          <div className="space-y-4">
            <h2 className="text-lg font-semibold">Select Project & Requirement</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {projects.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => handleProjectSelect(p)}
                  className={`rounded-xl border p-3 text-left text-sm transition-all ${form.project_id === p.id ? "border-primary bg-primary/5 ring-1 ring-primary/30" : "border-border hover:border-primary/40"}`}
                >
                  <div className="font-medium">{p.name}</div>
                  <div className="text-xs text-muted-foreground">Team: {p.team_size}</div>
                </button>
              ))}
            </div>
            {!projects.length && (
              <p className="text-sm text-muted-foreground">No projects linked to your account yet.</p>
            )}
            {form.project_id && requirements.length > 0 && (
              <div>
                <label className="text-sm font-medium block mb-2">Link to Requirement</label>
                <div className="space-y-2">
                  {requirements.map((r) => (
                    <button
                      key={r.id}
                      type="button"
                      onClick={() => setForm({ ...form, requirement_id: r.id })}
                      className={`w-full rounded-xl border p-3 text-left text-sm transition-all ${form.requirement_id === r.id ? "border-primary bg-primary/5" : "border-border hover:bg-accent/30"}`}
                    >
                      <div className="font-medium">{r.title}</div>
                      {r.description && (
                        <div className="text-xs text-muted-foreground truncate">{r.description}</div>
                      )}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {form.project_id && requirements.length === 0 && (
              <p className="text-xs text-muted-foreground bg-accent/50 rounded-xl p-3">
                No requirements yet — a new one will be created from your change description.
              </p>
            )}
          </div>
        )}

        {step === 2 && (
          <div className="space-y-4">
            <h2 className="text-lg font-semibold">Describe the Change</h2>
            <textarea
              value={form.change_description}
              onChange={(e) => setForm({ ...form, change_description: e.target.value })}
              rows={4}
              placeholder="What needs to change and why?"
              className="w-full rounded-xl border border-border bg-background px-4 py-3 text-sm outline-none resize-none focus:border-primary"
            />
            <textarea
              value={form.justification}
              onChange={(e) => setForm({ ...form, justification: e.target.value })}
              rows={2}
              placeholder="Business justification (optional)"
              className="w-full rounded-xl border border-border bg-background px-4 py-3 text-sm outline-none resize-none focus:border-primary"
            />
            <div className="grid grid-cols-2 gap-4">
              <div>
                <label className="text-sm font-medium block mb-1">Type</label>
                <select
                  value={form.change_type}
                  onChange={(e) => setForm({ ...form, change_type: e.target.value })}
                  className="w-full rounded-xl border border-border bg-background px-4 py-2.5 text-sm"
                >
                  <option value="addition">Addition</option>
                  <option value="modification">Modification</option>
                  <option value="removal">Removal</option>
                  <option value="refactor">Refactor</option>
                  <option value="optimization">Optimization</option>
                </select>
              </div>
              <div>
                <label className="text-sm font-medium block mb-1">Priority</label>
                <select
                  value={form.change_priority}
                  onChange={(e) => setForm({ ...form, change_priority: e.target.value })}
                  className="w-full rounded-xl border border-border bg-background px-4 py-2.5 text-sm"
                >
                  <option value="low">Low</option>
                  <option value="medium">Medium</option>
                  <option value="high">High</option>
                  <option value="critical">Critical</option>
                </select>
              </div>
            </div>
            <div>
              <label className="text-sm font-medium block mb-2">Affected Modules</label>
              <div className="flex flex-wrap gap-2">
                {MODULES.map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => toggleModule(m)}
                    className={`rounded-lg border px-3 py-1.5 text-xs transition-colors ${form.affected_modules.includes(m) ? "border-primary bg-primary/10 text-primary" : "border-border"}`}
                  >
                    {m}
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}

        {step === 3 && (
          <div className="space-y-4 text-sm">
            <div className="rounded-xl bg-accent/40 p-4 space-y-2">
              <p><strong>Project:</strong> {form.project_name || "—"}</p>
              <p><strong>Requirement:</strong> {
                requirements.find((r) => r.id === form.requirement_id)?.title || "Auto-created from description"
              }</p>
              <p><strong>Change:</strong> {form.change_description}</p>
              <p className="text-muted-foreground flex items-center gap-1.5">
                <BarChart3 className="h-4 w-4" />
                Full impact charts will appear immediately after submit.
              </p>
            </div>

            {/* Unified Studio Pre-Analysis Intelligence Preview */}
            <div className="rounded-xl border border-border p-4 space-y-3 bg-card">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="font-semibold text-sm">Impact Studio Pre-Submission Preview (v6.0)</h3>
                  <p className="text-xs text-muted-foreground">
                    Live PERT uncertainty, dependency blast radius, and historical similarity before committing.
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <input
                    type="number"
                    value={klocInput}
                    onChange={(e) => setKlocInput(e.target.value)}
                    placeholder="KLOC (opt.)"
                    className="w-28 rounded-lg border border-border bg-background px-2.5 py-1 text-xs"
                  />
                  <button
                    type="button"
                    onClick={loadStudioPreview}
                    disabled={previewLoading}
                    className="rounded-lg border border-border px-3 py-1 text-xs font-medium hover:bg-accent disabled:opacity-50"
                  >
                    {previewLoading ? "Refreshing..." : "Refresh Preview"}
                  </button>
                </div>
              </div>

              {preview && (() => {
                const det = preview.deterministic_estimate as Record<string, unknown> | undefined;
                const cost = det?.cost_impact as Record<string, unknown> | undefined;
                const time = det?.time_impact as Record<string, unknown> | undefined;
                const eff = det?.effort_impact as Record<string, unknown> | undefined;
                const sim = (preview.historical_similarity as Array<Record<string, unknown>>) || [];
                const adv = preview.ml_advisory as Record<string, unknown> | undefined;
                const cocomo = adv?.project_effort_cocomo as Record<string, unknown> | undefined;
                return (
                  <div className="space-y-3 text-xs">
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                      <div className="rounded-lg bg-muted/40 p-2.5">
                        <div className="text-muted-foreground">Est. Cost Delta</div>
                        <div className="font-bold text-sm">{form.currency} {String(cost?.increase ?? "—")}</div>
                      </div>
                      <div className="rounded-lg bg-muted/40 p-2.5">
                        <div className="text-muted-foreground">Schedule Delta</div>
                        <div className="font-bold text-sm">+{String(time?.increase ?? "—")} days</div>
                      </div>
                      <div className="rounded-lg bg-muted/40 p-2.5">
                        <div className="text-muted-foreground">Effort Delta</div>
                        <div className="font-bold text-sm">{String(eff?.increase ?? "—")} pd</div>
                      </div>
                      <div className="rounded-lg bg-muted/40 p-2.5">
                        <div className="text-muted-foreground">Risk Level</div>
                        <div className="font-bold text-sm capitalize">{String(det?.risk_level ?? "—")} ({String(det?.risk_score ?? 0)})</div>
                      </div>
                    </div>
                    {cocomo && (
                      <div className="rounded-lg border border-primary/20 bg-primary/5 p-2.5">
                        <strong>COCOMO-81/NASA-93 Reference:</strong> {String(cocomo.predicted_effort_person_months_p50)} PM
                        (P10–P90: {JSON.stringify(cocomo.quantile_interval_pm)}). {String(cocomo.domain_note)}
                      </div>
                    )}
                    {sim.length > 0 && (
                      <div>
                        <div className="font-semibold mb-1">Similar Historical Changes ({sim.length})</div>
                        <div className="space-y-1">
                          {sim.slice(0, 3).map((item, idx) => (
                            <div key={idx} className="flex justify-between rounded bg-muted/30 px-2.5 py-1.5">
                              <span className="truncate pr-2">{String(item.requirement_title || item.description)}</span>
                              <span className="font-mono text-primary shrink-0">sim {String(item.similarity_score)}</span>
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })()}
            </div>
          </div>
        )}

        <div className="flex justify-between mt-6 pt-4 border-t border-border">
          <button
            type="button"
            onClick={() => setStep(Math.max(1, step - 1))}
            disabled={step === 1}
            className="flex items-center gap-2 rounded-xl border px-4 py-2 text-sm disabled:opacity-30"
          >
            <ArrowLeft className="h-4 w-4" /> Back
          </button>
          {step < 3 ? (
            <button
              type="button"
              onClick={() => setStep(step + 1)}
              disabled={step === 1 && !canNextStep1 || step === 2 && !canNextStep2}
              className="flex items-center gap-2 rounded-xl bg-primary px-6 py-2 text-sm font-semibold text-primary-foreground disabled:opacity-40"
            >
              Next <ArrowRight className="h-4 w-4" />
            </button>
          ) : (
            <button
              type="button"
              onClick={handleSubmit}
              disabled={loading}
              className="flex items-center gap-2 rounded-xl bg-primary px-6 py-2 text-sm font-semibold text-primary-foreground disabled:opacity-50 shadow-lg shadow-primary/20"
            >
              <Zap className="h-4 w-4" /> {loading ? "Analyzing…" : "Submit & View Charts"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
