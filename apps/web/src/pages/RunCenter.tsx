import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams } from 'react-router';
import {
  Activity,
  ArrowLeft,
  ArrowUpRight,
  Clock3,
  Coins,
  Download,
  FileText,
  Square,
  CheckCircle2,
  RotateCcw,
  Layers,
} from 'lucide-react';
import { getTrace, listTraces } from '../services/workspace';
import { cancelRun } from '../services/runs';
import { useRunEvents } from '../features/runs/useRunEvents';
import { StageTimeline } from '../features/runs/StageTimeline';
import { RunEventCard } from '../features/runs/RunEventCard';
import { CancelDialog } from '../features/runs/CancelDialog';
import { ResumeRunAction } from '../features/runs/ResumeRunAction';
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
import { dateTime, duration, statusLabels } from '../features/workspace/presentation';
import { totalCounts } from '../features/workspace/presentation';
import { useWorkspaceSummary } from '../features/workspace/useWorkspaceSummary';
import { WorkspaceStats } from '../features/workspace/WorkspaceStats';
import { StructuredAnalysis } from '../features/reports/StructuredAnalysis';
import { EvidenceDialog } from '../features/reports/ProjectReports';

const runStatuses = [
  '',
  'running',
  'completed',
  'needs_review',
  'failed',
  'cancelled',
  'pending',
  'cancel_requested',
  'waiting_approval',
];
const active = (status?: string) =>
  !!status && ['pending', 'running', 'cancel_requested', 'waiting_approval'].includes(status);
