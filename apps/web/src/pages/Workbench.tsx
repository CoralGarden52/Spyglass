import { motion } from 'framer-motion';
import { ContentPlaceholder } from '../components/ContentPlaceholder';
import { useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate } from 'react-router';
import { useIdentity } from '../features/auth/session';
import { listProjects } from '../services/research';
import {
  ArrowRight,
  BarChart3,
  ChevronRight,
  ClipboardList,
  Clock3,
  Compass,
  FileText,
  Globe,
  ListChecks,
  MessageSquare,
  PieChart,
  Sparkles,
  Sun,
  Zap,
} from 'lucide-react';
import { WorkbenchSkills } from '../features/skills/WorkbenchSkills';
import { useWorkbench } from '../stores/workbench';
import { fetchReadiness } from '../services/health';
import { launchResearch, newLaunchAttempt, type LaunchAttempt } from '../services/launch';
import { useWorkspaceSummary } from '../features/workspace/useWorkspaceSummary';
import { WorkspaceStats } from '../features/workspace/WorkspaceStats';
import { totalCounts } from '../features/workspace/presentation';
import { useResearchIntake } from '../features/research/useResearchIntake';
import { ResearchIntakeDialog } from '../features/research/ResearchIntakeDialog';
import type { RunInput } from '../services/runs';

const templates = [
  {
    title: '竞品发现',
    description: '识别直接、间接与替代竞品，筛选值得深度研究的竞品池',
    icon: ClipboardList,
    prompt:
      '围绕【目标产品/目标业务/目标赛道】开展竞品发现与竞争格局调研，重点识别与其目标用户、核心需求、使用场景、产品能力或商业模式存在直接竞争、间接竞争或替代关系的产品。请分别整理主要竞品、潜在竞品和新兴产品，说明各产品的市场定位、目标用户、核心能力、主要差异以及竞争关系，并结合产品热度、市场影响力、增长趋势和近期动态，筛选出最值得重点研究的【1-5】个竞品，形成后续深度分析的竞品池。',
  },
  {
    title: '产品对标',
    description: '横向比较产品能力与体验，识别领先优势、差距及补齐方向',
    icon: ListChecks,
    prompt:
      '针对【目标产品】与所选竞品开展系统化产品对标，从产品定位、目标用户、核心场景、功能体系、关键工作流程、交互体验、技术能力、平台生态和扩展能力等维度进行横向比较。重点分析各竞品的核心功能覆盖情况、差异化能力、产品优势与明显短板，并区分基础能力、特色能力和壁垒能力，最终总结【目标产品】当前处于领先、持平或落后的能力，以及最值得借鉴和补齐的产品方向。',
  },
  {
    title: '市场洞察',
    description: '分析市场格局、需求变化与增长趋势，判断竞争焦点和机会窗口',
    icon: PieChart,
    prompt:
      '围绕【目标行业/细分赛道】分析当前市场发展情况，重点研究市场规模、发展阶段、增长趋势、主要参与者、竞争集中度、技术变化、用户需求变化及未来发展方向。识别当前市场中已经形成共识的产品能力、正在快速增长的新需求、尚未被充分满足的细分场景以及潜在市场机会，并结合主要竞争者近期产品更新、融资、合作、用户增长或战略调整，判断该市场未来【1–3年】可能出现的主要竞争焦点和机会窗口。',
  },
  {
    title: '产品战略',
    description: '综合竞争优势与能力缺口，制定优先投入方向和长期壁垒策略',
    icon: Compass,
    prompt:
      '基于【目标产品/目标业务】当前定位，对所在市场、主要竞品、用户需求、产品能力和商业模式进行综合分析，判断产品当前最主要的竞争优势、能力缺口和发展机会。重点寻找可以建立差异化的目标用户、细分场景、核心功能、技术能力、服务模式或商业模式，并分析哪些方向已经高度同质化、哪些方向仍存在竞争空白，最终提出未来【6–12个月】可优先投入的产品方向，包括重点建设能力、应避免的竞争区域以及能够形成长期竞争壁垒的战略建议。',
  },
];

