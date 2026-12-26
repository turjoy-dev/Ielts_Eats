"use client";

import "./globals.css";

/** Shown when the frame around every page fails, which the ordinary error page cannot catch. */
export default function RootError({ reset }: { error: Error; reset: () => void }) {
  return (
    <html lang="en">
      <body>
        <main className="mx-auto flex min-h-dvh max-w-md flex-col items-center justify-center gap-3 px-4 text-center">
          <h1 className="text-xl font-bold text-slate-900">IELTS Eats stopped working</h1>
          <p className="text-sm text-slate-700">Your saved progress is safe. Try again, or reload the page.</p>
          <button
            type="button"
            onClick={() => reset()}
            className="min-h-11 rounded-xl bg-indigo-600 px-4 text-sm font-semibold text-white hover:bg-indigo-700 cursor-pointer"
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
