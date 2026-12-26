"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { LayoutGroup, motion, MotionConfig } from "motion/react";
import {
  BookMarked,
  CalendarCheck,
  ClipboardCheck,
  Database,
  Layers,
  LayoutDashboard,
  Menu,
  Settings,
  ShieldAlert,
  X,
  type LucideIcon,
} from "lucide-react";
import { api, type HealthResponse } from "@/lib/api";
import { SKILLS } from "@/lib/skills";
import { PageMotion } from "@/components/PageMotion";

interface NavItem {
  href: string;
  label: string;
  icon: LucideIcon;
  /** Enamel colour, for the four exam skills only. */
  color?: string;
}

const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Today",
    items: [
      { href: "/", label: "Dashboard", icon: LayoutDashboard },
      { href: "/planner", label: "Study plan", icon: CalendarCheck },
    ],
  },
  {
    label: "Practice",
    items: SKILLS.map(({ href, name, icon, color }) => ({ href, label: name, icon, color })),
  },
  {
    label: "Vocabulary",
    items: [
      { href: "/vocab-course", label: "1-3-7 course", icon: Layers },
      { href: "/vocabulary", label: "Word bank", icon: BookMarked },
    ],
  },
  {
    label: "Exam",
    items: [
      { href: "/mock-exam", label: "Full mock exam", icon: ClipboardCheck },
      { href: "/mistakes", label: "Mistakes", icon: ShieldAlert },
    ],
  },
  {
    label: "Setup",
    items: [
      { href: "/factory", label: "Question bank", icon: Database },
      { href: "/settings", label: "Settings", icon: Settings },
    ],
  },
];

