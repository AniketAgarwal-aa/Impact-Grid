import { describe, expect, it, vi } from "vitest";
import { api, getAccessToken, setAccessToken } from "@/services/api";
import { useCurrencyStore } from "@/stores/currencyStore";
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
});
