import { useState } from 'react';
import { BookOpen, ExternalLink, Globe, Search, ShieldCheck } from 'lucide-react';
import type { ReportData } from './documentContent';
import { referenceDomains, sourceDomain } from './reportSources';

export function ReportSourcePanel({
  report,
  onEvidence,
}: {
  report: ReportData;
  onEvidence: (id: string) => void;
}) {
  const references = report.references ?? [];
  const candidates = report.search_sources ?? [];
  const [domainFilter, setDomainFilter] = useState('');
  const [query, setQuery] = useState('');
  const searchByEvidence = new Map(candidates.map((item) => [item.evidence_id, item]));
  const domainsByEvidence = referenceDomains(report);
  const domainFor = (reference: (typeof references)[number]) =>
    domainsByEvidence.get(reference.evidence_id)!;
  const domainCounts = new Map<string, number>();
  for (const reference of references) {
    const domain = domainFor(reference);
    domainCounts.set(domain, (domainCounts.get(domain) ?? 0) + 1);
  }
  const domains = [...domainCounts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const citedUrls = new Set(references.map((reference) => reference.url));
  const uniqueCandidates = new Map(candidates.map((item) => [item.result.url, item]));
  const unreferenced = [...uniqueCandidates.values()].filter(
    (item) => !citedUrls.has(item.result.url),
  );
  const visible = references.filter(
    (reference) =>
      (!domainFilter || domainFor(reference) === domainFilter) &&
      `${reference.title} ${reference.url}`
        .toLocaleLowerCase()
        .includes(query.trim().toLocaleLowerCase()),
  );

  return (
    <aside className="report-source-panel" aria-label="报告来源与域名">
      <div className="report-source-panel-heading">
        <BookOpen size={17} />
        <h2>来源与域名</h2>
      </div>
      <div className="report-source-summary">
        <div>
          <strong>{references.length}</strong>
          <span>引用证据</span>
        </div>
        <div>
          <strong>{domains.length}</strong>
          <span>独立域名</span>
        </div>
      </div>
      <section className="report-domain-list" aria-label="引用来源域名分布">
        <h3>
          <Globe size={14} /> 域名分布
        </h3>
        {domains.length ? (
          domains.map(([domain, count]) => (
            <button
              type="button"
              key={domain}
              aria-pressed={domainFilter === domain}
              aria-label={`筛选域名 ${domain}，${count} 条引用`}
              onClick={() => setDomainFilter((current) => (current === domain ? '' : domain))}
            >
              <span title={domain}>{domain}</span>
              <span>{count}</span>
            </button>
          ))
        ) : (
          <p>报告暂无已引用来源</p>
        )}
      </section>
      <label className="report-source-search">
        <Search size={14} />
        <input
          type="search"
          aria-label="搜索报告引用"
          placeholder="搜索引用标题或域名"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
      </label>
      <section className="report-cited-sources" aria-label="报告引用">
        <h3>
          <ShieldCheck size={14} /> 报告引用（{visible.length}）
        </h3>
        {references.length ? (
          visible.map((reference) => {
            const source = searchByEvidence.get(reference.evidence_id)?.result;
            return (
              <article key={reference.evidence_id} className="report-source-card">
                <button type="button" onClick={() => onEvidence(reference.evidence_id)}>
                  [{reference.number}] {reference.title}
                </button>
                <span>{domainFor(reference)}</span>
                {source && (
                  <small>
                    相关性 {source.rerank_score ?? '—'} / 3 · 权威度{' '}
                    {source.authority < 0 ? '未知' : `${source.authority} / 4`}
                  </small>
                )}
                <a href={reference.url} target="_blank" rel="noopener noreferrer">
                  打开原始页面 <ExternalLink size={12} />
                </a>
              </article>
            );
          })
        ) : (
          <p>没有可展示的报告引用。</p>
        )}
        {references.length > 0 && visible.length === 0 && <p>没有匹配的引用</p>}
      </section>
      {!!unreferenced.length && (
        <details className="report-candidate-sources">
          <summary>其余搜索结果（{unreferenced.length}）</summary>
          <ul>
            {unreferenced.map((item) => (
              <li key={item.evidence_id}>
                <span>{item.validity_status === 'valid' ? '已筛选' : '未采用'}</span>
                <button type="button" onClick={() => onEvidence(item.evidence_id)}>
                  {item.result.title || sourceDomain(item.result.url)}
                </button>
                <small>{sourceDomain(item.result.url)}</small>
              </li>
            ))}
          </ul>
        </details>
      )}
    </aside>
  );
}
