import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router';
import {
  ArrowUpRight,
  ExternalLink,
  Radar,
  Bookmark,
  FileText,
  Database,
  Layers,
  Clock3,
} from 'lucide-react';
import { listIntelligence } from '../services/workspace';
import { EvidenceDialog } from '../features/reports/ProjectReports';
import {
  CenterHeading,
  EmptyState,
  Pager,
  QueryState,
  RefreshButton,
  SearchForm,
  StatusBadge,
} from '../features/workspace/CenterUI';
import { useCenterFilters } from '../features/workspace/useCenterFilters';
import { categoryLabels, dateTime, safeUrl } from '../features/workspace/presentation';
import { WorkspaceStats } from '../features/workspace/WorkspaceStats';
import { useWorkspaceSummary } from '../features/workspace/useWorkspaceSummary';
import { IntelligenceUpdateDialog } from '../features/workspace/IntelligenceUpdateDialog';

export function Intelligence() {
  const { q, offset, params, change } = useCenterFilters();
  const category = params.get('category') ?? '';
  const projectId = params.get('project_id') ?? '';
  const runId = params.get('run_id') ?? '';
  const days = Number(params.get('days') ?? 30);
  const [updating, setUpdating] = useState(false);
  const summary = useWorkspaceSummary(days);
  const stats = summary.data;
  const [evidence, setEvidence] = useState<string>();
  const query = useQuery({
    queryKey: ['intelligence', q, offset, category, projectId, runId, days],
    queryFn: () =>
      listIntelligence({ q, offset, category, project_id: projectId, run_id: runId, days }),
    retry: false,
  });
  return (
    <main className="business-page center-page">
      <CenterHeading title="竞争情报" count={query.data?.meta.total}>
        <select
          aria-label="情报时间范围"
          value={days}
          onChange={(event) => change({ days: event.target.value, offset: 0 })}
        >
          <option value="7">过去 7 天</option>
          <option value="30">过去 30 天</option>
          <option value="90">过去 90 天</option>
          <option value="0">全部时间</option>
        </select>
        <RefreshButton pending={query.isFetching} refresh={() => void query.refetch()} />
        <button className="soft-button" onClick={() => setUpdating(true)}>
          <Radar size={16} />
          更新情报
        </button>
      </CenterHeading>
      <WorkspaceStats
        items={[
          { label: '关注竞品', value: stats?.followed_count, icon: Bookmark },
          { label: '有效情报', value: stats?.intelligence_count, icon: FileText },
          {
            label: '产品资料',
            value: stats ? (stats.category_counts.product ?? 0) : undefined,
            icon: Layers,
            tone: 'orange',
          },
          { label: '采集来源', value: stats?.source_count, icon: Database, tone: 'blue' },
          {
            label: '定价资料',
            value: stats ? (stats.category_counts.pricing ?? 0) : undefined,
            icon: Radar,
            tone: 'purple',
          },
        ]}
      />
      {summary.error && (
        <p role="alert" className="form-error">
          统计加载失败{' '}
          <button className="text-button" onClick={() => void summary.refetch()}>
            重试
          </button>
        </p>
      )}
      <div className="intelligence-workspace-grid">
        <div>
          <div className="center-toolbar">
            <div className="center-tabs" role="group" aria-label="情报分类">
              {[['', '全部情报'], ...Object.entries(categoryLabels)].map(([key, label]) => (
                <button
                  key={key}
                  className={category === key ? 'selected' : ''}
                  aria-pressed={category === key}
                  onClick={() => change({ category: key, offset: 0 })}
                >
                  {label}
                </button>
              ))}
            </div>
            <SearchForm
              key={q}
              query={q}
              label="搜索情报"
              onSearch={(value) => change({ q: value, offset: 0 })}
            />
          </div>
          {(projectId || runId) && (
            <div className="center-filter-note">
              已筛选关联调研
              <button
                className="text-button"
                onClick={() => change({ project_id: '', run_id: '', offset: 0 })}
              >
                清除筛选
              </button>
            </div>
          )}
          <QueryState
            pending={query.isPending}
            error={query.error}
            retry={() => void query.refetch()}
          />
          {query.data?.data.length === 0 && (
            <EmptyState
              title="暂无匹配情报"
              description="发起调研后，采集到的来源会自动汇集在这里。"
            />
          )}
          <div className="intelligence-feed">
            <div className="section-heading">
              <h2>
                <Clock3 size={19} />
                最新动态
              </h2>
              <span className="center-muted">按采集时间排序</span>
            </div>
            {query.data?.data.map((item) => (
              <article key={item.id} className="center-panel intelligence-item">
                <div className="intelligence-meta">
                  <span className="center-tag">
                    {categoryLabels[item.category] ?? item.category}
                  </span>
                  <StatusBadge status={item.validity_status} />
                  {item.competitor_name && (
                    <span className="center-tag">{item.competitor_name}</span>
                  )}
                  <time>采集于 {dateTime(item.collected_at)}</time>
                </div>
                <h2>
                  <button onClick={() => setEvidence(item.id)}>{item.title || '未命名来源'}</button>
                </h2>
                <p className="intelligence-excerpt">{item.excerpt}</p>
                <div className="intelligence-footer">
                  <span>
                    {item.site_name ?? '公开来源'}
                    {item.published_at ? ` · 发布于 ${dateTime(item.published_at)}` : ''}
                  </span>
                  <div>
                    <Link to={`/research/${item.project_id}`}>{item.project_title}</Link>
                    <button className="text-button" onClick={() => setEvidence(item.id)}>
                      查看证据 <ArrowUpRight size={14} />
                    </button>
                    {safeUrl(item.url) && (
                      <a
                        className="text-button"
                        href={safeUrl(item.url)}
                        target="_blank"
                        rel="noopener noreferrer"
                      >
                        原始来源 <ExternalLink size={14} />
                      </a>
                    )}
                  </div>
                </div>
              </article>
            ))}
          </div>
          <Pager meta={query.data?.meta} change={(value) => change({ offset: value })} />
        </div>
        <aside className="workspace-aside">
          <section className="center-panel">
            <h3>情报采集分布</h3>
            {stats?.collection_trend.length ? (
              <>
                <div className="collection-bars" aria-label="按日期的真实采集数量">
                  {stats.collection_trend.slice(-14).map((day) => (
                    <div key={day.date} title={`${day.date}：${day.count} 条`}>
                      <span>{day.count}</span>
                      <i
                        style={{
                          height: `${Math.max(8, (day.count / Math.max(...stats.collection_trend.map((item) => item.count))) * 110)}px`,
                        }}
                      />
                      <time>{day.date.slice(5)}</time>
                    </div>
                  ))}
                </div>
                <p className="center-muted">采集日期（UTC）· 非网络热度</p>
              </>
            ) : (
              <p className="center-muted">暂无采集记录</p>
            )}
          </section>
          <section className="center-panel">
            <h3>资料类型</h3>
            <div className="intelligence-category-summary">
              {Object.entries(categoryLabels).map(([value, label]) => (
                <button key={value} onClick={() => change({ category: value, offset: 0 })}>
                  <span>{label}</span>
                  <strong>{stats ? (stats.category_counts[value] ?? 0) : '—'}</strong>
                  <ChevronRightIcon />
                </button>
              ))}
            </div>
          </section>
          <section className="center-panel">
            <h3>最新线索</h3>
            <ol className="intelligence-highlights">
              {query.data?.data
                .filter((item) => item.validity_status === 'valid')
                .slice(0, 4)
                .map((item) => (
                  <li key={item.id}>
                    <button onClick={() => setEvidence(item.id)}>{item.title}</button>
                  </li>
                ))}
            </ol>
            {query.data?.data.length === 0 && <p className="center-muted">暂无可核验线索</p>}
          </section>
        </aside>
      </div>
      {evidence && <EvidenceDialog id={evidence} onClose={() => setEvidence(undefined)} />}
      {updating && <IntelligenceUpdateDialog close={() => setUpdating(false)} />}
    </main>
  );
}

function ChevronRightIcon() {
  return <ArrowUpRight size={14} />;
}
