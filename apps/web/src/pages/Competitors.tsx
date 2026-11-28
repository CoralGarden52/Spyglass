import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useLocation, useNavigate, useParams } from 'react-router';
import {
  ArrowUpRight,
  Bookmark,
  BookOpen,
  ChevronRight,
  ExternalLink,
  FileText,
  Pencil,
  Plus,
  Radar,
  ShieldCheck,
} from 'lucide-react';
import {
  getCompetitor,
  listCompetitors,
  refreshIntelligence,
  updateCompetitor,
} from '../services/workspace';
import { ApiError } from '../services/client';
import { EvidenceDialog } from '../features/reports/ProjectReports';
import { StructuredAnalysis } from '../features/reports/StructuredAnalysis';
import { CompetitorEditor } from '../features/workspace/CompetitorEditor';
import { CoreFindings } from '../features/workspace/CompetitorOverview';
import { competitorInput } from '../features/workspace/competitorInput';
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
import { dateTime, safeUrl } from '../features/workspace/presentation';

const tabs = {
  overview: '概览',
  product_capability: '产品能力',
  pricing_analysis: '定价模式',
  user_sentiment: '用户评价',
  technical: '技术生态',
  business_model: '商业模式',
  sources: '证据来源',
};

export function Competitors() {
  const { id } = useParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { q, offset, params, change } = useCenterFilters();
  const followed = params.get('followed') ?? '';
  const [creating, setCreating] = useState(false);
  const query = useQuery({
    queryKey: ['competitors', q, offset, followed],
    queryFn: () => listCompetitors(q, offset, followed),
    retry: false,
  });
  const selected = id ?? query.data?.data[0]?.id;
  return (
    <main className="business-page center-page">
      <CenterHeading title="竞品档案" count={query.data?.meta.total}>
        <RefreshButton pending={query.isFetching} refresh={() => void query.refetch()} />
        <button className="soft-button" onClick={() => setCreating(true)}>
          <Plus size={17} />
          新建竞品
        </button>
      </CenterHeading>
      <div className="competitor-layout">
        <section className="center-panel competitor-directory" aria-label="竞品列表">
          <SearchForm
            key={q}
            query={q}
            label="搜索竞品"
            onSearch={(value) => change({ q: value, offset: 0 })}
          />
          <div className="directory-filters" role="group" aria-label="关注筛选">
            <button
              className={!followed ? 'selected' : ''}
              aria-pressed={!followed}
              onClick={() => change({ followed: '', offset: 0 })}
            >
              全部竞品
            </button>
            <button
              className={followed ? 'selected' : ''}
              aria-pressed={!!followed}
              onClick={() => change({ followed: 'true', offset: 0 })}
            >
              <Bookmark size={14} />
              我关注的
            </button>
          </div>
          <QueryState
            pending={query.isPending}
            error={query.error}
            retry={() => void query.refetch()}
          />
          {query.data?.data.map((item) => (
            <Link
              key={item.id}
              to={`/competitors/${item.id}${location.search}`}
              className={`competitor-row ${selected === item.id ? 'selected' : ''}`}
            >
              <span className="competitor-monogram">{item.name.slice(0, 1).toUpperCase()}</span>
              <div>
                <strong>
                  {item.name}
                  {item.followed && <Bookmark size={13} className="inline-bookmark" />}
                </strong>
                <span>
                  {item.description || item.company || item.project_title || '待补充资料'}
                </span>
                <span>
                  {item.category || '未分类'} ·{' '}
                  {new Date(item.updated_at).toLocaleDateString('zh-CN')}
                </span>
              </div>
              <ChevronRight size={16} />
            </Link>
          ))}
          {query.data?.data.length === 0 && (
            <EmptyState
              action={false}
              title="暂无匹配竞品"
              description="新建档案，或从一次调研中自动积累。"
            />
          )}
          <Pager meta={query.data?.meta} change={(value) => change({ offset: value })} />
        </section>
        {selected ? (
          <CompetitorDetails key={selected} id={selected} />
        ) : (
          <EmptyState
            title="建立你的竞品档案"
            description="新建竞品后，即可关注并发起调研。"
            action={false}
          />
        )}
      </div>
      {creating && (
        <CompetitorEditor
          close={() => setCreating(false)}
          saved={(value) => {
            setCreating(false);
            navigate(`/competitors/${value}`);
          }}
        />
      )}
    </main>
  );
}

