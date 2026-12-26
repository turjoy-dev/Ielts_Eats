"use client";

import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";

const EASE = "cubic-bezier(0.22, 1, 0.36, 1)";

/**
 * Page transition, stagger and scroll reveal for every route, in one place.
 * Uses the Web Animations API with `fill: "backwards"`, so nothing (transform,
 * stacking context) is left on an element once it has arrived.
 */
export function PageMotion({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const pathname = usePathname();

  useEffect(() => {
    const root = ref.current;
    if (!root || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

    const seen = new WeakSet<Element>();
    const waiting = new Map<Element, Animation>();
    let order = 0;
    let reset: number | undefined;

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          waiting.get(entry.target)?.play();
          waiting.delete(entry.target);
          observer.unobserve(entry.target);
        }
      },
      { rootMargin: "0px 0px -6% 0px" },
    );

    const enter = (el: Element) => {
      if (seen.has(el) || !(el instanceof HTMLElement)) return;
      seen.add(el);
      const style = getComputedStyle(el);
      // Floating layers have their own entrance
      if (style.position === "fixed" || style.position === "absolute") return;
      const animation = el.animate(
        [
          { opacity: 0, translate: "0 18px" },
          { opacity: 1, translate: "0 0" },
        ],
        { duration: 560, delay: Math.min(order++, 6) * 70, easing: EASE, fill: "backwards" },
      );
      animation.pause();
      waiting.set(el, animation);
      observer.observe(el);
      window.clearTimeout(reset);
      reset = window.setTimeout(() => (order = 0), 120);
    };

    // A block is a direct child of the page, or a tile inside a grid
    const scan = () => {
      const page = root.firstElementChild;
      if (!page) return;
      for (const block of page.children) {
        if (block.classList.contains("grid")) Array.from(block.children).forEach(enter);
        else enter(block);
      }
    };

    scan();
    // Data arrives after the first paint, and tabs swap content
    const mutations = new MutationObserver(scan);
    mutations.observe(root, { childList: true, subtree: true });

    // Blocks still waiting to appear would print as blank space.
    const showAll = () => {
      waiting.forEach((animation) => animation.cancel());
      waiting.clear();
    };
    window.addEventListener("beforeprint", showAll);

    return () => {
      window.removeEventListener("beforeprint", showAll);
      mutations.disconnect();
      observer.disconnect();
      waiting.forEach((animation) => animation.cancel());
      window.clearTimeout(reset);
    };
  }, [pathname]);

  return (
    <div key={pathname} ref={ref} className="mx-auto max-w-7xl px-4 py-6 sm:px-8 sm:py-8">
      {children}
    </div>
  );
}
