import type { CompetitorRead } from '../../services/workspace';
import { dateTime } from './presentation';

export function CompetitorInsights({ item }: { item: CompetitorRead }) {
  const { insights, insights_status, insights_searched_at } = item.overview;
  const current = insights?.competitor_name === item.name ? insights : null;
  if (current && !current.strengths.length && !current.risks.length) return null;
  return (
    <section className="center-panel" aria-label={`${item.name}的优势与风险`}>
      <h3>优势与风险</h3>
      {current ? (
        <>
          {(['strengths', 'risks'] as const)
            .filter((key) => current[key].length > 0)
            .map((key) => (
              <div key={key}>
                <h4>{key === 'strengths' ? '优势' : '风险'}</h4>
                <ul className="profile-findings">
                  {current[key].map((finding) => (
                    <li key={finding.statement}>{finding.statement}</li>
                  ))}
                </ul>
              </div>
            ))}
          {insights_searched_at && (
            <p className="center-muted">更新于 {dateTime(insights_searched_at)}</p>
          )}
        </>
      ) : (
        <p className="center-muted">
          {insights_status === 'failed'
            ? '优势与风险补全未完成。'
            : insights_status === 'running'
              ? `正在补全${item.name}的优势与风险…`
              : '暂无该产品的优势与风险。'}
        </p>
      )}
    </section>
  );
}
