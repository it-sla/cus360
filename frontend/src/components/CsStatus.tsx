import { Package } from 'lucide-react';
import type { CsStatus } from '@/api';

const TONES = {
  red: 'text-rose-700 dark:text-rose-400 bg-rose-500/10 border-rose-500/30',
  amber: 'text-amber-700 dark:text-amber-400 bg-amber-500/10 border-amber-500/30',
  green: 'text-emerald-700 dark:text-emerald-400 bg-emerald-500/10 border-emerald-500/30',
  grey: 'text-zinc-300 bg-zinc-800 border-zinc-700',
};

export function CsBadge({ label, tone }: { label: string | null; tone: keyof typeof TONES }) {
  if (!label) return <span className="text-zinc-500">—</span>;
  return <span className={`inline-block px-1.5 py-0.5 rounded border text-[11px] font-semibold whitespace-nowrap ${TONES[tone]}`}>{label}</span>;
}

const day = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString('en-US', { month: 'short', day: 'numeric' });

export function CsBoxList({ cs }: { cs: Required<CsStatus> }) {
  const unnumbered = cs.total - cs.numbered;
  return (
    <div className="bg-zinc-800/50 border border-zinc-700 rounded-[14px] p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-xs font-bold text-zinc-50 tracking-tight flex items-center gap-2">
          <Package size={14} className="text-primary" /> {cs.total === 1 ? 'Box' : `${cs.total} Boxes`}
        </h3>
        <CsBadge label={cs.label} tone={cs.tone} />
      </div>
      <ul className="space-y-1.5">
        {cs.boxes.map((b, i) => (
          <li key={b.tracking} className="p-2.5 bg-zinc-800 rounded-lg flex items-start justify-between gap-3 text-xs">
            <div className="min-w-0">
              <p className="font-mono font-bold text-zinc-50 break-all">
                <span className="text-zinc-400 mr-1.5">{i + 1}</span>{b.tracking}
              </p>
              <p className="text-[11px] text-zinc-400 mt-0.5">
                {[
                  b.main && cs.total > 1 && 'Main AWB',
                  b.weight != null && `${Number(b.weight)} kg${b.weight_note ? ' (from the total)' : ''}`,
                  b.last_scan && `Last scan ${day(b.last_scan)}`,
                  b.issue,
                ].filter(Boolean).join(' · ')}
              </p>
            </div>
            <div className="flex flex-col items-end gap-1 shrink-0">
              {b.status ? <CsBadge label={b.status} tone={b.tone} /> : <span className="text-[11px] text-zinc-400">No CS status yet</span>}
              {b.quiet && <CsBadge label="No recent scan" tone="amber" />}
              {b.late && <CsBadge label="Late" tone="amber" />}
              {b.claim && <CsBadge label="Open claim" tone="red" />}
            </div>
          </li>
        ))}
      </ul>
      {unnumbered > 0 && (
        <p className="text-[11px] text-zinc-400">
          {unnumbered} more {unnumbered === 1 ? 'box has' : 'boxes have'} no tracking number here yet. They come from the daily UPS manifest email.
        </p>
      )}
    </div>
  );
}
