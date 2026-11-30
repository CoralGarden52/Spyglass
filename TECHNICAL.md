# Spyglass — 技术设计文档（TECHNICAL）

> 该文档是 MVP 的可执行架构约定。业务需求见 `PRD.md`，页面和原图映射见 `DESIGN.md`，Codex 规则见 `AGENTS.md`。所示 JSON、SQL、Python 为**协议/实现示例**，实施时补足完整定义、异常处理和测试。

## 1. 技术栈与架构原则

### 研究前范围确认（2026-11-26）

- POST `/api/v1/research/intake` 使用认证、Origin/CSRF 和幂等键，调用既有 ModelProvider 生成研究方式、对象或主题、领域及最多六个实际比较产品。`scope_type=product` 只用于明确指定目标产品，`subject` 是必须入选的目标产品；`scope_type=domain` 用于领域或无主次的产品研究，`subject` 仅为主题，不强制进入产品名单，也不将首个推荐产品设为目标。历史缺省类型按 product 读取。复用 `workspace_commands` 持久化同租户、同用户的幂等响应；此阶段不创建 Project/Thread/Run，不调用搜索或分析。前端为该模型请求单独保留 75 秒等待时间，避免普通请求的 15 秒限制提前中断。供应商错误返回 503，无效范围返回 502，同键异请求返回 409。
- 工作台与会话追加请求先展示相同的可编辑确认表单，可纠正研究方式。领域模式显示“研究主题”和可自由调整的产品名单；指定产品模式显示“研究对象”并保留目标产品。十项维度由后端 Literal 协议提供且默认全选，视角默认通用／综合，市场、人群和时间默认不限；服务端在保存 intake 响应前固定初始维度、范围和空白 extra，确认后的选择和用户补充不被重置。前端移除准确性下拉，历史 scope_accuracy 字段保持可读；对象/主题/领域仍可直接编辑。额外补充只显示占位提示，不接受模型生成的预填文字。用户可勾选或添加产品；完整产品名不按空格拆分。后端拒绝空名单、超过六个、重复名称，以及指定产品模式遗漏目标产品的名单。研究类型随 ResearchBrief 持久化并注入全部后续角色，领域模式只检索确认产品，以平级产品比较和行业结论为分析视角；不需要新增数据库迁移。
- 确认后的 `ResearchBrief` 随 RunRequest 存入既有 `request_json`，RunView 返回该配置。Planner 使用确认名单直接建立研究计划，不重新调用模型挑选产品。旧调用方未提供 brief 时仍使用 Planner；系统提示词解释“某产品的竞品”需要发现同领域竞争者，最多六个对象，不再只提取点名产品。
- NodeContext 向 Collector/Normalizer/Analyst/Writer/Reviewer 注入确认范围与统一执行规则；报告视角、重点、市场、人群和补充背景均进入实际模型输入。五项必选核心 Skills 始终执行。
- coverage_searches 对每个确认产品执行第 18 节 S1 的模式预算，并在查询中包含领域、指定市场与人群。评论/市场查询按时效使用近 30 天、365 天或不加日期限制；不限时间会移除模型擅自添加的日期过滤。产品/定价查询保留无发布日期的现行官方页面。此功能是创建 Run 前的范围确认，不改变 LangGraph resume 协议，不需要新增数据库迁移。

### 商业研究写作治理（2026-11-26）

- 角色提示词当前为 `business-research-decision-framework-v27`，`NodeContext.call` 为所有角色统一注入 `WRITING_STYLE`。充分证据直接陈述，商业推断说明机制，预测给出假设与时间；具体检索缺口仅保留在内部 limitations、证据状态与 Reviewer issues，正文不描述检索或 Skill 过程；具体来源冲突按版本、日期和适用条件解释。
- 13 项 Skill 升为 0.5.0，工具、依赖、搜索配额不变。`limitations` 保留为具体缺口/冲突数组；`sampling_bias` 取消至少一项的要求，允许 []。Finding.statement 的 Schema 描述强调结论、依据和商业影响。历史快照的 Schema 和正文继续冻结，新版本使用新 Schema。
- Analyst 提供结构化比较事实，Writer 负责标题、章节映射和有来源的解释性正文；Writer 同时读取分析产物与本次检索证据，补充差异原因、使用场景和商业影响。每节 `narrative` 保存段落及 Evidence ID，旧报告缺省为空列表；页面、文档和 PDF 同时展示精简比较表与正文。报告构建取消固定免责声明；Reviewer 以准确性、来源、深度、清晰度、完整性和商业价值评判，审查问题存 QualityReview，不再复制为报告通用说明。
- 页面、文档初始化和 PDF 不复制章节 limitations，不生成研究缺口说明、警告框或逐条“有来源/待验证”标签。insufficient_evidence 条目在比较表投影为“—”，原始 statement 和状态保留用于审查；不再作为单列正文或套餐明细展示。空章节不追加“本节未检索到相关资料”。保留业务风险、样本口径、引用、状态及可打开的审查记录，人工保存正文继续优先读取。详细规则与示例见 `docs/WRITING_STYLE_GOVERNANCE.zh-CN.md`。

### 多竞品比较与引用（2026-11-26）

- Finding 新增可选 `competitor_name`、`comparison_key`；ReviewObservation 新增可选 `competitor_name`，评论归属从持久化样本读取。历史冻结 Schema 不强加新字段。Analyst 输出明确产品及统一维度，跨产品判断保持独立。
- 报告读取 API 新增 `comparisons`、`references`。`domain/report_presentation.py` 依照持久化研究计划的产品顺序生成行列；没有显式产品归属的历史条目保留正文，不根据查询标签推测。表格之外的结论、原始研究和证据仍可查看。
- 引用按表格、剩余正文和结构化条目的实际展示顺序首次编号，每个 Evidence ID 全文只分配一个编号。正文与对比表的编号直接链接原始网页，新标签打开；审计面板继续提供证据详情，无网页地址的引用保留证据弹窗。来源查询限定同 Tenant、同 Run。人工文档保留 `#evidence-{id}` 关联，阅读页映射为真实 URL，按链接出现顺序编号，原研究引用接续保留，历史文档正文不改写。
- 页面、Tiptap 文档与 PDF 共享比较数据和编号。手机表格通过滚动容器保持列宽；PDF 按每组三个产品分表并重复维度列。前端类型随 OpenAPI 生成。

### 工作空间页面联通补充（2026-11-26）

- 竞品概览提供 POST `/competitors/{id}/enrich` 和 `/competitors/{id}/summarize`，使用写权限、CSRF、幂等键和 `expected_updated_at`。前者每次只执行一个 DeepSeek 搜索（最多 5 个来源）与一个模型请求，同时生成公司、成立年份、总部、赛道、官网、简介及一段核心发现总结；资料仅填空字段，保留已有核心发现。模型输出 `findings` 固定一项，`statement` 是连贯段落，不含分条、引用编号、链接或来源署名；引用 ID 仅作为内部元数据保存并校验。后者保留为兼容接口，并供旧档案自动补齐总结，复用保存的来源与研究结果，不截取 Analyst 原文。
- `0009_competitor_overview` 为竞品目录增加可空 `overview_json`，保存字段来源、来源摘要、独立总结、生成时间和模型/usage/提示词版本审计。旧记录返回空概览。引用必须属于该竞品可访问的来源或有效研究证据；官网取产品主页，不取母公司企业官网，域名必须出现在该字段引用的来源中。域名匹配兼容有无 www 前缀，排除域名子串及 URL 路径误匹配。未获资料支持的官网不写入，拒绝原因保存在 `generation.enrich.rejected_fields`，其他有效字段、来源及核心发现照常保存；已填官网不受模型建议影响。资料与总结保存后刷新直接读取，不在 GET 中自动调用模型。冲突返回 409，引用或输出格式错误返回 502，供应商错误返回 503。
- `CompetitorAutofill` 在模型及搜索已配置、迁移就绪后启动，后台扫描已有及后续新建的 `competitor_directory`。使用 `FOR UPDATE SKIP LOCKED` 和持久化执行标记认领档案，以该租户有效创建者及成员身份调用资料补全服务；待补全档案一次合并检索，同时生成资料与核心发现。已有来源但缺少核心发现的旧档案只执行一次总结，不重复检索；已有总结及用户编辑保留。完整且无来源或已尝试的档案跳过；失败保留状态，不随刷新、重启或多进程重复付费调用。测试环境通过受控 Provider 显式启动 worker，避免使用真实付费服务。
- 前端 `CompetitorOverview.tsx` 将自动生成的核心发现直接渲染为一个段落，兼容旧档案的多条内容，不展示列表、引用编号和链接；移除“生成总结/重新总结”按钮，以及基本资料专项搜索窗口、按钮、完成提示及长来源列表。详情在资料或核心发现生成期间读取后台保存结果，结束后停止轮询；GET 不触发搜索。已填资料通过编辑档案修改，资料引用仍保存在 `overview_json` 中。

- 七个导航路由均读取真实 API；新增 `/competitors`、`/competitors/:id`、`/intelligence`、`/reports`、`/reports/:id`、`/runs`、`/runs/:id` 页面。新业务页面按路由加载，沿用现有设计系统。
- 新增认证查询：GET `/api/v1/competitors`、`/competitors/{id}`、`/intelligence`、`/reports`、`/runs`、`/runs/{id}/trace`。列表均有 `q/limit/offset` 与 `meta.total/limit/offset`；竞品支持 `followed/category`，情报支持 `category/project_id/run_id/competitor_id/days`，报告支持 `status/days/sort`，运行支持 `status/days/mode`。每一层关联都限定当前 Tenant，外部 UUID 无权访问返回 404。
- `0007_workspace_management` 增加独立 `competitor_directory` 和 `workspace_commands`。POST `/competitors`、PATCH `/competitors/{id}` 支持基本资料和关注状态；以 Tenant + 规范化名称去重，编辑要求 `expected_updated_at`。不可变 `CompetitorProfile` 研究快照保持原样；目录连接同租户该产品的最新快照，只有显式证据引用/竞品定位的结论才投影到档案，完整度按六项资料和四项有证据的核心分析计算。
- GET `/workspace/summary?days=30` 聚合真实项目/报告/运行状态、近七天项目、竞品/关注数、来源、证据分类和采集日分布；没有实际 Token 记录时返回 null。GET `/research` 支持状态/场景和更新时间/创建时间/标题排序，包含真实来源/结论/竞品快照数。DELETE `/research/{id}` 只归档，项目锁和活动 Run 检查防止归档后开始研究；历史仍可读。
- 情报基于 Evidence/Source 汇集，采集时间与发布时间分开；右栏是采集量分布，不代表互联网热度。POST `/intelligence/refresh` 接收最多十个竞品 ID，校验归属与配置，复用真实 Project/Thread/Run 和执行器；各提交边界使用稳定幂等键。没有配置时在创建草稿前拒绝。它是用户主动更新，尚无定时监测，普通刷新只重新查询。
- GET `/reports/{id}?version=N` 返回指定版本，含 `viewed_version/versions/current_version`。PATCH 同路径接收 `expected_version/title/sections[{skill_id,heading,claims[{id,statement}]}]`，要求 Origin、CSRF、Idempotency-Key。锁定报告后校验版本及原章节/结论标识，保存新的 ReportVersion；证据关联不可由编辑请求替换。人工改写结论变为 unsupported，报告变为 needs_review，原模型分析和审查历史保留。
- 编辑版本 ID 由 report/user/idempotency-key 生成稳定 UUID，使用既有 ReportVersion 主键实现持久幂等；同键异内容与并发版本冲突返回 409。活动 Run 的报告不能人工编辑。研究报告、原分析与证据历史不因人工编辑而覆盖。
- `0008_report_documents` 为 ReportVersion 增加独立可空 `document_json`。PATCH `/reports/{id}/document` 接收 `{expected_version,title,document}`，保存 Tiptap 3 的受限文档树并生成新版本；GET 报告返回可空 `document`。原始 `content_json` 的章节、结论与证据保持原样，文档状态为 needs_review；原结构化编辑接口继续兼容。校验节点/属性白名单、安全链接、十六进制颜色、有限字体/字号、最多 16 层/10000 节点/20 万字符/1MB JSON，以及表格布局；拒绝原始 HTML、脚本、任意 CSS、外部图片和非法层级。
- 前端文档路由提供纸张/目录、富文本工具栏、表格行列/合并拆分、手动新版本保存、Ctrl/⌘+S、路由离开与关闭页面提醒。文字颜色只提供默认、灰、红、橙、绿、蓝、紫；高亮只提供浅黄、浅绿、浅蓝、浅粉、浅紫及取消高亮，不调用系统全色盘，旧文档已有颜色继续保留。未保存内容不会被导出，保存失败时保留编辑器草稿。原始研究与证据折叠展示，人工改写正文与已核验研究结果分开表达。无实时协作、评论、自动保存或图片上传。PDF 优先渲染所选版本文档树（文字颜色/高亮/字号/列表/表格等），无文档时沿用结构化导出；两条路径的正文引用均可点击原网址，末尾只列统一编号与引用链接，不附来源摘要、标题和采集信息。服务端 PDF 字体使用内置中文字体，浏览器自选字体与中文粗斜体精确排版使用浏览器打印。
- Trace 汇总 RunStep、ToolCall、RuntimeCall 和冻结技能快照；`0007` 为 RuntimeCall 增加 `step_id` 及 `input_summary_json`，记录实际活动步骤、Schema 名、上下文字段和集合数量，不保存原始私密 Prompt。并行调用按真实步骤关联；旧记录无关联时不猜测。运行事件复用 history/SSE，导出为 JSON；用量未知为空值。
- POST `/reports/{id}/export` 接收 `{format:"pdf",version?:N}`，校验 Origin、CSRF、Idempotency-Key 和 Tenant 后，在线程池中从指定持久化 ReportVersion 生成 ReportLab 中文 A4 PDF，包含章节、结论状态、证据链接、限制和页码；不读取浏览器 DOM 或未保存编辑，不支持格式返回 422。另保留浏览器打印。测试用独立数据库，浏览器 API 18001/Web 5174 避免干扰正在运行的业务实例。

| 层              | 选择                                                           | 说明                                         |
| --------------- | -------------------------------------------------------------- | -------------------------------------------- |
| Web             | React 19、TypeScript、Vite、TailwindCSS、Zustand、React Router | 前端应用                                     |
| UI 辅助         | ReactFlow、ECharts（可按需使用 D3）、Framer Motion、Lucide     | 流程图/报告图表/动效/图标                    |
| 数据请求        | TanStack Query + OpenAPI 生成的 TS 类型                        | 服务端状态与类型同步；Zustand 管本地 UI 状态 |
| HTTP            | FastAPI + Pydantic v2                                          | 认证、租户、业务 API、SSE                    |
| Agent           | LangGraph Python                                               | Agent Graph、Checkpoint、状态和中断          |
| DB              | PostgreSQL + pgvector、SQLAlchemy 2、Alembic                   | 业务数据与向量；迁移显式管理                 |
| Redis           | Redis                                                          | 认证/全局搜索限流、运行事件通知；可靠队列尚未接入 |
| AI Provider     | DeepSeek API，经自有适配层                                     | 接口隔离、可替换、记录模型版本               |
| Search Provider | DeepSeek Search API，经 Tool 适配层                            | 搜索结果规范化、去重、来源记录               |
| 测试            | pytest、Vitest、React Testing Library、Playwright              | 单元、集成与端到端                           |
| 部署            | Docker Compose，明确镜像版本和迁移指令                         | MVP 单实例部署；未来拆分 API/Worker          |

架构原则：模块化单体；业务 API 不直接承载 Graph 编排细节；Graph 不直接处理 HTTP/认证；Model/Tool/Storage 通过接口隔离；每个可追踪执行具有不可混用的 `tenant_id`、`user_id`、`project_id`、`thread_id` 和 `run_id`。