export function Workbench() {
  const store = useWorkbench();
  const { draft, setDraft, mode, setMode } = store;
  const hasTemplateFields = /\[(产品名称[^\]]*|目标行业)\]|【目标[^】]*】/.test(draft);
  const attempt = useRef<LaunchAttempt | null>(null);
  const [locked, setLocked] = useState(false);
  const [savedThreadId, setSavedThreadId] = useState<string>();
  const navigate = useNavigate();
  const client = useQueryClient();
  const readiness = useQuery({
    queryKey: ['system', 'readiness'],
    queryFn: fetchReadiness,
    retry: false,
  });
  const available =
    readiness.data?.status === 'ready' &&
    readiness.data.providers.deepseek === 'configured' &&
    readiness.data.providers.deepseek_search === 'configured';
  const launch = useMutation({
    mutationFn: (input: RunInput) => {
      if (!attempt.current) attempt.current = newLaunchAttempt(input);
      else if (!locked) {
        attempt.current.input = input;
        attempt.current.threadKey = crypto.randomUUID();
        attempt.current.runKey = crypto.randomUUID();
      }
      setLocked(true);
      return launchResearch(attempt.current);
    },
    onError: () => setSavedThreadId(attempt.current?.threadId),
    onSuccess: ({ threadId, run }) => {
      client.setQueryData(['run', run.id], { schema_version: 1, data: run });
      void client.invalidateQueries({ queryKey: ['projects'] });
      navigate(`/threads/${threadId}`);
    },
  });
  const intake = useResearchIntake((input) => launch.mutate(input));
  const preparing = intake.isPending || launch.isPending;
  const canBegin = Boolean(draft.trim()) && !hasTemplateFields && available && !preparing;
  function begin() {
    if (launch.error && attempt.current) launch.mutate(attempt.current.input);
    else
      intake.start({
        user_message: draft.trim(),
        mode,
        scenario_skill_id: store.scenarioSkillId,
        advanced_skill_ids: store.advancedSelection === 'manual' ? store.advancedSkillIds : [],
        advanced_skill_selection: store.advancedSelection,
      });
  }
  const { data: identity } = useIdentity();
  const recent = useQuery({
    queryKey: ['projects', 'recent'],
    queryFn: () => listProjects(),
    retry: false,
  });
  const summary = useWorkspaceSummary();
  return (
    <motion.main
      className="workbench"
      initial={false}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.35 }}
    >
      <section className="welcome">
        <h1>
          <Sun size={40} strokeWidth={1.8} />
          你好，{identity?.user.display_name}
        </h1>
      </section>
      <section className="composer" aria-label="新建研究">
        <label className="sr-only" htmlFor="research-input">
          研究目标
        </label>
        <textarea
          id="research-input"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              if (canBegin) begin();
            }
          }}
          enterKeyHint="send"
          disabled={preparing || locked}
          maxLength={8000}
          placeholder="输入产品名称、所属行业和研究目标，对比产品能力、定价与用户口碑"
        />
        <div className="composer-toolbar">
          <div className="mode-options" role="group" aria-label="报告模式">
            {(
              [
                { id: 'quick', label: '快速调研', icon: Zap },
                { id: 'standard', label: '标准调研', icon: BarChart3 },
                { id: 'deep', label: '深度调研', icon: Clock3 },
              ] as const
            ).map(({ id, label, icon: Icon }) => (
              <button
                key={id}
                className={mode === id ? 'mode-button selected' : 'mode-button'}
                aria-pressed={mode === id}
                onClick={() => setMode(id)}
                disabled={preparing || locked}
              >
                <Icon size={17} />
                {label}
              </button>
            ))}
          </div>
          <div className="composer-actions">
            <button
              className="primary-button"
              disabled={!canBegin}
              onClick={begin}
              aria-describedby="research-disabled"
            >
              {intake.isPending
                ? '正在识别研究范围…'
                : launch.isPending
                  ? '正在创建研究…'
                  : launch.error
                    ? '重试开始分析'
                    : '开始分析'}{' '}
              <ArrowRight size={18} />
            </button>
          </div>
        </div>
        {(hasTemplateFields || (!readiness.isPending && !available)) && (
          <p id="research-disabled" className="composer-note">
            {hasTemplateFields
              ? '请将模板中的目标产品、业务或赛道替换为本次研究对象后，再开始分析。'
              : '研究服务未就绪或 DeepSeek 模型/搜索未配置，请检查服务配置后重试。'}
          </p>
        )}
        {launch.error && (
          <div role="alert" className="form-error">
            {launch.error.message}。已保留配置和创建记录，重试将使用同一幂等请求。
          </div>
        )}
        {intake.error && (
          <p role="alert" className="form-error">
            {intake.error.message}
          </p>
        )}
        {launch.error && (
          <button
            className="text-button"
            onClick={() => {
              const savedThread = attempt.current?.threadId;
              if (savedThread) navigate(`/threads/${savedThread}`);
              else {
                setLocked(false);
                launch.reset();
              }
            }}
          >
            {savedThreadId ? '打开已保存会话并调整配置' : '返回编辑研究需求'}
          </button>
        )}
      </section>
      <fieldset className="workbench-skills-fieldset" disabled={preparing || locked}>
        <WorkbenchSkills />
      </fieldset>
      <section className="template-section">
        <div className="section-heading">
          <div className="section-title">
            <ClipboardList size={23} />
            <h2>推荐模板</h2>
          </div>
        </div>
        <div className="template-grid">
          {templates.map(({ title, description, icon: Icon, prompt }) => (
            <motion.button
              whileHover={{ y: -3 }}
              key={title}
              className="template-card"
              onClick={() => {
                setDraft(prompt);
                document.querySelector<HTMLTextAreaElement>('#research-input')?.focus();
              }}
              disabled={preparing || locked}
            >
              <span className="tile-icon green">
                <Icon size={26} />
              </span>
              <div>
                <h3>{title}</h3>
                <p>{description}</p>
              </div>
              <ChevronRight size={17} />
            </motion.button>
          ))}
        </div>
      </section>
      <div className="bottom-grid">
        <section className="recent-panel">
          <div className="section-heading">
            <div className="section-title">
              <Clock3 size={21} />
              <h2>最近调研</h2>
            </div>
            <Link className="text-button" to="/research">
              查看全部
            </Link>
          </div>
          {recent.isPending ? (
            <ContentPlaceholder />
          ) : recent.error ? (
            <div role="alert">
              <p className="muted">最近调研加载失败</p>
              <button className="text-button" onClick={() => void recent.refetch()}>
                重新加载
              </button>
            </div>
          ) : recent.data?.data.length ? (
            <div className="recent-projects">
              {recent.data.data.slice(0, 2).map((project) => (
                <Link key={project.id} to={`/research/${project.id}`} className="recent-project">
                  <FileText size={23} />
                  <div>
                    <h3>{project.title}</h3>
                    <p className="muted">
                      {new Date(project.created_at).toLocaleDateString('zh-CN')} · 已保存项目
                    </p>
                  </div>
                  <ChevronRight size={16} />
                </Link>
              ))}
            </div>
          ) : (
            <div className="empty-research">
              <span className="empty-icon">
                <MessageSquare size={26} />
              </span>
              <div>
                <h3>尚未创建调研</h3>
                <p>在“我的调研”创建项目，这里将展示最近记录。</p>
              </div>
              <Sparkles size={20} />
            </div>
          )}
        </section>
        <div className="workbench-overview">
          <section className="center-panel">
            <h3>工作空间概览</h3>
            <WorkspaceStats
              items={[
                {
                  label: '累计调研',
                  value: totalCounts(summary.data?.project_counts),
                  icon: ClipboardList,
                },
                { label: '有效情报', value: summary.data?.intelligence_count, icon: Globe },
                {
                  label: '已生成报告',
                  value: totalCounts(summary.data?.report_counts),
                  icon: FileText,
                },
                {
                  label: '近 7 天新增调研',
                  value: summary.data?.recent_project_count,
                  icon: BarChart3,
                },
              ]}
            />
            {summary.error && (
              <button className="text-button" onClick={() => void summary.refetch()}>
                重试加载统计
              </button>
            )}
          </section>
        </div>
      </div>
      {intake.draft && (
        <ResearchIntakeDialog
          response={intake.draft.response}
          onConfirm={intake.confirm}
          onClose={intake.close}
        />
      )}
    </motion.main>
  );
}
