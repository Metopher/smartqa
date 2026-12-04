// Small coloured labels for run status, requirement status, test outcome and verdict.

const STYLES: Record<string, string> = {
  // run status
  running: 'bg-blue-100 text-blue-800',
  paused: 'bg-amber-100 text-amber-800',
  done: 'bg-emerald-100 text-emerald-800',
  failed: 'bg-red-100 text-red-800',
  // requirement status
  passing: 'bg-emerald-100 text-emerald-800',
  failing: 'bg-red-100 text-red-800',
  untested: 'bg-slate-200 text-slate-700',
  ambiguous: 'bg-amber-100 text-amber-800',
  // test outcome
  passed: 'bg-emerald-100 text-emerald-800',
  error: 'bg-red-100 text-red-800',
  skipped: 'bg-slate-200 text-slate-700',
  not_run: 'bg-slate-200 text-slate-700',
  // triage verdict
  real_bug: 'bg-red-600 text-white',
  broken_test: 'bg-violet-100 text-violet-800',
  env_issue: 'bg-orange-100 text-orange-800',
  // spec diff
  new: 'bg-sky-100 text-sky-800',
  changed: 'bg-amber-100 text-amber-800',
  unchanged: 'bg-slate-100 text-slate-500',
  // auto-fix and mutants
  verified: 'bg-emerald-600 text-white',
  unverified: 'bg-amber-100 text-amber-800',
  killed: 'bg-emerald-100 text-emerald-800',
  survived: 'bg-red-100 text-red-800',
  // review status
  pending: 'bg-slate-200 text-slate-700',
  approved: 'bg-emerald-100 text-emerald-800',
  rejected: 'bg-slate-300 text-slate-600 line-through',
}

/** A pill showing `value` ("real_bug" is shown as "real bug"), coloured by its meaning. */
export default function StatusBadge({ value }: { value: string }) {
  const style = STYLES[value] ?? 'bg-slate-100 text-slate-700'
  return (
    <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${style}`}>
      {value.replace('_', ' ')}
    </span>
  )
}