```mermaid
flowchart TB
  Web[React Web] -->|REST / SSE| API[FastAPI API / Auth / Tenant Context]
  API --> App[Application Services]
  App --> Exec[RunExecutor Port]
  Exec --> Graph[LangGraph Research Graph]
  Graph --> Skills[Skill Resolver + Registry]
  Graph --> Tools[Tool Registry + Permissions]
  Tools --> Search[DeepSeek Search / Web Fetch / File Parser]
  Graph --> Model[LLM Provider / DeepSeek]
  Graph --> CK[Postgres Checkpointer]
  App --> DB[(PostgreSQL: business + pgvector)]
  Exec --> Events[Persistent Run Events]
  Events -->|replay + live| API
  API --> Redis[(Redis admission / event wakeups)]
```

### 1.1 责任分层

- **API**：参数/鉴权、Tenant 解析、Pydantic、分页、SSE 传递；不写 Prompt 或 Tool 的业务逻辑。
- **Application**：项目/会话/Run/报告/权限/事务/取消及版本管理。
- **Domain**：Competitor、Evidence、Claim、Report、Review、Skill 等业务协议和不变量。
- **Agent Runtime**：图构建、模型与工具循环、阶段转换、Checkpoint、人工中断、Retry 策略。
- **Infrastructure**：数据库仓储、Redis、模型、搜索、文件、向量适配器。
- **Frontend**：根据 API 和事件呈现状态；不得根据假计时器推测 Agent 的执行进度。

## 2. 仓库结构

```text
spyglass/
  apps/
    web/
      src/{app,layouts,pages,components,features,services,hooks,stores,types,styles}/
      public/
    api/
      app/
        api/v1/{auth,research,threads,runs,competitors,evidence,intelligence,reports,skills}.py
        core/{config,security,dependencies}.py
        application/{services,dto,ports}/
        domain/{entities,schemas,enums}/
        infrastructure/{database,repositories,cache,storage,providers}/
        agent/
          runtime/{graph,state,executor,lifecycle,routing}.py
          agents/{collector,analyst,writer,reviewer}.py
          skills/{registry,resolver,loader,validator}.py
          tools/{registry,permissions,search,fetch,extract,retrieval}.py
          {models,context,memory,hooks,tracing,evaluation}/
      alembic/
      tests/{unit,integration}/
  extensions/skills/{general_analysis,ecommerce,internet_product,hardware_iot,ai_llm,finance,product_capability,pricing_analysis,user_sentiment,swot_analysis,market_landscape,business_model,strategic_recommendation}/
  assets/references/               # 本文档包中 UI 原图；项目中按需复制
  docs/{PRD,TECHNICAL,DESIGN,AGENTS,prompt}.md
  tests/e2e/
  infra/docker/
  docker-compose.yml
  .env.example
  README.md
```

后续 Harness 模块只在需要时落地，不创建大量空类、未调用的 facade 或 TODO 模拟实现。

## 3. ID、隔离、认证和并发不变量

- ID 使用 UUID/ULID 等稳定全局唯一值，UI 展示 ID 和 DB 主键之间保持一一对应。
- `thread_id` 是 LangGraph Checkpointer 的 Thread 标识；`run_id` 是**一次执行**，不是 Thread；一个 Thread 允许串行多个 Runs。
- 所有用户资源在业务层和数据库层限定 Tenant。服务端根据认证主体 + `tenant_members` 决定当前 Tenant；**不信任客户端随意填写的 `tenant_id`**。
- 个人工作空间即 MVP 默认 Tenant。若使用 Cookie 认证，启用 HttpOnly/Secure/SameSite 策略和匹配的 CSRF 防护、CORS 白名单；密码使用安全哈希，登录限流，密钥只在后端。
- MVP 每个 `thread_id` 同时最多一个活动 Run：原子创建或 DB 唯一约束/锁保证；第二个请求返回可解释冲突或明确入队，不能交叉写入历史。同租户不同 Thread/用户的活动 Run 可并行，但 LocalExecutor 必须有有界容量。
- Run 创建接口接收 `Idempotency-Key`；对同一用户同一 Thread 的重复创建返回原 Run，不重复生成消息或执行有副作用工具。
- Run 生命周期与 HTTP/SSE 连接解耦；关闭页面不取消运行，只有明确取消命令才请求取消。
- 单实例 LocalRunExecutor 是 MVP 选择，不宣称跨进程强恢复；后续通过 `RunExecutor` port 切换 `QueueRunExecutor`，保持 API/事件协议稳定。

## 4. 技能注册与解析规范

### 4.1 分类及强制规则

- `scenario`：`general_analysis`、`ecommerce`、`internet_product`、`hardware_iot`、`ai_llm`、`finance`；一次运行**恰好一个**主场景，默认 general。
- `core`：`product_capability`、`pricing_analysis`、`user_sentiment`、`market_landscape`、`swot_analysis`；**始终全部执行**。SWOT 依赖前三项，缺少证据时标为 partial/insufficient_evidence。
- `advanced`：`business_model`、`strategic_recommendation`；由用户选择或 Planner 智能匹配。
- `internal`：采集、证据检索、标准化、质检/写作属于内部能力或工具，不纳入用户 13 Skill。

每次创建 Run 保存 `resolved_skills`（id、version、manifest checksum、选择来源 manual/auto/required）；运行期间不得因仓库文件被更新就默默改变既有配置。

### 4.2 Skill Manifest（Spyglass 自定义协议）

```yaml
id: user_sentiment
name: 用户评价分析
version: 0.1.0
kind: core
entrypoint: SKILL.md
applies_to: [analyst]
requires: [normalized_evidence]
allowed_tools: [evidence_search, knowledge_retrieval]
schema_version: 1
description: 抽取真实评论的整体四分类与方面级情感，报告去重样本、分母与来源偏差。
input_schema: EvidenceInput
output_schema: SentimentResult
config_schema: SentimentConfig
dimensions: [整体四分类, 方面级情感, 去重, 样本与偏差]
source_priorities: [具有公开定位的真实评论]
review_aspects: [功能, 性能, 价格, 易用性]
recommended_advanced: { quick: [], standard: [], deep: [] }
```

Registry 验证：唯一 ID、SemVer/版本、文件合法性、输入输出 Schema、声明工具是否在白名单、依赖是否可解析、必选 Skill 禁用保护。`SKILL.md` 包含专业指导与来源/输出约束，不包含真实密钥、不授予系统权限。加载顺序为元数据发现 → 按需读取内容 → 审核版本 → 注入相关 Agent 上下文。

Slice 2 已实现：启动时校验所有定义文件及 Schema 并计算完整内容校验和；后续 Agent 上下文只注入选中版本。`skills` 以 `(id,version)` 为主键，存 Manifest、指导和三个 Schema；数据库触发器禁止修改/删除旧版本。相同版本不同校验和返回 409，必须升版。租户配置含 skill_version、revision；写入以租户行锁、修订号和规范 JSON 请求指纹防止并发覆盖与重复写入。版本变化显示 `config_status=migration_required`，新版本参数须显式确认保存，未确认的选中技能不能解析。历史详情返回旧定义及默认配置，实际运行参数以 Run 快照为准。

新增 API（均 `/api/v1`、认证 TenantContext）：GET `/skills`（kind 过滤）、GET `/skills/{id}`（version 查询）、PATCH `/skills/{id}/config`（CSRF、Idempotency-Key、expected_revision）、POST `/skills/resolve`（CSRF 保护的预览）。返回 envelope 和 Snapshot 声明 schema_version=1；统一错误协议保持不变。配置 Schema 拒绝额外字段和超范围数值，五基础及场景不能停用；客户端不能提供可删改的 core 列表。自动增强选择目前使用 Manifest 的 recommended_advanced 场景/模式规则，返回 manifest_rules 与逐项原因；真实 Planner 留在 Slice 3。

切片依赖说明：Slice 2 要求冻结 Run Skill 版本，公共 Run 创建入口安排在 Slice 4。因此本切片只落地内部 RunPreparation 事务，保存真实 pending Run、请求指纹与用户消息，线程行锁和活动部分唯一索引保证同 Thread 串行；幂等重放返回原快照。没有提前提供无法执行的公共 Run API，前端计划预览不创建 Run，也不调用 LLM。

### 4.3 分析产物依赖

```text
scenario context + normalized evidence
  ├─ market_landscape ─────> report writer（与以下三项并发）
  ├─ product_capability ─┐
  ├─ pricing_analysis ───┼─> SWOT（再关联外部机会/威胁证据）
  └─ user_sentiment ─────┘
  └─ selected advanced skills ──> report writer
```

五项核心产物**各有 status、字段和 Evidence 引用**。扩展的场景维度由 Scenario 提供，不能在各行业目录复制相同五套算法。

## 5. Agent/Graph 协议

### 5.1 有责任边界的节点

| 节点            | 责任                                           | 结构化输出                              |
| --------------- | ---------------------------------------------- | --------------------------------------- |
| Planner         | 解读需求、确定竞品、范围、深度、任务计划       | `ResearchPlan`                          |
| SkillResolver   | 固定场景/五核心/增强 Skill 及其版本            | `ResolvedSkills`                        |
| Collector Agent | 搜索、读取合规资料、去重、采集并记录来源       | `Source[]`, `Evidence[]`、采集缺口      |
| Normalizer      | 映射功能树、套餐、评价等结构化 Schema          | `CompetitorProfile[]`、`ReviewSample[]` |
| Analyst Agent   | 按 Skill 生成四项独立基础分析、SWOT 和增强结果     | `AnalysisBundle` / `Claim[]`            |
| Writer Agent    | 报告大纲、章节、表格、图表数据、Claim 映射     | `ReportDraft`                           |
| Reviewer Agent  | Schema、真实性、来源关联、矛盾、遗漏与逻辑检查 | `ReviewResult`                          |

固定为四个专业 Agent（Collector、Analyst、Writer、Reviewer）；Planner/Resolver/Normalizer 是职责明确的编排或转换节点，不额外宣传成多个自治 Agent。

Planner 的 `ResearchPlan` 增加 `intent=research|greeting`（默认 research）和可空 `reply`。greeting 要求竞品列表为空、reply 非空，直接结束 Graph；research 要求至少一个竞品且 reply=null，继续 Resolver。共享系统提示词声明“竞品分析师 Spyglass”身份，Planner 区分纯问候与带研究任务的招呼。问候仍保留真实 Planner 调用、用量、Run 和事件；终态事务保存回复与完成事件，report_id=null，不调用搜索或生成报告。问候的 run.completed 事件携带 intent=greeting，前端只展示已执行的需求理解阶段。新 Run 显式清空回复状态，避免同 Thread 检查点继承上一轮问候。

```mermaid
flowchart TD
  START --> P[Planner]
  P -->|greeting| G[Persist assistant reply] --> END
  P -->|research| SR[SkillResolver] --> C[Collector] --> N[Normalizer]
  N --> P1[Product analysis]
  N --> P2[Pricing analysis]
  N --> P3[Review sentiment analysis]
  N --> P4[Market landscape analysis]
  P1 --> JOIN[Collect typed analysis]
  P2 --> JOIN
  P3 --> JOIN
  P4 --> JOIN
  JOIN --> SWOT[SWOT + selected advanced]
  SWOT --> W[Writer] --> R[Reviewer]
  R -->|pass| SAVE[Persist report / evidence links] --> END
  R -->|missing source; bounded| C
  R -->|analysis issue; bounded| JOIN
  R -->|writing/schema issue; bounded| W
  R -->|exceeded budget| MANUAL[needs_review]
```

图中是**逻辑依赖图**；实际编写 LangGraph 时应避免多条未配置 reducer 的边同时覆盖同一 State 键。根据 2026-10-20 用户确认的性能要求，产品能力、定价、用户评价、市场格局四个独立分析必须并发调用 LLM，使用独立输出键或 reducer 汇合；SWOT 在四项汇合后执行，Writer 和 Reviewer 遵守真实数据依赖。Provider 必须有全局并发上限、单调用超时、Run 总时间预算及有限重试；取消/超时应终止未完成请求并显式记录 partial/needs_review/failed，不得以假进度掩盖延迟。Trace 记录各调用起止时间；测试验证实际并发重叠、并发上限及整轮截止时间。具体预算可配置，实际端到端耗时在 Slice 3–6 联调中测量，不预先承诺供应商响应时间。

### 5.2 State 和消息约束

```python
from typing import TypedDict

class ResearchState(TypedDict):
    tenant_id: str
    user_id: str
    project_id: str
    thread_id: str
    run_id: str
    user_request: str
    competitor_ids: list[str]
    research_mode: str
    resolved_skills: list[dict]       # frozen id/version/checksum
    plan_id: str | None
    evidence_ids: list[str]           # 引用；不将网页全文塞入 checkpoint
    profile_ids: list[str]
    analysis_refs: dict[str, str]     # 每个 Skill 对应持久化产物 ID
    report_draft_id: str | None
    review_result: dict | None
    review_count: int
    status: str
```

业务字段采用 Pydantic Schema 作为节点边界；内部发送包含 `run_id`、`producer`、`schema_version`、`payload`、`evidence_ids` 的结构化事件/产物。大文本/文件保存在 Storage；State 保存受控摘要和引用。Graph Context 注入经服务端验证的身份、配置、取消令牌及工具权限，而不是从不可信模型输出读取身份。

### 5.3 质检反馈机制

`ReviewResult` 必须包含 `passed`、`issues[{type,severity,target,claim_id?,evidence_id?,description,repair_request}]`、`next_target`、`review_count` 和 `status`。类型至少有 `missing_evidence`、`unsupported_claim`、`contradiction`、`schema_error`、`outdated_source`。返回 Collector/Analyst/Writer 时按目标增量返工；记录修复前后的 Evidence/Claim 差异。有限重试后进入 `needs_review` 而非宣称完成。测试需要人工提供可复现的缺证据 fixture，验证真正改变产物。

报告证据缺口使用可选 `Issue.search_gap={competitor_name,category,missing_information}` 结构化交接；category 为 product/pricing/review/market，产品名必须属于用户确认范围。缺少具体事实或来源过期且仍有补检预算时才交给 Collector；已有有效来源的引用映射错误仍由 Analyst/Writer 修复，旧 Review 不含该字段时兼容原有证据复用。

Reviewer 在选择 `next_target` 前执行一次独立的 `EvidenceRouting` 核对：读取当前 Run 全部有效证据（含报告未引用的来源）、确认范围、必选章节、比较表和审查问题，区分 `available`、`missing`、`not_public`。即使原审查误派 Analyst/Writer、漏报问题或章节自报 complete，也核对必选内容。已有资料须返回真实 Evidence UUID 和逐字原文，由运行时校验来源、产品归属及原文包含关系，再交给 Analyst 采用；确缺事实则补齐具体 `search_gap`，有剩余额度且未尝试过时改派 Collector。来源明确不公开、已检索或额度耗尽不再触发搜索；未解决缺口仍保留于内部问题，不能因改派 Analyst 而丢失。格式、重复正文等 Writer 问题保持原路由。核对使用 `reviewer-evidence-routing-` Prompt 版本并记录真实模型调用，核对失败不能视为审查通过；这一步会增加一次 Reviewer 模型调用，不改数据库、公开 API 或 Redis 准入协议。

只有经证据核对确认为 `missing` 且被纳入剩余预算的缺口才能进入 Collector；未确认的 Collector 问题改交 Analyst。分析产物带 `schema_error`、`model_invalid_json` 或 `model_output_truncated` 标记时先修复产物，不将其缺失的结构化字段当作证据缺口花费搜索额度。证据核对失败时保留稳定错误码与未解决问题，并移除尚未确认的 Collector 路由，避免进入不执行查询的空补检循环。

