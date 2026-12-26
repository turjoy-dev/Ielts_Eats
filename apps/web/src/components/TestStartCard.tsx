"use client";

/** The answer sheet that replaces this card once the test starts. */
export const ANSWER_SHEET_ID = "answer-sheet";

export function TestStartCard({
  title,
  detail,
  action,
  onStart,
}: {
  title: string;
  detail: string;
  action: string;
  onStart: () => void;
}) {
  const start = () => {
    onStart();
    // The button is gone now, so move keyboard and screen-reader users on to the questions.
    requestAnimationFrame(() => document.getElementById(ANSWER_SHEET_ID)?.focus({ preventScroll: true }));
  };
  return (
    <section
      aria-labelledby="test-start-title"
      className="rounded-2xl border border-slate-200 bg-white px-5 py-5 sm:px-8 sm:py-10"
    >
      <h2 id="test-start-title" className="text-2xl font-semibold text-slate-900">
        {title}
      </h2>
      <p className="mt-2 max-w-xl text-base text-slate-600">{detail}</p>
      <button
        type="button"
        onClick={start}
        className="mt-6 inline-flex min-h-12 items-center rounded-xl bg-indigo-600 px-6 text-base font-medium text-white transition-colors hover:bg-indigo-700 cursor-pointer"
      >
        {action}
      </button>
    </section>
  );
}