export function RunCenter() {
  const { q, offset, params, change } = useCenterFilters();
  const status = params.get('status') ?? '';
  const days = Number(params.get('days') ?? 0);
  const mode = params.get('mode') ?? '';
  const summary = useWorkspaceSummary();
  const stats = summary.data;
  const query = useQuery({
    queryKey: ['traces', q, status, offset, days, mode],
    queryFn: () => listTraces(q, status, offset, days, mode),
    retry: false,
    refetchInterval: (query) =>
      query.state.data?.data.some((item) => active(item.status)) ? 5000 : false,
  });
  const selected =
    query.data?.data.find((item) => item.id === params.get('selected')) ?? query.data?.data[0];
  return (
    <main className="business-page center-page">
      <CenterHeading title="运行追踪" count={query.data?.meta.total}>
        <RefreshButton pending={query.isFetching} refresh={() => void query.refetch()} />
      </CenterHeading>
      <WorkspaceStats
        items={[
          { label: '全部运行', value: totalCounts(stats?.run_counts), icon: Layers },
          {
            label: '运行中',
            value: stats
              ? Object.entries(stats.run_counts)
                  .filter(([key]) => active(key))
                  .reduce((sum, [, value]) => sum + value, 0)
              : undefined,
            icon: Activity,
            tone: 'blue',
          },
          {
            label: '已完成',
            value: stats ? (stats.run_counts.completed ?? 0) : undefined,
            icon: CheckCircle2,
          },
          { label: '质检退回', value: stats?.repair_count, icon: RotateCcw, tone: 'orange' },
        ]}
      />
      <WorkspaceStats
        items={[
          {
            label: '平均运行时长',
            value:
              stats?.run_average_seconds == null
                ? null
                : `${stats.run_average_seconds.toFixed(1)} 秒`,
            icon: Clock3,
          },
          {
            label: '已知 Token 合计',
            value: stats?.total_tokens,
            icon: Coins,
            note: stats ? `${stats.known_token_runs} 次运行有用量记录` : undefined,
          },
          { label: '工具调用', value: stats?.tool_call_count, icon: FileText },
          {
            label: '平均模型响应',
            value:
              stats?.average_response_seconds == null
                ? null
                : `${stats.average_response_seconds.toFixed(1)} 秒`,
            icon: Clock3,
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
        <label className="center-select">
          运行状态
          <select
            aria-label="运行状态"
            value={status}
            onChange={(event) => change({ status: event.target.value, offset: 0 })}
          >
            {runStatuses.map((value) => (
              <option key={value} value={value}>
                {value ? statusLabels[value] : '全部状态'}
              </option>
            ))}
          </select>
        </label>
        <select
          aria-label="运行模式"
          value={mode}
          onChange={(event) => change({ mode: event.target.value, offset: 0 })}
        >
          <option value="">全部模式</option>
          <option value="quick">快速调研</option>
          <option value="standard">标准调研</option>
          <option value="deep">深度调研</option>
        </select>
        <select
          aria-label="运行时间范围"
          value={days}
          onChange={(event) => change({ days: event.target.value, offset: 0 })}
        >
          <option value="0">全部时间</option>
          <option value="7">近 7 天</option>
          <option value="30">近 30 天</option>
        </select>
        <SearchForm
          key={q}
          query={q}
          label="搜索运行项目"
          onSearch={(value) => change({ q: value, offset: 0 })}
        />
      </div>
      <QueryState
        pending={query.isPending}
        error={query.error}
        retry={() => void query.refetch()}
      />
      {query.data?.data.length === 0 && (
        <EmptyState title="暂无匹配运行" description="从工作台开始调研后，即可查看每一次执行。" />
      )}
      {!!query.data?.data.length && (
        <div className="center-panel trace-table-wrap">
          <table className="trace-table">
            <thead>
              <tr>
                <th>选择</th>
                <th>调研项目</th>
                <th>状态</th>
                <th>开始时间</th>
                <th>耗时</th>
                <th>Token</th>
                <th>模型调用</th>
                <th>工具调用</th>
                <th>质检退回</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {query.data.data.map((item) => (
                <tr key={item.id} className={selected?.id === item.id ? 'selected' : ''}>
                  <td>
                    <input
                      type="radio"
                      name="selected-run"
                      aria-label={`选择运行 ${item.project_title}`}
                      checked={selected?.id === item.id}
                      onChange={() => change({ selected: item.id })}
                    />
                  </td>
                  <td>
                    <Link className="trace-project" to={`/runs/${item.id}`}>
                      <Activity size={18} />
                      {item.project_title}
                    </Link>
                    <span className="trace-id">{item.id}</span>
                  </td>
                  <td>
                    <StatusBadge status={item.status} />
                  </td>
                  <td>{dateTime(item.started_at ?? item.requested_at)}</td>
                  <td>{duration(item.started_at, item.finished_at)}</td>
                  <td>
                    {typeof item.usage_json?.total_tokens === 'number'
                      ? item.usage_json.total_tokens.toLocaleString()
                      : '—'}
                  </td>
                  <td>{item.model_call_count}</td>
                  <td>{item.tool_call_count}</td>
                  <td>{item.repair_count}</td>
                  <td>
                    <Link className="text-button" to={`/runs/${item.id}`}>
                      查看记录 <ArrowUpRight size={15} />
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <Pager meta={query.data?.meta} change={(value) => change({ offset: value })} />
      {selected && (
        <section className="trace-selection" aria-label="所选运行概览">
          <div>
            <h3>{selected.project_title}</h3>
            <p>{selected.id}</p>
          </div>
          <div>
            <span>状态</span>
            <StatusBadge status={selected.status} />
          </div>
          <div>
            <span>运行时长</span>
            <strong>{duration(selected.started_at, selected.finished_at)}</strong>
          </div>
          <div>
            <span>模型调用</span>
            <strong>{selected.model_call_count} 次</strong>
          </div>
          <div>
            <span>质检退回</span>
            <strong>{selected.repair_count} 次</strong>
          </div>
          <Link className="primary-button" to={`/runs/${selected.id}`}>
            进入详情 <ArrowUpRight size={16} />
          </Link>
        </section>
      )}
    </main>
  );
}

export function RunDetail() {
  const { id = '' } = useParams();
  const [stage, setStage] = useState('');
  const [stepQuery, setStepQuery] = useState('');
  const [evidence, setEvidence] = useState<string>();
  const [confirm, setConfirm] = useState(false);
  const [reconnect, setReconnect] = useState(0);
  const key = useRef(crypto.randomUUID());
  const client = useQueryClient();
  const query = useQuery({
    queryKey: ['trace', id],
    queryFn: () => getTrace(id),
    retry: false,
    refetchInterval: (query) => (active(query.state.data?.data.status) ? 5000 : false),
  });
  const run = query.data?.data;
  const events = useRunEvents(run?.id, active(run?.status), reconnect);
  const cancel = useMutation({
    mutationFn: () => cancelRun(id, key.current),
    onSuccess: () => {
      setConfirm(false);
      void client.invalidateQueries({ queryKey: ['trace', id] });
      void client.invalidateQueries({ queryKey: ['traces'] });
    },
  });
  const nodes = [...new Set(run?.steps.map((step) => step.node) ?? [])];
  const modelCalls = run?.calls.filter((call) => call.kind === 'model') ?? [];
  const averageResponse = modelCalls.length
    ? modelCalls.reduce(
        (sum, call) =>
          sum + (new Date(call.ended_at).getTime() - new Date(call.started_at).getTime()) / 1000,
        0,
      ) / modelCalls.length
    : undefined;
  function refresh() {
    void query.refetch();
    void events.refetch();
    setReconnect((value) => value + 1);
  }
  function download() {
    if (!run) return;
    const url = URL.createObjectURL(
      new Blob(
        [JSON.stringify({ schema_version: 1, trace: run, events: events.data ?? [] }, null, 2)],
        { type: 'application/json' },
      ),
    );
    const link = document.createElement('a');
    link.href = url;
    link.download = `spyglass-run-${id}.json`;
    link.click();
    URL.revokeObjectURL(url);
  }
  return (
    <main className="business-page center-page">
      <Link className="text-button report-back" to="/runs">
        <ArrowLeft size={16} />
        返回运行追踪
      </Link>
      <CenterHeading title="运行详情">
        <RefreshButton pending={query.isFetching} refresh={refresh} />
        {run && (
          <>
            <Link className="outline-button" to={`/threads/${run.thread_id}`}>
              打开会话 <ArrowUpRight size={15} />
            </Link>
            <ResumeRunAction key={run.id} runId={run.id} status={run.status} />
            <button
              className="outline-button"
              disabled={!events.data || !!events.error}
              onClick={download}
            >
              <Download size={15} />
              导出记录
            </button>
            {active(run.status) && (
              <button
                className="outline-button"
                onClick={() => {
                  key.current = crypto.randomUUID();
                  cancel.reset();
                  setConfirm(true);
                }}
              >
                <Square size={14} />
                取消运行
              </button>
            )}
          </>
        )}
      </CenterHeading>
      <QueryState pending={query.isPending} error={query.error} retry={refresh} />
      {run && (
        <>
          <div className="center-panel trace-overview">
            <div className="section-heading">
              <h2>{run.project_title}</h2>
              <StatusBadge status={run.status} />
            </div>
            <p className="trace-id">{run.id}</p>
            {run.error_code && <p className="form-error">{run.error_code}</p>}
            <div className="trace-metrics">
              <div>
                <Clock3 size={20} />
                <span>运行耗时</span>
                <strong>{duration(run.started_at, run.finished_at)}</strong>
              </div>
              <div>
                <Activity size={20} />
                <span>模型调用</span>
                <strong>{run.calls.filter((call) => call.kind === 'model').length} 次</strong>
              </div>
              <div>
                <FileText size={20} />
                <span>工具调用</span>
                <strong>{run.tools.length} 次</strong>
              </div>
              <div>
                <Coins size={20} />
                <span>Token 用量</span>
                <strong>
                  {typeof run.usage_json?.total_tokens === 'number'
                    ? run.usage_json.total_tokens.toLocaleString()
                    : '—'}
                </strong>
              </div>
              <div>
                <RotateCcw size={20} />
                <span>质检退回</span>
                <strong>{run.repair_count} 次</strong>
              </div>
              <div>
                <Clock3 size={20} />
                <span>平均模型响应</span>
                <strong>
                  {averageResponse === undefined ? '—' : `${averageResponse.toFixed(1)} 秒`}
                </strong>
              </div>
            </div>
            <div className="trace-related">
              <span>开始 {dateTime(run.started_at)}</span>
              <span>结束 {dateTime(run.finished_at)}</span>
              <Link to={`/intelligence?run_id=${id}`}>
                查看采集来源 <ArrowUpRight size={14} />
              </Link>
              {run.report_id && (
                <Link to={`/reports/${run.report_id}`}>
                  查看报告 <ArrowUpRight size={14} />
                </Link>
              )}
            </div>
          </div>
          <section className="center-panel trace-stages">
            <h2>执行阶段</h2>
            <QueryState pending={events.isPending} error={events.error} retry={refresh} />
            {events.data && <StageTimeline events={events.data} />}
          </section>
          <div className="center-toolbar">
            <div className="center-tabs" role="group" aria-label="阶段快捷筛选">
              <button
                className={!stage ? 'selected' : ''}
                aria-pressed={!stage}
                onClick={() => setStage('')}
              >
                全部阶段
              </button>
              {nodes.map((node) => (
                <button
                  key={node}
                  className={stage === node ? 'selected' : ''}
                  aria-pressed={stage === node}
                  onClick={() => setStage(node)}
                >
                  {nodeNames[node] ?? node}
                </button>
              ))}
            </div>
            <input
              className="trace-step-search"
              aria-label="搜索步骤"
              placeholder="搜索步骤或模型…"
              value={stepQuery}
              onChange={(event) => setStepQuery(event.target.value)}
            />
          </div>
          <div className="trace-detail-grid">
            <section className="center-panel">
              <div className="section-heading">
                <h2>步骤记录</h2>
                <select
                  aria-label="阶段筛选"
                  value={stage}
                  onChange={(event) => setStage(event.target.value)}
                >
                  <option value="">全部阶段</option>
                  {nodes.map((node) => (
                    <option key={node} value={node}>
                      {nodeNames[node] ?? node}
                    </option>
                  ))}
                </select>
              </div>
              {!run.steps.length && <p className="center-muted">暂无已记录步骤</p>}
              {run.steps
                .filter(
                  (step) =>
                    (!stage || step.node === stage) &&
                    `${nodeNames[step.node] ?? step.node} ${run.calls
                      .filter((call) => call.step_id === step.id)
                      .map((call) => call.model)
                      .join(' ')}`
                      .toLowerCase()
                      .includes(stepQuery.trim().toLowerCase()),
                )
                .map((step) => (
                  <details className="trace-step" key={step.id}>
                    <summary>
                      <strong>{nodeNames[step.node] ?? step.node}</strong>
                      <StatusBadge status={step.status} />
                      <span>{duration(step.started_at, step.ended_at)}</span>
                      <span>
                        Token{' '}
                        {typeof step.usage_json?.total_tokens === 'number'
                          ? step.usage_json.total_tokens.toLocaleString()
                          : '—'}
                      </span>
                    </summary>
                    <dl className="center-facts">
                      <dt>开始</dt>
                      <dd>{dateTime(step.started_at)}</dd>
                      <dt>结束</dt>
                      <dd>{dateTime(step.ended_at)}</dd>
                    </dl>
                    <div className="trace-step-content">
                      <div className="trace-step-columns">
                        <div>
                          <h4>模型与输入摘要</h4>
                          {run.calls
                            .filter((call) => call.step_id === step.id && call.kind === 'model')
                            .map((call, index) => (
                              <div className="trace-call" key={index}>
                                <strong>{call.model ?? '模型未返回'}</strong>
                                <span>
                                  Prompt {call.prompt_version ?? '—'} ·{' '}
                                  {duration(call.started_at, call.ended_at)}
                                </span>
                                <span>{statusLabels[call.status] ?? call.status}</span>
                                {call.input_summary_json && (
                                  <details>
                                    <summary>脱敏输入结构</summary>
                                    <pre>{JSON.stringify(call.input_summary_json, null, 2)}</pre>
                                  </details>
                                )}
                              </div>
                            ))}
                          {!run.calls.some(
                            (call) => call.step_id === step.id && call.kind === 'model',
                          ) && <p className="center-muted">此步骤没有模型调用记录</p>}
                        </div>
                        <div>
                          <h4>调用工具</h4>
                          {run.tools
                            .filter((tool) => tool.step_id === step.id)
                            .map((tool) => (
                              <div className="trace-call" key={tool.id}>
                                <strong>{tool.tool_name}</strong>
                                <span>
                                  {statusLabels[tool.status] ?? tool.status} ·{' '}
                                  {duration(tool.started_at, tool.ended_at)}
                                </span>
                                {typeof tool.result_ref?.result_count === 'number' && (
                                  <span>{tool.result_ref.result_count} 条结果</span>
                                )}
                              </div>
                            ))}
                          {!run.tools.some((tool) => tool.step_id === step.id) && (
                            <p className="center-muted">此步骤未调用外部工具</p>
                          )}
                        </div>
                      </div>
                      {run.artifacts
                        .filter((artifact) =>
                          referenceIds(step.artifact_refs).includes(artifact.id),
                        )
                        .map((artifact) => (
                          <div key={artifact.id}>
                            <h4>
                              {skillNames[artifact.skill_id] ?? artifact.skill_id} · v
                              {artifact.revision}
                            </h4>
                            <StructuredAnalysis
                              analysis={artifact.payload}
                              onEvidence={setEvidence}
                            />
                          </div>
                        ))}
                      <details>
                        <summary>产物引用</summary>
                        <pre>{JSON.stringify(step.artifact_refs, null, 2)}</pre>
                      </details>
                    </div>
                  </details>
                ))}
              <details className="trace-technical">
                <summary>模型调用与 Prompt 版本（{run.calls.length}）</summary>
                {run.calls.map((call, index) => (
                  <div key={index} className="trace-call">
                    <strong>{call.name}</strong>
                    <span>
                      {call.model ?? '工具'} · {statusLabels[call.status] ?? call.status} ·{' '}
                      {duration(call.started_at, call.ended_at)}
                    </span>
                    <span>
                      Prompt {call.prompt_version ?? '—'} · Token{' '}
                      {typeof call.usage_json?.total_tokens === 'number'
                        ? call.usage_json.total_tokens
                        : '—'}
                    </span>
                    {call.error_code && <span className="form-error">{call.error_code}</span>}
                  </div>
                ))}
              </details>
              <details className="trace-technical">
                <summary>工具调用（{run.tools.length}）</summary>
                {run.tools.map((tool) => (
                  <details className="trace-step" key={tool.id}>
                    <summary>
                      {tool.tool_name}
                      <StatusBadge status={tool.status} />
                    </summary>
                    <pre>
                      {JSON.stringify(
                        {
                          arguments: tool.args_redacted_json,
                          result: tool.result_ref,
                          error: tool.error_code,
                        },
                        null,
                        2,
                      )}
                    </pre>
                  </details>
                ))}
              </details>
              <details className="trace-technical">
                <summary>本次技能版本（{run.skills_snapshot.length}）</summary>
                <pre>{JSON.stringify(run.skills_snapshot, null, 2)}</pre>
              </details>
            </section>
            <section className="center-panel trace-event-panel">
              <h2>运行事件</h2>
              {events.data?.length ? (
                <ol className="run-events">
                  {events.data.map((event) => (
                    <RunEventCard event={event} key={event.event_id} />
                  ))}
                </ol>
              ) : (
                <p className="center-muted">暂无运行事件</p>
              )}
              {events.connection?.error && (
                <p className="form-error" role="alert">
                  {events.connection.error}
                </p>
              )}
            </section>
          </div>
        </>
      )}
      {confirm && (
        <CancelDialog
          pending={cancel.isPending}
          error={cancel.error?.message}
          onCancel={() => cancel.mutate()}
          onClose={() => setConfirm(false)}
        />
      )}
      {evidence && <EvidenceDialog id={evidence} onClose={() => setEvidence(undefined)} />}
    </main>
  );
}
const nodeNames: Record<string, string> = {
  analyse: '竞品分析',
  planner: '需求理解',
  resolver: '技能解析',
  collector: '证据采集',
  normalizer: '结构化整理',
  product: '产品能力',
  pricing: '定价策略',
  sentiment: '用户评价',
  synthesis: 'SWOT 与增强分析',
  writer: '报告撰写',
  reviewer: '质量审查',
};

const skillNames: Record<string, string> = {
  product_capability: '产品能力',
  pricing_analysis: '定价策略',
  user_sentiment: '用户评价',
  swot_analysis: 'SWOT 分析',
  market_landscape: '市场格局',
  business_model: '商业模式',
  strategic_recommendation: '战略建议',
};
function referenceIds(value: unknown): string[] {
  if (typeof value === 'string') return [value];
  if (Array.isArray(value)) return value.flatMap(referenceIds);
  if (typeof value === 'object' && value !== null)
    return Object.values(value).flatMap(referenceIds);
  return [];
}