2026-11-29 路由修复验证：`uv run --frozen pytest -m 'not integration' -q --tb=short` 为 658 passed、172 deselected；缺口补检、运行返工回归、Redis 执行三个集成测试文件为 31 passed，覆盖误派 Analyst/Writer、Reviewer 漏报、未引用的已有证据、无结果/假通过、真实 Redis 准入、新证据在对应章节引用及报告版本变化；Ruff 检查、相关八个 Python 文件格式检查与 mypy（116 个源文件）通过。全量检查中一次旧 PDF 引用计数用例失败，单独复跑及最终完整重跑通过，未修改 PDF 业务代码或该断言。真实快速档请求 `2a2417ba-12ac-4a2b-b973-8b58857d5b35` 耗时 183.5 秒，执行九次首轮搜索与一次补检，生成报告 v4；该补检返回六条证据均因 `low_or_unknown_relevance` 被拒绝，未新增有效证据，最终仍为 `needs_review`。实测后补充 Schema 错误优先修复与核对失败路由保护，并完成上述最终回归；本地 API 已重建，API 与 Web 代理的 readiness 均返回 200。

首轮保留快速/标准/深度每产品每基础方向 1/3/5 个查询。每 Run 额外预留 1/3/5 个报告缺口查询，首轮与补检合计最多 120 次；首轮槽位窗口先固定再过滤历史尝试，不能通过重规划绕开保留额度。Reviewer 同时取得实际查询历史、调用状态与剩余预算。Collector 用独立 GapCollectionPlan 回显 gap_id，结合旧证据为缺失事实生成新词；未知缺口、范围外产品、未经验证的 site:、重复查询和超长查询不执行，也不退回通用模板补位。

补检幂等键为 `search-gap:` 加产品、方向、缺失事实规范化后的摘要，与首轮 `search-direction:` 槽位分开。ToolCall 在请求前原子占位，同一缺口更换查询措辞或节点恢复不能重复付费，空结果和失败同样消耗机会；预算按两种键的实际记录合计。新来源复用既有 Source/Evidence 保存及质量过滤，再沿原 Graph 的 Normalizer → Analyst → Writer → Reviewer 路由更新带引用的章节与报告版本。返工缺口关键词参与上下文证据排序与片段提取，减少新证据被长正文裁掉的情况；报告内容摘要仍要求实际变化，未取得所缺事实不算修复成功。

### 5.4 Human-in-the-loop / 范围变化

应用层保存 ScopeChange/ApprovalRequest；Graph 在明确定义的检查点通过 `interrupt`/`Command(resume=...)` 协调恢复。节点重进时副作用工具须具备幂等保护。MVP 只保证阶段边界应用范围变更，不承诺任意时刻无损修改运行中节点。用户编辑报告需写入新版本，不得直接覆盖模型正在写的内容。

## 6. 证据、竞品知识与用户评价 Schema

- `Source`：id、tenant_id、origin_type（web/upload/survey/interview）、canonical_url?、title、publisher?、published_at?、collected_at、content_hash、content_location、access_scope、license/permission note；不可信网页只作为数据，不能覆盖系统指令。
- `Evidence`：id、source_id、tenant_id、quote/excerpt、locator（页码/段落/URL fragment 等）、observed_at、validity_status；去重与版本关联。
- `CompetitorProfile`：名称、官网?、定位?、功能树、套餐/币种/周期、受众、结构化字段来源、最后采集/验证时间；未知信息为空并解释。
- `Claim`：正文、type、competitor_ids、run_id、claim_status（supported/partial/unsupported/contradicted）、章节定位；`ClaimEvidence` 是多对多关联，保留支持/反驳关系。
- `ReportDraft`：有版本号的 sections[]（heading/paragraph/comparison_table/chart/evidence_block）、Claims 引用、数据图表 payload、缺失字段、整体状态；导出使用同一结构化内容。

### 6.1 Review sentiment 规范

评论级四分类：`positive / negative / neutral / mixed`。每条评论 `ReviewSample` 保存 `source_id`、`evidence_id`、`competitor_id`、原文或允许引用片段、发布时间?、采集时间、评论级分类、方面[]、去重指纹、分类置信度?、语言。方面对象包含 `aspect_key`、`opinion_span`、`sentiment`、`evidence_id`；跨场景可通过场景 Schema 添加物流、上下文能力等方面。

```json
{
  "overall_sentiment": "mixed",
  "aspects": [
    {
      "aspect_key": "code_completion",
      "opinion_span": "补全效果好",
      "sentiment": "positive",
      "evidence_id": "ev-example-1"
    },
    {
      "aspect_key": "pricing",
      "opinion_span": "价格偏高",
      "sentiment": "negative",
      "evidence_id": "ev-example-1"
    }
  ]
}
```

这是测试 fixture，不是真实评价。整体情感占比以**去重评论总数**为分母；方面情感占比以该方面已分类观点总数为分母。一条 mixed 评价整体只计一次；不能把置信度解释为评论真实性。聚合时附上样本量、采样/平台偏差、来源覆盖与不足提示；不凭空生成外部论坛评论。

### 6.2 报告事实与覆盖率

有证据覆盖率 = 至少关联 1 条**有效** Evidence 的事实性 Claim 数 ÷ 全部需要来源的事实性 Claim 数。它不等于事实准确率或来源可信度。价格必须注明币种、计费单位、采集/生效相关时间；产品“未发现支持证据”与“明确不支持”分开。时间序列不足时不渲染伪趋势。

## 7. 数据库设计（迁移必须落实）

当前迁移 head：`0011_source_origin_dedup`（前驱 `0010_knowledge_chunks`）。0011 将 `sources.uq_source_run_content` 改为 `(tenant_id, run_id, origin_type, content_hash)`，与摘要、搜索正文、独立网页抓取的来源 ID 区分保持一致；相同网页文本不再跨来源类型被忽略，从而避免后续 Evidence 引用不存在的 Source。保留历史来源 ID、内容哈希及证据引用；同来源类型重复写入仍幂等。已存在跨类型相同文本时，降回 0010 将由旧唯一约束拒绝，不删除或合并证据。

0010 新增租户级 `knowledge_chunks`，不继承 RunEntity、不含 run_id；字段为 id、tenant_id、chunk_index、chunk_text、search_text（TSVECTOR）、embedding（可空 vector(1024)）、source_kind、source_ref_json、content_hash、created_at。tenant_id 外键及索引、`(tenant_id, content_hash)` 唯一约束、search_text GIN、embedding HNSW cosine 索引由迁移管理。

`KnowledgeStore.ingest(tenant_id, ...)` 使用 800 字符、100 字符重叠的边界优先切块与既有 digest；事务内先执行 ON CONFLICT DO NOTHING RETURNING，只批量向量化实际插入块，所有向量更新带 tenant_id。重复摄入保留首次来源引用；已配置 provider 的调用失败则事务回滚，不把错误转换成假向量。`EmbeddingProvider` 使用 httpx 流式有界读取、每请求 30 秒超时、每批 32 条、单文本最多 8192 字符，校验数量、索引、有限数值和配置维度。Settings 允许 16..8192 维；当前仓库仅支持 1024，启用其他维度明确报配置不匹配，须先迁移表与索引。

`search(tenant_id, query, limit=8)` 为两通道各开独立 AsyncSession 并行召回：关键词 `to_tsvector('simple', ...)` / `plainto_tsquery` + `ts_rank`；向量 `embedding <=> query_vector`。各通道最多召回 max(32, limit×4) 条，以 RRF `sum(1/(60+rank))` 融合，返回 chunk_text、source_kind、source_ref、score、matched_by（keyword/vector/both）。每条 SQL 均过滤 tenant_id。未配置 embedding 时摄入不调用模型、检索只走关键词；未额外引入中文分词，中文语义由向量通道负责。此基础设施不接入现有图谱、证据工具、报告或 SSE；接入及重排属于 S2b。

MVP 至少建立：

| 表                       | 核心字段/关系                                                                                                                                                                 |
| ------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `users`                  | id、email(unique)、password_hash、status、created_at                                                                                                                          |
| `tenants`                | id、name、type、created_at                                                                                                                                                    |
| `tenant_members`         | tenant_id + user_id(unique)、role、status                                                                                                                                     |
| `research_projects`      | id、tenant_id、created_by、title、mode、scenario_skill_id、status、created_at                                                                                                 |
| `threads`                | id、tenant_id、project_id、created_by、title、created_at                                                                                                                      |
| `messages`               | id、tenant_id、thread_id、run_id?、role、content_json、created_at、sequence                                                                                                   |
| `runs`                   | id、tenant_id、project_id、thread_id、user_id、status、skills_snapshot_json、requested_at、started_at?、finished_at?、error_code?、usage_json、idempotency_key、request_hash? |
| `run_events`             | id、tenant_id、run_id、seq、type、schema_version、payload_json、created_at；unique(run_id,seq)                                                                                |
| `run_steps`              | id、tenant_id、run_id、node、status、started_at、ended_at?、usage_json、artifact_refs                                                                                         |
| `tool_calls`             | id、tenant_id、run_id、step_id、tool_name、args_redacted_json、result_ref、status、idempotency_key、usage_json                                                                |
| `skills`                 | (id,version) 主键、kind、manifest_checksum、metadata_json、instructions、is_system_required；定义不可更新/删除                                                                |
| `skill_configs`          | (tenant_id,skill_id) 主键、skill_version、enabled、config_json、revision、updated_at；禁止关闭四基础                                                                          |
| `skill_config_mutations` | (tenant_id,user_id,idempotency_key) 主键、request_hash、response_json、created_at；租户成员复合外键                                                                           |
| `competitors`            | id、tenant_id、canonical_name、website?、profile_json、updated_at                                                                                                             |
| `project_competitors`    | project_id、competitor_id、tenant_id                                                                                                                                          |
| `sources`                | id、tenant_id、source_type、url?、title、published_at?、collected_at、content_hash、content_ref、metadata_json                                                                |
| `evidence`               | id、tenant_id、source_id、excerpt、locator_json、validity_status、embedding?、created_at                                                                                      |
| `claims`                 | id、tenant_id、run_id、competitor_id?、statement、type、status、created_at                                                                                                    |
| `claim_evidence`         | tenant_id、claim_id、evidence_id、relation                                                                                                                                    |
| `review_samples`         | id、tenant_id、competitor_id、source_id、evidence_id、text_excerpt、sentiment、aspects_json、fingerprint、published_at?                                                       |
| `analysis_artifacts`     | id、tenant_id、run_id、skill_id、skill_version、status、content_json、source_refs_json                                                                                        |
| `reports`                | id、tenant_id、project_id、run_id、title、status、current_version_id?                                                                                                         |
| `report_versions`        | id、tenant_id、report_id、version、content_json、editor_type、editor_id?、created_at                                                                                          |
| `assets`                 | id、tenant_id、owner_id、filename、media_type、size、storage_ref、created_at                                                                                                  |

- `tenant_id` 在高频业务表中显式存在，并用联合键/仓储校验避免跨租户外键链接；按 `(tenant_id, created_at)`、`(tenant_id, thread_id, sequence)`、`(tenant_id, run_id, seq)` 建索引。
- `runs` 对活跃状态建立与实现一致的单 Thread 并发约束；同一用户/Thread/幂等键重复请求去重。
- `run_events` 的递增 seq 由事务/行锁/可靠序列分配，绝不由前端本地计数代替。
- pgvector 仅在配置合法 embedding provider 且完成索引构建后开放语义检索；否则使用关键词/结构化检索并清晰标注降级。向量查询必须强制 Tenant 过滤。
- LangGraph 使用 PostgreSQL Checkpointer，持久化业务状态和 Graph State 分开；部署要运行 migration/checkpointer 初始化并检验。
- 文件数据存储可先使用经目录隔离的本地卷和 `assets` 元数据；业务层通过 Storage Port 使用，未来换 OSS/S3。文件下载与访问需鉴权，不能直接公开原始绝对路径。

## 8. Run 与 SSE 协议

会话建立 SSE 前先读取持久事件并设置游标。若首批历史已包含执行事件，前端额外对齐一次当前 Run 与会话运行列表，避免 `run.started` 已在游标之前而让启动时缓存的 pending 状态一直显示“等待执行”。后续继续事件驱动失效，不增加轮询或逐条模型 delta 刷新。

### 8.1 生命周期

`pending → running → completed / failed / cancelled / needs_review`；在确有审批需求时使用 `waiting_approval`，取消过程中使用 `cancel_requested`。所有状态转移应由服务端校验和持久化，终态只有经过校验的手动 resume 才能回到 pending，再由执行器领取为 running。Worker 崩溃的遗留任务需要明确的恢复/失败标记策略；LocalExecutor 不宣称提供分布式故障恢复。

### 8.2 RunExecutor port

```python
class RunExecutor(Protocol):
    async def submit(self, run_id: str) -> None: ...
    async def request_cancel(self, run_id: str) -> None: ...
    async def get_status(self, run_id: str) -> str: ...
```

MVP 实现有界、进程内 `LocalRunExecutor`；不能把 FastAPI `BackgroundTasks` 当成可靠队列。后续实现 `QueueRunExecutor` 时不改变上层 Run API。Graph 工具副作用（如写入 Source、报告导出等）使用 `run_id + tool_call_id + operation` 的幂等机制。

### 8.3 SSE 事件封装

```json
{
  "event_id": "evt-example",
  "schema_version": 1,
  "seq": 17,
  "run_id": "run-example",
  "thread_id": "thread-example",
  "type": "evidence.added",
  "timestamp": "2026-10-20T00:00:00Z",
  "payload": { "evidence_id": "ev-example", "source_id": "src-example" }
}
```

规范事件：`run.started`、`run.resumed`、`plan.updated`、`agent.started`、`agent.completed`、`tool.started`、`tool.completed`、`model.started`、`model.delta`、`model.completed`、`message.delta`、`evidence.added`、`report.updated`、`review.failed`、`run.interrupted`、`run.completed`、`run.failed`、`run.cancelled`。所有持久关键事件应先写 DB 再向订阅者可见；断线凭 `Last-Event-ID` / `after_seq` 重放，恢复后继续 live stream。模型 delta 按第 24 节批量持久化；重连后的**最终消息正确**、不重复拼接。前端必须按 `event_id`/seq 去重。

SSE 使用 `GET /runs/{id}/events`，Run 创建使用单独 POST，天然适配浏览器 GET 订阅。后端要处理客户端断开和订阅取消，但不因此隐式取消业务 Run。

## 9. REST API v1（前后端共同遵守）

- 基础前缀 `/api/v1`；JSON 统一 `{data, meta?}` 或明确的 Pydantic 响应 Schema；错误统一 `{error:{code,message,details?,request_id}}`；支持分页和权限检查；API 按 OpenAPI 生成前端 TS 类型。
- 以下路由为**Spyglass 应用层拟定协议**，不是 LangGraph 框架原生端点。

