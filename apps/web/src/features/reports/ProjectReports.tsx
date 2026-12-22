import { lazy, Suspense, useEffect, useState } from 'react';
import { ContentPlaceholder } from '../../components/ContentPlaceholder';
import { useQuery } from '@tanstack/react-query';
import { useLocation } from 'react-router';
import { motion } from 'framer-motion';
import {
  BookOpen,
  CalendarDays,
  ExternalLink,
  Files,
  Globe,
  MessageSquareText,
  RefreshCw,
  X,
} from 'lucide-react';
import { getEvidence, getReport, listProjectReports } from '../../services/reports';
import type { components } from '../../types/api.generated';
import { SourceCards } from './SourceCards';
import { StructuredAnalysis } from './StructuredAnalysis';
import { ComparisonTable } from './ComparisonTable';
import {
  citationLabel,
  citationNumbers,
  coveredStatements,
  remainingAnalysis,
} from './reportPresentation';
import { CitationLink } from './CitationLink';
import { PricingDetails, ReportOverview } from './ReportSupplements';

const ReportDocumentView = lazy(() =>
  import('./ReportDocument').then((module) => ({ default: module.ReportDocumentView })),
);

function SourceIdentity({ result }: { result: components['schemas']['SearchResultMetadata'] }) {
  const [failed, setFailed] = useState(false);
  const icon = result.site_icon?.startsWith('https://') ? result.site_icon : null;
  return (
    <div className="source-identity">
      <span className="source-site">
        {icon && !failed ? (
          <img
            src={icon}
            width={18}
            height={18}
            alt=""
            loading="lazy"
            referrerPolicy="no-referrer"
            onError={() => setFailed(true)}
          />
        ) : (
          <Globe size={18} aria-label="默认站点图标" />
        )}
        {result.site_name ?? '站点名称未知'}
      </span>
      <a href={result.url} target="_blank" rel="noopener noreferrer" className="source-url">
        {result.url} <ExternalLink size={12} />
      </a>
    </div>
  );
}

function SearchMetadata({ result }: { result: components['schemas']['SearchResultMetadata'] }) {
  return (
    <div className="source-metadata">
      <p>
        发布时间（UTC）：
        {result.date
          ? new Date(result.date).toISOString().replace('T', ' ').replace('.000Z', ' UTC')
          : '未知'}
      </p>
      <p>
        相关性：{result.rerank_score ?? '—'} / 3 · 权威度：
        {result.authority === -1 ? '未知' : `${result.authority} / 4`} · 来源指数：
        {result.source_confidence === null
          ? '—'
          : `${(result.source_confidence * 100).toFixed(1)} / 100`}
      </p>
      <p className="muted">来源指数 = 70% × 相关性 / 3 + 30% × 权威度 / 4</p>
    </div>
  );
}

const statusNames: Record<string, string> = {
  complete: '已完成',
  partial: '部分结果',
  needs_review: '需复核',
  insufficient_evidence: '证据不足',
  supported: '有来源支持',
  unsupported: '未关联来源',
};

export function ProjectReports({ projectId }: { projectId: string }) {
  const query = useQuery({
    queryKey: ['project-reports', projectId],
    queryFn: () => listProjectReports(projectId),
    retry: false,
  });
  const [selected, setSelected] = useState<string | null>(null);
  return (
    <section className="saved-reports">
      <div className="section-heading">
        <div className="section-title">
          <BookOpen size={22} />
          <h2>已保存的研究报告</h2>
        </div>
        <button
          className="text-button"
          onClick={() => void query.refetch()}
          disabled={query.isFetching}
        >
          <RefreshCw size={15} />
          刷新报告
        </button>
      </div>
      {query.isPending ? (
        <ContentPlaceholder />
      ) : query.error ? (
        <div role="alert">
          {query.error.message}
          <button className="text-button" onClick={() => void query.refetch()}>
            重试
          </button>
        </div>
      ) : query.data?.data.length ? (
        <>
          <div className="report-choices">
            {query.data.data.map((report) => (
              <button
                className={`outline-button ${selected === report.id ? 'selected' : ''}`}
                key={report.id}
                aria-pressed={selected === report.id}
                onClick={() => setSelected(report.id)}
              >
                {report.title} · v{report.current_version}
              </button>
            ))}
          </div>
          {selected ? (
            <SavedReport id={selected} />
          ) : (
            <p className="muted">选择一份报告，查看持久化产物、来源与返工记录。</p>
          )}
        </>
      ) : (
        <p className="muted">暂无已保存报告。开始一次研究后，这里将显示真实保存的结果。</p>
      )}
    </section>
  );
}

