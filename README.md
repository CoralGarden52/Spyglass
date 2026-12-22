<p align="center">
  <img src="https://raw.githubusercontent.com/lucide-icons/lucide/main/icons/compass.svg" width="72" height="72" alt="Spyglass Compass · Lucide" />
</p>

<h1 align="center">Spyglass · 竞品分析 Agent 工作台</h1>

<p align="center">确认研究范围，采集真实来源，通过多 Agent 协作形成可追溯的竞品报告</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.13-2563EB?style=flat-square&amp;logo=python&amp;logoColor=white" alt="Python 3.13" />
  <img src="https://img.shields.io/badge/FastAPI-API-2563EB?style=flat-square&amp;logo=fastapi&amp;logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/LangGraph-Agent_Workflow-2563EB?style=flat-square&amp;logo=langgraph&amp;logoColor=white" alt="LangGraph" />
  <img src="https://img.shields.io/badge/React-19-2563EB?style=flat-square&amp;logo=react&amp;logoColor=white" alt="React 19" />
  <img src="https://img.shields.io/badge/TypeScript-5.9-2563EB?style=flat-square&amp;logo=typescript&amp;logoColor=white" alt="TypeScript 5.9" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Vite-8-18181B?style=flat-square&amp;logo=vite&amp;logoColor=white" alt="Vite 8" />
  <img src="https://img.shields.io/badge/Tailwind_CSS-4-18181B?style=flat-square&amp;logo=tailwindcss&amp;logoColor=white" alt="Tailwind CSS 4" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-18181B?style=flat-square&amp;logo=postgresql&amp;logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/pgvector-RAG-18181B?style=flat-square&amp;logo=postgresql&amp;logoColor=white" alt="pgvector RAG" />
  <img src="https://img.shields.io/badge/Redis-7-18181B?style=flat-square&amp;logo=redis&amp;logoColor=white" alt="Redis 7" />
</p>

<p align="center">
  <a href="#项目介绍">项目介绍</a> · <a href="#核心能力">核心能力</a> · <a href="#技术架构">技术架构</a> · <a href="#本地启动">本地启动</a> · <a href="#开发与验证">开发与验证</a>
</p>

## 项目介绍

Spyglass 面向产品经理、市场研究与战略团队，将竞品范围确认、联网采集、证据整理、多维分析、质量复核和报告编辑放进同一个工作台。既可以比较指定产品，也可以围绕一个行业或赛道发现候选竞品，再确认研究名单。

研究由 LangGraph 编排 Collector、Analyst、Writer、Reviewer 四个专业 Agent，通过结构化产物交接。事实结论关联来源与证据，Reviewer 可以针对具体缺口发起补检索和返工；团队可以查看研究过程、追问结论、编辑报告并导出 PDF。

**技术栈：** React 19 · TypeScript · Vite · Tailwind CSS · Zustand · TanStack Query · Framer Motion · Tiptap；Python 3.13 · FastAPI · Pydantic · SQLAlchemy · Alembic · LangGraph；PostgreSQL / pgvector · Redis。模型与搜索分别通过 Provider 接入，当前支持 DeepSeek 兼容聊天模型与 DeepSeek Search。

## 核心能力

| 能力 | 实际功能 |
| --- | --- |
| 研究范围确认 | 区分指定产品与领域研究，最多选择六个产品，确认市场、人群、时效和分析视角后再采集 |
| 多 Agent 研究 | 采集、分析、写作、复核独立交接，支持定向补检索与有上限的质量返工 |
| 版本化 Skills | 场景、基础分析与增强分析独立注册，冻结运行时版本、Schema 和工具许可 |
| 来源与证据 | 保存网页来源、原文定位、价格币种及计费条件，报告引用可打开查看 |
| 用户评价分析 | 从可访问正文及 JSON-LD 提取个体反馈，按产品去重，展示原声、平台与情感统计 |
| 租户知识库 | PostgreSQL 全文检索与可选向量检索，RRF 融合历史研究背景，按 Tenant 隔离 |
| 报告阅读与编辑 | 目录、来源面板、比较图表、富文本编辑、历史版本及 PDF 导出 |
| 运行追踪与恢复 | 查看步骤、模型和工具调用、真实 usage，支持取消及有效断点上的手动续跑 |

