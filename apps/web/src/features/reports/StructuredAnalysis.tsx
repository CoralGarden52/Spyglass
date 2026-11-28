import { dateTime } from '../workspace/presentation';
import { analysisCitationNumbers, citationLabel } from './reportPresentation';
import { CitationLink } from './CitationLink';

type Row = Record<string, unknown>;
function rows(value: unknown): Row[] {
  return Array.isArray(value)
    ? value.filter(
        (item): item is Row => typeof item === 'object' && item !== null && !Array.isArray(item),
      )
    : [];
}
function label(value: unknown, fallback = '—') {
  return typeof value === 'string' || typeof value === 'number' ? String(value) : fallback;
}
const featureStatus: Record<string, string> = {
  supported: '已支持',
  partial: '部分支持',
  not_found: '未检索到资料',
  unsupported: '明确不支持',
  unverified: '资料不明确',
};
const sentiments: Record<string, string> = {
  positive: '正面',
  negative: '负面',
  neutral: '中性',
  mixed: '混合',
};
const groups: Record<string, string> = {
  positioning: '产品定位',
  strengths: '优势',
  weaknesses: '劣势',
  opportunities: '机会',
  threats: '威胁',
  participants: '市场参与者',
  positioning_differences: '定位差异',
  revenue_paths: '收入路径',
  channels_and_costs: '渠道与成本',
  risks: '风险',
  recommendations: '行动建议',
};

export function StructuredAnalysis({
  analysis,
  onEvidence,
  numbers,
  sourceUrls,
}: {
  analysis: Record<string, unknown>;
  onEvidence: (id: string) => void;
  numbers?: Map<string, number>;
  sourceUrls?: Map<string, string>;
}) {
  const referenceNumbers = numbers ?? analysisCitationNumbers(analysis);
  const features = rows(analysis.features);
  const plans = rows(analysis.plans);
  const seen = new Set<string>();
  const reviews = rows(analysis.reviews).filter((item) => {
    const key = label(item.fingerprint, label(item.evidence_id));
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  function references(item: Row) {
    const refs = Array.isArray(item.evidence_ids)
      ? item.evidence_ids
      : typeof item.evidence_id === 'string'
        ? [item.evidence_id]
        : [];
    return (
      <span className="source-buttons">
        {refs
          .filter((ref): ref is string => typeof ref === 'string')
          .map((ref) => (
            <CitationLink
              key={ref}
              id={ref}
              label={citationLabel(referenceNumbers, ref)}
              url={sourceUrls?.get(ref)}
              onEvidence={onEvidence}
            />
          ))}
      </span>
    );
  }
  return (
    <div className="structured-analysis">
      {!!features.length && (
        <div className="analysis-table-wrap">
          <table className="analysis-table">
            <thead>
              <tr>
                <th>功能模块</th>
                <th>支持情况</th>
                <th>能力分析</th>
                <th>来源</th>
              </tr>
            </thead>
            <tbody>
              {features.map((item, index) => (
                <tr key={index}>
                  <td>{label(item.feature_name)}</td>
                  <td>{featureStatus[label(item.feature_status)] ?? '未记录'}</td>
                  <td>{label(item.statement)}</td>
                  <td>{references(item)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!!plans.length && (
        <div className="analysis-table-wrap">
          <table className="analysis-table">
            <thead>
              <tr>
                <th>套餐</th>
                <th>公开价格</th>
                <th>计费单位</th>
                <th>采集时间</th>
                <th>来源</th>
              </tr>
            </thead>
            <tbody>
              {plans.map((item, index) => (
                <tr key={index}>
                  <td>
                    <strong>{label(item.plan_name)}</strong>
                    <p>{label(item.statement, '')}</p>
                  </td>
                  <td>
                    {item.amount === null || item.amount === undefined
                      ? '见套餐说明'
                      : `${label(item.currency, '')} ${label(item.amount)}`}
                  </td>
                  <td>{label(item.billing_unit)}</td>
                  <td>{typeof item.observed_at === 'string' ? dateTime(item.observed_at) : '—'}</td>
                  <td>{references(item)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!!reviews.length && (
        <>
          <div className="sentiment-distribution">
            {Object.entries(sentiments).map(([key, name]) => {
              const count = reviews.filter((item) => item.overall_sentiment === key).length;
              return (
                <div key={key}>
                  <span>{name}</span>
                  <strong>{count}</strong>
                  <span>
                    {Math.round((count / reviews.length) * 100)}% · 共 {reviews.length} 个样本
                  </span>
                </div>
              );
            })}
          </div>
          <div className="analysis-table-wrap">
            <table className="analysis-table">
              <thead>
                <tr>
                  <th>样本平台</th>
                  <th>整体情感</th>
                  <th>方面评价</th>
                  <th>来源</th>
                </tr>
              </thead>
              <tbody>
                {reviews.map((item, index) => (
                  <tr key={index}>
                    <td>{label(item.source_platform)}</td>
                    <td>{sentiments[label(item.overall_sentiment)] ?? '未分类'}</td>
                    <td>
                      {rows(item.aspects).map((aspect, i) => (
                        <p key={i}>
                          {label(aspect.aspect_key)} ·{' '}
                          {sentiments[label(aspect.sentiment)] ?? '未分类'}：
                          {label(aspect.opinion_span)}
                        </p>
                      ))}
                    </td>
                    <td>{references(item)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <div className="analysis-groups">
        {Object.entries(groups).map(([key, name]) => {
          const values = rows(analysis[key]);
          return values.length ? (
            <div key={key} className="analysis-group">
              <h4>{name}</h4>
              {values.map((item, index) => (
                <div key={index}>
                  <p>{label(item.statement)}</p>
                  {references(item)}
                </div>
              ))}
            </div>
          ) : null;
        })}
      </div>
    </div>
  );
}
