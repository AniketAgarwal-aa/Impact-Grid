/**
 * Impact Grid v6.0 - Main Responsive Layout
 */
import { Outlet } from "react-router-dom";
import Sidebar from "./Sidebar";
import Navbar from "./Navbar";
import { useEffect, useState } from "react";
import { useCurrencyStore } from "@/stores/currencyStore";
import { useThemeStore } from "@/stores/themeStore";
import { useAuthStore } from "@/stores/authStore";
import { wsClient } from "@/services/websocket";
import { useNotificationStore } from "@/stores/notificationStore";
import { api } from "@/services/api";

export default function Layout() {
  const { fetchExchangeRate } = useCurrencyStore();
  const { theme } = useThemeStore();
  const { user } = useAuthStore();
  const { setItems } = useNotificationStore();
  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    fetchExchangeRate();
  }, [fetchExchangeRate]);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
  }, [theme]);

  useEffect(() => {
    if (!user?.id) return;
    wsClient.connect(user.id);
    const unsub = wsClient.subscribe((ev) => {
      if (ev.type === "notification") {
        api.getNotifications().then((d) => setItems(Array.isArray(d) ? d as never[] : [])).catch(() => {});
      }
    });
    return () => {
      unsub();
      wsClient.disconnect();
    };
  }, [user?.id, setItems]);

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-primary focus:px-3 focus:py-2 focus:text-primary-foreground"
      >
        Skip to main content
      </a>
      <Sidebar mobileOpen={mobileNavOpen} onCloseMobile={() => setMobileNavOpen(false)} />
      <div className="flex flex-1 flex-col overflow-hidden min-w-0">
        <Navbar onOpenMobileNav={() => setMobileNavOpen(true)} />
        <main id="main-content" className="flex-1 overflow-y-auto p-4 sm:p-6">
          <div className="mx-auto max-w-7xl animate-fade-in">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}