### 工作空间

- **工作台 / 我的调研**：输入需求、确认范围、选择模式，查看项目状态、最近活动与归档。
- **竞品档案 / 竞争情报**：管理竞品资料、关注产品、查看来源与核心发现；按需启动情报更新。
- **报告中心**：阅读研究结论、查看引用和图表，编辑正文并保存新版本。
- **技能中心 / 运行追踪**：管理 Skill 配置，查看分析计划、执行步骤和质量返工。

### 报告与知识

报告采用结论先行的商业研究风格，覆盖产品能力、定价、用户评价、市场格局与 SWOT，并按配置补充商业模式和战略建议。标准、深度报告补充研究问题、比较口径、竞争关系、分场景判断与行动建议。未知表格值使用“—”，事实结论保留引用，模型竞争力评分单独标识。

用户评价区分正面、负面、中性和混合，保留样本分母与平台分组；营销文案和汇总评分不计作个体评论。图表读取结构化研究数据，只有同币种、同计费口径的价格才进入比较，没有时间序列时不生成趋势线。

知识库在采集完成及报告保存后增量摄入，支持关键词与向量混合检索。历史知识作为背景，不冒充当前研究的证据引用。Embedding 未配置时使用关键词检索；当前向量维度固定为 1024。

## 研究流程

```mermaid
flowchart TD
    Input["研究需求"] --> Scope["确认产品 / 市场 / 人群 / 时效"]
    Scope --> Plan["Planner / Resolver · 冻结 Skill 计划"]
    Plan --> Collect["Collector · 搜索 / 网页采集"]
    Collect --> Normalize["Normalizer · 来源与证据整理"]
    Normalize --> Analyze["Analyst · 多维分析"]
    Analyze --> Write["Writer · 结构化报告"]
    Write --> Review["Reviewer · 质量复核"]
    Review -->|通过| Report["保存版本 · 阅读 / 编辑 / PDF"]
    Review -->|定向补检索| Collect
    Review -->|达到返工上限| Pending["保存为 needs_review"]
```

研究运行具有独立 Run、证据、调用审计与 PostgreSQL Checkpoint。SSE 断开不会取消运行；刷新后可读取持久化结果，失败、取消或重启后仅在存在有效断点时提供续跑入口。

## 技术架构

| 层次 | 技术与职责 |
| --- | --- |
| 前端工作台 | React、TypeScript、Vite、Tailwind CSS、React Router；Zustand 管理界面状态，TanStack Query 管理服务端数据 |
| 报告呈现 | Tiptap 富文本、Framer Motion 交互、本地 SVG 图表、ReportLab PDF |
| API 服务 | FastAPI、Pydantic、SQLAlchemy、Alembic；认证、租户隔离、幂等请求与版本校验 |
| Agent 运行时 | LangGraph、版本化 Skills、Provider / Tool 适配、Reviewer 返工与 Checkpoint |
| 数据与检索 | PostgreSQL 16、pgvector、全文检索、可选 Embedding 与 RRF 融合 |
| 实时与限流 | Redis 共享搜索准入、认证限流和 SSE 更新提醒；PostgreSQL 事件序号用于恢复与补读 |

API 搜索统一经过 Redis 共享准入，事件先写 PostgreSQL 再发送更新提醒。业务数据与 LangGraph Checkpoint 分开管理，同一 Thread 只能有一个活动 Run；当前执行器为有界进程内运行器。

## 本地启动

需要 **Python 3.13、Node.js ≥22.12、uv 和 Docker Compose**。以下命令在仓库根目录执行。

### 1. 配置环境

首次使用时复制示例配置；已有 `.env` 时保留现有文件。

```powershell
Copy-Item .env.example .env
```

macOS / Linux 使用 `cp .env.example .env`。在 `.env` 中填写模型和搜索配置：