| Method           | Endpoint                        | 说明                                     |
| ---------------- | ------------------------------- | ---------------------------------------- |
| POST             | `/auth/register`                | 注册；创建默认个人 Tenant                |
| POST             | `/auth/login`                   | 登录；设置安全会话                       |
| POST             | `/auth/logout`                  | 登出；注销会话                           |
| GET              | `/users/me`                     | 当前账户与有效工作空间                   |
| GET              | `/skills`                       | 按 kind 查询、可用/必选/版本             |
| GET              | `/skills/{skill_id}`            | Skill 元信息/配置/说明                   |
| PATCH            | `/skills/{skill_id}/config`     | 有权限的开关/配置；core 不可关闭         |
| POST             | `/research`                     | 创建 Project                             |
| GET              | `/research`                     | 列表、搜索、状态/分页                    |
| GET/PATCH/DELETE | `/research/{project_id}`        | 详情/更新/软删除或归档                   |
| POST             | `/threads`                      | 为 Project 创建 Thread                   |
| GET              | `/threads/{thread_id}`          | 详情                                     |
| GET              | `/threads/{thread_id}/messages` | 消息历史                                 |
| POST             | `/threads/{thread_id}/questions` | 选中文本质疑问答，幂等保存问题与有来源的回答 |
| POST             | `/threads/{thread_id}/runs`     | 创建 Run，`Idempotency-Key`，返回 run_id |
| GET              | `/runs`                         | Run 列表/筛选                            |
| GET              | `/runs/{run_id}`                | Run 状态、统计与关联                     |
| GET (SSE)        | `/runs/{run_id}/events`         | `after_seq` / Last-Event-ID，回放 + 实时 |
| POST             | `/runs/{run_id}/cancel`         | 显式请求取消                             |
| GET              | `/runs/{run_id}/resume`         | 查询当前 Run 是否有可恢复断点及待执行节点 |
| POST             | `/runs/{run_id}/resume`         | 幂等地继续存在有效断点的中断 Run |
| POST             | `/runs/{run_id}/scope-changes`  | 记录运行中范围变更请求                   |
| GET              | `/competitors`                  | 租户内竞品档案列表                       |
| GET              | `/competitors/{competitor_id}`  | 概况/能力/套餐/评价/来源                 |
| GET              | `/evidence/{evidence_id}`       | 查看证据及其可访问来源                   |
| GET              | `/intelligence`                 | 真实竞品动态、筛选与分页                 |
| POST             | `/intelligence/refresh`         | 对授权竞品触发主动采集或更新             |
| GET              | `/intelligence/summary`         | 基于真实记录的指标                       |
| GET              | `/reports`                      | 报告列表                                 |
| GET              | `/reports/{report_id}`          | 当前报告/关联数据                        |
| GET              | `/reports/{report_id}/versions` | 版本历史                                 |
| PATCH            | `/reports/{report_id}`          | 乐观版本校验后创建人工编辑版本           |
| POST             | `/reports/{report_id}/export`   | MVP 支持 PDF；其他格式明确拒绝           |
| POST             | `/assets`                       | 校验上传格式/大小/归属并返回资产 ID      |

### 9.1 创建 Run 请求示例

```json
{
  "user_message": "比较 Cursor 与 Windsurf 的产品能力、定价和口碑",
  "competitor_ids": ["<existing-competitor-uuid>"],
  "competitor_names_to_add": ["Windsurf"],
  "mode": "standard",
  "scenario_skill_id": "ai_llm",
  "advanced_skill_ids": ["business_model"],
  "advanced_skill_selection": "manual"
}
```

后端校验枚举/竞品归属/数量/资源限制；自动补足五 core，锁定版本，原子持久化用户消息和 Run。`201 Created` 返回 `run_id`,`thread_id`,`status`,`events_url`。自动选择增强技能时 `advanced_skill_selection=auto`，Planner 必须记录选择理由及版本；不可通过客户端删掉核心技能。

### 9.2 报告和编辑

报告 API 返回稳定的结构化 `sections` + `claim_ids` + `chart_data`，前端按 block type 渲染。`PATCH` 必须带 `expected_version`，冲突返回 409 并提示刷新/比较；Agent 更新与用户编辑不能互相覆盖。PDF 导出从当前已持久化版本构建，不能把未保存的页面 DOM 当成事实来源。

## 10. 模型、工具及安全策略

- `ModelProvider` 封装 DeepSeek 的消息、工具调用、结构化输出、用量和错误响应；不向 Agent 内部泄漏供应商 SDK 细节；未知 usage 保留 null。
- `ToolRegistry` 保存工具 ID、Pydantic 参数 Schema、能力类型（read/write）、可访问源、审计和超时/重试策略；通过 Tenant/Run/Skill 权限决策后才能执行。
- `web_fetch` 必须限制 scheme、私网/回环/元数据服务地址、跳转目标、响应大小/类型、超时；尊重 robots、服务条款和授权；不接受任意本地路径或把网页 HTML 当系统 Prompt。
- 文件上传校验类型、大小、扩展名/内容一致性、存储路径、访问权限；展示 Markdown/HTML 时做安全清洗；外部 URL 添加安全跳转策略。
- Prompt/工具参数/Trace 存储时保护 Token、用户隐私、问卷与访谈记录；最小权限、可审计；不公开模型内部隐式推理。Trace 展示可解释的执行摘要、结构化产物及真实事件。
- 搜索/向量/缓存索引包含 Tenant 范围；跨 Tenant 不共享私有证据。公共网络资料复用也必须经过数据来源/访问许可判断。
- 具副作用的写工具采用幂等键，Graph 恢复/重试不得重复发外部请求或重复创建报告。

## 11. Context、Memory、Observability、Evaluation

**MVP**：上下文按预算组织，保留用户目标、已冻结 Skill/关键结论、来源引用；过长的采集正文切分并存储引用而非整段塞入消息。Checkpointer 保存 Thread/Graph State；业务表保存长期可查询的 Source、Competitor、Claim、Report。基础事件记录节点输入/输出摘要（脱敏）、工具调用、模型名、Prompt 版本、usage、耗时、状态及错误码。

**扩展接口**：`ContextManager` 可在后续加入摘要压缩、不同信息优先级和 Token 预算；`MemoryStore` 可增加跨 Thread 的长期记忆及检索；`TracingSink`、`HookRegistry`、`EvaluationRunner` 独立于业务路由。Memory 的归属以 Tenant/User 为边界，不能将用户隐私写入公共向量空间。

基本评测 fixture：真实权限隔离、缺失价格证据、错误 Schema、矛盾来源、用户评价 mixed、多方面情感、评论去重、SWOT 溯源、Reviewer 定向打回、重试幂等、SSE 断线重连、报告版本冲突、同时两 Thread 执行。

## 12. 运行、部署和未来迁移

MVP Docker Compose 服务可为 `web`、`api`、`postgres`（安装 pgvector）、`redis`；LocalExecutor 与 `api` 同进程，必须配置有界任务容量、进程退出处理、故障遗留 Run 检查及健康探针。Dockerfile 使用固定主版本/锁文件，密钥通过 `.env` 注入，提供 `.env.example`（无任何真实凭证）。所有 Schema 变更通过 Alembic，禁止启动时直接 `create_all` 替代生产迁移。

未来路径：API/Gateway → 持久队列 → 独立 Agent Workers → EventBus/SSE Gateway，保留 RunExecutor 和统一事件协议；随后支持 tenant-level 配额、正式成员管理/RBAC、MCP、Subagents、Hooks、Sandbox、CLI 和扩展插件。不要在 MVP 冒充已具备分布式强可靠性。

## 13. 技术验收清单

- [ ] 迁移可在干净数据库执行，租户/会话/Run/证据/报告之间外键有效。
- [ ] 编译后的 LangGraph 具备真实 Checkpointer，Node 输出按约定 Schema 交接。
- [ ] 五 core Skill 的产物始终可观察到结果或显式不足状态；场景与增强 Skill 的版本被 Run 冻结。
- [ ] 具证据缺失的 Fixture 能触发 Reviewer 路由返工，超过限制进入 needs_review。
- [ ] 断线重连用事件游标恢复，无最终消息重复拼接；Run 不绑定 SSE 连接。
- [ ] 同 Thread 并发冲突有原子保护；不同 Thread 不共享 State；跨 Tenant API/文件/向量/事件不可读。
- [ ] Token、模型调用、工具耗时和错误来自真实记录；没有模拟统计进入正常业务环境。
- [ ] 认证、上传、web_fetch SSRF、敏感信息脱敏和报告版本冲突均有测试。

## 14. Slice 1 已落地协议补充

- 认证使用 PostgreSQL 持久化的随机 Cookie Session（令牌与 CSRF 只存摘要），Argon2id 密码哈希；默认个人工作空间由有效 `tenant_members` 关系解析。用户/租户从服务端身份获得，客户端传 `tenant_id` 会被额外字段校验拒绝。
- `POST /auth/register`：email、password（15–128 字符）、display_name；返回 201 Identity（schema_version/user/tenant）并设置 Cookie。`POST /auth/login` 返回同一 Identity；`GET /users/me` 恢复身份；`POST /auth/logout` 返回 204 并撤销会话。受保护 API 的 401、Origin/CSRF 的 403、重复邮箱/幂等冲突的 409、限流 429、Redis 故障 503 都采用统一错误。
- Auth 写入要求精确匹配白名单的 Origin；私有写入再校验 `X-CSRF-Token`。默认登录/注册每来源 IP/接口 5 次/60 秒，Redis Lua 原子 INCR/EXPIRE。生产必须开启 Secure Cookie 与 HTTPS；开发显式使用 HTTP Cookie。
- Project/Thread 创建要求 `Idempotency-Key`（8–128 个字母、数字或 `_.:-`），请求内容摘要与实体同时保存；同键不同内容 409。Project 列表接受 q/limit（1–100）/offset（0–10000），返回 `{schema_version,data,meta:{total,limit,offset}}`。读取单项返回 `{schema_version,data}`。消息历史查询真实 messages 表；空会话返回空数组，不生成示例消息。
- Slice 1 新增业务迁移 `0002_auth_workspace`：users、tenants、tenant_members、sessions、research_projects、threads、runs、messages。组合外键/唯一约束与活动 Run 部分索引已在真实数据库测试；Run 执行与事件在后续切片实现，LangGraph Checkpointer 尚未初始化。
- OpenAPI 为运行代码生成，TypeScript 类型通过 `npm run api:types` 同步；具体当前验收结果记录在 `docs/slices/`，此补充不改变 Slice 2–6 的原有验收要求。

## 15. Slice 3 已落地 Runtime 与只读结果协议

技能清单校验和的新写入统一将 Manifest/指导的 CRLF 转为 LF；兼容旧版本对相同原文件及 Schema 的 LF/CRLF 原始字节哈希，不忽略其他内容差异。已保存版本不改写；列表/详情和新 Run 快照使用数据库版本的实际校验和，执行仍读取其冻结内容。此兼容规则避免 Windows 与 Linux 部署之间仅因换行误报版本冲突，真正内容变化仍要求升版。

- `agent/runtime` 为真实 LangGraph StateGraph；Planner → Resolver → Collector → Normalizer → 四项并发基础分析 → 汇合 → SWOT/无相互依赖增强项并发 → 战略建议（如选中）→ Writer → Reviewer。依赖通过独立 State 输出键和多源汇合边实现，未引入第二个 Agent 编排核心。
- 四专业角色分别调用模型，交接内容经 Pydantic/冻结 JSON Schema 验证。运行时读取数据库 `(id,version,checksum)` 对应的 Skill 指导、输入/输出契约和工具许可，不重读可变文件替换历史版本。跨字段事实安全规则对历史版本也生效：有来源状态不可缺证据，已知价格必须有币种和单位；当前冻结 Schema 与注册类型相同时同时执行 Pydantic 业务校验。
- Collector 生成结构化检索计划、并发调用 DeepSeek Search；S1 保留 summary 并额外摄取搜索正文及安全抓取正文，具体规则见第 18 节。保留原生评分、date 和查询；正文不改变空 summary 的 rejection 语义。旧 search_snippet/web_page 证据保留历史语义。独立网页工具逐跳验证 DNS/IP，固定连接到已验证 IP、保留 Host/TLS SNI，检查目标 robots、大小、类型及超时。robots 本身重定向目前拒绝访问；不把拒绝访问当作产品不支持。
- Normalizer 只保存来源片段中的逐字评论；同一 Evidence 可对应多个样本，通过服务器 fingerprint 区分，并验证方面 opinion_span 属于对应引用。报告统计来自最新 sentiment artifact，旧修订分类不参与新版本聚合；同时保留真实样本总数、已分类/未分类数、四分类和独立方面分母。未找到合法评论时保持零样本和不足说明。
- 模型适配支持兼容 Chat Completions 的 JSON/SSE、显式 stream=true、真实 usage、响应大小限制与脱敏错误；全局 semaphore 计入排队时间的单调用超时。未知 Token 为 null。调用审计仅保存角色/工具、Prompt 版本、输入/输出摘要哈希、模型/usage、起止时间和错误码，不记录密钥或隐藏推理。
- `0004_research_runtime` 建立 research_plans、sources、evidence、competitors、review_samples、analysis_artifacts、claims、claim_evidence、reports、report_versions、runtime_calls、quality_reviews，并为 runs 增加 request_json。所有私有实体通过 Tenant/Run 外键及仓储过滤关联；当前 competitors 是本轮有来源快照，完整可复用知识档案留在 Slice 5。
- `0005_langgraph_checkpoint` 用 SDK 初始化独立 langgraph schema。含并发索引的 SDK setup 只在部署迁移中执行；必须在线升级，`--sql` 明确报错且不会连接数据库。每 Run 使用已建表的 PostgreSQL Checkpointer，避免运行时并发 setup 死锁。业务 ORM 不管理 SDK 表。State 保存引用而非网页正文；LangGraph 的 configurable.thread_id 使用独立 Run UUID，业务 Thread UUID 仍保存在 State，避免后继 Run 覆盖前一个 Run 的恢复位置。读取兼容旧版业务 Thread 键下的历史 checkpoint，按租户、项目、Thread 与 Run 校验归属；执行续跑时迁移选中的状态及 pending writes，原历史保留。历史业务报告另行版本化持久保存。
- `LocalRunExecutor` 有界管理任务，DB 原子 claim 防止重复执行。取消、初始化错误、清理错误均尝试持久化明确终态；Run 总预算后只执行有界无模型清理。它不宣称具备进程崩溃后的分布式恢复/可靠队列；公开恢复和重启遗留任务处理在后续切片继续完善。
- Reviewer 合并确定性引用/Schema 检查与模型独立审查，按 target 路由真实节点，保存每轮问题和内容摘要；摘要包含解释性正文并排除新分配的 Claim ID，仅 ID 变化不能当作返工成功。最多两次返工，无变化或仍不合格进入 needs_review。服务器无损保留本轮已有 Claim；Writer 基于分析产物与本轮检索证据撰写段落，正文引用须属于当前 Run，并接受 Reviewer 核验。
- 新增认证只读 API：GET `/research/{project_id}/reports`、GET `/reports/{report_id}`、GET `/evidence/{evidence_id}`；路径为 UUID，统一错误和生成的 TS 类型保持同步。报告返回当前结构化版本、质量历史、真实调用和产物修订，项目详情可查看/刷新和打开证据。此为当前最小结果读回，不提前宣布 Slice 4 的 Run 创建/SSE/实时双栏或 Slice 5 的完整报告中心完成。

## 16. DeepSeek Search 原生来源字段（2026-10-20 用户变更）

- 唯一搜索端点固定为 `https://api.deepseek.com/v1/tools/search`，仅读取 `DEEPSEEK3_API_KEY`，不复用聊天网关 BASE_URL，无 Bocha 网络回退。单查询最多 128 字符、最多取 20 条（S1）；API 搜索通过 Redis 按命名空间与密钥指纹共享并发上限 3、至少 0.21 秒的准入间隔，请求/排队总预算 30 秒，不自动重试收费调用。独立 MCP 工具保留原本的单进程限流，不连接 Redis。
- Source/Evidence 继续使用既有模型，无新增迁移。`locator.search_result` 保存 title/url/snippet/summary/content/rerank_score/authority/date/site_name/site_icon 以及计算指标；`published_at` 仅来自 date，统一 UTC，未知 null。S1 将 summary 与正文保存为不同 origin 的 excerpt，模型上下文按第 22 节 S4a 排序选择并抽取压缩。低于 1.5 或未知相关性、缺少 summary 的候选保存为 rejected，正常证据检索排除这些候选；权威度低不会自动否定用户评价。
- `source_confidence = round(0.7 * rerank_score / 3 + 0.3 * authority / 4, 4)`，政策名 `deepseek-native-weighted-v1`。任一评分未知（authority=-1）则指数 null。这是项目自定义的来源参考指数，不是供应商提供的事实真实性概率；不额外推断旧 Bocha 来源质量或日期。历史政策名称与原始数值保留。
- 有日期的有效证据按 date 从近到远提供，未知日期后置；Collector Prompt `collector-deepseek-search-v1` 明确产品消歧、官方来源及 after: 日期操作符，时效敏感的消息/评价优先近期；持续更新但无发布日期的官方价格页仍可用，Analyst 明确区分采集时间与发布时间并解释陈旧/冲突证据。
- 只读 Evidence API 新增可空 search_result；Report API 新增 search_sources（同 Tenant/Run 候选，含 rejected），前端显示原生评分、date、来源指数和公式，snippet 用于列表，summary 用于证据正文。历史无原生字段的证据显示未知，不回填评分。
- 6 个场景 Skill 升至 0.1.1 并声明 deepseek_search，4 核心/3 增强版本不变。历史 0.1.0 的 bocha_search 仅作为 DeepSeek 的许可别名兼容，不再实现或访问 Bocha；历史快照/报告不改写。API 当前 schema_version 1 采用可选字段增量演进，OpenAPI/TS 同步生成。

