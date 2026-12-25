import Link from "next/link";
import { Compass, GraduationCap, Home, Sparkles } from "lucide-react";

export default function NotFound() {
  return (
    <div className="mx-auto flex min-h-[60vh] max-w-xl flex-col items-center justify-center px-4 py-12 text-center">
      <div className="w-full rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
          <Compass className="h-6 w-6" />
        </div>
        <h1 className="mt-2 text-2xl font-bold text-slate-900">We can&apos;t find that page</h1>
        <p className="mt-2 text-sm text-slate-600">
          The address may be mistyped, or the page has moved. Pick up from one of these.
        </p>
        <div className="mt-6 flex flex-wrap items-center justify-center gap-3">
          <Link
            href="/"
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-indigo-700"
          >
            <Home className="h-4 w-4" />
            Dashboard
          </Link>
          <Link
            href="/mock-exam"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 transition hover:bg-slate-50"
          >
            <GraduationCap className="h-4 w-4" />
            Full mock exam
          </Link>
          <Link
            href="/vocab-course"
            className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-2.5 text-sm font-semibold text-indigo-700 transition hover:bg-indigo-100"
          >
            <Sparkles className="h-4 w-4" />
            1-3-7 course
          </Link>
        </div>
      </div>
    </div>
  );
}
