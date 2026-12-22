import { useState } from 'react';
import { ChevronDown, MessageSquareQuote } from 'lucide-react';
import type { ReportData } from './documentContent';
import { CitationLink } from './CitationLink';

interface ReviewSample {
  fingerprint: string;
  evidence_id: string;
  competitor_name: string;
  quote: string;
  source_platform: string;
  source_url?: string;
  published_at?: string | null;
  overall_sentiment: string | null;
}

const sentiments: Record<string, string> = {
  positive: '正面',
  negative: '负面',
  neutral: '中性',
  mixed: '混合',
};

export function ReviewSamples({
  report,
  onEvidence,
}: {
  report: ReportData;
  onEvidence: (id: string) => void;
}) {
  const [product, setProduct] = useState('');
  const raw = report.content.sentiment_summary.samples;
  if (!Array.isArray(raw) || raw.length === 0) return null;
  const samples = raw as ReviewSample[];
  const products = [...new Set(samples.map((sample) => sample.competitor_name))];
  const references = new Map(
    report.references?.map((reference) => [reference.evidence_id, reference]),
  );
  const visible = samples.filter((sample) => !product || sample.competitor_name === product);
  return (
    <details className="report-review-details" open>
      <summary>
        <MessageSquareQuote size={17} />
        <strong>用户评价原文</strong>
        <span>{samples.length} 条去重样本</span>
        <ChevronDown size={15} className="review-sample-toggle" />
      </summary>
      <div className="review-sample-controls">
        <p>按产品与原文去重，每条评价只计入一次整体情感。</p>
        <select
          aria-label="筛选评价产品"
          value={product}
          onChange={(event) => setProduct(event.target.value)}
        >
          <option value="">全部产品</option>
          {products.map((name) => (
            <option key={name} value={name}>
              {name}
            </option>
          ))}
        </select>
      </div>
      <div className="review-sample-grid">
        {visible.map((sample) => {
          const reference = references.get(sample.evidence_id);
          return (
            <article className="review-sample-card" key={sample.fingerprint}>
              <header>
                <strong>{sample.competitor_name}</strong>
                <span data-sentiment={sample.overall_sentiment}>
                  {sample.overall_sentiment ? sentiments[sample.overall_sentiment] : '未分类'}
                </span>
              </header>
              <blockquote>{sample.quote}</blockquote>
              <footer>
                <span>{sample.source_platform}</span>
                {sample.published_at ? (
                  <time dateTime={sample.published_at}>
                    {new Date(sample.published_at).toLocaleDateString('zh-CN')}
                  </time>
                ) : (
                  <span>评论日期未知</span>
                )}
                <CitationLink
                  id={sample.evidence_id}
                  label={reference ? `[${reference.number}] 原始页面` : '原始页面'}
                  url={sample.source_url ?? reference?.url}
                  onEvidence={onEvidence}
                />
                <button type="button" onClick={() => onEvidence(sample.evidence_id)}>
                  查看证据
                </button>
              </footer>
            </article>
          );
        })}
      </div>
    </details>
  );
}
