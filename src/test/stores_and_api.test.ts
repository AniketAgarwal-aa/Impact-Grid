import { describe, expect, it, vi } from "vitest";
import { api, APIError, getAccessToken, setAccessToken } from "@/services/api";
import { useAuthStore } from "@/stores/authStore";
import { useCurrencyStore } from "@/stores/currencyStore";
import { useNotificationStore } from "@/stores/notificationStore";
import { useThemeStore } from "@/stores/themeStore";

describe("Frontend stores and API client", () => {
  it("toggles and persists theme state on documentElement", () => {
    const store = useThemeStore.getState();
    store.setTheme("dark");
    expect(useThemeStore.getState().theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);

    store.toggleTheme();
    expect(useThemeStore.getState().theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });

  it("converts and formats currencies cleanly", () => {
    const store = useCurrencyStore.getState();
    store.setCurrency("USD");
    const converted = store.convert(8350, "INR");
    expect(Math.round(converted)).toBe(100);
    expect(store.format(100)).toContain("$");
    store.setCurrency("INR");
  });

  it("uses single-flight refresh lock when concurrent requests get 401 without localStorage tokens", async () => {
    setAccessToken("expired-access");

    let refreshCalls = 0;
    let projectCalls = 0;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/auth/refresh")) {
          refreshCalls += 1;
          return new Response(
            JSON.stringify({ access_token: "fresh-access" }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          );
        }
        projectCalls += 1;
        if (projectCalls <= 2) {
          return new Response(JSON.stringify({ detail: "Expired" }), {
            status: 401,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }),
    );

    await Promise.all([api.getProjects(), api.getProjects()]);
    expect(refreshCalls).toBe(1);
    expect(getAccessToken()).toBe("fresh-access");
    expect(localStorage.getItem("access_token")).toBeNull();
    expect(localStorage.getItem("refresh_token")).toBeNull();
  });

  it("manages authStore role helpers and clears in-memory token on logout", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ message: "ok" }), { status: 200 })),
    );
    const store = useAuthStore.getState();
    store.setToken("mem-token", "rt-unused", {
      id: 7,
      email: "pm@acme.com",
      full_name: "PM",
      role: "project_manager",
      company_id: 1,
      is_verified: true,
    });
    expect(getAccessToken()).toBe("mem-token");
    expect(useAuthStore.getState().isPM()).toBe(true);
    expect(useAuthStore.getState().isAdmin()).toBe(false);
    expect(useAuthStore.getState().canApprove()).toBe(true);

    await useAuthStore.getState().logout();
    expect(getAccessToken()).toBeNull();
    expect(useAuthStore.getState().isAuthenticated).toBe(false);
  });

  it("tracks unread notification counts across setItems, markReadLocal, and removeLocal", () => {
    const nStore = useNotificationStore.getState();
    nStore.setItems([
      { id: 1, title: "A", is_read: false },
      { id: 2, title: "B", is_read: true },
      { id: 3, title: "C", is_read: false },
    ]);
    expect(useNotificationStore.getState().count).toBe(2);
    nStore.markReadLocal(1);
    expect(useNotificationStore.getState().count).toBe(1);
    nStore.removeLocal(3);
    expect(useNotificationStore.getState().count).toBe(0);
    nStore.increment();
    expect(useNotificationStore.getState().count).toBe(1);
    nStore.reset();
    expect(useNotificationStore.getState().count).toBe(0);
  });

  it("throws typed APIError with backend detail on HTTP error responses", async () => {
    setAccessToken("valid-token");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ detail: "Project not found" }), { status: 404 })),
    );
    await expect(api.getProject(999)).rejects.toThrow(APIError);
    await expect(api.getProject(999)).rejects.toMatchObject({ status: 404, detail: "Project not found" });
  });
});