## 17. Slice 4 已实现协议（2026-10-21）

- `0006_run_events` 新增 run_events、run_steps、tool_calls。均有 Tenant/Run 复合外键；事件 `(run_id,seq)` 唯一，写入持有 Run 行锁，step 的 ContextVar 隔离并行节点。终态操作按 Thread → Run 顺序加锁，原子保存 Run 状态、唯一最终 assistant 消息和终态事件；完成后不能被迟到取消逆转。
- 新增认证接口（统一 `/api/v1` 前缀）：POST/GET `/threads/{id}/runs`、GET `/runs/{id}`、GET `/runs/{id}/events/history?after_seq&limit`、GET SSE `/runs/{id}/events?after_seq`、POST `/runs/{id}/cancel` 与 `/resume`、GET `/research/{project_id}/threads`。写操作要求 CSRF、可信 Origin 和 Idempotency-Key；取消本身为幂等状态转移。失败、取消或带运行错误的 needs_review 可在存在有效 checkpoint 时通过 resume 继续原 Run；普通已完成或仅质检需复核的 Run、缺失断点、归档项目返回 409。GET resume 查询能力，POST resume 要求幂等键、租户授权、CSRF 与会话活动 Run 锁；重复请求不再次调度。会话页和运行详情页提供“断点续跑”。恢复调用 ainvoke(None, Run 配置)，不指定 checkpoint_id，原生复用成功任务的 pending writes；同节点内已完成的分析按冻结技能与审查轮次复用。搜索次数预算仍按原 Run 计数，已尝试方向不重复联网。新报告追加版本，原报告保留；最终助手消息按 Run 更新而不重复插入。重启后先将遗留活动 Run 标为 process_restarted，再由用户手动续跑，不自动调度，也不引入审批 interrupt。
- RunView 返回持久化状态、selection、起止时间、错误、真实 usage、report_id。创建在同 Thread 事务锁及活动唯一索引之上进行；提交锁覆盖配置/本地容量检查与提交，配置不足或容量满不留下新 pending。相同创建键重放原 Run，不重新调模型。
- RunEventView v1：`{event_id:UUID,schema_version:1,seq,run_id,thread_id,type,timestamp,payload}`。事件涵盖 run.started/completed/failed/cancel_requested/cancelled、agent.started/completed、tool.started/completed、model.completed、plan.updated、evidence.added、analysis.updated、report.updated、review.updated 和 message.delta。`run.completed` 的 payload.status 可为 completed/needs_review；message.delta 引用最终持久化消息，不模拟逐 Token 输出。
- SSE `id` 为 event_id，支持 after_seq 与 Last-Event-ID，游标必须属于当前 Tenant/Run；JSON 历史分页 limit 为 1..500，终态仍排空剩余页。心跳为注释，断线不取消；订阅循环复查会话有效性和成员关系。前端按 Run 独立保存 seq/id 并去重，重连最多三次，刷新读取历史、消息和报告；真实节点阶段由事件推导，独立分析汇合后才标记完成。
- 当前执行器仍为单 API 进程。启动时把遗留 pending/running/cancel_requested 显式标记 failed/process_restarted；保留已保存报告，不能声称可跨进程续跑。正式队列与 Worker 尚未实现。
- 工具事件只公开白名单字段、截短查询、脱敏邮箱/Bearer/sk 前缀和 URL 凭证/查询串；模型事件保存真实模型、Prompt 版本、耗时、usage 和安全错误码，不公开隐藏推理。未知用量为 null，步骤混有未知调用时不宣称完整 Token 总量。
- 历史提示词版本 `product-agnostic-bounded-search-v6`（2026-11-26，单方向一次、总数 40 的策略已由第 18 节 S1 替代）：目标产品仅来自用户输入，禁止生产代码/系统 Prompt/默认模板绑定某产品或域名。身份消歧并入产品查询，不执行未验证的模型 site: 域名。评价/消息默认使用过去 365 天的 after: 日期，确认范围另有时效选择时遵循该选择；无日期官方价格页仍可采纳。
- Run 级搜索配额使用已有 `tool_calls.idempotency_key` 和 Tenant/Run 作用域：产品名称规范化、方向与有界 search_index 生成稳定键，槽位 0 保留旧哈希键，在持有 Run 行锁时查重并于实际网络调用前持久化预约。同一槽位只允许第一个调用执行，无论最终成功、空结果、低相关、失败或取消，均不重试该槽位；不同产品、方向和 Run 配额独立。Collector 再入读取已有 ToolCall，核心槽位耗尽后跳过规划调用并复用持久化证据。Reviewer 不能因缺证据重置配额，分析仍须输出实际的 partial/insufficient_evidence。无需数据库迁移，不改变公开 API/SSE 协议。
- 模型输入使用有效 Evidence.excerpt，按第 22 节 S4a 保证产品/类别覆盖后，以相关度选择及抽取压缩替代轮转和前缀截取；不修改数据库原始片段。Reviewer 只接收被引用证据和紧凑章节，移除重复 analysis；Writer 生成有 Schema 的章节和 narrative 正文，并读取检索证据；服务器校验正文引用属于当前 Run，从持久化产物无损映射全部 Claim ID，避免复制长 UUID 列表导致格式错误。段落引用纳入全文编号、Reviewer 输入和返工摘要，正文单独修改也计为产物变化。

- 报告协议兼容增加 `executive_summary`（内部带来源、展示为首段纯文本）、`actions`（最多三项，包含优先级、用户、问题、动作、预期改善、指标、取舍和来源），章节增加 `pricing_comparison`（最多六个产品的免费边界、付费门槛、典型成本、关键限制和来源，仅用于定价章节）。Writer 校验产品名属于本次研究计划、产品不重复、引用属于当前 Run，服务器保留全部原始 Claim 和套餐记录。Reviewer 同时接收这些字段的证据，单独修改结论、成本摘要或行动也计入返工变化。历史版本缺少新增字段时按原内容读取，无数据库迁移；人工保存的正文不自动重生成。网页将完整套餐放进折叠详情，PDF 在参考来源前附完整套餐。报告级行动集中展示，主表不重复列出原始行动项；原始分析仍保留。
- `business-research-intake-v19` 增加 `key_findings: ReportParagraph[]`，最多三项；历史版本默认空数组，Writer 响应显式声明。报告首页顺序固定为全篇总判断、关键发现、优先建议、原有 Skill 章节；网页、编辑器和 PDF 使用相同顺序，文末不重复行动清单。总判断保留内部来源且不显示行内引用，发现和建议来源优先纳入全文编号、Reviewer 输入、证据计数与返工摘要。完整分析产物已有总判断但缺少三条独立发现/三项独立建议时，确定性质检退回 Writer；不足的分析不通过虚构补齐。`report_metrics.summary` 只读取 `executive_summary.statement`，缺失时返回空字符串供界面显示明确空态，不再回退第一条 Claim。
- 默认角色输出预算：Planner 2000、Collector 3000、Normalizer/Analyst 6000、Writer 8000、Reviewer 4000；`LLM_ROLE_MAX_TOKENS` 允许部分覆盖 100..12000。`finish_reason=length` 明确失败，不靠截断/拼补 JSON 消除错误。`LLM_PROVIDER` 显式选择 deepseek/deepseek3 对应配置；`LLM_THINKING=provider_default` 不发送额外字段，仅支持该选项的供应商可显式 enabled/disabled。原有并发 3、单调用 60 秒、Run 240 秒、最多返工 2 次不变。
- 来源列表/证据详情显示原生 title、snippet、完整 URL、UTC date、site_name/site_icon；图标限 HTTPS、无 referrer，缺失或失败使用默认图标。评分与自定义来源指数继续按第 16 节，未知日期不改写。报告质量仍由 Reviewer 决定，完整输入链路不等于质量必定通过。

## 18. 证据摄取升级 S1（2026-11-28）

- 采集固定请求 `count=20, need_content=true`；工具参数允许 1..20，其他调用方的缺省 count=5 保留。搜索返回正文优先作为工具 excerpt，并由 Collector 另存 `search_content`（最多 14000 字符），原始 `search_summary`（最多 6000 字符）继续保存，不互相覆盖。
- 仅 `rerank_score >= 1.5` 的候选可触发 `web_fetch`。搜索正文为空、去空白后少于 max(200, summary 字符数)、等于 summary，或以省略号 / `[truncated]` / `[截断]` 结束时补抓；供应商没有正文完整性标志，此处采用可测试的截断启发式。抓取必须经过既有 SafeFetcher；成功正文以额外 `web_fetch` Evidence 保存，最多 14000 字符，保留原搜索元数据、查询、竞品、URL 及原始抓取 URL。失败、拒绝或空正文保留摘要，不重复抓取。
- quick/standard/deep 每产品每方向分别至多 1/2/3 个固定槽位，总搜索预算 80；每次覆盖优先保证核心方向，额外 query 使用不同子主题，market 仅在非 quick 且规划器提出时执行。允许槽位集合在读取模型候选前固定，总窗口不因重规划或可选市场查询变化而扩张；查询文案与时间变化不重置槽位键。
- 抓取以去 fragment 的 URL 生成 Run 内稳定键，沿用现有 ToolCall 的事务预约；同 URL 在方向/查询间复用正文，租户和 Run 间不共享缓存。续跑从 ResearchStore 读取已保存摘要与原生元数据，完成尚未预约的补抓，不重新搜索。所有 Source/Evidence 写入继续由 ResearchStore 限定 tenant_id + run_id；摘要缺失及低/未知相关性的 rejection 规则不变，正文不能使被拒绝结果变为有效。
- 不引入向量化，不改变数据库 Schema、公开 API、报告结构、SSE 或前端。正文来源种类参与 Source ID 区分，旧摘要 ID 保持稳定；相同 URL 和文本的摘要/搜索正文/抓取正文仍分别可追溯。

## 19. S2b 知识库运行时接线（2026-11-28）

- 复用 S2a `0010_knowledge_chunks`，就绪检查同步到该迁移。启动处用 settings 和共享 httpx 客户端构造 EmbeddingProvider；KnowledgeStore 复用 Resources.sessions，同一实例注入 ToolRegistry 和正常执行/恢复路径的 NodeContext，不在节点 facade 添加依赖。
- Collector 在采集完成及无新搜索的恢复路径逐条摄入有效证据 excerpt，source_kind=evidence；source_ref 保留 run_id、evidence_id、url、category、competitor_name、origin、published_at、rerank_score、authority。发布日期和评分读取已保存原生 search_scores，产品归属读取 locator；不把采集时间当发布日期。
- Writer 落库后读取实际 ReportVersion.version，再摄入 executive_summary、key_findings、actions 各业务文字字段及 section narrative/claims.statement，source_kind=report，source_ref 保留 run_id、report_id、version、title。沿用租户 + content_hash 唯一约束，不因恢复或重复写入重新计算重复块的 embedding。
- 可选知识库边界独立限时 5 秒：证据摄入按整个批次计时，报告摄入和分析师检索分别计时。普通异常只记录事件名及异常类型，不记录私密正文、凭证或供应商异常内容；外部取消继续传播。摄入事务失败回滚；未配置 embedding 沿用 S2a 的纯关键词路径，搜索单通道失败保留另一通道，两通道失败为空结果。
- `ToolRegistry.execute` 对 RetrievalArgs 按工具名分派：knowledge_retrieval 必须取得服务端 Tenant 才调用 KnowledgeStore.search，缺省 top-K=8；evidence_search 的当前 Run 子串过滤及空 query 返回全部有效证据语义不变。没有新增公开 API、报告字段或 SSE 事件协议。
- RRF 融合后按 `score = Σ 1/(60+rank) + 0.01*C + 0.01*F` 重排，再截取 top-K；`C = mean(clamp(rerank_score,0,3)/3, clamp(authority,0,4)/4)`，缺失评分项贡献 0；`F = 1/(1+max(age_days,0)/365)`，发布日期未知/无效取 0.5，无时区日期按 UTC，未来日期按 age_days=0。固定一次检索的当前时间，同分按 chunk UUID 排序，保留 matched_by=keyword/vector/both。跨编码器或 API rerank 留作后续可配置项。
- `AnalysisNodes.skill` 以 Skill 展示名、计划内竞品名称和原始 user_request 构造至多 400 字符查询；检索结果排除当前 Run 后作为 `prior_knowledge` 单独传给 Analyst，并明确标记历史背景、本次不可引用。`business-research-knowledge-v20` 明确其不可信内容属性，结论只能引用本次 untrusted_evidence 的 evidence_ids；输入交接的 evidence_ids 仍仅来自 evidence_search，持久化 Claim 的现有归属校验继续生效。

## 20. S3a 三档报告与竞争力评估（2026-11-28）

- `business-research-report-tiers-v21` 对齐《Spyglass_竞品分析报告三档模板》§4.2、§5.2 和 §8.4。Writer/Reviewer 均接收持久化 request.mode；八项基础内容和各档 additional_topics 映射进现有 4–7 个 Skill 章节及开头结论。未选市场/商业模式/战略增强项时，由产品/定价/全篇结论承接相应基础内容，不改变种子 kind 或 Skill 执行配置。保留最多三条关键发现、三项建议；建议字数不是验收硬阈值。
- `WritingOutline`、`WritingPlan`、`ReportDraft` 一致增加 `competitive_assessment: CompetitiveAssessment | null = null`，schema_version 仍为 1，旧报告可读，无数据库迁移。quick 仅输出定性总结；standard/deep 输出统一评分矩阵，缺证据可全部留空，不通过补零或编分满足结构。
- 评估结构为 `dimensions: string[]`、`scores: {维度: {竞品名称: {score: number | null, evidence_ids: UUID[], explanation: string}}}`、`weights: {维度: number}`、`methodology: string`。维度唯一，各行包含相同且仅为本次计划的全部竞品；分值 0–5，权重为 0–1 且总和为 1。评分方法说明尺度锚点、维度定义、权重理由、版本/时间口径和缺失值处理。有数值的格子必须有 Evidence ID；无分数的格子明确写“证据不足”。
- Reviewer 合并确定性结构、模式、当前 Run 引用、竞品覆盖与重复段落检查，以及模型对八项内容、档位深度、结论先行、来源是否支持具体评分的语义审查。评分引用单独纳入审查证据，即使没有出现在正文；矩阵全部字段纳入返工摘要。持久化矩阵不合法时定向返工 Writer，达到上限保留原始版本和质量记录，不将非法评分静默当作完成报告。公开 API、SSE、前端、搜索和 RAG 接线均不变。

## 21. S3b 市场格局基础技能（2026-11-28）

