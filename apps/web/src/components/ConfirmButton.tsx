"use client";

import { useEffect, useRef, useState } from "react";

/** A button that asks once more, in place, before it removes something the learner wrote. */
export function ConfirmButton({
  children,
  question,
  confirmLabel,
  needsConfirm,
  onConfirm,
  className,
}: {
  children: React.ReactNode;
  question: string;
  confirmLabel: string;
  /** False when there is nothing to lose: the action then runs at once. */
  needsConfirm: boolean;
  onConfirm: () => void;
  className: string;
}) {
  const [asking, setAsking] = useState(false);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const keepRef = useRef<HTMLButtonElement>(null);
  const wasAskingRef = useRef(false);

  useEffect(() => {
    if (asking) keepRef.current?.focus();
    else if (wasAskingRef.current) triggerRef.current?.focus();
    wasAskingRef.current = asking;
  }, [asking]);

  if (!asking) {
    return (
      <button
        ref={triggerRef}
        type="button"
        onClick={() => (needsConfirm ? setAsking(true) : onConfirm())}
        className={className}
      >
        {children}
      </button>
    );
  }

  return (
    <span
      role="group"
      aria-label={question}
      onKeyDown={(e) => {
        if (e.key === "Escape") setAsking(false);
      }}
      className="inline-flex flex-wrap items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-semibold text-rose-900"
    >
      {question}
      <button
        type="button"
        onClick={() => {
          setAsking(false);
          onConfirm();
        }}
        className="rounded-md bg-rose-600 px-2.5 py-1 text-white hover:bg-rose-700 cursor-pointer"
      >
        {confirmLabel}
      </button>
      <button
        ref={keepRef}
        type="button"
        onClick={() => setAsking(false)}
        className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-slate-700 hover:bg-slate-50 cursor-pointer"
      >
        Keep
      </button>
    </span>
  );
}
