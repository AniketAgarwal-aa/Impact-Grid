import { useEffect, useState } from "react";
import { api } from "@/services/api";
import { toast } from "@/components/common/Toast";
import { Webhook, Plus, Trash2, CheckCircle2, XCircle, Play } from "lucide-react";

interface WebhookItem {
  id: number;
  name: string;
  type: string;
  url: string;
  events: string[];
  enabled: boolean;
  created_at?: string;
}

export default function AdminIntegrations() {
  const [webhooks, setWebhooks] = useState<WebhookItem[]>([]);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({
    name: "",
    provider: "slack",
    event_type: "change_request.created",
    target_url: "",
    secret_token: "",
  });
  const [testing, setTesting] = useState<number | null>(null);

  useEffect(() => {
    load();
  }, []);

  const load = async () => {
    try {
      const data = await api.getWebhooks();
      setWebhooks(data as unknown as WebhookItem[]);
    } catch (err: unknown) {
      toast.error((err as Error).message || "Failed to load webhooks");
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createWebhook({
        name: form.name.trim() || `${form.provider} webhook`,
        type: form.provider,
        url: form.target_url.trim(),
        events: form.event_type === "*" ? [] : [form.event_type],
        secret: form.secret_token.trim() || undefined,
        enabled: true,
      });
      toast.success("Webhook configured");
      setShowForm(false);
      setForm({ name: "", provider: "slack", event_type: "change_request.created", target_url: "", secret_token: "" });
      load();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Failed to create webhook");
    }
  };

  const handleDelete = async (id: number) => {
    try {
      await api.deleteWebhook(id);
      toast.success("Webhook deleted");
      load();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Delete failed");
    }
  };

  const handleTest = async (id: number) => {
    try {
      setTesting(id);
      const res = (await api.testWebhook(id)) as { success?: boolean; error?: string };
      if (res.success === false) {
        toast.warning(res.error || "Webhook delivery did not succeed (target unreachable)");
      } else {
        toast.success("Test payload sent successfully");
      }
      load();
    } catch (err: unknown) {
      toast.error((err as Error).message || "Test failed");
    } finally {
      setTesting(null);
    }
  };

  const providers = ["slack", "jira", "github", "zapier", "generic"];
  const events = ["change_request.created", "change_request.approved", "change_request.rejected", "analysis.completed", "comment.created"];

  return (
    <div className="space-y-6 max-w-5xl mx-auto">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold flex items-center gap-2">
            <Webhook className="h-6 w-6 text-primary" /> Integrations & Webhooks
          </h1>
          <p className="text-sm text-muted-foreground">
            Configure SSRF-validated, HMAC-signed outbound webhooks for Jira, Slack, GitHub, and Zapier.
          </p>
        </div>
        <button
          onClick={() => setShowForm(true)}
          className="flex items-center gap-2 bg-primary text-primary-foreground px-4 py-2 rounded-xl text-sm font-medium"
        >
          <Plus className="h-4 w-4" /> Add Webhook
        </button>
      </div>

      {showForm && (
        <form onSubmit={handleCreate} className="rounded-2xl border border-border bg-card p-6 space-y-4">
          <h3 className="font-semibold">Configure Webhook</h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div className="md:col-span-2">
              <label className="text-xs text-muted-foreground block mb-1">Webhook Name</label>
              <input
                type="text"
                placeholder="e.g. Engineering Slack Alerts"
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            </div>
            <div>
              <label className="text-xs text-muted-foreground block mb-1">Provider</label>
              <select
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm capitalize"
                value={form.provider}
                onChange={(e) => setForm({ ...form, provider: e.target.value })}
              >
                {providers.map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </select>
            </div>
            <div>
              <label className="text-xs text-muted-foreground block mb-1">Event Type</label>
              <select
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
                value={form.event_type}
                onChange={(e) => setForm({ ...form, event_type: e.target.value })}
              >
                <option value="*">All Events (*)</option>
                {events.map((ev) => (
                  <option key={ev} value={ev}>{ev}</option>
                ))}
              </select>
            </div>
            <div className="md:col-span-2">
              <label className="text-xs text-muted-foreground block mb-1">Target URL (HTTPS recommended)</label>
              <input
                type="url"
                required
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
                placeholder="https://hooks.slack.com/services/..."
                value={form.target_url}
                onChange={(e) => setForm({ ...form, target_url: e.target.value })}
              />
            </div>
            <div className="md:col-span-2">
              <label className="text-xs text-muted-foreground block mb-1">Signing Secret (Optional)</label>
              <input
                type="text"
                className="w-full rounded-xl border border-border bg-background px-3 py-2 text-sm"
                placeholder="Used for X-ImpactGrid-Signature HMAC-SHA256"
                value={form.secret_token}
                onChange={(e) => setForm({ ...form, secret_token: e.target.value })}
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button type="button" onClick={() => setShowForm(false)} className="px-4 py-2 text-sm rounded-xl hover:bg-accent">
              Cancel
            </button>
            <button type="submit" className="px-4 py-2 text-sm bg-primary text-primary-foreground font-semibold rounded-xl">
              Save Config
            </button>
          </div>
        </form>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {webhooks.length === 0 && !showForm && (
          <div className="col-span-full py-12 text-center text-muted-foreground bg-card border border-border rounded-2xl">
            No webhooks configured. Click &ldquo;Add Webhook&rdquo; to integrate with external systems.
          </div>
        )}

        {webhooks.map((wh) => (
          <div key={wh.id} className="rounded-2xl border border-border bg-card p-5 relative overflow-hidden">
            <div className="flex justify-between items-start mb-3">
              <div>
                <div className="flex items-center gap-2">
                  <span className="capitalize font-semibold text-lg">{wh.name || wh.type}</span>
                  {wh.enabled ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-500" />
                  ) : (
                    <XCircle className="h-4 w-4 text-red-500" />
                  )}
                </div>
                <span className="text-xs text-muted-foreground uppercase">{wh.type}</span>
              </div>
              <div className="flex gap-2">
                <button
                  onClick={() => handleTest(wh.id)}
                  disabled={testing === wh.id}
                  className="p-1.5 text-muted-foreground hover:text-primary rounded-lg hover:bg-accent disabled:opacity-50"
                  title="Send Test Payload"
                >
                  <Play className={`h-4 w-4 ${testing === wh.id ? "animate-pulse" : ""}`} />
                </button>
                <button
                  onClick={() => handleDelete(wh.id)}
                  className="p-1.5 text-muted-foreground hover:text-red-500 rounded-lg hover:bg-accent"
                  aria-label={`Delete webhook ${wh.name}`}
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            </div>

            <div className="space-y-2 text-sm">
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground text-xs">Events:</span>
                <span className="font-mono bg-accent px-1.5 py-0.5 rounded text-xs">
                  {wh.events?.length ? wh.events.join(", ") : "*"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-muted-foreground text-xs">Target:</span>
                <span className="truncate max-w-[220px] text-xs" title={wh.url}>{wh.url}</span>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
