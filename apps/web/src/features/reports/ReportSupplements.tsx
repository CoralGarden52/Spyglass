import type { ReportData } from './documentContent';
import { StructuredAnalysis } from './StructuredAnalysis';
import { CitationLink } from './CitationLink';
import { citationLabel, citationNumbers } from './reportPresentation';

interface Props {
  report: ReportData;
  onEvidence: (id: string) => void;
}

export function PricingDetails({ report, onEvidence }: Props) {
  const sections = report.content.sections.filter(
    (section) =>
      section.pricing_comparison?.length &&
      Array.isArray(section.analysis.plans) &&
      section.analysis.plans.some((plan) => plan.evidence_status !== 'insufficient_evidence'),
  );
  if (!sections.length) return null;
  const groups = new Map<string, Record<string, unknown>[]>();
  for (const section of sections) {
    for (const plan of section.analysis.plans as Record<string, unknown>[]) {
      if (plan.evidence_status === 'insufficient_evidence') continue;
      const name = typeof plan.competitor_name === 'string' ? plan.competitor_name : '套餐记录';
      const plans = groups.get(name) ?? [];
      plans.push({
        ...plan,
        plan_name:
          typeof plan.competitor_name === 'string'
            ? `${plan.competitor_name} · ${plan.plan_name}`
            : plan.plan_name,
      });
      groups.set(name, plans);
    }
  }
  return (
    <details className="report-pricing-details">
      <summary>
        完整套餐明细 <span>{groups.size} 个产品</span>
      </summary>
      {[...groups].map(([name, plans]) => (
        <section className="pricing-product-card" key={name}>
          <header>
            <h3>{name}</h3>
            <span>{plans.length} 项套餐</span>
          </header>
          <StructuredAnalysis
            analysis={{ plans }}
            numbers={citationNumbers(report.references ?? [])}
            sourceUrls={new Map(report.references?.map((ref) => [ref.evidence_id, ref.url]))}
            onEvidence={onEvidence}
          />
        </section>
      ))}
    </details>
  );
}

export function ReportOverview({
  report,
  onEvidence,
  sectionAnchors = true,
}: Props & { sectionAnchors?: boolean }) {
  const numbers = citationNumbers(report.references ?? []);
  const urls = new Map(report.references?.map((ref) => [ref.evidence_id, ref.url]));
  return (
    <section
      className="report-narrative"
      aria-label="全篇结论"
      id={sectionAnchors ? 'report-section-overview' : undefined}
    >
      <h3>全篇结论</h3>
      <p>{report.content.executive_summary?.statement ?? '全篇结论尚未生成。'}</p>
      {!!report.content.key_findings?.length && (
        <>
          <h4>关键发现</h4>
          <ul>
            {report.content.key_findings.map((finding, index) => (
              <li key={index}>
                {finding.statement}{' '}
                {finding.evidence_ids.map((id) => (
                  <CitationLink
                    key={id}
                    id={id}
                    label={citationLabel(numbers, id)}
                    url={urls.get(id)}
                    onEvidence={onEvidence}
                  />
                ))}
              </li>
            ))}
          </ul>
        </>
      )}
      <ReportActions report={report} onEvidence={onEvidence} />
    </section>
  );
}

function ReportActions({ report, onEvidence }: Props) {
  if (!report.content.actions?.length) return null;
  const numbers = citationNumbers(report.references ?? []);
  const urls = new Map(report.references?.map((ref) => [ref.evidence_id, ref.url]));
  return (
    <section className="report-narrative" aria-label="优先建议">
      <h4>优先建议</h4>
      <ol>
        {report.content.actions.map((action, index) => (
          <li key={index}>
            <p>
              <strong>
                {action.priority} · {action.action}
              </strong>
            </p>
            <p>
              目标用户：{action.target_user}；解决问题：{action.problem}
            </p>
            <p>
              预期改善：{action.expected_impact}；观察指标：{action.success_metric}；投入取舍：
              {action.tradeoff}{' '}
              {action.evidence_ids.map((id) => (
                <CitationLink
                  key={id}
                  id={id}
                  label={citationLabel(numbers, id)}
                  url={urls.get(id)}
                  onEvidence={onEvidence}
                />
              ))}
            </p>
          </li>
        ))}
      </ol>
    </section>
  );
}