- `market_landscape` 从 advanced 提升为 core，与六个场景 Skill 一并升为 0.6.0；其 `EvidenceInput → MarketResult`、analyst 角色、工具与 normalized_evidence 依赖保持不变。其余六项 Skill 保持 0.5.0。当前分类为六场景、五基础、两增强；全部场景的 quick/standard/deep 均必选市场格局，场景推荐只保留商业模式与战略建议。
- 新 Run 的产品、价格、评价、市场四个独立节点并行，独立 State 引用通过多源边汇聚到 synthesis；synthesis 仅运行 SWOT/商业模式及随后可选的战略建议。市场分析参与定向返工与已完成产物复用。三档均由市场技能生成“市场概况与竞争格局”章节，缺证据时保留章节和不足状态。
- 沿用不可变 `(id, version)` 数据库目录作为旧 checksum 的兼容机制：七个旧 0.5.0 定义、指导、Schema 和校验和不改写；新定义以 0.6.0 插入，不将旧 hash 加入新版本允许集合。`ResearchStore.definitions()` 仍按冻结 id/version 精确比对数据库 checksum，原有 LF/CRLF legacy_checksums 规则保留。旧 Run 不自动补选市场技能；依照冻结 kind 保留旧三节点汇聚通道和 synthesis 断点适配，续跑继续使用原版本。
- 目录登记复用 `SkillRepository.ensure_catalogue`，无需种子或数据库迁移。已有旧版租户配置仍遵循显式确认的新版本配置流程。S3b 替代第 20 节关于市场技能可选的描述；报告 Schema、公开 SSE、前端、搜索预算与 RAG 接线均不变。
- 创建请求的 `Selection` 只允许两项增强技能；运行详情使用独立的只读 `RunSelection`，继续读取历史三增强选择，保留原请求与冻结快照。响应字段及 SSE 事件结构不变，旧运行详情不会因新请求枚举收紧而校验失败。

## 22. S4a 证据上下文选择与抽取压缩（2026-11-29）

- 模型输入副本剔除 locator 的 `url/kind/search_query/fetch_url/rejection_reason`：URL 与来源类型已在证据顶层，搜索和抓取审计保留在数据库。原 Evidence/Source ID、顶层 URL、产品归属、发布时间、评分和原文偏移不变；避免最多六产品、多方向正文的重复元数据耗尽覆盖预算。该投影不改写持久化证据或前端来源详情。
- `evidence_context(rows, role, query="", budget=None, reference_queries=None)` 仅处理本次模型输入副本。Normalizer 仍只保留 review/product；采集和分析按 `(locator.competitor_name, category)` 先选择各组最高分证据并预留短摘录。Reviewer 对每个被引用 Evidence ID 分别保留摘录，不能用同产品、同类别的另一条来源代替；再将剩余预算按相关度用于扩充摘录，不固定 24/32 条。
- 确定性排序：`S = 0.45*L + 0.40*C + 0.10*O + 0.05*F`。`L` 为 query 的去重词集合与 excerpt 词集合的交集比例，英文大小写折叠、中文采用相邻双字；`C` 使用已保存 source_confidence，缺失时按 `0.7*rerank_score/3 + 0.3*authority/4` 的可用分量贡献排序分，未知分量不加分，不回填原字段。`O` 对 web_fetch/search_content 为 1，其他为 0；`F = 1/(1+age_days/365)`，age 相对于本批最新原生发布日期计算，未知/无效日期为 0，不使用采集时间；日期统一 UTC，同分按 Evidence ID 排序。
- 证据输入预算默认复用 `ROLE_TOKEN_BUDGETS[role]`，Reviewer 独立使用 12000 估算 token 以容纳被引用来源，输出仍为原有 4000 token；调用仍可显式指定预算。按与 ChatProvider 相同的 JSON 编码估算 `ceil(UTF-8字节数/3)`，计入原元数据、压缩标记、偏移与列表分隔符；这是证据列表的输入估算，不改变其他角色的输出 max_tokens，也不代表整个 Prompt 的上限。覆盖预留从最多 80 字符逐步缩小；连各组原元数据和非空摘录都无法容纳时显式抛出 `evidence_context_budget_insufficient_for_coverage`，不静默丢组或超预算。Reviewer 的每条来源按实际引用它的陈述抽取相关原文，保留原偏移，避免研究主题过宽而漏选关键段落。
- 超过 2000 字符或当前可用预算的 excerpt 复用 `chunk_text`，最多 600 字符、零重叠、优先句边界切块，按 query 词面匹配选择完整块，再按原文顺序以空行拼接，最终不超过 2000 字符及可用预算。预算紧张时缩小块长；不调用生成式摘要模型。`context_excerpt_compressed` 替代旧 truncated 标记；压缩行增加 `context_excerpt_spans[{start,end}]`，对应同一行原 Evidence ID 的原始 excerpt 字符偏移，保留可逐字核对的块边界。
- `NodeContext.call` 从 Analyst 的 Skill id/展示名、skill_input.user_request，Writer/Reviewer 的 request.user_message，Collector/Normalizer 的 plan.scope 提炼 query；结合 context/plan/已确认 research_brief 的竞品名称，缺少名称时读取证据 locator 中的竞品名，不把 Profile UUID 当查询词；确认范围的主题、领域、重点和补充背景同样进入查询。只读当前上下文，不增加模型、搜索或知识库请求。
- 角色提示词版本更新为 `business-research-evidence-context-v22`，Normalizer/Analyst/Writer/Reviewer 同步使用 compressed/spans 语义，逐字引用限定在单个原文块内。原 id/source_id/url/search_scores 和 locator 的产品及定位信息保留；持久化证据、Reviewer 的 evidence_ids 校验、报告 Schema、公开 API/SSE、前端和搜索/RAG 核心均保持既有协议。

## 23. S4b 运行时生命周期 Hooks（2026-11-29）

- `agent/hooks.py` 的 `HookRegistry` 提供 `run_started`、`run_finished`、`before_node`、`after_node`、`before_model`、`after_model`、`before_tool`、`after_tool` 八个观察点。通过 `register(point, async_callback, name=...)` 显式注册；同一观察点按注册顺序串行 await，没有阻断返回值。空 registry 不创建任务、不改变既有产物、审计或 SSE。
- Hook 上下文 `schema_version=1`，为深度只读的 Mapping 快照，包含 point、run_id、tenant_id、node、role、tool、status 和 payload。节点前、模型前和工具前只暴露字段名及集合数量，节点后提供产物引用，模型后提供输出哈希，工具后提供结果数量；不传原始 Prompt、工具参数值、模型输出正文、Provider 或环境配置。节点名通过 ContextVar 在并行分支中隔离。
- 每个 Hook 默认最多等待 1 秒，可在构造 registry 时通过 `timeout_seconds` 调整。超时请求取消该 Hook，主流程不等待其取消清理；异常、超时和 Hook 自身的 CancelledError 只记录观察点、Hook 名和异常类型，继续下一个 Hook。研究任务的外部取消继续传播并取消正在执行的 Hook，不被当作插件错误吞掉。
- `observed()`、`NodeContext.call/tool` 和 `ResearchRunner.execute` 接入对应前后观察点。节点、模型、工具失败或取消时仍发送后置观察；run_started 在成功 claim 后执行，run_finished 在终态落库后执行，未领取运行的重复调用不发送生命周期 Hook。正常执行和恢复快照共用注入的 registry。
- `main.create_app(settings, hooks=registry)` 支持代码注入；默认在应用 lifespan 创建空 registry，通过 `application.state.hooks` 共享给 ResearchRunner 和 NodeContext。`RUNTIME_HOOKS=[]` 默认不注册任何内置消费者；设置为 `["knowledge_evidence_ingest"]` 后，在启动时注册 `infrastructure/knowledge_hooks.py` 的 after_node 证据摄入示例。
- 示例仅处理成功的 collector 节点，以服务端上下文中的 Tenant/Run 查询持久化有效 Evidence 及同 Tenant/Run 的 Source，再调用既有 KnowledgeStore.ingest，保留原证据 source_ref 字段。Collector/Writer 原有摄入调用及 5 秒可选边界保留，默认行为和时序不变；显式启用示例后的重复内容仍由既有 `(tenant_id, content_hash)` 唯一约束去重。报告摄入本次不迁移。
- 无数据库迁移、公开 API、报告 Schema、SSE、前端、搜索或 RAG 检索协议变更。测试覆盖顺序、只读上下文、异常/超时/取消隔离、默认无 Hook、节点/模型/工具及 Run 接线、启动共享和 Tenant/Run 过滤的摄入示例。

### S4b 验收记录

- 已实现功能：八个观察点、默认空 registry、只读脱敏摘要、串行有界执行、异常隔离及显式启用的证据摄入示例。
- 修改的关键文件：`agent/hooks.py`、`agent/runtime/{context,graph,executor}.py`、`infrastructure/knowledge_hooks.py`、`core/config.py`、`main.py`、`.env.example`；新增 `tests/unit/test_hooks.py`，原市场并发测试改用真实空 Hook 的 NodeContext，原断言保留。
- 数据库/API/前端联调结果：不新增迁移和接口，不修改前端；现有验收命令选中的报告 API/PDF 用例使用真实测试数据库执行。新消费者以隔离 Session/KnowledgeStore fixture 校验 Tenant/Run 过滤与摄入参数。
- 测试命令与真实结果：`uv run pytest -m "not integration" -q` 最终 440 passed、126 deselected；`uv run ruff check apps/api` 通过；`uv run mypy` 检查 102 个源文件通过。环境设置 `UV_CACHE_DIR=D:\github\Spyglass\.uv-cache`，`PYTEST_ADDOPTS=-o cache_dir=.artifacts/s4b/pytest-cache --basetemp=.artifacts/s4b/pytest-final-temp`，避免系统缓存/临时目录的写权限限制。
- 仍未实现或待确认内容：首版不提供阻断型 Hook，报告摄入不迁移；全量验收过程中报告 PDF 引用 URL 计数断言曾失败一次，同一用例单独复跑 2 passed、随后完整验收通过，导出代码及该测试均未修改。
- 下一切片建议：按实际扩展需要注册观察器；迁移原摄入前先核对时序、恢复幂等及摄入覆盖率。

## 24. S4c 模型实时生成事件（2026-11-29）

- `NodeContext.call` 在调用 Provider 前持久化 `model.started`：`call_id`、`role`、`prompt_version`、`output_schema` title、`input_summary`（context_fields/item_counts）和 `estimated_max_tokens`。预算为 ModelInput 的角色默认估算；Provider 的环境覆盖继续按原规则生效，不将估算作为实际 usage。开始、增量和原有 `model.completed` 共用审计调用 ID。
- `ModelInput.on_delta` 是可选的异步文本回调，默认 null，不进入序列化、JSON Schema、HTTP 请求或检查点；`ModelProvider.generate(call)` 签名不变。ChatProvider 在仍持有网络响应、并发槽及超时边界时增量解码 UTF-8/SSE；支持 LF、CR、CRLF 与缺少 SSE Content-Type 的兼容网关，只转发 delta.content，不转发 reasoning_content。原 JSON 响应兼容、末帧 usage、截断错误及 2 MB 响应限制保留。
- `agent/runtime/model_stream.py` 收集回调，达到 250 ms 或 240 UTF-8 字节时批量发布（沿用上下文预算每 3 字节约 1 token 的估算，约 80 token）；稀疏输出等待网络时也会按时冲刷。完成、失败或取消时冲刷已收集尾段并回收生成任务。单事件脱敏后的 content 最多 4000 字符，超出分多条，不丢弃剩余文本。
- `model.delta.payload` 为 `{call_id, role, seq, content, finished:false}`，content 是增量片段，payload.seq 从 1 按调用递增；封装 seq 仍由 EventStore 在 Run 行锁事务下分配。所有增量经 `EventStore.emit → append` 持久化，复用 history、Last-Event-ID 和 after_seq；完成/失败/取消/needs_review 后不再写入。既有 model.completed 字段保持兼容，报告、最终消息和真实 usage 不从增量推算。
- 发布前脱敏 Bearer、sk- 和 api_key/access_token/secret/password 赋值模式；跨网络块与批次保留未完成单词及凭证，形成完整边界后再脱敏，防止分片泄漏。脱敏仅作用于公开增量副本，不修改模型完整响应、Schema 校验或报告内容。

### S4c 验收记录

- 已实现功能：模型开始事件、真实生成内容回调、定时/大小批聚合、有界增量、跨片段脱敏、持久化重放及终态拦截。
- 修改的关键文件：`agent/runtime/{contracts,context,model_stream}.py`、`infrastructure/providers/chat.py`、`infrastructure/{event_store,research_store}.py`；新增 `tests/unit/test_model_stream.py`，扩展 `tests/integration/test_event_store.py`，为原有调用边界测试替身补充 events.emit。
- 数据库/API/前端联调结果：既有 RunEvent 存储和 SSE 路由直接承载新事件，无数据库迁移及 REST/报告 Schema 变更，无前端修改；真实测试数据库验证调用 ID 关联、事件落库、游标重放、认证 SSE 读回和终态阻止追加，既有撤销 Cookie 测试通过。
- 测试命令与真实结果：`uv run pytest -m "not integration" -q` 为 462 passed、127 deselected；`uv run ruff check apps/api` 通过；`uv run mypy` 检查 103 个源文件通过；另执行 `uv run pytest -q --tb=short apps/api/tests/integration/test_event_store.py`，3 passed。新文件和 Provider 等五个文件的 `ruff format --check` 通过。测试使用隔离 fixture，不调用收费模型；缓存和临时目录定向至仓库 `.uv-cache` 与 `.artifacts/s4c`。
- 仍未实现或待确认内容：本切片无待完成后端项；前端消费 model.started/model.delta 不在本次范围，未进行真实供应商联网生成测试。
- 下一切片建议：前端按 call_id 展示角色与内容生成状态，复用事件封装 seq/id 去重，并以原有 model.completed 的 usage 展示真实用量。

## 25. S4d 独立 MCP stdio 工具入口（2026-11-29）

- `app/mcp/server.py` 实现进程内协议适配，`scripts/run_mcp.py` 将仓库 `apps/api` 加入导入路径后启动服务。启动阶段读取既有 `Settings`，以有界 timeout、禁用环境代理和自动重定向的共享 `httpx.AsyncClient` 构造 ToolRegistry；EOF 关闭客户端并正常退出。只支持本机 stdio，不启动 FastAPI，不创建数据库/Redis 连接或租户上下文。
- MCP 能力仅声明 tools；允许集合固定为 `deepseek_search`、`web_fetch`，不能通过别名调用 evidence_search / knowledge_retrieval。`tools/list.inputSchema` 直接由既有 SearchArgs / FetchArgs 生成；调用入口按相同 Schema 严格验证 JSON 类型，再调用 `ToolRegistry.execute`。搜索 count 默认 5、范围 1–20，need_content 默认 false；搜索限流、超时和结果处理复用原实现。抓取完全复用 SafeFetcher，包括 robots、DNS/IP 固定、私网/协议/端口/凭证校验及重定向、大小限制。
- 传输是 UTF-8 换行分隔的 JSON-RPC 2.0。初始化协商支持 `2025-06-18`、`2025-03-26`、`2024-11-05`；不支持的客户端版本返回本端支持的 `2025-06-18`，客户端可终止连接。收到 `notifications/initialized` 后开放工具；`ping` 可在握手前调用。通知不回包、无 ID 的工具通知不执行，拒绝 batch 和非法 ID，保留数值 0 及字符串请求 ID，输入解析失败后继续处理下一行。
- 错误按本次约定统一使用 JSON-RPC error：解析错误 -32700、请求错误 -32600、方法不存在 -32601、参数/工具名错误 -32602、内部异常 -32603、尚未初始化 -32002、工具失败 -32000。搜索未配置密钥时明确返回 `DEEPSEEK3_API_KEY is not configured`；SafeFetcher 拒绝和 robots 拒绝返回固定安全文案；其他错误不回显输入、供应商响应、异常正文或堆栈。成功结果为 text content block，其中 text 是 JSON 序列化的结果数组。
- 工具结果只对输出副本递归脱敏：屏蔽 Settings 中所有非空 SecretStr 值，复用 `public_model_content` 凭证模式，并按 `public_arguments` 的邮箱与 URL 思路隐藏邮箱、移除来源 URL / site_icon 的 query、fragment 和用户信息。不修改真实查询和来源原数据，不截断为审计摘要。stdout 仅写协议消息，启动失败仅在 stderr 输出固定文案。
- SDK 评估：当前锁定环境未安装 mcp / fastmcp；本切片只需固定工具发现、调用与 stdio 生命周期，采用标准库加已有 httpx/Pydantic 即可实现，不新增依赖，故无 pyproject/uv.lock 变更。上游 GitHub 与协议站点在本次环境无法联网读取，未复制 deer-flow 源码或声称验证其当前实现；本适配器保持传输与既有工具实现分离。安装、Claude Code `.mcp.json` 与 Codex TOML 配置见 README 的 MCP 小节。