export function SavedReport({
  id,
  view = 'content',
  version,
  sectionAnchors = true,
  threadId,
}: {
  id: string;
  view?: 'content' | 'outline' | 'sources';
  version?: number;
  sectionAnchors?: boolean;
  threadId?: string;
}) {
  const query = useQuery({
    queryKey: ['report', id, version],
    queryFn: () => getReport(id, version),
    retry: false,
  });
  const [evidence, setEvidence] = useState<string | null>(null);
  const { hash } = useLocation();
  useEffect(() => {
    if (sectionAnchors && query.data && hash.startsWith('#report-section-')) {
      document.getElementById(hash.slice(1))?.scrollIntoView({ block: 'start' });
    }
  }, [query.data, hash, sectionAnchors]);
  if (query.isPending) return <ContentPlaceholder />;
  if (query.error)
    return (
      <div role="alert">
        {query.error.message}
        <button className="text-button" onClick={() => void query.refetch()}>
          重试
        </button>
      </div>
    );
  if (!query.data) return null;
  const report = query.data.data;
  if (threadId && view === 'content')
    return (
      <Suspense fallback={<ContentPlaceholder />}>
        <ReportDocumentView
          key={`${id}-${report.viewed_version}`}
          report={report}
          threadId={threadId}
        />
      </Suspense>
    );
  const numbers = citationNumbers(report.references ?? []);
  const sourceUrls = new Map(report.references?.map((ref) => [ref.evidence_id, ref.url]));
  const searchSources = report.search_sources ?? [];
  const claimCount = report.content.sections.reduce(
    (sum, section) => sum + section.claims.length,
    0,
  );
  const sampleCount = report.content.sentiment_summary.sample_count;
  return (
    <motion.article
      className="persisted-report"
      initial={{ opacity: 0, y: 5 }}
      animate={{ opacity: 1, y: 0 }}
    >
      <div className="section-heading report-document-heading">
        <h2>{report.content.title}</h2>
        <span className="small-badge">
          {statusNames[report.content.status] ?? report.content.status}
        </span>
      </div>
      <div className="report-document-meta">
        <span>
          <CalendarDays size={15} />
          {new Date(report.created_at).toLocaleDateString('zh-CN')}
        </span>
        <span>
          <Files size={15} />
          {searchSources.length} 个候选来源
        </span>
        <span>
          <BookOpen size={15} />
          {claimCount} 条结论
        </span>
        <span>
          <MessageSquareText size={15} />
          {typeof sampleCount === 'number' ? sampleCount : '—'} 个评价样本
        </span>
        <span>v{report.viewed_version}</span>
      </div>
      {view === 'outline' && (
        <ol className="report-outline">
          <li>
            <strong>全篇结论</strong>
          </li>
          {report.content.sections.map((section) => (
            <li key={section.skill_id}>
              <strong>{section.heading}</strong>
              <span className="small-badge">{statusNames[section.status] ?? section.status}</span>
            </li>
          ))}
        </ol>
      )}
      {view === 'content' && (
        <ReportOverview report={report} onEvidence={setEvidence} sectionAnchors={sectionAnchors} />
      )}
      {view === 'content' &&
        report.content.sections.map((section, sectionIndex) => {
          const table = report.comparisons?.find((item) => item.skill_id === section.skill_id);
          const covered = coveredStatements(table, section, !!report.content.actions?.length);
          for (const paragraph of section.narrative ?? []) covered.add(paragraph.statement);
          return (
            <section
              className="persisted-section"
              key={section.skill_id}
              id={sectionAnchors ? `report-section-${section.skill_id}` : undefined}
            >
              <div className="section-heading">
                <h3>
                  <span className="report-section-number">
                    {String(sectionIndex + 1).padStart(2, '0')}
                  </span>
                  {section.heading}
                </h3>
                <span className="small-badge">{statusNames[section.status] ?? section.status}</span>
              </div>
              {!!section.narrative?.length && (
                <div className="report-narrative">
                  {section.narrative.map((paragraph, index) => (
                    <div key={index}>
                      {paragraph.heading && <h4>{paragraph.heading}</h4>}
                      <p>
                        {paragraph.statement}{' '}
                        {paragraph.evidence_ids.map((source) => (
                          <CitationLink
                            key={source}
                            id={source}
                            label={citationLabel(numbers, source)}
                            url={sourceUrls.get(source)}
                            onEvidence={setEvidence}
                          />
                        ))}
                      </p>
                    </div>
                  ))}
                </div>
              )}
              {table && (
                <ComparisonTable
                  table={table}
                  numbers={numbers}
                  onEvidence={setEvidence}
                  sourceUrls={sourceUrls}
                />
              )}
              <div className="report-claim-grid">
                {section.claims
                  .filter((claim) => !covered.has(claim.statement))
                  .map((claim, claimIndex) => (
                    <div className="report-claim" key={claim.id}>
                      <span className="claim-number">{claimIndex + 1}</span>
                      <div className="claim-body">
                        <p>{claim.statement}</p>
                        <div className="source-buttons">
                          {claim.evidence_ids.map((source) => (
                            <CitationLink
                              key={source}
                              id={source}
                              label={citationLabel(numbers, source)}
                              url={sourceUrls.get(source)}
                              onEvidence={setEvidence}
                            />
                          ))}
                        </div>
                      </div>
                    </div>
                  ))}
              </div>
              <StructuredAnalysis
                analysis={remainingAnalysis(
                  section.analysis,
                  table,
                  !!section.pricing_comparison?.length,
                  !!report.content.actions?.length,
                )}
                onEvidence={setEvidence}
                numbers={numbers}
                sourceUrls={sourceUrls}
              />
              {section.limitations.length > 0 && (
                <div className="section-data-notes">
                  {[...new Set(section.limitations)].map((text, index) => (
                    <p className="muted" key={index}>
                      {text}
                    </p>
                  ))}
                </div>
              )}
              <details>
                <summary>查看结构化分析产物</summary>
                <pre>{JSON.stringify(section.analysis, null, 2)}</pre>
              </details>
            </section>
          );
        })}
      {view === 'content' && <PricingDetails report={report} onEvidence={setEvidence} />}
      {view === 'content' && !!report.references?.length && (
        <section className="report-references" aria-label="参考来源">
          <h3>参考来源</h3>
          <ol>
            {report.references.map((ref) => (
              <li key={ref.evidence_id} value={ref.number}>
                <button className="text-button" onClick={() => setEvidence(ref.evidence_id)}>
                  [{ref.number}] {ref.title}
                </button>
                <a href={ref.url} target="_blank" rel="noopener noreferrer">
                  {ref.url}
                </a>
              </li>
            ))}
          </ol>
        </section>
      )}
      {view === 'sources' && searchSources.length > 0 && (
        <SourceCards sources={searchSources} onEvidence={setEvidence} />
      )}
      {view === 'content' && searchSources.length > 0 && (
        <details className="report-audit">
          <summary>DeepSeek 检索来源（{searchSources.length} 条）</summary>
          <SourceCards sources={searchSources} onEvidence={setEvidence} />
        </details>
      )}
      {view === 'sources' && searchSources.length === 0 && (
        <p className="muted">暂无来源清单，可通过正文引用查看出处。</p>
      )}
      {view === 'content' && (
        <>
          <details className="report-audit">
            <summary>质检与返工记录（{report.review_history.length} 次）</summary>
            {report.review_history.map((review) => (
              <section key={review.review_count}>
                <h3>
                  第 {review.review_count} 次审查 ·{' '}
                  {review.status === 'passed'
                    ? '通过'
                    : review.status === 'repair'
                      ? '定向返工'
                      : '需人工复核'}
                </h3>
                {review.issues.map((issue, index) => (
                  <p key={index}>
                    {issue.target} · {issue.type}：{issue.description}；{issue.repair_request}
                  </p>
                ))}
                <code>产物摘要 {review.before_digest}</code>
              </section>
            ))}
            {report.artifact_history.map((item) => (
              <details key={`${item.skill_id}-${item.revision}`}>
                <summary>
                  {item.skill_id} v{item.skill_version} · 产物修订 {item.revision} · {item.status}
                </summary>
                <pre>{JSON.stringify(item.payload, null, 2)}</pre>
              </details>
            ))}
          </details>
        </>
      )}
      <details className="report-audit">
        <summary>实际模型与工具调用（{report.calls.length} 次）</summary>
        {report.calls.map((call, index) => (
          <div key={index} className="audit-call">
            <strong>{call.name}</strong>
            <span>
              {call.model ?? '工具'} · {call.status} ·{' '}
              {(
                (new Date(call.ended_at).getTime() - new Date(call.started_at).getTime()) /
                1000
              ).toFixed(2)}{' '}
              秒
            </span>
            <span>
              Token：
              {typeof call.usage_json?.total_tokens === 'number'
                ? call.usage_json.total_tokens
                : '—'}
            </span>
            {call.error_code && <span>{call.error_code}</span>}
          </div>
        ))}
      </details>
      {evidence && <EvidenceDialog id={evidence} onClose={() => setEvidence(null)} />}
    </motion.article>
  );
}

