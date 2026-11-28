import type { CompetitorRead } from '../../services/workspace';
import { dateTime } from './presentation';

export function CoreFindings({ item }: { item: CompetitorRead }) {
  const { findings, sources, summarized_at, autofill_status } = item.overview;
  return (
    <div className="profile-core-findings">
      <div className="profile-section-heading">
        <h3>核心发现</h3>
      </div>
      {findings.length ? (
        <p className="profile-summary">{findings.map((finding) => finding.statement).join(' ')}</p>
      ) : (
        <p className="center-muted">
          {autofill_status === 'failed'
            ? '核心发现暂未生成。'
            : autofill_status === 'running' || sources.length
              ? '正在生成核心发现…'
              : '暂无核心发现。'}
        </p>
      )}
      {summarized_at && <p className="center-muted">更新于 {dateTime(summarized_at)}</p>}
    </div>
  );
}
