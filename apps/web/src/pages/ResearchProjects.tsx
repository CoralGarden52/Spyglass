import { useRef, useState, type FormEvent } from 'react';
import { ContentPlaceholder } from '../components/ContentPlaceholder';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router';
import {
  AlertTriangle,
  Archive,
  ArrowLeft,
  CheckCircle2,
  ChevronRight,
  CircleDashed,
  FileText,
  Clock3,
  Database,
  Lightbulb,
  Users,
  TrendingUp,
  FolderPlus,
  LoaderCircle,
  Search,
  X,
  XCircle,
} from 'lucide-react';
import { archiveProject, createProject, getProject, listProjects } from '../services/research';
import { ApiError } from '../services/client';
import { ProjectReports } from '../features/reports/ProjectReports';
import { ProjectThreads } from '../features/runs/ProjectThreads';
import { WorkspaceStats } from '../features/workspace/WorkspaceStats';
import { useWorkspaceSummary } from '../features/workspace/useWorkspaceSummary';
import { totalCounts } from '../features/workspace/presentation';
import { WorkspaceDialog } from '../features/workspace/WorkspaceDialog';

const modeLabels: Record<string, string> = {
  quick: '快速调研',
  standard: '标准调研',
  deep: '深度调研',
};
const scenarioLabels: Record<string, string> = {
  general_analysis: '通用分析',
  ecommerce: '电商行业',
  internet_product: '互联网产品',
  hardware_iot: '硬件与智能设备',
  ai_llm: 'AI 与大模型',
  finance: '金融行业',
};
const statusLabels: Record<string, string> = {
  draft: '草稿',
  running: '运行中',
  completed: '已完成',
  needs_review: '需复核',
  failed: '失败',
  archived: '已归档',
};
const statusIcons: Record<string, typeof CheckCircle2> = {
  draft: CircleDashed,
  running: LoaderCircle,
  completed: CheckCircle2,
  needs_review: AlertTriangle,
  failed: XCircle,
  archived: Archive,
};

function StatusIcon({ status }: { status: string }) {
  const Icon = statusIcons[status] ?? CircleDashed;
  return (
    <Icon size={13} aria-hidden className={status === 'running' ? 'animate-spin' : undefined} />
  );
}

