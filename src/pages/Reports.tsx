import { useEffect, useState } from "react";
import { api } from "@/services/api";
import { toast } from "@/components/common/Toast";
import { FileBarChart, Download, CalendarClock, Plus, Play, Trash2 } from "lucide-react";
import { useCurrencyStore } from "@/stores/currencyStore";
import { useAuthStore } from "@/stores/authStore";
import { ViewportModal } from "@/components/common/ViewportModal";

interface ProjectItem {
  id: number;
  name: string;
  requirements_count: number;
}

interface ProjectReport {
  generated_at?: string;
  project: {
    id: number;
    name: string;
    status: string;
    stage: string;
    currency: string;
    team_size: number;
    budget: number;
    initial_duration: number;
  };
  summary: {
    total_requirements: number;
    total_change_requests: number;
    total_analyses: number;
    average_risk_score: number;
    total_cost_increase: number;
    total_time_increase_days: number;
    members_count: number;
    change_requests_by_status: Record<string, number>;
  };
}

interface ScheduledReportItem {
  id: number;
  name: string;
  frequency: string;
  format: string;
  recipients: string[];
  last_run_at: string | null;
}

export default function Reports() {
  const { user } = useAuthStore();
  const canManageSchedule = user?.role === "admin" || user?.role === "project_manager";
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [selectedProject, setSelectedProject] = useState<number | null>(null);
  const [report, setReport] = useState<ProjectReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);
  const { format, convert } = useCurrencyStore();

  const [scheduledReports, setScheduledReports] = useState<ScheduledReportItem[]>([]);
  const [showScheduleModal, setShowScheduleModal] = useState(false);
  const [scheduleForm, setScheduleForm] = useState({
    name: "",
    frequency: "weekly",
    format: "pdf",
    recipients: "",
  });

  const loadScheduled = () => {
    if (!canManageSchedule) return;
    api
      .getScheduledReports()
      .then((d) => setScheduledReports(d as unknown as ScheduledReportItem[]))
      .catch(() => { });
  };

  useEffect(() => {
    api
      .getProjects()
      .then((d) => setProjects(d as unknown as ProjectItem[]))
      .catch(() => { });
    loadScheduled();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canManageSchedule]);

  const loadReport = async (pid: number) => {
    setSelectedProject(pid);
    setLoading(true);
    try {
      const r = await api.getProjectReport(pid);
      setReport(r as unknown as ProjectReport);
    } catch (err: unknown) {
      toast.error((err as Error).message || "Failed to load report");
    } finally {
      setLoading(false);
    }
  };

  const handleExport = async (fmt: "csv" | "xlsx" | "pdf") => {
    if (!selectedProject) return;
    setExporting(fmt);
    try {
      await api.exportProjectReport(selectedProject, fmt);
      toast.success(`Exported ${fmt.toUpperCase()} report`);
    } catch (err: unknown) {
      toast.error((err as Error).message || "Export failed");
    } finally {
      setExporting(null);
    }
  };

  const handleCreateSchedule = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      const recips = scheduleForm.recipients
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      await api.createScheduledReport({
        name: scheduleForm.name,
        frequency: scheduleForm.frequency,
        format: scheduleForm.format,
        recipients: recips,
      });
      toast.success("Scheduled report created");
      setShowScheduleModal(false);
      setScheduleForm({ name: "", frequency: "weekly", format: "pdf", recipients: "" });
      loadScheduled();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Failed to create schedule");
    }
  };

  const handleRunSchedule = async (id: number) => {
    try {
      await api.runScheduledReport(id);
      toast.success("Scheduled report executed");
      loadScheduled();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Execution failed");
    }
  };

  const handleDeleteSchedule = async (id: number) => {
    try {
      await api.deleteScheduledReport(id);
      toast.success("Schedule removed");
      loadScheduled();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Delete failed");
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold flex items-center gap-2">
          <FileBarChart className="h-6 w-6 text-primary" /> Reports & Exports
        </h1>
        <p className="text-sm text-muted-foreground mt-1">
          Generate auditable PDF, CSV, and Excel reports with project baselines, units, and assumptions.
        </p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-6">
          <div className="rounded-2xl border border-border bg-card p-5">
            <h3 className="font-semibold mb-3">Select a Project</h3>
            {projects.length === 0 ? (
              <p className="text-sm text-muted-foreground">No projects available.</p>
            ) : (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {projects.map((p) => (
                  <button
                    key={p.id}
                    onClick={() => loadReport(p.id)}
                    className={`rounded-xl border p-3 text-left text-sm transition-all ${selectedProject === p.id ? "border-primary bg-primary/5" : "border-border hover:border-primary/30"}`}
                  >
                    <div className="font-medium">{p.name}</div>
                    <div className="text-xs text-muted-foreground">{p.requirements_count} reqs</div>
                  </button>
                ))}
              </div>
            )}
          </div>

          {loading && <p className="text-center text-muted-foreground py-8">Loading report data...</p>}

          {report && (
            <div className="space-y-4">
              <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
                <div>
                  <h2 className="text-lg font-semibold">Report: {report.project.name}</h2>
                  <p className="text-xs text-muted-foreground">
                    Stage: {report.project.stage} · Currency: {report.project.currency}
                  </p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {(["pdf", "csv", "xlsx"] as const).map((fmt) => (
                    <button
                      key={fmt}
                      onClick={() => handleExport(fmt)}
                      disabled={exporting !== null}
                      className="flex items-center gap-1.5 rounded-xl border border-border px-3 py-1.5 text-sm hover:bg-accent disabled:opacity-50"
                    >
                      <Download className="h-4 w-4" />
                      {exporting === fmt ? "Exporting..." : fmt.toUpperCase()}
                    </button>
                  ))}
                </div>
              </div>

              <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                {[
                  ["Requirements", report.summary.total_requirements],
                  ["Change Requests", report.summary.total_change_requests],
                  ["Analyses", report.summary.total_analyses],
                  ["Avg Risk", `${report.summary.average_risk_score}/100`],
                ].map(([label, val], i) => (
                  <div key={i} className="rounded-2xl border border-border bg-card p-4 text-center">
                    <div className="text-xl font-bold">{val}</div>
                    <div className="text-xs text-muted-foreground">{label}</div>
                  </div>
                ))}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="rounded-2xl border border-border bg-card p-4">
                  <div className="text-lg font-bold">
                    {format(convert(report.summary.total_cost_increase, report.project.currency))}
                  </div>
                  <div className="text-xs text-muted-foreground">Total Estimated Cost Increase</div>
                </div>
                <div className="rounded-2xl border border-border bg-card p-4">
                  <div className="text-lg font-bold">{report.summary.total_time_increase_days} days</div>
                  <div className="text-xs text-muted-foreground">Total Estimated Time Increase</div>
                </div>
              </div>
            </div>
          )}
        </div>

        {canManageSchedule && (
          <div className="space-y-6">
            <div className="rounded-2xl border border-border bg-card p-5">
              <div className="flex items-center justify-between mb-4">
                <h3 className="font-semibold flex items-center gap-2">
                  <CalendarClock className="h-5 w-5 text-blue-500" /> Scheduled Reports
                </h3>
                <button
                  onClick={() => setShowScheduleModal(true)}
                  aria-label="Create scheduled report"
                  className="text-primary p-1.5 hover:bg-primary/10 rounded-lg"
                >
                  <Plus className="h-4 w-4" />
                </button>
              </div>

              <div className="space-y-3">
                {scheduledReports.length === 0 ? (
                  <p className="text-sm text-muted-foreground text-center py-4">No scheduled reports.</p>
                ) : (
                  scheduledReports.map((sr) => (
                    <div key={sr.id} className="p-3 border border-border rounded-xl flex items-start justify-between gap-2">
                      <div>
                        <div className="font-medium text-sm">{sr.name}</div>
                        <div className="text-xs text-muted-foreground capitalize">
                          {sr.frequency} · {sr.format.toUpperCase()}
                        </div>
                        {sr.last_run_at && (
                          <div className="text-[11px] text-muted-foreground mt-0.5">
                            Last run: {new Date(sr.last_run_at).toLocaleDateString()}
                          </div>
                        )}
                      </div>
                      <div className="flex gap-1">
                        <button
                          onClick={() => handleRunSchedule(sr.id)}
                          aria-label={`Run ${sr.name}`}
                          className="p-1.5 rounded-lg text-emerald-500 hover:bg-emerald-500/10"
                        >
                          <Play className="h-3.5 w-3.5" />
                        </button>
                        <button
                          onClick={() => handleDeleteSchedule(sr.id)}
                          aria-label={`Delete ${sr.name}`}
                          className="p-1.5 rounded-lg text-red-500 hover:bg-red-500/10"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      <ViewportModal
        open={showScheduleModal}
        onClose={() => setShowScheduleModal(false)}
        maxWidth="max-w-md"
        title="Schedule Automated Report"
      >
        <h2 className="text-lg font-bold mb-4">Schedule Report</h2>
        <form onSubmit={handleCreateSchedule} className="space-y-4">
          <input
            required
            placeholder="Report name"
            value={scheduleForm.name}
            onChange={(e) => setScheduleForm({ ...scheduleForm, name: e.target.value })}
            className="w-full rounded-xl border border-border bg-background px-4 py-2.5 text-sm"
          />
          <div className="grid grid-cols-2 gap-3">
            <select
              value={scheduleForm.frequency}
              onChange={(e) => setScheduleForm({ ...scheduleForm, frequency: e.target.value })}
              className="rounded-xl border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
            </select>
            <select
              value={scheduleForm.format}
              onChange={(e) => setScheduleForm({ ...scheduleForm, format: e.target.value })}
              className="rounded-xl border border-border bg-background px-3 py-2 text-sm"
            >
              <option value="pdf">PDF</option>
              <option value="csv">CSV</option>
              <option value="xlsx">Excel (XLSX)</option>
            </select>
          </div>
          <input
            placeholder="Recipient emails (comma-separated)"
            value={scheduleForm.recipients}
            onChange={(e) => setScheduleForm({ ...scheduleForm, recipients: e.target.value })}
            className="w-full rounded-xl border border-border bg-background px-4 py-2.5 text-sm"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowScheduleModal(false)}
              className="rounded-xl border border-border px-4 py-2 text-sm"
            >
              Cancel
            </button>
            <button
              type="submit"
              className="rounded-xl bg-primary px-5 py-2 text-sm font-semibold text-primary-foreground"
            >
              Save Schedule
            </button>
          </div>
        </form>
      </ViewportModal>
    </div>
  );
}