### S4d 验收记录

- 已实现功能：独立 stdio 服务、初始化及 ping、两工具发现/真实实现适配、固定允许集合、严格参数校验、安全错误和递归输出脱敏。
- 修改的关键文件：新增 `app/mcp/{__init__,server}.py`、`scripts/run_mcp.py`、`tests/unit/test_mcp_server.py`；增补 README 与本节；既有未提交变更保留。
- 数据库/API/前端联调结果：不新增迁移、REST API 或 TypeScript 契约，不修改报告、SSE、证据和前端逻辑；mock HTTP/DNS 验证完整工具链，真实子进程在仓库外目录启动，在无数据库连接、无搜索密钥时完成握手、发现、错误响应、ping 和 EOF 退出。
- 测试命令与真实结果：`uv run pytest -m "not integration" -q` 为 506 passed、127 deselected（23.21 秒）；其中新增 MCP 单元测试 44 passed。`uv run ruff check apps/api` 通过，`uv run mypy` 检查 105 个源文件通过；新增 Python 文件 `ruff format --check` 通过。缓存与临时目录使用仓库内 `.uv-cache`、`.artifacts/s4d/pytest-cache`、`.artifacts/s4d/pytest-full-temp`。
- 仍未实现或待确认内容：未执行真实供应商付费搜索或真实 Claude Code / Codex 客户端连接；首版不提供 MCP HTTP 服务、资源/Prompt 管理或租户研究 Run/报告工具。
- 下一切片建议：如需暴露租户研究能力，先定义认证主体、Tenant 解析及 Run 幂等协议，再增加相应工具。

## 26. S5a 报告质疑问答后端

- `POST /api/v1/threads/{thread_id}/questions` 接收 `{quoted_text, question}`，限制分别为 1–4000、1–1000 字符且不能全为空白，拒绝额外字段。返回 HTTP 200：`{schema_version:1, answer:{text,evidence_ids,citations}, message_id, answer_message_id}`。每条 citation 含 `evidence_id/url/title/excerpt/source_kind/collected_at/published_at`；source_kind 为 search、knowledge 或 run，未知发布时间为 null。
- Router 复用 `Database`、`WriteContext` 和 `IdempotencyKey`；认证从 Cookie/成员关系解析 Tenant，不接受客户端 tenant_id。先检查 Thread 归属，跨租户或不存在返回 404，再读取幂等回执。回执复用 `workspace_commands`，作用域为 Tenant、用户、Thread、question 操作和幂等键，请求指纹包含完整问题及选中文本。事务级 advisory lock 串行化同键并发；同内容重放原消息 ID/回答、不重复检索，不同内容返回 409。
- `QuestionService` 从问题和选中文本提取关键词，各保留查询预算，总长不超过现有工具的 128 字符限制。并行调用 `ToolRegistry.execute("deepseek_search", {query,count:8}, ["deepseek_search"])` 与同查询的 `KnowledgeStore.search(tenant_id, query)`；额外读取最近 Run 最多 8 条相关、有效且同 Tenant 的 Evidence。外部检索保留既有 DEEPSEEK3_API_KEY、限流、超时、响应大小和 URL 安全校验，不增加直接 HTTP 或绕过 SafeFetcher 的抓取路径。
- 搜索命中没有持久 Evidence ID，服务为本次真实命中的受控快照分配确定性 UUID，并把 URL、原始片段、标题和日期保存到助手消息 `retrieved_evidence`。这些 search 引用属于该问答快照，可通过已有消息历史查询并打开 citation.url；它们不是 Run 的 Evidence 表记录，不应传给 `/evidence/{id}`。此方式支持没有 Run 的 Thread，且不向已完成研究追加证据或更改历史报告。knowledge/run 引用沿用实际 Evidence ID；知识块的 source_ref.evidence_id 还必须通过同 Tenant、有效 Evidence/Source 联查，缺失、非法、失效或跨租户引用不进入生成上下文。
- `ANSWER` + `WRITING_STYLE` 复用既有 ModelProvider/ChatProvider 的身份与安全规则，以 analyst 角色、`question-v1` 版本、显式 2000 token 上限完成一次生成。上下文明确把选中文本和检索内容作为不可信数据；输出为 `{answer_text,evidence_ids,limitations}`。动态 JSON Schema 把可引用 ID 限定为本次上下文，JSON Schema 与 Pydantic 双重校验，同时检查行内 UUID 引用；没有引用必须说明具体缺口，伪造引用或无效结构返回 502，不静默删除伪造 ID 后保存。
- 两条 Message 及幂等响应共用一个事务提交；最后分配 sequence 前锁 Thread，匹配 RunPreparation 和 EventStore.finish 的锁序，保证不同问题与 Run 终态消息并发时序号不冲突。两消息 role 为 user/assistant，保存 quoted_text、question、text、UTC 时间戳；助手消息保存 answer、citations、全部检索快照、limitations、真实模型/usage、Prompt 版本、输入输出摘要哈希和起止时间。未知 usage 保留 null，关联检索时最近 Run；没有 Run 则 run_id=null。
- 整个 HTTP 操作（含锁等待、检索、生成、保存）限时 60 秒，超时返回 504 / question_timeout；供应商错误返回 503，搜索缺少密钥明确返回 search_unconfigured 和配置名。失败/取消在请求 Session 结束时回滚，不保留半条问答或成功回执，可使用原键重试。问答独立于 Run，不通过 NodeContext 发起 Run 事件，Schema 校验与问答审计在本服务和消息中完成。
- 本切片不新增依赖或数据库迁移，不改变报告 Schema、研究 Graph、Run 生命周期或前端；可选 question.started/question.completed SSE 留待后续。FastAPI OpenAPI 已包含请求/响应与 502/504 错误，沿用全局 401/403/404/409/422/503 错误 Schema；本次按只做后端的要求，不修改 apps/web 的生成类型，S5b 接入时运行 npm run api:types。

### S5a 验收记录

- 已实现功能：同步质疑问答、外部/历史知识并行检索、最近 Run 证据补充、来源白名单校验、幂等重放、双消息原子落库及并发 sequence 分配。
- 修改的关键文件：新增 `application/question.py`、`domain/question.py`、`infrastructure/question_repository.py`、`tests/unit/test_questions.py`、`tests/integration/test_question_api.py`；扩展 `api/research.py`、`agent/agents/prompts.py`，更新 README 与本节，保留既有未提交改动。
- 数据库/API/前端联调结果：真实 PostgreSQL/Redis 隔离测试库完成从空库迁移，4 项新增集成测试通过，验证 HTTP 回答和消息读回、同键并发去重、与 Run.finish 并发序号、跨租户 404、缺密钥错误及无效回答回滚后原键重试；前端留在 S5b。
- 测试命令与真实结果：`uv run pytest -m "not integration" -q` 为 532 passed、131 deselected（24.04 秒）；`uv run ruff check apps/api` 通过；`uv run mypy` 检查 108 个源文件通过。新增定向用例 `uv run pytest apps/api/tests/unit/test_questions.py apps/api/tests/integration/test_question_api.py -q` 为 30 passed（含 4 项真实数据库集成测试）；6 个新增/修改 Python 文件 `ruff format --check` 通过，`git diff --check` 通过；`uv run python scripts/export_openapi.py` 成功导出当前契约。缓存与临时目录使用 `.uv-cache` 和 `.artifacts/s5a`。
- 仍未实现或待确认内容：未执行供应商付费联网验收，未实现可选问答 SSE；search 引用从消息快照读回，既有 Evidence 详情端点仅承载 knowledge/run 引用。
- 下一切片建议：S5b 增加选中文本提问、同步请求等待/失败状态、消息恢复和按 source_kind 打开引用，并从当前 OpenAPI 生成 TypeScript 类型。

## S6：结构化图表与输出脱敏（2026-11-29）

### 已实现功能与数据口径

- `ReportDocumentView` 在正文和套餐详情后展示 `ReportCharts`；只创建固定 SVG 元素，不执行模型代码、不接收 SVG/HTML 字符串、不访问远程绘图服务。雷达与散点只读取 `competitive_assessment` 的有来源、有限且在 0–5 范围内的评分，权重提供原生提示与键盘可展开表格；空评分不转成零，不连接不完整雷达系列。散点选取首组至少有两个共同评分产品的维度对，其他情况说明并省略点。
- 定价图使用 `sections[].pricing_comparison` 的产品名单和已有 `analysis.plans` 中的 `amount/currency/billing_unit/evidence_ids`。金额支持 JSON number 与严格十进制 Decimal 字符串，不从价格说明、用户数、限额等自然语言中猜金额；按币种与计费单位分图，每产品取该口径最低正金额，不混算免费套餐、汇率、年/月费。缺失金额显示“未披露”。
- `sentiment_summary.overall` 必须包含四类非负整数，合计等于正数 `sample_count`，否则显示空态；混合评价计入一次。当前数据没有约定的可比时间序列，因此使用正/负/中性/混合分布柱状图，不生成折线或趋势数据。
- PDF 使用 ReportLab 原生 `Drawing` 输出同口径的雷达、定价柱状、情感分布和定位散点；标题与图保持分页关联。无需 SVG 解析、浏览器或新增 Python 包。网页与 PDF 都使用所选报告版本保留的结构化研究数据，编辑器正文不反写评分或套餐。
- `desensitize(text)` 遮蔽邮箱、11 位中国大陆手机（含 +86/0086 与常用分隔符）、sk/Bearer、显式凭证赋值、JWT、长 hex/混合 token、18 位身份证模式、通过 Luhn 校验的 13–19 位银行卡号。中文姓名与普通数字不自动遮蔽；递归 JSON 处理保留引用标识与审计哈希，并遮蔽显式凭证字段。保留内部 Evidence UUID 锚点，富文本跨 mark 的敏感片段合并识别。
- 消息历史读取、即时问答及其重放、SSE 帧与事件历史、运行追踪详情（前端 JSON 下载的数据源）、PDF 的文本/标题/链接在输出边界复用规则；不改写 Message、报告或 Evidence。工具参数和公开模型流复用既有脱敏审计入口，数字/凭证跨流式批次保留至可完整识别后输出；事件 ID、seq、Run 生命周期不变。

### 修改的关键文件与联调

- 前端新增 `features/reports/{ReportCharts.tsx,reportChartData.ts,ReportCharts.test.tsx}`、`styles/report-charts.css`，增量接入 `ReportDocument.tsx` 的只读视图，编辑/保存流程保留。
- 后端新增 `infrastructure/{desensitize.py,report_charts_pdf.py}`；增量接入 `application/{research,run_events,workspace}.py`、`api/research.py`、`infrastructure/{event_store,report_document_pdf,report_pdf}.py` 和既有 `agent/runtime/model_stream.py`。测试新增 `unit/test_desensitize.py`、`unit/test_report_charts.py`、`integration/test_output_desensitize.py` 并扩展流式测试。
- 不新增数据库迁移、API 字段、依赖或锁文件变更。真实 PostgreSQL/Redis 隔离测试库从空库迁移，验证消息/SSE/追踪/PDF 输出被遮蔽后原始存储未变，以及即时问答、幂等重放、历史消息保持相同公开回答。报告编辑、来源引用、版本恢复、租户隔离沿用既有集成测试。
- PDF 回归中的引用唯一性断言改为完整 URL 列表比对，保留“一条引用只出现一次且无额外 URL”的检查，消除 `/source/1` 与 `/source/10` 的子串误计数；未删测试或改业务引用机制。
- 浏览器使用本地 Playwright、受控合成 fixture、1440×1000 和 390×844 视口，验证四类图表、键盘权重表、四个空态、减少动态效果、无整页横向溢出及无控制台错误。MCP 浏览器调用受环境审批策略阻止，改用已安装的本地 Playwright；测试浏览器关闭本地网络访问检查以允许 Vite 热更新连接，应用配置不变。截图与脚本位于系统临时目录，PDF 经 Poppler 转图逐页检查。

### S6 测试命令与真实结果

- `uv run pytest -m "not integration" -q`：572 passed、133 deselected，22.46 秒；包含现有未标 integration 的两项真实报告/PDF 联调用例。缓存使用 `.artifacts/s6/pytest-cache`，临时目录使用 `.artifacts/s6/pytest-acceptance`。
- `uv run pytest apps/api/tests/integration/test_output_desensitize.py apps/api/tests/integration/test_question_api.py apps/api/tests/integration/test_report_documents.py apps/api/tests/integration/test_workspace_centers.py -q`：9 passed，22.25 秒；从空测试库迁移并验证输出边界、问答重放、编辑/PDF/工作台及租户访问约束。
- `uv run ruff check apps/api`、`uv run mypy`：通过，mypy 检查 110 个源文件；相关 Python 文件 `ruff format --check`、新增前端文件 `prettier --check`、`git diff --check` 通过。
- `npm run typecheck`、`npm run lint`、`npm test`、`npm run build`：全部通过，Vitest 为 12 个文件、44 项测试通过；Windows PowerShell 使用 `npm.cmd` 执行，以绕开 npm.ps1 的系统执行策略，不改系统策略。
- 本地 Playwright 受控组件验收通过：四个 SVG、可键盘展开权重、四个空态、减少动态效果、桌面及移动端布局、零控制台错误；PDF 实际图形操作符与文本提取均通过，并经 Poppler 转图检查。

### 仍未实现或待确认内容、下一切片建议

当前没有时间序列契约，折线按本次要求退化为分布柱状图；未执行付费供应商调研。S6 不新增后续 MVP 切片；如要时间趋势，应先定义真实采样日期和可比口径，再扩展报告契约与图表。

## Redis 搜索准入与运行事件通知（2026-11-29）

- `infrastructure/search_admission.py` 使用 Redis `TIME` 和 Lua 原子管理在途租约及下次准入时间。同一 `RATE_LIMIT_NAMESPACE`、同一搜索密钥 SHA-256 指纹共享最多 3 个在途请求、至少 210 ms 的准入间隔。键不包含密钥原文或查询内容；租约最长 31 秒，覆盖工具排队与 HTTP 合计 30 秒的硬超时，正常结束、错误或取消均只释放自己的租约，崩溃遗留租约到期回收。
- FastAPI lifespan 将准入器注入共享 `ToolRegistry`，初始查询、缺口补查询、即时问答和竞品补全均沿用同一搜索入口。Redis 准入失败返回脱敏的 `search_admission_unavailable`，不发送外部搜索、不退回进程内无限制执行、不重试付费 HTTP。现有 Tenant/Run 工具预约、查询预算、空结果计数与证据审查机制不变；独立 MCP/离线工具未注入 Redis 时保留本地限流。
- `EventStore.append` 在当前 Session 记录各 Tenant/Run 本事务最新序号。资源工厂使用 `NotifyingAsyncSession`，先完成数据库 commit，再用有界 250 ms 的 Redis pipeline 发布序号；rollback 清除待通知项。频道包含部署命名空间、Tenant、Run；通知不带正文、私有材料或凭证。发布失败仅记录脱敏事件名，已提交结果仍可重放。
- SSE 先订阅再读取数据库历史；通知唤醒后继续使用原 EventStore 授权、seq 排序及公开脱敏。空闲每 5 秒校验事件和运行状态，每秒以内复查认证；Redis 断开时重连订阅并继续周期补读。连续历史超过 500 条时立即翻页，终态排空尾页，心跳按真实时间发送；断开 SSE 不取消研究。
- 公开 REST/OpenAPI、RunEventView v1、前端游标与报告结构保持兼容。既有 `useRunEvents` 收到 `report.updated` 后使报告查询失效并读取新版本；本次只为该行为增加前端测试。数据库、检查点仍以 PostgreSQL 为准，不新增依赖、迁移、可靠队列或自动故障接管。
- 受控集成测试串起 Reviewer 缺口、包含缺口的新查询、真实 Redis 准入、mock HTTP 提供商、证据与新报告版本持久化、Redis 唤醒和完整 SSE 序列；外部模型和搜索均使用显式合成 fixture，不调用付费供应商。
- 验证结果：`uv run --frozen pytest -m "not integration" -q --tb=short` 为 594 passed、150 deselected；Redis 执行、事件存储、缺口补检索、搜索预算、Run API/续跑、认证/安全及问答这九个集成测试文件共 82 passed。`npm test` 为 13 个文件、45 项通过，包含 `report.updated` 使报告从缺失字段的旧版本刷新到新版本、重复事件不重复刷新且不重连 SSE 的 Hook 测试。
- `uv run --frozen ruff check apps/api`、`uv run --frozen mypy`（113 个源文件）、本次 11 个 Python 文件格式检查、前端新增测试 Prettier、`npm run typecheck`、`npm run lint`、`npm run build` 和 `git diff --check` 均通过。一次并发检查期间的独立 MCP 子进程启动超时，单独复跑通过，随后完整非集成测试也通过；未放宽超时或改动 MCP 逻辑。