export function ResearchProjects() {
  const [search, setSearch] = useState('');
  const [query, setQuery] = useState('');
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const [title, setTitle] = useState('');
  const [status, setStatus] = useState('');
  const [sort, setSort] = useState('updated');
  const [scenario, setScenario] = useState('');
  const [archiving, setArchiving] = useState<{ id: string; title: string }>();
  const archiveKey = useRef(crypto.randomUUID());
  const summary = useWorkspaceSummary();
  const stats = summary.data;
  const creationKey = useRef(crypto.randomUUID());
  const client = useQueryClient();
  const projects = useQuery({
    queryKey: ['projects', query, offset, status, sort, scenario],
    queryFn: () => listProjects(query, offset, status, sort, scenario),
    retry: false,
  });
  const mutation = useMutation({
    mutationFn: () =>
      createProject(
        { title: title.trim(), mode: 'standard', scenario_skill_id: 'general_analysis' },
        creationKey.current,
      ),
    onSuccess: () => {
      setTitle('');
      setCreating(false);
      creationKey.current = crypto.randomUUID();
      void client.invalidateQueries({ queryKey: ['projects'] });
      void client.invalidateQueries({ queryKey: ['workspace-summary'] });
    },
  });
  const archive = useMutation({
    mutationFn: () => archiveProject(archiving!.id, archiveKey.current),
    onSuccess: () => {
      setArchiving(undefined);
      void client.invalidateQueries({ queryKey: ['projects'] });
      void client.invalidateQueries({ queryKey: ['workspace-summary'] });
    },
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    mutation.mutate();
  }
  return (
    <main className="business-page">
      <div className="page-heading">
        <div>
          <h1>我的调研</h1>
        </div>
        <button className="soft-button" onClick={() => setCreating(true)}>
          <FolderPlus size={17} />
          创建项目
        </button>
      </div>
      <div className="research-workspace-grid">
        <div>
          <WorkspaceStats
            items={[
              {
                label: '累计调研',
                value: totalCounts(stats?.project_counts),
                icon: FileText,
                tone: 'blue',
              },
              {
                label: '运行中',
                value: stats ? (stats.project_counts.running ?? 0) : undefined,
                icon: LoaderCircle,
              },
              {
                label: '已完成',
                value: stats ? (stats.project_counts.completed ?? 0) : undefined,
                icon: CheckCircle2,
              },
              {
                label: '待处理',
                value: stats
                  ? (stats.project_counts.draft ?? 0) +
                    (stats.project_counts.needs_review ?? 0) +
                    (stats.project_counts.failed ?? 0)
                  : undefined,
                icon: Clock3,
                tone: 'orange',
              },
              {
                label: '近 7 天新增',
                value: stats?.recent_project_count,
                icon: TrendingUp,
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
          <form
            className="project-search"
            onSubmit={(event) => {
              event.preventDefault();
              setQuery(search.trim());
              setOffset(0);
            }}
          >
            <Search size={18} />
            <input
              aria-label="搜索调研项目"
              value={search}
              maxLength={100}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="搜索调研项目"
            />
            <button className="outline-button">搜索</button>
          </form>
          <div className="center-toolbar project-filter-toolbar">
            <div className="center-tabs" role="group" aria-label="项目状态">
              {[
                ['', '全部'],
                ['running', '运行中'],
                ['completed', '已完成'],
                ['draft', '草稿'],
                ['needs_review', '需复核'],
                ['failed', '失败'],
                ['archived', '已归档'],
              ].map(([value, label]) => (
                <button
                  key={value}
                  className={status === value ? 'selected' : ''}
                  aria-pressed={status === value}
                  onClick={() => {
                    setStatus(value);
                    setOffset(0);
                  }}
                >
                  {label}
                </button>
              ))}
            </div>
            <select
              aria-label="项目排序"
              value={sort}
              onChange={(event) => {
                setSort(event.target.value);
                setOffset(0);
              }}
            >
              <option value="updated">最近更新</option>
              <option value="created">最新创建</option>
              <option value="title">项目名称</option>
            </select>
            {scenario && (
              <button
                className="text-button"
                onClick={() => {
                  setScenario('');
                  setOffset(0);
                }}
              >
                清除场景筛选：{scenarioLabels[scenario]}
              </button>
            )}
          </div>
          {creating && (
            <section className="create-project-panel" aria-label="创建调研项目">
              <div className="section-heading">
                <h2>创建调研项目</h2>
                <button
                  className="icon-button"
                  aria-label="关闭创建项目"
                  onClick={() => setCreating(false)}
                >
                  <X size={17} />
                </button>
              </div>
              <form onSubmit={submit}>
                <label>
                  项目名称
                  <input
                    required
                    maxLength={200}
                    value={title}
                    onChange={(event) => {
                      setTitle(event.target.value);
                      creationKey.current = crypto.randomUUID();
                    }}
                  />
                </label>
                {mutation.error && (
                  <p role="alert" className="form-error">
                    {mutation.error instanceof ApiError
                      ? mutation.error.message
                      : '创建失败，请重试'}
                  </p>
                )}
                <button className="primary-button" disabled={mutation.isPending || !title.trim()}>
                  {mutation.isPending ? '正在保存…' : '保存项目'}
                </button>
              </form>
            </section>
          )}
          {projects.isPending ? (
            <ContentPlaceholder />
          ) : projects.error ? (
            <div role="alert" className="route-state">
              <p>项目加载失败</p>
              <button className="outline-button" onClick={() => void projects.refetch()}>
                重试
              </button>
            </div>
          ) : (
            <>
              <p className="project-count">共 {projects.data?.meta.total ?? 0} 个项目</p>
              <div className="project-list">
                {projects.data?.data.length ? (
                  projects.data.data.map((project) => (
                    <article className="project-card connected-project-card" key={project.id}>
                      <span className="tile-icon green">
                        <FileText size={24} />
                      </span>
                      <div className="project-card-body">
                        <h2>
                          <Link to={`/research/${project.id}`}>{project.title}</Link>
                        </h2>
                        <p>
                          {modeLabels[project.mode]} · {scenarioLabels[project.scenario_skill_id]}
                        </p>
                        <div className="project-data-points">
                          <span>
                            <Database size={15} />
                            来源 {project.source_count}
                          </span>
                          <span>
                            <Lightbulb size={15} />
                            结论 {project.claim_count}
                          </span>
                          <span>
                            <Users size={15} />
                            竞品快照 {project.competitor_count}
                          </span>
                        </div>
                      </div>
                      <div className="project-card-actions">
                        <span className={`status-badge status-${project.status}`}>
                          <StatusIcon status={project.status} />
                          {statusLabels[project.status] ?? project.status}
                        </span>
                        <time>{new Date(project.updated_at).toLocaleDateString('zh-CN')} 更新</time>
                        <div className="center-actions">
                          <Link className="outline-button" to={`/research/${project.id}`}>
                            查看详情
                          </Link>
                          {project.report_id ? (
                            <Link className="primary-button" to={`/reports/${project.report_id}`}>
                              打开报告
                            </Link>
                          ) : project.thread_id ? (
                            <Link className="primary-button" to={`/threads/${project.thread_id}`}>
                              继续分析
                            </Link>
                          ) : null}
                          {project.status !== 'archived' && (
                            <button
                              className="icon-button"
                              aria-label={`归档 ${project.title}`}
                              disabled={project.status === 'running'}
                              title={
                                project.status === 'running' ? '请先结束运行再归档' : '归档项目'
                              }
                              onClick={() => {
                                archiveKey.current = crypto.randomUUID();
                                archive.reset();
                                setArchiving(project);
                              }}
                            >
                              <Archive size={16} />
                            </button>
                          )}
                        </div>
                      </div>
                    </article>
                  ))
                ) : (
                  <div className="empty-research">
                    <FileText size={28} />
                    <div>
                      <h2>{query ? '没有找到匹配项目' : '尚未创建调研项目'}</h2>
                      <p>{query ? '试试其他关键词。' : '创建你的第一个项目，开始整理研究目标。'}</p>
                    </div>
                  </div>
                )}
              </div>
              {(projects.data?.meta.total ?? 0) > 20 && (
                <div className="pagination">
                  <button
                    className="outline-button"
                    disabled={offset === 0}
                    onClick={() => setOffset(Math.max(0, offset - 20))}
                  >
                    上一页
                  </button>
                  <span>
                    {offset + 1}–{Math.min(offset + 20, projects.data!.meta.total)}
                  </span>
                  <button
                    className="outline-button"
                    disabled={offset + 20 >= projects.data!.meta.total}
                    onClick={() => setOffset(offset + 20)}
                  >
                    下一页
                  </button>
                </div>
              )}
            </>
          )}
        </div>
        <aside className="workspace-aside">
          <section className="center-panel">
            <h3>
              <Clock3 size={18} />
              最近活动
            </h3>
            <div className="recent-activity-list">
              {stats?.recent_projects.map((project) => (
                <Link key={project.id} to={`/research/${project.id}`}>
                  <span className="tile-icon green">
                    <FileText size={20} />
                  </span>
                  <div>
                    <strong>{project.title}</strong>
                    <span>
                      {statusLabels[project.status]} ·{' '}
                      {new Date(project.updated_at).toLocaleDateString('zh-CN')}
                    </span>
                  </div>
                  <ChevronRight size={14} />
                </Link>
              ))}
              {stats && stats.recent_projects.length === 0 && (
                <p className="center-muted">暂无项目活动</p>
              )}
            </div>
          </section>
          <section className="center-panel">
            <h3>调研场景</h3>
            <div className="workspace-tag-list">
              {Object.entries(stats?.scenario_counts ?? {}).map(([value, count]) => (
                <button
                  className="center-tag"
                  key={value}
                  onClick={() => {
                    setScenario(value);
                    setOffset(0);
                  }}
                >
                  {scenarioLabels[value] ?? value} <strong>{count}</strong>
                </button>
              ))}
              {stats && Object.keys(stats.scenario_counts).length === 0 && (
                <p className="center-muted">创建项目后自动归类</p>
              )}
            </div>
          </section>
        </aside>
      </div>
      {archiving && (
        <WorkspaceDialog
          title="归档调研项目"
          pending={archive.isPending}
          close={() => setArchiving(undefined)}
        >
          <h2>归档调研项目</h2>
          <p className="dialog-description">
            将“{archiving.title}”移入已归档。历史会话、证据和报告仍可查看。
          </p>
          {archive.error && (
            <p role="alert" className="form-error">
              {archive.error.message}
            </p>
          )}
          <div className="center-actions">
            <button
              className="outline-button"
              disabled={archive.isPending}
              onClick={() => setArchiving(undefined)}
            >
              取消
            </button>
            <button
              className="primary-button"
              disabled={archive.isPending}
              onClick={() => archive.mutate()}
            >
              {archive.isPending ? '正在归档…' : '确认归档'}
            </button>
          </div>
        </WorkspaceDialog>
      )}
    </main>
  );
}

export function ResearchDetail() {
  const { id = '' } = useParams();
  const project = useQuery({
    queryKey: ['project', id],
    queryFn: () => getProject(id),
    retry: false,
  });
  return (
    <main className="business-page">
      <Link className="text-button" to="/research">
        <ArrowLeft size={16} />
        返回我的调研
      </Link>
      {project.isPending ? (
        <ContentPlaceholder />
      ) : project.error ? (
        <section className="route-state" role="alert">
          <h1>
            {project.error instanceof ApiError && project.error.status === 404
              ? '项目不存在或无权访问'
              : '项目加载失败'}
          </h1>
          <button className="outline-button" onClick={() => void project.refetch()}>
            重试
          </button>
        </section>
      ) : (
        <>
          <div className="page-heading">
            <h1>{project.data?.data.title}</h1>
            <span className="small-badge">
              {statusLabels[project.data?.data.status ?? ''] ?? '待确认'}
            </span>
          </div>
          <ProjectThreads projectId={id} archived={project.data?.data.status === 'archived'} />
          <ProjectReports projectId={id} />
        </>
      )}
    </main>
  );
}
