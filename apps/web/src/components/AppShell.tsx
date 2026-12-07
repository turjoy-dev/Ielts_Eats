"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import {
  BookMarked,
  BookOpen,
  CalendarCheck,
  ClipboardCheck,
  Cpu,
  Database,
  GraduationCap,
  Headphones,
  LayoutDashboard,
  Menu,
  Mic,
  PenTool,
  Settings,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { api, type HealthResponse } from "@/lib/api";

const NAV_ITEMS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard, badge: null },
  { href: "/planner", label: "Study Planner", icon: CalendarCheck, badge: null },
  { href: "/mistakes", label: "Mistake Bank", icon: ShieldAlert, badge: null },
  { href: "/mock-exam", label: "Full Mock Exam", icon: ClipboardCheck, badge: null },
  { href: "/vocab-course", label: "1–3–7 Vocab Course", icon: Sparkles, badge: "3D" },
  { href: "/vocabulary", label: "Band 8–9 Vocab", icon: BookMarked, badge: null },
  { href: "/speaking", label: "AI Speaking", icon: Mic, badge: null },
  { href: "/writing", label: "AI Writing", icon: PenTool, badge: null },
  { href: "/reading", label: "Reading CBT", icon: BookOpen, badge: null },
  { href: "/listening", label: "Listening CBT", icon: Headphones, badge: null },
  { href: "/factory", label: "Mock Factory", icon: Database, badge: null },
  { href: "/settings", label: "Settings", icon: Settings, badge: null },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [apiError, setApiError] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileMenuOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileMenuOpen]);

  useEffect(() => {
    let active = true;
    let inFlight = false;
    const poll = async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const res = await api.getHealth();
        if (active) {
          setHealth(res);
          setApiError(false);
        }
      } catch {
        if (active) setApiError(true);
      } finally {
        inFlight = false;
      }
    };
    const onRefresh = () => {
      void poll();
    };
    void poll();
    const timer = setInterval(poll, 20000);
    window.addEventListener("ielts:health-refresh", onRefresh);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener("ielts:health-refresh", onRefresh);
    };
  }, []);

  const renderSidebarBody = () => (
    <>
      <div>
        <div className="px-5 py-5 border-b border-slate-100 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center shadow-sm">
              <GraduationCap className="h-5 w-5" />
            </div>
            <div>
              <div className="font-bold text-slate-900 tracking-tight leading-tight">IELTS Eats</div>
              <div className="text-xs text-slate-500">100% Free IELTS Prep</div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            aria-label="Close navigation menu"
            className="md:hidden min-h-[40px] min-w-[40px] flex items-center justify-center rounded-lg text-slate-600 hover:bg-slate-100 cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <nav className="p-3 space-y-1" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive =
              item.href === "/"
                ? pathname === "/"
                : pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={isActive ? "page" : undefined}
                className={`relative flex items-center gap-3 px-3.5 py-2.5 min-h-[40px] rounded-xl text-sm font-medium transition-colors cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-600 ${
                  isActive
                    ? "bg-indigo-50 text-indigo-800 font-semibold shadow-2xs before:absolute before:left-0 before:top-2 before:bottom-2 before:w-1 before:rounded-full before:bg-indigo-600"
                    : "text-slate-600 hover:bg-slate-100/90 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="flex-1 truncate">{item.label}</span>
                {item.badge && (
                  <span className="px-1.5 py-0.5 rounded-md text-[10px] font-extrabold bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow-xs">
                    {item.badge}
                  </span>
                )}
              </Link>
            );
          })}
        </nav>
      </div>

      {/* Active AI Status Widget */}
      <Link
        href="/settings"
        className="block p-3 m-3 rounded-xl border border-slate-200 bg-slate-50 hover:bg-slate-100/80 transition-colors text-xs space-y-2"
      >
        <div className="flex items-center justify-between gap-1">
          <span className="font-semibold text-slate-700 flex items-center gap-1.5 truncate">
            <Cpu className="h-3.5 w-3.5 text-indigo-600 shrink-0" />
            {health?.active_provider_label || "AI Engine"}
          </span>
          <span
            className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full font-medium shrink-0 ${
              apiError
                ? "bg-red-100 text-red-700"
                : health?.ai_ready
                ? "bg-emerald-100 text-emerald-700"
                : "bg-amber-100 text-amber-800"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                apiError
                  ? "bg-red-600"
                  : health?.ai_ready
                  ? "bg-emerald-600"
                  : "bg-amber-600"
              }`}
            />
            {apiError
              ? "API Off"
              : health?.ai_ready
              ? "Ready"
              : health?.active_provider === "ollama"
              ? "Ollama Off"
              : "Add Key"}
          </span>
        </div>
        <div className="text-slate-600 truncate" title={health?.active_model || ""}>
          Model: <span className="font-mono text-slate-800">{health?.active_model || "loading..."}</span>
        </div>
        <div className="text-slate-500">Click to switch Gemini / Groq / Local</div>
      </Link>
    </>
  );

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-slate-50 text-slate-900 overflow-x-clip">
      {/* WCAG 2.1 AA Skip-to-Content Keyboard Shortcut */}
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-xl focus:bg-indigo-600 focus:px-4 focus:py-2.5 focus:text-xs focus:font-bold focus:text-white focus:shadow-lg"
      >
        Skip to main content
      </a>

      {/* Mobile Header Bar */}
      <header className="no-print md:hidden sticky top-0 z-30 flex items-center justify-between px-4 py-2.5 bg-white/90 backdrop-blur-md border-b border-slate-200/90 shadow-2xs">
        <Link href="/" className="flex items-center gap-2.5 min-h-[40px]">
          <div className="h-8 w-8 rounded-lg bg-indigo-600 text-white flex items-center justify-center shadow-xs">
            <GraduationCap className="h-4 w-4" />
          </div>
          <span className="font-bold text-slate-900 tracking-tight">IELTS Eats</span>
        </Link>
        <button
          type="button"
          onClick={() => setMobileMenuOpen(true)}
          aria-label="Open navigation menu"
          aria-expanded={mobileMenuOpen}
          className="inline-flex items-center gap-1.5 min-h-[40px] rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-800 hover:bg-slate-50 shadow-2xs cursor-pointer"
        >
          <Menu className="h-4 w-4" /> Menu
        </button>
      </header>

      {/* Mobile Slide-Over Navigation Drawer */}
      {mobileMenuOpen && (
        <div className="md:hidden fixed inset-0 z-40 flex" role="dialog" aria-modal="true" aria-label="Navigation menu">
          <div
            className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs"
            onClick={() => setMobileMenuOpen(false)}
          />
          <aside className="relative z-50 w-64 max-w-[80vw] bg-white border-r border-slate-200 flex flex-col justify-between overflow-y-auto shadow-2xl">
            {renderSidebarBody()}
          </aside>
        </div>
      )}

      {/* Left Desktop Sidebar */}
      <aside className="no-print hidden md:flex w-60 shrink-0 border-r border-slate-200 bg-white flex-col justify-between">
        {renderSidebarBody()}
      </aside>

      {/* Main Content Area */}
      <main id="main-content" tabIndex={-1} className="flex-1 min-w-0 overflow-y-auto overflow-x-hidden focus:outline-none">
        {apiError && (
          <div className="bg-red-50 border-b border-red-200 px-6 py-2.5 text-sm text-red-800">
            Local FastAPI backend (<code className="font-mono">127.0.0.1:8000</code>) is not reachable. Launch via{" "}
            <code className="font-mono font-semibold">Start-IELTS-Prep.bat</code>.
          </div>
        )}
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-6">{children}</div>
      </main>
    </div>
  );
}
