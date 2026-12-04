// Shared header for AI Lab panels: a title, what the feature does, and how it works.

/** Title + short explanation shown at the top of every AI Lab panel. */
export default function LabIntro({ title, children, how }: { title: string; children: React.ReactNode; how: string }) {
  return (
    <div className="space-y-1">
      <p className="text-xs font-semibold tracking-wide text-violet-700 uppercase">✦ AI Lab</p>
      <h2 className="text-base font-semibold">{title}</h2>
      <p className="text-sm text-slate-600">{children}</p>
      <p className="text-xs text-slate-500">How it works: {how}</p>
    </div>
  )
}
