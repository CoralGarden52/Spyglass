import type { CSSProperties } from 'react';
import type { LucideIcon } from 'lucide-react';

export interface StatItem {
  label: string;
  value: number | string | null | undefined;
  icon: LucideIcon;
  tone?: string;
  note?: string;
}

export function WorkspaceStats({ items }: { items: StatItem[] }) {
  return (
    <div className="workspace-stats" style={{ '--stat-columns': items.length } as CSSProperties}>
      {items.map(({ label, value, icon: Icon, tone = 'green', note }) => (
        <div key={label} className="workspace-stat">
          <span className={`tile-icon ${tone}`}>
            <Icon size={23} />
          </span>
          <div>
            <span>{label}</span>
            <strong>
              {typeof value === 'number'
                ? value.toLocaleString('zh-CN', { maximumFractionDigits: 1 })
                : (value ?? '—')}
            </strong>
            {note && <small>{note}</small>}
          </div>
        </div>
      ))}
    </div>
  );
}