| 配置 | 用途 |
| --- | --- |
| `LLM_PROVIDER` | `deepseek` 或 `deepseek3`，选择对应聊天模型配置 |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_BASE_URL` / `DEEPSEEK_MODEL` | DeepSeek 聊天模型连接 |
| `DEEPSEEK3_API_KEY` | DeepSeek Search 凭证；使用 deepseek3 聊天模型时同时配置对应 BASE_URL / MODEL |
| `EMBEDDING_BASE_URL` / `EMBEDDING_API_KEY` / `EMBEDDING_MODEL` | 可选向量检索，维度为 1024 |
| `DATABASE_URL` / `REDIS_URL` | 数据库与缓存连接，示例默认端口为 55432 / 56379 |

完整配置项见 [.env.example](.env.example)。真实密钥保留在本地环境，前端不读取模型凭证。

### 2. 安装依赖并迁移

```powershell
uv sync --frozen
npm ci
docker compose up -d --wait postgres redis
uv run alembic -c apps/api/alembic.ini upgrade head
```

### 3. 启动前后端

终端一启动 API：

```powershell
uv run uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000 --loop app.core.event_loop:database_event_loop
```

终端二启动 Web：

```powershell
npm run dev
```

访问 [工作台](http://127.0.0.1:5173) 和 [OpenAPI](http://127.0.0.1:8000/docs)。首次访问可注册账户。Windows 下 psycopg 异步连接需要保留上述 `--loop` 参数。

### Docker Compose 启动

```powershell
docker compose up -d --build
```

访问 [容器 Web](http://127.0.0.1:8080)。API 启动前自动迁移，Web 经 Nginx 同源代理 `/api/`，端口仅绑定本机。数据保存在命名卷中；`docker compose down` 停止服务并保留数据。生产部署需配置 HTTPS、安全 Cookie 和 CORS 白名单，并替换开发数据库凭据。

## MCP 工具接入

独立 stdio 入口暴露 `deepseek_search` 和 `web_fetch`，无需启动 API、PostgreSQL 或 Redis；它提供资料工具，不创建研究 Run 或访问租户知识库。

```powershell
uv run --frozen python scripts/run_mcp.py
```

客户端将命令设为 `uv`，参数设为 `--directory <仓库绝对路径> run --frozen python scripts/run_mcp.py`。搜索读取本地 `.env` 中的 `DEEPSEEK3_API_KEY`；网页抓取复用协议、域名、IP、重定向与响应大小限制。

## 开发与验证

启动 PostgreSQL / Redis 并迁移后，执行完整检查：

```powershell
pwsh -File scripts/verify.ps1
```

检查覆盖 Python 格式、lint、类型、单元与集成测试、数据库迁移、前端格式、lint、类型、组件测试、构建和 Playwright。集成测试与浏览器测试使用随机命名的隔离数据库，不复用业务账户；普通测试使用受控 Provider，不调用付费模型或搜索。

```powershell
# 无需基础设施的快速后端检查
uv run --frozen pytest -m "not integration" -q

# API 契约变化后重新生成 TypeScript 类型
npm run api:types

# 仅运行浏览器验收，自动创建并清理隔离数据库
npm run test:e2e
```

研究评测包含意图、Skill 路由、搜索、事实引用、报告质量、Reviewer、并行与断点恢复八类；数据集规模与真实执行结果分别记录，详见 [评测说明](evaluation/README.md)。受控运行示例：

```powershell
uv run --frozen python scripts/benchmark_research.py validate
uv run --frozen python scripts/benchmark_research.py run --mode controlled --limit 1
```

## 代码目录

```text
Spyglass/
├── apps/api/           # FastAPI、Agent、仓储、迁移与后端测试
├── apps/web/           # React 工作台与组件测试
├── extensions/skills/  # 版本化 Skill 定义
├── evaluation/         # 研究评测数据集、执行器与评分
├── infra/              # Docker 与服务部署配置
├── scripts/            # 开发、验证、MCP 与诊断入口
└── tests/e2e/          # 隔离数据库的浏览器验收
```

## 当前边界

项目处于持续开发阶段，研究结果可能保留为 `needs_review`。当前支持手动断点续跑，尚未提供自动跨进程调度、定时监测、批量导入、团队协作或外部技能市场。报告支持手动保存版本，尚无多人实时协作、评论、图片上传和自动保存；网页采集不执行脚本或绕过登录，历史报告不自动重新抽取评价。
