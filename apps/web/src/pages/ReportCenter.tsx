import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Link, useOutletContext, useParams, useSearchParams } from 'react-router';
import {
  ArrowLeft,
  ArrowUp,
  ArrowUpRight,
  ChevronRight,
  FileText,
  Pencil,
  Printer,
  CheckCircle2,
  Clock3,
  TrendingUp,
  List,
  LayoutGrid,
  BookOpen,
  ShieldCheck,
  Menu,
} from 'lucide-react';
import { listReports } from '../services/workspace';
import { getReport } from '../services/reports';
import type { components } from '../types/api.generated';
import { SavedReport } from '../features/reports/ProjectReports';
import { ReportDocumentEditor, ReportDocumentView } from '../features/reports/ReportDocument';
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
import { WorkspaceStats } from '../features/workspace/WorkspaceStats';
import { useWorkspaceSummary } from '../features/workspace/useWorkspaceSummary';
import { totalCounts, dateTime } from '../features/workspace/presentation';
import { ReportExportButton } from '../features/workspace/ReportExportButton';

export function ReportCenter() {
  const { q, offset, params, change } = useCenterFilters();
  const status = params.get('status') ?? '';
  const days = Number(params.get('days') ?? 0);
  const sort = params.get('sort') ?? 'newest';
  const view = params.get('view') ?? 'list';
  const summary = useWorkspaceSummary();
  const stats = summary.data;
  const query = useQuery({
    queryKey: ['reports', q, offset, status, days, sort],
    queryFn: () => listReports(q, offset, status, days, sort),
    retry: false,
  });
  const selected =
    query.data?.data.find((item) => item.id === params.get('selected')) ?? query.data?.data[0];
  return (
    <main className="business-page center-page">
      <CenterHeading title="报告中心" count={query.data?.meta.total}>
        <RefreshButton pending={query.isFetching} refresh={() => void query.refetch()} />
        <Link className="soft-button" to="/">
          新建调研 <ArrowUpRight size={16} />
        </Link>
      </CenterHeading>
      <div className="report-workspace-grid">
        <div>
          <WorkspaceStats
            items={[
              { label: '报告总数', value: totalCounts(stats?.report_counts), icon: FileText },
              { label: '近 7 天新增', value: stats?.recent_report_count, icon: TrendingUp },
              {
                label: '已完成',
                value: stats ? (stats.report_counts.complete ?? 0) : undefined,
                icon: CheckCircle2,
              },
              {
                label: '需复核',
                value: stats ? (stats.report_counts.needs_review ?? 0) : undefined,
                icon: Clock3,
                tone: 'orange',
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
          <div className="center-toolbar">
            <SearchForm
              key={q}
              query={q}
              label="搜索报告或项目"
              onSearch={(value) => change({ q: value, offset: 0 })}
            />
            <select
              aria-label="报告时间范围"
              value={days}
              onChange={(event) => change({ days: event.target.value, offset: 0 })}
            >
              <option value="0">全部时间</option>
              <option value="7">过去 7 天</option>
              <option value="30">过去 30 天</option>
              <option value="90">过去 90 天</option>
            </select>
          </div>
          <div className="center-toolbar">
            <div className="center-tabs" role="group" aria-label="报告状态">
              {[
                ['', '全部报告'],
                ['complete', '已完成'],
                ['partial', '部分结果'],
                ['needs_review', '需复核'],
              ].map(([value, label]) => (
                <button
                  key={value}
                  className={status === value ? 'selected' : ''}
                  aria-pressed={status === value}
                  onClick={() => change({ status: value, offset: 0 })}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="center-actions">
              <select
                aria-label="报告排序"
                value={sort}
                onChange={(event) => change({ sort: event.target.value, offset: 0 })}
              >
                <option value="newest">最新创建</option>
                <option value="oldest">最早创建</option>
                <option value="title">报告名称</option>
              </select>
              <button
                className={`icon-button ${view === 'list' ? 'selected' : ''}`}
                aria-label="列表视图"
                aria-pressed={view === 'list'}
                onClick={() => change({ view: 'list' })}
              >
                <List size={18} />
              </button>
              <button
                className={`icon-button ${view === 'grid' ? 'selected' : ''}`}
                aria-label="网格视图"
                aria-pressed={view === 'grid'}
                onClick={() => change({ view: 'grid' })}
              >
                <LayoutGrid size={18} />
              </button>
            </div>
          </div>
          <QueryState
            pending={query.isPending}
            error={query.error}
            retry={() => void query.refetch()}
          />
          {query.data?.data.length === 0 && (
            <EmptyState title="暂无匹配报告" description="调研生成的报告会自动保存在这里。" />
          )}
          <div className={`report-center-grid ${view === 'list' ? 'list-layout' : ''}`}>
            {query.data?.data.map((item) => (
              <article
                key={item.id}
                className={`center-panel report-center-card ${selected?.id === item.id ? 'selected' : ''}`}
              >
                <div className="report-card-top">
                  <span className="tile-icon green">
                    <FileText size={26} />
                  </span>
                  <StatusBadge status={item.status} />
                </div>
                <button
                  className="report-select"
                  aria-label={`选择报告 ${item.title}`}
                  aria-pressed={selected?.id === item.id}
                  onClick={() => change({ selected: item.id })}
                >
                  <h2>{item.title}</h2>
                  <p>{item.summary || '暂无全篇结论'}</p>
                </button>
                <div className="report-inline-metrics">
                  <span>{item.evidence_count} 条引用证据</span>
                  <span>{item.claim_count} 条结论</span>
                  <span>
                    {item.coverage === null ? '—' : `${Math.round(item.coverage * 100)}%`}{' '}
                    结论有来源支持
                  </span>
                </div>
                <div className="report-card-bottom">
                  <span>
                    v{item.current_version} ·{' '}
                    {new Date(item.created_at).toLocaleDateString('zh-CN')}
                  </span>
                  <div className="center-actions">
                    <Link className="primary-button" to={`/reports/${item.id}`}>
                      查看报告 <ChevronRight size={16} />
                    </Link>
                    <ReportExportButton id={item.id} version={item.current_version} />
                    <Link className="outline-button" to={`/reports/${item.id}?edit=1`}>
                      <Pencil size={15} />
                      继续编辑
                    </Link>
                  </div>
                </div>
              </article>
            ))}
          </div>
          <Pager meta={query.data?.meta} change={(value) => change({ offset: value })} />
        </div>
        <aside className="workspace-aside">
          {selected ? (
            <SelectedReport key={selected.id} item={selected} />
          ) : (
            <section className="center-panel">
              <h3>报告信息</h3>
              <p className="center-muted">选择报告后查看摘要与大纲。</p>
            </section>
          )}
        </aside>
      </div>
    </main>
  );
}

function SelectedReport({ item }: { item: components['schemas']['WorkspaceReportView'] }) {
  const query = useQuery({
    queryKey: ['report', item.id, undefined],
    queryFn: () => getReport(item.id),
    retry: false,
  });
  const report = query.data?.data;
  const hasOverview =
    report &&
    (!report.document ||
      report.document.content?.some(
        (node) => node.type === 'heading' && node.attrs?.anchor === 'report-section-overview',
      ));
  return (
    <>
      <section className="center-panel selected-report-summary">
        <span className="report-cover">
          <FileText size={30} />
        </span>
        <h2>{item.title}</h2>
        <StatusBadge status={item.status} />
        <p>{item.summary || '暂无全篇结论'}</p>
        <Link className="primary-button" to={`/reports/${item.id}`}>
          查看完整报告 <ArrowUpRight size={16} />
        </Link>
      </section>
      <section className="center-panel">
        <h3>
          <FileText size={18} />
          报告信息
        </h3>
        <dl className="center-facts">
          <dt>生成时间</dt>
          <dd>{dateTime(item.created_at)}</dd>
          <dt>所属项目</dt>
          <dd>
            <Link to={`/research/${item.project_id}`}>{item.project_title}</Link>
          </dd>
          <dt>当前版本</dt>
          <dd>v{item.current_version}</dd>
          <dt>文件格式</dt>
          <dd>PDF</dd>
        </dl>
      </section>
      <section className="center-panel">
        <h3>
          <ShieldCheck size={18} />
          关键指标
        </h3>
        <div className="report-key-metrics">
          <div>
            <strong>{item.evidence_count}</strong>
            <span>引用证据</span>
          </div>
          <div>
            <strong>{item.coverage === null ? '—' : `${Math.round(item.coverage * 100)}%`}</strong>
            <span>结论有来源支持</span>
          </div>
          <div>
            <strong>{item.claim_count}</strong>
            <span>研究结论</span>
          </div>
          <div>
            <strong>{item.section_count}</strong>
            <span>报告章节</span>
          </div>
        </div>
      </section>
      <section className="center-panel">
        <h3>
          <BookOpen size={18} />
          报告大纲
        </h3>
        <QueryState
          pending={query.isPending}
          error={query.error}
          retry={() => void query.refetch()}
        />
        <ol className="selected-report-outline">
          {hasOverview && (
            <li>
              <Link to={`/reports/${item.id}#report-section-overview`}>
                <span>1</span>全篇结论
                <ChevronRight size={14} />
              </Link>
            </li>
          )}
          {query.data?.data.content.sections.map((section, index) => (
            <li key={section.skill_id}>
              <Link to={`/reports/${item.id}#report-section-${section.skill_id}`}>
                <span>{index + (hasOverview ? 2 : 1)}</span>
                {section.heading}
                <ChevronRight size={14} />
              </Link>
            </li>
          ))}
        </ol>
      </section>
    </>
  );
}

function ReportBackToTop() {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const update = () => setVisible(window.scrollY > 320);
    update();
    window.addEventListener('scroll', update, { passive: true });
    return () => window.removeEventListener('scroll', update);
  }, []);
  return (
    <button
      type="button"
      className="report-back-to-top"
      aria-label="回到顶部"
      title="回到顶部"
      aria-hidden={!visible}
      disabled={!visible}
      data-visible={visible}
      onClick={() =>
        window.scrollTo({
          top: 0,
          behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
            ? 'instant'
            : 'smooth',
        })
      }
    >
      <ArrowUp size={20} aria-hidden="true" />
    </button>
  );
}

export function ReportDetail() {
  const { openNavigation } = useOutletContext<{ openNavigation: () => void }>();
  const { id = '' } = useParams();
  const [params, setParams] = useSearchParams();
  const rawVersion = Number(params.get('version'));
  const version = rawVersion > 0 && Number.isInteger(rawVersion) ? rawVersion : undefined;
  const [editing, setEditing] = useState(params.get('edit') === '1');
  const query = useQuery({
    queryKey: ['report', id, version],
    queryFn: () => getReport(id, version),
    retry: false,
    refetchOnWindowFocus: !editing,
    refetchOnReconnect: !editing,
  });
  const report = query.data?.data;
  const [saved, setSaved] = useState(false);
  const canEdit =
    !!report &&
    report.viewed_version === report.current_version &&
    !['pending', 'running', 'cancel_requested', 'waiting_approval'].includes(report.run_status);
  const isEditing = editing && canEdit;
  return (
    <main className="business-page center-page report-detail-page">
      <div className="report-reading-navigation">
        <button className="icon-button" aria-label="打开导航" onClick={openNavigation}>
          <Menu size={18} />
        </button>
        <Link className="text-button report-back" to="/reports">
          <ArrowLeft size={16} />
          返回报告中心
        </Link>
      </div>
      <CenterHeading title="报告详情">
        {!isEditing && (
          <RefreshButton pending={query.isFetching} refresh={() => void query.refetch()} />
        )}
        {report && (
          <>
            <label className="version-picker">
              版本
              <select
                aria-label="报告版本"
                disabled={isEditing}
                value={report.viewed_version}
                onChange={(event) => {
                  setParams({ version: event.target.value });
                  setEditing(false);
                  setSaved(false);
                }}
              >
                {report.versions.map((item) => (
                  <option key={item} value={item}>
                    v{item}
                    {item === report.current_version ? ' · 当前版本' : ''}
                  </option>
                ))}
              </select>
            </label>
            <button
              className="outline-button"
              disabled={isEditing || !canEdit}
              title={
                ['pending', 'running', 'cancel_requested', 'waiting_approval'].includes(
                  report.run_status,
                )
                  ? '请等待研究结束后再编辑报告'
                  : undefined
              }
              onClick={() => {
                setEditing(true);
                setSaved(false);
              }}
            >
              <Pencil size={15} />
              编辑报告
            </button>
            <ReportExportButton id={id} version={report.viewed_version} disabled={isEditing} />
            <button className="outline-button" disabled={isEditing} onClick={() => window.print()}>
              <Printer size={16} />
              打印 / 保存 PDF
            </button>
            <Link className="soft-button" to={`/runs/${report.run_id}`}>
              运行追踪 <ArrowUpRight size={16} />
            </Link>
          </>
        )}
      </CenterHeading>
      <QueryState
        pending={query.isPending}
        error={query.error}
        retry={() => void query.refetch()}
      />
      {saved && (
        <p className="center-success" role="status">
          新版本已保存
        </p>
      )}
      {report &&
        (isEditing ? (
          <ReportDocumentEditor
            key={`${id}-${report.current_version}`}
            report={report}
            close={() => setEditing(false)}
            saved={() => {
              setEditing(false);
              setSaved(true);
              setParams({});
            }}
          />
        ) : (
          <>
            <ReportDocumentView key={`${id}-${report.viewed_version}`} report={report} />
            <details className="report-original-research">
              <summary>原始研究与证据</summary>
              <SavedReport id={id} version={version} sectionAnchors={false} />
            </details>
          </>
        ))}
      {report && <ReportBackToTop />}
    </main>
  );
}