export function EvidenceDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const query = useQuery({
    queryKey: ['evidence', id],
    queryFn: () => getEvidence(id),
    retry: false,
  });
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', close);
    return () => window.removeEventListener('keydown', close);
  }, [onClose]);
  return (
    <div className="evidence-overlay">
      <section role="dialog" aria-modal="true" aria-label="证据来源" className="evidence-dialog">
        <div className="section-heading">
          <h2>证据来源</h2>
          <button autoFocus className="icon-button" aria-label="关闭证据" onClick={onClose}>
            <X size={20} />
          </button>
        </div>
        {query.isPending ? (
          <ContentPlaceholder />
        ) : query.error ? (
          <p role="alert">{query.error.message}</p>
        ) : (
          query.data && (
            <>
              <h3>{query.data.data.title}</h3>
              <p className="muted">
                {['search_snippet', 'search_summary'].includes(query.data.data.origin)
                  ? '搜索摘要'
                  : '公开网页片段'}{' '}
                · 采集于 {new Date(query.data.data.collected_at).toLocaleString('zh-CN')}
              </p>
              {query.data.data.search_result && (
                <>
                  <SourceIdentity result={query.data.data.search_result} />
                  <p>{query.data.data.search_result.snippet}</p>
                  <SearchMetadata result={query.data.data.search_result} />
                </>
              )}
              <blockquote>{query.data.data.excerpt}</blockquote>
              <p className="muted">{query.data.data.permission_note}</p>
              <a
                className="text-button"
                href={query.data.data.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                打开原始来源 <ExternalLink size={15} />
              </a>
            </>
          )
        )}
      </section>
    </div>
  );
}
