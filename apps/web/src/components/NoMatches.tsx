/** What a filtered list shows when nothing fits, with the way back. */
export function NoMatches({ onClear }: { onClear: () => void }) {
  return (
    <div role="status" className="col-span-full flex flex-wrap items-center justify-center gap-3 py-6">
      <p className="text-sm text-slate-700">No tests found for these filters.</p>
      <button
        type="button"
        onClick={onClear}
        className="min-h-11 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
      >
        Clear filters
      </button>
    </div>
  );
}