function CompetitorDetails({ id }: { id: string }) {
  const [tab, setTab] = useState<keyof typeof tabs>('overview');
  const [evidence, setEvidence] = useState<string>();
  const [editing, setEditing] = useState(false);
  const key = useRef(crypto.randomUUID());
  const client = useQueryClient();
  const navigate = useNavigate();
  const query = useQuery({
    queryKey: ['competitor', id],
    queryFn: () => getCompetitor(id),
    retry: false,
    refetchInterval: ({ state }) => {
      const current = state.data?.data;
      if (!current || current.overview.autofill_status === 'failed') return false;
      if (
        current.overview.autofill_status === 'running' ||
        (!current.overview.findings.length && current.overview.sources.length)
      )
        return 2000;
      if (current.overview.searched_at || current.overview.autofill_status === 'completed')
        return false;
      return [
        current.company,
        current.founded_year,
        current.country,
        current.category,
        current.website,
        current.description,
      ].some((value) => !value)
        ? 2000
        : false;
    },
  });
  const item = query.data?.data;
  const follow = useMutation({
    mutationFn: async () => {
      const followed = !item!.followed;
      const save = async () => {
        const { data: latest } = await getCompetitor(id);
        return updateCompetitor(
          id,
          { ...competitorInput(latest), followed, expected_updated_at: latest.updated_at },
          key.current,
        );
      };
      // Autofill can finish between reading the profile and changing its follow state.
      return save().catch((error: unknown) => {
        if (!(error instanceof ApiError) || error.code !== 'competitor_version_conflict')
          throw error;
        key.current = crypto.randomUUID();
        return save();
      });
    },
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ['competitor', id] }),
        client.invalidateQueries({ queryKey: ['competitors'] }),
        client.invalidateQueries({ queryKey: ['workspace-summary'] }),
      ]);
      key.current = crypto.randomUUID();
    },
  });
  const update = useMutation({
    mutationFn: () => refreshIntelligence([id], key.current),
    onSuccess: ({ data }) => {
      void client.invalidateQueries({ queryKey: ['projects'] });
      navigate(`/threads/${data.thread_id}`);
    },
  });
  if (!item)
    return (
      <QueryState
        pending={query.isPending}
        error={query.error}
        retry={() => void query.refetch()}
      />
    );
  const website = safeUrl(item.website);
  const section = item.sections.find(
    (value) => value.skill_id === (tab === 'technical' ? 'product_capability' : tab),
  );
  const swot = item.sections.find((value) => value.skill_id === 'swot_analysis');
  return (
    <section className="competitor-detail" aria-label={`${item.name}档案`}>
      <div className="center-panel competitor-profile-heading">
        <span className="competitor-monogram large">{item.name.slice(0, 1).toUpperCase()}</span>
        <div>
          <h2>
            {item.name}{' '}
            {website && (
              <a href={website} rel="noopener noreferrer" target="_blank" aria-label="打开官网">
                <ExternalLink size={18} />
              </a>
            )}
          </h2>
          <p>{item.description || '尚未填写产品简介'}</p>
          <div className="profile-tags">
            {[item.category, item.company, item.country].filter(Boolean).map((value) => (
              <span className="center-tag" key={value}>
                {value}
              </span>
            ))}
          </div>
        </div>
        <div className="profile-actions">
          <div className="center-actions">
            <button
              className={item.followed ? 'soft-button' : 'outline-button'}
              disabled={follow.isPending}
              onClick={() => {
                key.current = crypto.randomUUID();
                follow.mutate();
              }}
            >
              <Bookmark size={16} />
              {item.followed ? '已关注' : '关注竞品'}
            </button>
            <button className="icon-button" aria-label="编辑档案" onClick={() => setEditing(true)}>
              <Pencil size={17} />
            </button>
          </div>
          <span>更新于 {new Date(item.updated_at).toLocaleDateString('zh-CN')}</span>
          <span>资料完整度 {item.completeness}%</span>
        </div>
      </div>
      {(follow.error || update.error) && (
        <p role="alert" className="form-error">
          {follow.error?.message ?? update.error?.message}
        </p>
      )}
      <div className="center-tabs profile-tabs" role="group" aria-label="档案内容">
        {Object.entries(tabs).map(([value, label]) => (
          <button
            key={value}
            aria-pressed={tab === value}
            className={tab === value ? 'selected' : ''}
            onClick={() => setTab(value as keyof typeof tabs)}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === 'overview' ? (
        <>
          <div className="profile-overview-grid">
            <div className="center-panel">
              <h3>
                <BookOpen size={18} />
                基本信息
              </h3>
              <dl className="center-facts">
                <dt>公司名称</dt>
                <dd>{item.company || '待补充'}</dd>
                <dt>成立年份</dt>
                <dd>{item.founded_year ? `${item.founded_year} 年` : '待补充'}</dd>
                <dt>总部地区</dt>
                <dd>{item.country || '待补充'}</dd>
                <dt>所属赛道</dt>
                <dd>{item.category || '未分类'}</dd>
                <dt>官网</dt>
                <dd>
                  {website ? (
                    <a href={website} rel="noopener noreferrer" target="_blank">
                      {website} <ExternalLink size={14} />
                    </a>
                  ) : (
                    '未检索到资料'
                  )}
                </dd>
                <dt>研究快照</dt>
                <dd>
                  {item.snapshot_count} 次 · {item.evidence_ids.length} 条直接证据
                </dd>
              </dl>
            </div>
            <div className="center-panel">
              <h3>
                <FileText size={18} />
                产品简介
              </h3>
              <p className="profile-description">{item.description || '暂无产品简介'}</p>
              <CoreFindings item={item} />
            </div>
          </div>
          <div className="center-panel">
            <h3>
              <ShieldCheck size={18} />
              信息完整度
            </h3>
            <div className="profile-completeness">
              <div
                className="completeness-ring"
                style={{ background: `conic-gradient(#0c5b3d ${item.completeness}%, #eaf2ed 0)` }}
              >
                <strong>{item.completeness}%</strong>
              </div>
              <div>
                <strong>
                  {item.completed_fields} / {item.total_fields} 项已补充
                </strong>
                <p>6 项基础资料、4 类有证据的核心分析</p>
              </div>
              <button className="outline-button" onClick={() => setEditing(true)}>
                完善档案 <ChevronRight size={15} />
              </button>
            </div>
          </div>
          {swot && (
            <div className="center-panel">
              <h3>优势与风险</h3>
              <ul className="profile-findings">
                {swot.claims.slice(0, 6).map((claim) => (
                  <li key={claim.id}>{claim.statement}</li>
                ))}
              </ul>
            </div>
          )}
        </>
      ) : tab === 'sources' ? (
        <div className="center-panel">
          <h3>直接关联证据</h3>
          {item.evidence_ids.length ? (
            <div className="evidence-link-list">
              {item.evidence_ids.map((ref, index) => (
                <button key={ref} className="outline-button" onClick={() => setEvidence(ref)}>
                  证据 {index + 1} <ArrowUpRight size={15} />
                </button>
              ))}
            </div>
          ) : (
            <EmptyState action={false} title="暂无直接关联证据" description="发起调研补充资料。" />
          )}
        </div>
      ) : (
        <div className="center-panel">
          <h3>{tabs[tab]}</h3>
          {section && <StructuredAnalysis analysis={section.analysis} onEvidence={setEvidence} />}
          {section?.claims.length ? (
            section.claims.map((claim) => (
              <article className="competitor-finding" key={claim.id}>
                <StatusBadge status={claim.status} />
                <p>{claim.statement}</p>
                {claim.evidence_ids
                  .filter((ref) => item.evidence_ids.includes(ref))
                  .map((ref, index) => (
                    <button key={ref} className="text-button" onClick={() => setEvidence(ref)}>
                      证据 {index + 1}
                    </button>
                  ))}
              </article>
            ))
          ) : (
            <EmptyState
              action={false}
              title="暂无已关联的分析"
              description={
                tab === 'technical'
                  ? '技术能力结论随产品分析一同采集，保留来源后展示。'
                  : '完成相关研究后，在这里查看有来源的分析。'
              }
            />
          )}
        </div>
      )}
      <div className="center-panel profile-bottom-actions">
        <button
          className="primary-button"
          disabled={update.isPending}
          onClick={() => {
            key.current = crypto.randomUUID();
            update.mutate();
          }}
        >
          <Radar size={16} />
          {update.isPending ? '正在创建研究…' : '更新竞品情报'}
        </button>
        {item.thread_id && (
          <Link className="outline-button" to={`/threads/${item.thread_id}`}>
            继续调研 <ArrowUpRight size={16} />
          </Link>
        )}
        {item.report_id && (
          <Link className="text-button" to={`/reports/${item.report_id}`}>
            查看完整调研报告 <ArrowUpRight size={16} />
          </Link>
        )}
        {item.project_id && (
          <Link className="text-button" to={`/research/${item.project_id}`}>
            来源调研
          </Link>
        )}
        <span className="center-muted">
          {item.collected_at ? `最近采集 ${dateTime(item.collected_at)}` : '尚未开始采集'}
        </span>
      </div>
      {evidence && <EvidenceDialog id={evidence} onClose={() => setEvidence(undefined)} />}
      {editing && (
        <CompetitorEditor
          item={item}
          close={() => setEditing(false)}
          saved={() => setEditing(false)}
        />
      )}
    </section>
  );
}
