/**
 * Impact Grid v6.0 - Centralized API Service
 * Includes single-flight refresh lock, clean query serialization, and authenticated file downloads.
 */

const BASE_URL = import.meta.env.VITE_API_URL || "/api";

export class APIError extends Error {
  constructor(
    public detail: string,
    public status: number,
  ) {
    super(detail);
    this.name = "APIError";
  }
}

type QueryParams = Record<string, string | number | boolean | undefined | null>;

function buildQuery(params?: QueryParams): string {
  if (!params) return "";
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  });
  const s = sp.toString();
  return s ? `?${s}` : "";
}

let inMemoryAccessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;

  refreshPromise = (async () => {
    try {
      const refreshResp = await fetch(`${BASE_URL}/auth/refresh`, {
        method: "POST",
        credentials: "include",
        headers: {
          "Content-Type": "application/json",
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify({}),
      });
      if (!refreshResp.ok) {
        inMemoryAccessToken = null;
        return null;
      }
      const data = await refreshResp.json();
      inMemoryAccessToken = data.access_token as string;
      return inMemoryAccessToken;
    } catch {
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

function hasAuthHint(): boolean {
  try {
    const raw = localStorage.getItem("impactsensei-auth-v5");
    if (!raw) return false;
    const parsed = JSON.parse(raw);
    return Boolean(parsed?.state?.isAuthenticated);
  } catch {
    return false;
  }
}

async function request<T>(
  endpoint: string,
  options: RequestInit = {},
): Promise<T> {
  if (!inMemoryAccessToken && !endpoint.startsWith("/auth/") && hasAuthHint()) {
    await refreshAccessToken();
  }
  const token = inMemoryAccessToken;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Requested-With": "XMLHttpRequest",
    ...(options.headers as Record<string, string>),
  };
  if (token) headers["Authorization"] = `Bearer ${token}`;

  let resp = await fetch(`${BASE_URL}${endpoint}`, {
    ...options,
    credentials: "include",
    headers,
  });

  if (resp.status === 401 && !endpoint.startsWith("/auth/login") && !endpoint.startsWith("/auth/refresh")) {
    const newToken = await refreshAccessToken();
    if (newToken) {
      headers["Authorization"] = `Bearer ${newToken}`;
      resp = await fetch(`${BASE_URL}${endpoint}`, {
        ...options,
        credentials: "include",
        headers,
      });
    } else if (inMemoryAccessToken === null && window.location.pathname !== "/login") {
      window.location.href = "/login";
      throw new APIError("Session expired", 401);
    }
  }

  if (!resp.ok) {
    let detail = `HTTP ${resp.status}`;
    try {
      const err = await resp.json();
      detail = err.detail || err.message || detail;
    } catch {
      // Fallback to HTTP status string
    }
    throw new APIError(detail, resp.status);
  }

  if (resp.status === 204 || resp.headers.get("content-length") === "0") {
    return {} as T;
  }
  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("text/csv") || ct.includes("application/pdf") || ct.includes("spreadsheetml")) {
    return resp.blob() as unknown as T;
  }
  return resp.json();
}

async function downloadBinary(endpoint: string, filename: string): Promise<void> {
  let token = inMemoryAccessToken;
  const headers: Record<string, string> = { "X-Requested-With": "XMLHttpRequest" };
  if (token) headers["Authorization"] = `Bearer ${token}`;
  let resp = await fetch(`${BASE_URL}${endpoint}`, { credentials: "include", headers });
  if (resp.status === 401) {
    token = await refreshAccessToken();
    if (token) {
      headers["Authorization"] = `Bearer ${token}`;
      resp = await fetch(`${BASE_URL}${endpoint}`, { credentials: "include", headers });
    }
  }
  if (!resp.ok) {
    throw new APIError(`Download failed (${resp.status})`, resp.status);
  }
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const get = <T>(url: string) => request<T>(url);
const post = <T>(url: string, body?: unknown) =>
  request<T>(url, {
    method: "POST",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
const put = <T>(url: string, body?: unknown) =>
  request<T>(url, {
    method: "PUT",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
const del = <T>(url: string) => request<T>(url, { method: "DELETE" });
const patchFn = <T>(url: string, body?: unknown) =>
  request<T>(url, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

export { get as apiGet, post as apiPost, del as apiDelete, patchFn as apiPatch, put as apiPut };

export type JsonRecord = Record<string, unknown>;

export const api = {
  get: <T = unknown>(url: string) => get<T>(url),
  post: <T = unknown>(url: string, body?: unknown) => post<T>(url, body),
  delete: <T = unknown>(url: string) => del<T>(url),
  patch: <T = unknown>(url: string, body?: unknown) => patchFn<T>(url, body),
  put: <T = unknown>(url: string, body?: unknown) => put<T>(url, body),

  // ── AUTH ──────────────────────────────────────────────
  login: (
    email: string,
    password: string | undefined,
    remember_me = false,
    tfa_code?: string,
    login_role?: string,
    tfa_mode = false,
  ) => post<JsonRecord>("/auth/login", { email, password, remember_me, tfa_code, login_role, tfa_mode }),
  register: (data: unknown) => post<JsonRecord>("/auth/register", data),
  logout: () => post<JsonRecord>("/auth/logout"),
  refreshToken: (refresh_token: string) => post<JsonRecord>("/auth/refresh", { refresh_token }),
  getMe: () => get<JsonRecord>("/auth/me"),
  updateProfile: (data: unknown) => put<JsonRecord>("/auth/me", data),
  changePassword: (data: unknown) => post<JsonRecord>("/auth/change-password", data),
  forgotPassword: (email: string) => post<JsonRecord>("/auth/forgot-password", { email }),
  resetPassword: (data: unknown) => post<JsonRecord>("/auth/reset-password", data),
  verifyEmail: (token: string) => post<JsonRecord>("/auth/verify-email", { token }),
  resendVerification: (email: string) => post<JsonRecord>("/auth/resend-verification", { email }),

  // ── PUBLIC ────────────────────────────────────────────
  getPublicSettings: () => get<JsonRecord>("/settings/public"),
  refreshCurrency: () => post<JsonRecord>("/currency/refresh"),
  health: () => get<JsonRecord>("/health"),

  // ── ADMIN — USERS ─────────────────────────────────────
  getAdminUsers: (params?: QueryParams) => get<JsonRecord>(`/admin/users${buildQuery(params)}`),
  createAdminUser: (data: unknown) => post<JsonRecord>("/admin/users", data),
  updateAdminUser: (id: number, data: unknown) => put<JsonRecord>(`/admin/users/${id}`, data),
  deleteAdminUser: (id: number) => del<JsonRecord>(`/admin/users/${id}`),
  updateUserRole: (id: number, role: string) => put<JsonRecord>(`/admin/users/${id}/role`, { role }),
  verifyUser: (id: number, role: string) => patchFn<JsonRecord>(`/admin/users/${id}/verify`, { role }),

  // ── ADMIN — COMPANIES ─────────────────────────────────
  getCompanies: (params?: QueryParams) => get<JsonRecord>(`/admin/companies${buildQuery(params)}`),
  getCompany: (id: number) => get<JsonRecord>(`/admin/companies/${id}`),
  createCompany: (data: unknown) => post<JsonRecord>("/admin/companies", data),
  updateCompany: (id: number, data: unknown) => put<JsonRecord>(`/admin/companies/${id}`, data),
  deleteCompany: (id: number) => del<JsonRecord>(`/admin/companies/${id}`),
  assignPMToCompany: (companyId: number, userId: number) =>
    post<JsonRecord>(`/admin/companies/${companyId}/assign-pm?user_id=${userId}`),

  // ── ADMIN — ANALYTICS / SETTINGS / AUDIT ─────────────
  getAdminOverview: () => get<JsonRecord>("/admin/analytics/overview"),
  getAdminUserAnalytics: (period = "month") => get<JsonRecord>(`/admin/analytics/users?period=${period}`),
  getAdminProjectAnalytics: () => get<JsonRecord>("/admin/analytics/projects"),
  getAuditLogs: (params?: QueryParams) => get<JsonRecord>(`/admin/audit-logs${buildQuery(params)}`),
  getSettings: () => get<JsonRecord[]>("/admin/settings"),
  updateSetting: (key: string, value: string) =>
    put<JsonRecord>(`/admin/settings/${encodeURIComponent(key)}`, { value }),

  // ── PROJECTS ──────────────────────────────────────────
  getProjects: (params?: QueryParams) => get<JsonRecord[]>(`/projects${buildQuery(params)}`),
  createProject: (data: unknown) => post<JsonRecord>("/projects", data),
  getProject: (id: number) => get<JsonRecord>(`/projects/${id}`),
  updateProject: (id: number, data: unknown) => put<JsonRecord>(`/projects/${id}`, data),
  deleteProject: (id: number) => del<JsonRecord>(`/projects/${id}`),
  getProjectMembers: (id: number) => get<JsonRecord[]>(`/projects/${id}/members`),
  addProjectMember: (id: number, data: unknown) => post<JsonRecord>(`/projects/${id}/members`, data),
  removeProjectMember: (projectId: number, userId: number) =>
    del<JsonRecord>(`/projects/${projectId}/members/${userId}`),
  linkProjectClient: (projectId: number, data: unknown) =>
    post<JsonRecord>(`/projects/${projectId}/clients`, data),
  getProjectAnalytics: (id: number) => get<JsonRecord>(`/projects/${id}/analytics`),

  // ── REQUIREMENTS & DEPENDENCIES ───────────────────────
  getRequirements: (params?: QueryParams) => get<JsonRecord[]>(`/requirements${buildQuery(params)}`),
  createRequirement: (data: unknown) => post<JsonRecord>("/requirements", data),
  updateRequirement: (id: number, data: unknown) => put<JsonRecord>(`/requirements/${id}`, data),
  deleteRequirement: (id: number) => del<JsonRecord>(`/requirements/${id}`),
  getRequirementDependencies: (reqId: number) => get<JsonRecord[]>(`/requirements/${reqId}/dependencies`),
  addRequirementDependency: (reqId: number, data: unknown) =>
    post<JsonRecord>(`/requirements/${reqId}/dependencies`, data),
  deleteRequirementDependency: (reqId: number, depId: number) =>
    del<JsonRecord>(`/requirements/${reqId}/dependencies/${depId}`),

  // ── CHANGE REQUESTS ───────────────────────────────────
  getChangeRequests: (params?: QueryParams) =>
    get<JsonRecord[]>(`/change-requests${buildQuery(params)}`),
  getChangeRequest: (id: number) => get<JsonRecord>(`/change-requests/${id}`),
  submitChangeRequest: (id: number) => post<JsonRecord>(`/change-requests/${id}/submit`),
  approveChangeRequest: (id: number, comment?: string) =>
    post<JsonRecord>(`/change-requests/${id}/approve`, { comment }),
  rejectChangeRequest: (id: number, reason?: string) =>
    post<JsonRecord>(`/change-requests/${id}/reject`, { comment: reason }),

  // ── ANALYSIS & EXPORTS ────────────────────────────────
  runAnalysis: (data: unknown, engineVersion = "6.0") =>
    post<JsonRecord>(`/analyze?engine_version=${encodeURIComponent(engineVersion)}`, data),
  getAnalysis: (id: number) => get<JsonRecord>(`/analyses/${id}`),
  exportAnalysis: (id: number, format: "csv" | "xlsx" | "pdf") =>
    downloadBinary(`/analyses/${id}/export?format=${format}`, `analysis_${id}.${format}`),

  // ── SCENARIOS & MONTE CARLO SIMULATION ────────────────
  getScenarios: (params?: QueryParams) => get<JsonRecord[]>(`/scenarios${buildQuery(params)}`),
  createScenario: (data: unknown) => post<JsonRecord>("/scenarios", data),
  updateScenario: (id: number, data: unknown) => put<JsonRecord>(`/scenarios/${id}`, data),
  deleteScenario: (id: number) => del<JsonRecord>(`/scenarios/${id}`),
  compareScenarios: (ids: number[]) => post<JsonRecord>("/scenarios/compare", { scenario_ids: ids }),
  runSimulation: (data: unknown) => post<JsonRecord>("/scenarios/simulate", data),
  evaluatePareto: (ids: number[]) => post<JsonRecord>("/scenarios/pareto", { scenario_ids: ids }),

  // ── GRAPH, REPO INTELLIGENCE, OUTCOMES & ML ───────────
  getProjectGraph: (projectId: number, modules = "") =>
    get<JsonRecord>(`/graph/project/${projectId}${modules ? `?modules=${encodeURIComponent(modules)}` : ""}`),
  analyzeRepository: (data: unknown) => post<JsonRecord>("/repo-intel/analyze", data),
  analyzePullRequest: (data: unknown) => post<JsonRecord>("/repo-intel/analyze-pr", data),
  getRepositorySnapshot: (projectId: number) => get<JsonRecord>(`/repo-intel/project/${projectId}`),
  createProjectSnapshot: (projectId: number, data: { label: string; trigger?: string }) =>
    post<JsonRecord>(`/twin/projects/${projectId}/snapshots`, data),
  listProjectSnapshots: (projectId: number) => get<JsonRecord[]>(`/twin/projects/${projectId}/snapshots`),
  compareProjectSnapshots: (projectId: number, fromId: number, toId: number) =>
    get<JsonRecord>(`/twin/projects/${projectId}/snapshots/compare?from_id=${fromId}&to_id=${toId}`),
  getStaleAnalyses: (projectId: number) => get<JsonRecord>(`/twin/projects/${projectId}/stale-analyses`),
  auditProjectRequirements: (projectId: number) =>
    get<JsonRecord>(`/twin/projects/${projectId}/requirements/quality-audit`),
  importProjectRequirements: (projectId: number, data: unknown) =>
    post<JsonRecord>(`/twin/projects/${projectId}/requirements/import`, data),
  askAssistant: (projectId: number, question: string) =>
    post<JsonRecord>("/assistant/query", { project_id: projectId, question }),
  getPortfolioSummary: () => get<JsonRecord>("/analytics/portfolio"),
  getOutcomes: (projectId?: number) =>
    get<JsonRecord>(`/outcomes${projectId ? `?project_id=${projectId}` : ""}`),
  recordOutcome: (data: unknown) => post<JsonRecord>("/outcomes", data),
  verifyOutcome: (outcomeId: number) => post<JsonRecord>(`/outcomes/${outcomeId}/verify`),
  getCalibration: (projectId: number) => get<JsonRecord>(`/outcomes/calibration/${projectId}`),
  getMLModels: () => get<JsonRecord>("/ml/models"),
  getMLEvaluation: () => get<JsonRecord>("/ml/evaluation"),
  findSimilarChanges: (query: string, top_k = 5) =>
    post<JsonRecord>("/ml/similarity", { query, top_k }),
  predictHybrid: (data: unknown) => post<JsonRecord>("/ml/predict-hybrid", data),

  // ── COMMENTS ──────────────────────────────────────────
  getComments: (entityType: string, entityId: number) =>
    get<JsonRecord[]>(`/comments/${entityType}/${entityId}`),
  addComment: (data: unknown) => post<JsonRecord>("/comments", data),
  updateComment: (id: number, content: string) => put<JsonRecord>(`/comments/${id}`, { content }),
  deleteComment: (id: number) => del<JsonRecord>(`/comments/${id}`),

  // ── NOTIFICATIONS ─────────────────────────────────────
  getNotifications: () => get<JsonRecord[]>("/notifications"),
  markNotificationRead: (id: number) => put<JsonRecord>(`/notifications/${id}/read`),
  markNotificationUnread: (id: number) => put<JsonRecord>(`/notifications/${id}/unread`),
  markAllRead: () => put<JsonRecord>("/notifications/read-all"),
  deleteNotification: (id: number) => del<JsonRecord>(`/notifications/${id}`),

  // ── REPORTS ───────────────────────────────────────────
  getProjectReport: (id: number) => get<JsonRecord>(`/reports/project/${id}`),
  exportProjectReport: (id: number, format: "csv" | "xlsx" | "pdf") =>
    downloadBinary(`/reports/project/${id}/export?format=${format}`, `project_report_${id}.${format}`),
  getTeamReport: () => get<JsonRecord>("/reports/team"),
  getAnalysisReport: (id: number) => get<JsonRecord>(`/reports/analysis/${id}`),

  // ── TEMPLATES ─────────────────────────────────────────
  getTemplates: () => get<JsonRecord[]>("/templates"),
  createTemplate: (data: unknown) => post<JsonRecord>("/templates", data),
  updateTemplate: (id: number, data: unknown) => put<JsonRecord>(`/templates/${id}`, data),
  deleteTemplate: (id: number) => del<JsonRecord>(`/templates/${id}`),
  applyTemplate: (id: number, variables?: unknown) =>
    post<JsonRecord>(`/templates/${id}/apply`, { variables }),

  // ── 2FA (TOTP) ────────────────────────────────────────
  setup2FA: () => post<JsonRecord>("/auth/2fa/setup"),
  verify2FA: (code: string) => post<JsonRecord>("/auth/2fa/verify", { code }),
  disable2FA: (code: string) => post<JsonRecord>("/auth/2fa/disable", { code }),
  get2FAStatus: () => get<JsonRecord>("/auth/2fa/status"),
  getBackupCodes: () => get<JsonRecord>("/auth/2fa/backup-codes"),

  // ── ANALYTICS ─────────────────────────────────────────
  getPredictions: (weeks = 6, project_id?: number) =>
    get<JsonRecord>(`/analytics/predictions?weeks=${weeks}${project_id ? `&project_id=${project_id}` : ""}`),
  getAnomalies: (project_id?: number, threshold = 2.0) =>
    get<JsonRecord>(`/analytics/anomalies?threshold=${threshold}${project_id ? `&project_id=${project_id}` : ""}`),
  getUsageAnalytics: (period = "month") => get<JsonRecord>(`/analytics/usage?period=${period}`),
  getSprintForecast: (sprints = 4, project_id?: number) =>
    get<JsonRecord>(`/analytics/forecast/sprints?sprints=${sprints}${project_id ? `&project_id=${project_id}` : ""}`),
  analyzeSentiment: (text: string) => post<JsonRecord>("/analytics/sentiment", { text }),
  getThreadSentiment: (entityType: string, entityId: number) =>
    get<JsonRecord>(`/analytics/sentiment/thread/${entityType}/${entityId}`),

  // ── WEBHOOKS ──────────────────────────────────────────
  getWebhooks: () => get<JsonRecord[]>("/integrations/webhooks"),
  createWebhook: (data: unknown) => post<JsonRecord>("/integrations/webhooks", data),
  deleteWebhook: (id: number) => del<JsonRecord>(`/integrations/webhooks/${id}`),
  testWebhook: (id: number) => post<JsonRecord>(`/integrations/webhooks/${id}/test`, {}),

  // ── PROJECT MANAGEMENT (Sprints, Gantt, SLA, Roadmap) ─
  getSprints: (projectId: number) => get<JsonRecord[]>(`/sprints/${projectId}`),
  createSprint: (data: unknown) => post<JsonRecord>("/sprints", data),
  getSprintTasks: (sprintId: number) => get<JsonRecord[]>(`/sprints/${sprintId}/tasks`),
  createSprintTask: (sprintId: number, data: unknown) =>
    post<JsonRecord>(`/sprints/${sprintId}/tasks`, data),
  updateSprintTask: (sprintId: number, taskId: number, data: unknown) =>
    put<JsonRecord>(`/sprints/${sprintId}/tasks/${taskId}`, data),
  getGantt: (projectId: number) => get<JsonRecord>(`/gantt/${projectId}`),
  getBurndown: (sprintId: number) => get<JsonRecord>(`/burndown/${sprintId}`),
  getRoadmap: (companyId: number) => get<JsonRecord>(`/roadmap/${companyId}`),
  getSLADashboard: () => get<JsonRecord>("/sla/dashboard"),
  getSLAConfig: () => get<JsonRecord[]>("/sla/config"),
  updateSLAConfig: (data: unknown) => post<JsonRecord>("/sla/config", data),
  getSurveys: (projectId: number) => get<JsonRecord>(`/satisfaction/${projectId}`),
  submitSurvey: (projectId: number, data: unknown) => post<JsonRecord>(`/satisfaction/${projectId}`, data),

  // ── SCHEDULED REPORTS ─────────────────────────────────
  getScheduledReports: () => get<JsonRecord[]>("/reports/scheduled"),
  createScheduledReport: (data: unknown) => post<JsonRecord>("/reports/scheduled", data),
  updateScheduledReport: (id: number, data: unknown) => put<JsonRecord>(`/reports/scheduled/${id}`, data),
  deleteScheduledReport: (id: number) => del<JsonRecord>(`/reports/scheduled/${id}`),
  runScheduledReport: (id: number) => post<JsonRecord>(`/reports/scheduled/${id}/run`),

  // ── SECURITY SETTINGS (Admin) ─────────────────────────
  getIPWhitelist: () => get<JsonRecord[]>("/admin/ip-whitelist"),
  addIPWhitelist: (data: unknown) => post<JsonRecord>("/admin/ip-whitelist", data),
  removeIPWhitelist: (id: number) => del<JsonRecord>(`/admin/ip-whitelist/${id}`),
  getEncryptionStatus: () => get<JsonRecord>("/admin/encryption/status"),
  rotateEncryptionKey: () => post<JsonRecord>("/admin/encryption/rotate-key", {}),

  // ── GITHUB REPO INTELLIGENCE & SCENARIO EXPORT ────────
  registerGithubRepo: (data: { project_id: number; repo_full_name: string; default_branch?: string; token?: string }) =>
    post<JsonRecord>("/repo-intel/github/register", data),
  getGithubConnection: (projectId: number) =>
    get<JsonRecord>(`/repo-intel/github/${projectId}/connection`),
  getGithubBranches: (projectId: number) =>
    get<JsonRecord>(`/repo-intel/github/${projectId}/branches`),
  getGithubPulls: (projectId: number, state = "open") =>
    get<JsonRecord>(`/repo-intel/github/${projectId}/pulls?state=${state}`),
  analyzeGithubPr: (projectId: number, prNumber: number) =>
    post<JsonRecord>(`/repo-intel/github/${projectId}/analyze-pr`, { pr_number: prNumber }),
  exportScenariosCsv: () =>
    downloadBinary("/scenarios/export?format=csv", "impact_grid_scenarios.csv"),
  simulateMultiple: (projectId: number, changeRequestIds: number[]) =>
    post<JsonRecord>("/scenarios/simulate-multi", {
      project_id: projectId,
      change_request_ids: changeRequestIds,
    }),
  computeCpmSchedule: (
    projectId: number,
    tasks: Array<{ id: string; duration_hours: number; depends_on: string[] }>,
  ) =>
    post<JsonRecord>("/scenarios/cpm-schedule", {
      project_id: projectId,
      tasks,
    }),
  computeRcpspSchedule: (
    projectId: number,
    tasks: Array<{ id: string; duration_hours: number; depends_on: string[] }>,
    maxParallelTasks = 2,
    delayCostPerDay = 0,
  ) =>
    post<JsonRecord>("/scenarios/rcpsp-schedule", {
      project_id: projectId,
      tasks,
      max_parallel_tasks: maxParallelTasks,
      delay_cost_per_day: delayCostPerDay,
    }),
  diffArchitecture: (projectId: number) =>
    post<JsonRecord>("/repo-intel/architecture-diff", { project_id: projectId }),
  checkArchitecturePolicies: (projectId: number) =>
    post<JsonRecord>("/repo-intel/policy-check", { project_id: projectId }),
};