/** Four stacked tiers and a handle: the tiffin from the dashboard, at icon size. */
function TiffinMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 36" className={className} aria-hidden="true">
      <path d="M4 33V9q0-6 6-6h12q6 0 6 6v24" fill="none" stroke="var(--color-brass-400)" strokeWidth="2.5" />
      {SKILLS.map((s, i) => (
        <rect key={s.key} x="7" y={9 + i * 6.25} width="18" height="5" rx="1.25" fill={s.color} />
      ))}
    </svg>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [apiError, setApiError] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    setMobileMenuOpen(false);
  }, [pathname]);

  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!mobileMenuOpen) return;
    const menuButton = menuButtonRef.current;
    closeButtonRef.current?.focus();
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileMenuOpen(false);
    };
    window.addEventListener("keydown", onKeyDown);
    // The page behind the drawer stays where it is.
    const root = document.documentElement;
    const overflowBefore = root.style.overflow;
    root.style.overflow = "hidden";
    // Turning the phone can reach the desktop layout, which hides the drawer but would leave the page behind it locked.
    const desktop = window.matchMedia("(min-width: 768px)");
    const onDesktop = () => {
      if (desktop.matches) setMobileMenuOpen(false);
    };
    desktop.addEventListener("change", onDesktop);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      root.style.overflow = overflowBefore;
      desktop.removeEventListener("change", onDesktop);
      // Wait for the page behind the drawer to stop being inert
      requestAnimationFrame(() => menuButton?.focus());
    };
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

  const aiStatus = apiError
    ? { label: "App server is off", dot: "bg-red-500" }
    : health === null
      ? { label: "Checking AI", dot: "bg-slate-400" }
      : health.ai_ready
        ? { label: "AI ready", dot: "bg-emerald-500" }
        : health.active_provider === "ollama"
          ? { label: "Ollama is off", dot: "bg-amber-400" }
          : { label: "Add an API key", dot: "bg-amber-400" };

  const renderSidebarBody = (drawer: boolean) => (
    <LayoutGroup id={drawer ? "drawer" : "sidebar"}>
      <div className="flex items-center justify-between px-5 pb-2 pt-5">
        <Link href="/" className="flex min-h-10 items-center gap-3 rounded-lg">
          <TiffinMark className="h-9 w-8" />
          <span className="text-lg font-semibold text-white">IELTS Eats</span>
        </Link>
        {drawer && (
          <button
            ref={closeButtonRef}
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            aria-label="Close navigation menu"
            className="flex h-11 w-11 items-center justify-center rounded-lg text-indigo-100 hover:bg-white/10 cursor-pointer"
          >
            <X className="h-5 w-5" />
          </button>
        )}
      </div>

      <nav className="min-h-0 flex-1 overflow-y-auto px-3 pb-4" aria-label="Main navigation">
        {NAV_GROUPS.map((group) => (
          <div key={group.label} className="pt-4">
            <div className="px-3 pb-1 text-xs text-indigo-300">{group.label}</div>
            <ul className="space-y-0.5">
              {group.items.map((item) => {
                const Icon = item.icon;
                const isActive =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname === item.href || pathname.startsWith(`${item.href}/`);
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      aria-current={isActive ? "page" : undefined}
                      className={`relative flex items-center gap-3 rounded-lg px-3 text-sm transition-colors ${
                        drawer ? "min-h-11" : "min-h-9"
                      } ${
                        isActive
                          ? "font-semibold text-white"
                          : "text-indigo-100 hover:bg-white/5 hover:text-white"
                      }`}
                    >
                      {isActive && (
                        <motion.span
                          layoutId="nav-active"
                          className="absolute inset-0 rounded-lg bg-white/10 ring-1 ring-inset ring-brass-300/40"
                          transition={{ type: "spring", duration: 0.35, bounce: 0.12 }}
                        />
                      )}
                      <Icon
                        className={`relative h-[18px] w-[18px] shrink-0 ${isActive ? "text-brass-300" : "text-indigo-300"}`}
                        strokeWidth={1.75}
                      />
                      <span className="relative flex-1 truncate">{item.label}</span>
                      {item.color && (
                        <span
                          aria-hidden="true"
                          className="relative h-2 w-3.5 rounded-[3px]"
                          style={{ backgroundColor: item.color }}
                        />
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      <Link
        href="/settings"
        className="block border-t border-white/10 px-6 py-3.5 text-sm transition-colors hover:bg-white/5"
        title="Change the AI provider"
      >
        <span className="flex items-center gap-2 font-medium text-white">
          <span aria-hidden="true" className={`h-2 w-2 shrink-0 rounded-full ${aiStatus.dot}`} />
          {aiStatus.label}
        </span>
        <span className="mt-0.5 block truncate text-xs text-indigo-200">
          {health ? [health.active_provider_label, health.active_model].filter(Boolean).join(", ") : "Open AI settings"}
        </span>
      </Link>
    </LayoutGroup>
  );

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex min-h-dvh flex-col bg-slate-50 text-slate-900 md:flex-row">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-4 focus:py-2.5 focus:text-sm focus:font-semibold focus:text-white"
        >
          Skip to main content
        </a>

        <header
          inert={mobileMenuOpen}
          className="no-print sticky top-0 z-30 flex items-center justify-between border-b border-slate-200 bg-white px-4 py-2 md:hidden"
        >
          <Link href="/" className="flex min-h-11 items-center gap-2.5">
            <TiffinMark className="h-8 w-7" />
            <span className="text-base font-semibold text-slate-900">IELTS Eats</span>
          </Link>
          <button
            ref={menuButtonRef}
            type="button"
            onClick={() => setMobileMenuOpen(true)}
            aria-haspopup="dialog"
            aria-expanded={mobileMenuOpen}
            className="inline-flex min-h-11 items-center gap-2 rounded-lg px-3 text-sm font-medium text-slate-900 hover:bg-slate-100 cursor-pointer"
          >
            <Menu className="h-5 w-5" /> Menu
          </button>
        </header>

        {mobileMenuOpen && (
          <div className="fixed inset-0 z-40 md:hidden" role="dialog" aria-modal="true" aria-label="Navigation menu">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              transition={{ duration: 0.18 }}
              className="absolute inset-0 bg-slate-950/50"
              onClick={() => setMobileMenuOpen(false)}
            />
            <motion.aside
              initial={{ x: "-100%" }}
              animate={{ x: 0 }}
              transition={{ type: "spring", duration: 0.35, bounce: 0 }}
              className="relative flex h-full w-72 max-w-[84vw] flex-col bg-indigo-950"
              // Any link closes the menu, including the one for the page already open.
              onClick={(e) => {
                if ((e.target as Element).closest("a")) setMobileMenuOpen(false);
              }}
            >
              {renderSidebarBody(true)}
            </motion.aside>
          </div>
        )}

        <aside className="no-print sticky top-0 hidden h-dvh w-60 shrink-0 flex-col bg-indigo-950 md:flex">
          {renderSidebarBody(false)}
        </aside>

        <main
          id="main-content"
          tabIndex={-1}
          inert={mobileMenuOpen}
          className="min-w-0 flex-1 overflow-x-clip focus:outline-none"
        >
          {apiError && (
            <div role="alert" className="border-b border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 sm:px-8">
              The app server is not running, so tests and scores can&apos;t load. Open{" "}
              <span className="font-semibold">Start-IELTS-Prep.bat</span> to start it. This page reconnects by itself.
            </div>
          )}
          <PageMotion>{children}</PageMotion>
        </main>
      </div>
    </MotionConfig>
  );
}
