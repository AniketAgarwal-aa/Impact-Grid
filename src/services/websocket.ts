/**
 * Impact Grid v6.0 — Authenticated WebSocket Client
 * Supports heartbeat ping/pong, room subscriptions, and exponential backoff reconnect.
 */

import { getAccessToken } from "./api";

export type WSListener = (event: { type: string; payload: Record<string, unknown>; timestamp?: string }) => void;

class ImpactWebSocketClient {
  private ws: WebSocket | null = null;
  private userId: number | null = null;
  private listeners = new Set<WSListener>();
  private heartbeatTimer: number | null = null;
  private reconnectTimer: number | null = null;
  private attempts = 0;
  private intentionallyClosed = false;

  async connect(userId: number): Promise<void> {
    const token = getAccessToken();
    if (!token || !userId) return;
    if (this.ws && this.userId === userId && this.ws.readyState <= WebSocket.OPEN) {
      return;
    }

    this.intentionallyClosed = false;
    this.userId = userId;
    this.clearTimers();

    const apiBase = (import.meta.env.VITE_API_URL as string | undefined) || "/api";
    let ticket = "";
    try {
      const resp = await fetch(`${apiBase.replace(/\/$/, "")}/ws/ticket`, {
        method: "POST",
        credentials: "include",
        headers: {
          Authorization: `Bearer ${token}`,
          "X-Requested-With": "XMLHttpRequest",
        },
      });
      if (resp.ok) {
        const data = (await resp.json()) as { ticket?: string };
        ticket = data.ticket || "";
      }
    } catch {
      // fallback handled below
    }
    if (!ticket) {
      this.scheduleReconnect();
      return;
    }

    let wsUrl: string;
    if (apiBase.startsWith("http")) {
      const parsed = new URL(apiBase);
      const proto = parsed.protocol === "https:" ? "wss:" : "ws:";
      wsUrl = `${proto}//${parsed.host}/ws/${userId}?ticket=${encodeURIComponent(ticket)}`;
    } else {
      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      wsUrl = `${proto}//${window.location.host}/ws/${userId}?ticket=${encodeURIComponent(ticket)}`;
    }

    try {
      this.ws = new WebSocket(wsUrl);
    } catch {
      this.scheduleReconnect();
      return;
    }

    this.ws.onopen = () => {
      this.attempts = 0;
      this.heartbeatTimer = window.setInterval(() => {
        this.send("ping", {});
      }, 25000);
    };

    this.ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        this.listeners.forEach((fn) => fn(msg));
      } catch {
        // Ignore malformed frames
      }
    };

    this.ws.onclose = () => {
      this.clearTimers();
      this.ws = null;
      if (!this.intentionallyClosed) {
        this.scheduleReconnect();
      }
    };

    this.ws.onerror = () => {
      // onclose handles reconnect
    };
  }

  private scheduleReconnect(): void {
    if (this.intentionallyClosed || !this.userId) return;
    if (this.attempts >= 5) return;
    const delay = Math.min(30000, 1500 * Math.pow(2, this.attempts));
    this.attempts += 1;
    this.reconnectTimer = window.setTimeout(() => {
      if (this.userId) this.connect(this.userId);
    }, delay);
  }

  private clearTimers(): void {
    if (this.heartbeatTimer !== null) {
      window.clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }

  send(type: string, payload: Record<string, unknown> = {}): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type, payload }));
    }
  }

  joinRoom(room: string): void {
    this.send("join_room", { room });
  }

  leaveRoom(room: string): void {
    this.send("leave_room", { room });
  }

  subscribe(listener: WSListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  disconnect(): void {
    this.intentionallyClosed = true;
    this.userId = null;
    this.clearTimers();
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }
}

export const wsClient = new ImpactWebSocketClient();