## 检索词与报告完整性修复（2026-11-29）

- `queries.scope_query` 不再把 ResearchBrief.domain 追加到每条搜索词；领域仍作为研究上下文，用户明确指定的市场、人群和时效仍参与查询。有完整研究范围时也不再机械追加 `AI software` 或 `product`，无 ResearchBrief 的旧调用保留原有消歧行为。查询槽位、预算、Redis 准入及幂等键不变。
- Analyst 显式接收确认的产品名单。产品能力使用最多三个共同任务维度逐产品覆盖；SWOT 四象限分别覆盖每个产品。`comparison_issues` 把表格空单元格定向交还 Analyst，明确无资料的记录可保留；用户评价不要求合成补齐，真实样本规则保持不变。
- Writer 先生成正文与全篇结论，标准、深度模式随后独立调用 ASSESSOR。模型可根据定性检索内容评定 0–5 分，每项必须有理由与本 Run 的证据，来源无需自带数字评分。内部使用扁平的 `AssessmentOutline.scores` 数组，再转换为原有 `CompetitiveAssessment` 矩阵；重复评分、维度或产品覆盖不一致、权重不合计为 1 均不通过校验。
- Writer 接收 `required_sections`、`required_pricing_products` 和 `validation_feedback`。章节集合不一致时按真实 Skill 产物重映射，保留有效总结与正文；含无效引用的条目被剔除并反馈，定价与评分失败不再清空整篇。`writer_feedback` 经状态传给 Reviewer 和下一轮 Writer，问题仍走原有有限返工与 `needs_review`，不伪报质量通过。
- 流式模型响应分别限制 SSE 封装为 8 MB、累计正文为 2 MB，避免逐 token 事件的封装开销触发小报告失败；非流式 JSON 和未完成大帧仍受 2 MB 上限约束。网页与 PDF 标明“模型分析评分”，表格真实缺失显示“—”；价格、评论统计、时间序列继续使用来源事实。
- 不新增依赖、迁移或公开报告字段。实际旧报告修复通过新建版本保存，历史版本与原有 Skill 快照保持不变；用户人工编辑文档不自动覆盖。
- 验证：`uv run --frozen pytest -m "not integration" -q --tb=short` 为 608 passed、150 deselected；`npm test` 为 13 个文件、45 项通过。Ruff 检查、15 个相关 Python 文件格式检查、mypy（113 个源文件）、前端 typecheck/lint/build 与 OpenAPI 类型生成通过。
- 相关六文件集成回归为 48 passed、1 failed；失败是既有 `test_missing_reference_is_repaired_without_repeating_searches` 仍断言 3 次首轮查询，实际标准档为 9 次。当前 HEAD 已使用每产品每方向 3 个槽位，本轮未更改此配额或该测试。新增缺口检索、Redis 准入与报告版本相关用例通过。
- 已用真实模型复用已有来源重建一份旧报告并保存为下一版本：结论由空变为 218 字，新增三条发现、三项建议和 14 段章节正文；统一维度后表格空单元格由 45 个变为 0，生成五产品五维度共 25 项评分，无额外外部检索。旧版本可切换，新版保持待复核。浏览器验证桌面与 390px 移动视口无整页横向溢出，四张图表、评分权重展开与版本切换正常，控制台零错误与警告；更新后的 API 健康检查为 200。

## 产品经理视角的决策报告（2026-11-29）

### 问题与实现

- 旧报告填满表格仍缺少竞品入选逻辑、用户任务与适用边界，建议只有指标名，没有负责人、执行阶段和验证方式。新增可选 `ReportDraft.research_scope` 保存本版本确认范围；`decision_frame` 包含研究问题、比较口径、逐产品的竞争关系与入选理由，以及 1–3 项分场景判断、来源与取舍。
- `ReportAction` 增加可选 `owner_role/time_horizon/validation_plan`。新标准、深度报告的 Writer 生成这些字段，区分受影响用户与内部执行团队；负责角色与阶段是建议，验证方案说明任务、可观察结果及继续／停止条件，不伪装为公司的既定计划或效果承诺。
- `agents/decision_quality.py` 校验确认名单的完整覆盖、目标产品与领域调研语义、场景中的产品名和去重、来源归属及行动完整性，定向返回 Writer。决策框架、范围与行动的变化进入审查 digest，仅修正这些内容也可被识别为真实返工。
- Analyst、Writer、ASSESSOR 和 Reviewer 统一区分事实、商业推断与建议：未检索到不能推成能力不存在、报价高或确定流失；旧投诉不能证明当前普遍问题；厂商宣传不能当作实测提效。Reviewer 根据已有主题内容审查，不要求每个模板主题独立成章；有明确缺口的 null 评分合法。
- 模型交接的 `WritingOutline/OutlineSection/AssessmentOutline` 忽略未声明的附加备注字段，再转换成严格的业务契约。必需字段、字段类型、证据引用、评分完整性及持久报告仍校验；不会补括号、伪造数值或修改冻结的 Skill Schema。这解决了模型附带 `extra_*_note` 导致有效总结整篇丢弃的实测故障。
- Reviewer 保留每条被引用来源，使用独立的 12000 估算 token 输入预算，输出仍为 4000。按引用该 Evidence ID 的具体陈述挑选原文段落，保留原始偏移；数据库的来源不改写，避免同类别来源被遗漏或关键原文因宽泛查询而未进入审查。
- 网页正文、编辑器初始文档与 PDF 同步输出范围、竞争关系、场景判断和行动验证；新引用统一进入报告编号与来源清单。已有人工文档不覆盖，旧版本缺少新字段时保持原有展示。
- 定价简表未列出某产品时，只从分析结果中恢复该产品已经明确记录的 `insufficient_evidence`、空引用缺价说明；没有记录的遗漏继续交给审查，不补金额、不伪造来源，也不把资料不足转成零成本。

### 兼容性与验证范围

不新增数据库迁移、依赖或接口端点；报告 JSON 增加可选字段，schema_version 仍为 1，OpenAPI 与 TypeScript 类型同步生成。保留旧四核心 Run 的 Skill 快照，新的研究仍执行五项核心 Skill。相关行为测试覆盖旧报告、新字段入库交接、来源编号、领域调研无目标产品、单独修正决策框架、缺失行动验证、PDF 文本及模型附加备注。

### 本轮验收结果

- `uv run --frozen pytest -m "not integration" -q --tb=short`：625 passed、150 deselected。缺口补检索、Redis 执行、报告文档三个集成测试文件复跑：15 passed。先前记录的旧查询次数断言失败未纳入这三个文件，也未通过修改配额或删除断言规避。
- 前端 `npm.cmd run typecheck`、`npm.cmd run lint`、`npm.cmd test`、`npm.cmd run build` 均通过；测试为 13 个文件、46 项。Ruff 检查、11 个相关 Python 文件格式检查、mypy（114 个源文件）、OpenAPI 类型生成与 `git diff --check` 通过。
- 实际报告已保存为 v7，保留 v1–v6。五个产品均有竞争关系与入选理由，包含三类场景判断、三项具备负责角色／阶段／验证方案的行动；对比表空单元格为 0，真实缺价保留明确说明。沿用原 Run 已确认的通用／综合视角及四核心快照，没有将历史研究范围改写为新的产品经理视角任务。
- v7 复用现有来源、没有新增外部搜索。评分为四维度共 20 项，其中 15 项有分数，定价维度五项均为 `null`；本轮没有足够可比价格，不能用无关来源补分。该结果更新了前一节旧版本的 25 项评分记录。
- 更新后的 API 健康检查为 200。浏览器验证 v5／v7 切换、正文新结构与四张图表正常；1440px 桌面与 390px 移动视口没有整页横向溢出，移动端对比表在各自容器内滚动；控制台零错误、零警告。
- v7 实际 PDF 导出返回 200，生成 17 页。已逐页渲染检查，研究范围、竞争关系、场景判断、行动验证与引用均进入导出，中文文本提取无替换字符。
- 实际 Reviewer 已复审，v7 仍为 `needs_review`：现有来源缺少可比报价与免费额度，部分评论的产品归属／情感分类和部分 SWOT 推断仍有争议。结构和校验升级不等于历史证据自动达标；下一切片优先补同口径价格与原始评论，再定向重算相关分析和复审。

## 竞品档案的逐产品优势与风险（2026-11-29）

- 旧概览直接显示 `swot_analysis.claims`，而共享证据可能支撑跨产品比较，不能据此把整条 Claim 视为某个产品的优势或风险。新展示只读取独立的 `overview.insights`，不再使用汇总 Claim；结构化研究投影也优先尊重条目的显式 `competitor_name`，排除其他产品即使共用了来源的条目。
- `CompetitorInsightsService` 分两次模型调用：先结合当前产品名称、公司、官网与简介生成一条最多 128 字符的查询，再通过现有 `ToolRegistry.deepseek_search` 检索一次（最多五个来源，开启内容返回），最后从本次来源生成该产品最多三项优势、三项风险及具体缺口。查询不机械追加行业领域，不批量扩写多个搜索词；搜索继续使用共享 Redis 准入。
- 查询必须包含当前产品名称，分析必须返回相同产品名，每项引用必须属于本次检索来源。缺少风险资料时不生成负面判断；搜索为空、模型格式或引用错误保留失败状态，不展示其他产品或历史汇总内容。新来源以目录记录 ID 为命名空间保存引用 ID，隔离不同产品与租户。
- 沿用 `CompetitorAutofill` 后台任务，基本资料处理空闲后认领待补全的优势与风险。`FOR UPDATE SKIP LOCKED` 认领后先提交 `insights_status=running`，再调用模型与检索；成功／失败均持久化，重启、GET 或多 worker 不重复自动尝试。真实模型、usage、Prompt 版本、查询和来源保存在既有 `overview_json.generation.insights`，不新增表、迁移或接口端点。
- 每个产品的基础资料搜索与本次优势／风险补全是两个独立的一次性流程；本次不是给每次档案读取增加检索。用户已有字段、核心发现及历史报告不改写，生成期间的人工编辑保留。前端在待处理或运行时读取状态，完成或失败后停止该补全的轮询。按最新展示要求，`CompetitorInsights` 仅渲染非空优势／风险分类，不显示 `gaps`、空分类提示和来源列表；两类均为空时不渲染该分析卡片。后台仍保存完整缺口与引用，不重新搜索或生成分析。
- 检索审计保存本次 `source_ids`，格式校验失败记录脱敏的字段路径和错误类型，不记录输入原文。此次真实回填中 Kimi 首次分析格式校验失败，复用了已保存的五条检索来源重新生成，未追加搜索；当前账号 12 个产品均已保存独立优势与风险，各三项，合计 12 次专项检索。
- 验证：`uv run --frozen pytest -m 'not integration' -q --tb=short` 为 627 passed、159 deselected；本次竞品优势风险、原有自动补全、概览和工作空间四个集成测试文件为 27 passed。覆盖一产品一查询、刷新／重启不重搜、多 worker 认领、错误产品名／引用／格式拒绝、空结果、真实缺口、租户隔离和并发人工编辑保留。
- 前端 14 个文件、50 项测试通过，typecheck、lint、Docker Web 生产构建、API 类型生成、Ruff、7 个相关 Python 文件格式、mypy（115 个源文件）及 `git diff --check` 通过。因 Browser plugin 不可用，使用现有 Playwright 验证：飞书切换到钉钉后两类判断与来源一并变化，来源折叠可展开，刷新后读取已保存内容；1440px 桌面与 390px 移动视口无整页横向溢出，无框架错误遮罩，控制台零错误、零警告。

## 大证据量 Reviewer 路由修复（2026-11-29）

- 已复现 `runtime_error_ValueError`：证据路由把 208 条有效来源传入单次 Reviewer 上下文；保留每个 Evidence ID 的元数据已超过 12000 估算 token，压缩正文仍不能覆盖，因此抛出 `evidence_context_budget_insufficient_for_coverage`。失败发生在模型调用之前，与 Redis、数据库约束和供应商配置无关。
- `review_evidence_batches` 按序保留全部来源，为每条来源的元数据、摘录和偏移预留输入预算；不截取前 N 条，也不改变持久化证据。小输入仍沿用一次核对；大输入先冻结具体必选事实，再用相同事实逐批核对，最多三个批次并发。
- 每批必须完整回答冻结的事实，引用必须属于该批且原文可验证。汇总时任何一批存在证据均转 Analyst；明确不公开次之；只有全部批次均缺少事实才允许在既有预算和幂等约束下转 Collector。遗漏核对、跨批伪造引用和不可容纳的单条元数据返回明确错误码，沿用既有 Reviewer 返工边界；批次失败或取消会回收未完成任务。
- 上下文容量不足使用独立 `EvidenceContextBudgetError`，`NodeContext` 将此类容量错误转换成可处理的 `ProviderError`；非法预算等其他 `ValueError` 不被吞掉。主 Reviewer 对报告已引用来源的逐 ID 保留规则、输出预算、搜索额度、数据库 Schema、公开 API 和前端协议不变。
- 验证：`uv run --frozen pytest -m 'not integration' -q --tb=short` 为 664 passed、173 deselected；本次六项分批单元测试与原缺口补检、运行返工、Redis 集成测试合跑为 37 passed，新增大来源量完整调研集成测试为 1 passed（合计 32 项集成测试）。Ruff 检查、五个相关 Python 文件格式检查、mypy（116 个源文件）和 `git diff --check` 通过。
- 更新本地 API 后，8001 与 8080 代理的 readiness 均为 200。对原故障任务的真实证据验证：208 个 ID 全部保留，分为 29/30/29/30/30/30/30 条共七批，分别为 11993/11988/11998/11999/12000/11998/11992 估算 token，每批均不超过 12000。
- 原 Run `47825116-337d-4022-bc76-0acfea8fcc1b` 从 Reviewer 检查点续跑结束，`error_code=null`，保存三个 QualityReview 和 v3–v5 新报告版本。最后一轮七个批次模型调用全部完成，输入计数合计 208；最后一次质检不再含证据路由错误。前两轮模型引用分别因跨产品和非逐字引用被拒绝，并进入受控返工；没有忽略这些检查。最终 v5 为 `needs_review`，尚有 14 项报告结构／内容质检问题，包括 Writer Schema、全篇结论、决策框架与竞争力评估；累计仍为原 54 次搜索，没有执行新补检，不能把本次运行异常修复称为报告质量或真实补检闭环通过。Run 与报告读取接口实测均返回 200。
