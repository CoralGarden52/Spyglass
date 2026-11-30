# Spyglass

报告写作采用结论先行的商业研究风格：直接说明定位、差异、影响和行动。检索缺口仅保留在内部审查与状态中，正文不写“未检索到”、片段不全或技能范围说明；表格未知值用“—”，保留引用、样本、具体来源冲突和真实商业风险。Skills 当前版本为 0.5.0，完整变更见[写作治理记录](docs/WRITING_STYLE_GOVERNANCE.zh-CN.md)。

竞品分析 Agent 工作台。产品、技术、视觉和任务顺序分别以根目录 `PRD.md`、`TECHNICAL.md`、`DESIGN.md`、`prompt.md` 为准。

工作台与会话追加研究在采集前先确认范围：区分指定产品与领域调研，只在用户明确指定目标产品时固定保留它；行业或赛道作为研究主题，不加入产品名单，也不固定首个推荐产品。最多选择六个实际产品，领域模式全部可自由勾选、取消和补充，支持纠正研究方式、分析重点、报告视角、目标市场/用户、时效及业务背景。默认视角通用／综合，市场、人群、时间均不限；确认后才开始检索与分析。确认配置随运行保存，后续分析使用相同范围。工作台输入框按 Enter 开始，Shift+Enter 换行；竞品名单统一在范围确认表单中调整。

当前范围：**Slice 0–4 + 工作空间页面联通**。认证、个人 Tenant、项目/Thread、13 个版本化 Skill、真实 LangGraph 研究图、DeepSeek 兼容模型/DeepSeek Search、证据与结构化报告、Reviewer 定向返工及 PostgreSQL Checkpoint 已接入。七个侧边栏入口均可访问：工作台、我的调研、竞品档案、竞争情报、报告中心、技能中心、运行追踪。业务页面读取当前租户的持久化数据，支持搜索、筛选、分页、详情与刷新恢复。

API 内的初始检索、Reviewer 缺口补检索、即时问答和竞品资料补全统一经过 Redis 搜索准入。同一 `RATE_LIMIT_NAMESPACE` 与搜索密钥指纹共享最多 3 个在途请求、至少 210 毫秒的准入间隔；排队与请求合计最多 30 秒，Redis 不可用时不发送付费搜索请求。Run 事件先提交 PostgreSQL，再通过按 Tenant/Run 隔离的 Redis 频道通知 SSE；前端沿用既有事件协议刷新报告。空闲时事件/状态每 5 秒校验一次，会话权限至多每秒复查一次；漏通知或 Redis 故障仍从数据库按序号补读。独立 MCP 入口保留本地限流，不依赖 Redis；本次不增加任务队列或自动故障接管。

Redis 运行期接入的实测数据、复现命令与修改说明见 [性能对比](REDIS_PERFORMANCE.md)：本机三轮受控基准中，空闲 SSE 的 SQL 查询约减少 90%，平均事件推送延迟从 142.89ms 降到 9.01ms；单实例搜索批次耗时增加约 4.8%，跨实例共享配额的拒绝情况单独统计。

工作台可选已有竞品发起研究。我的调研提供真实统计、状态/场景筛选、排序、最近活动与归档；归档保留历史并阻止新增会话或运行。竞品档案支持新建、编辑、关注和七个内容页签，用户资料与不可变研究快照分开保存；产品简介等基本资料与核心发现一次自动生成，核心发现展示为一段总结、不显示引用，旧档案复用已保存来源补齐核心发现，无需点击生成总结。竞争情报按真实采集记录汇集，显示采集量分布；「刷新」只读库，「更新情报」由用户明确选择竞品后启动真实研究，可能产生模型/搜索费用，尚无周期调度。

档案中的“优势与风险”按产品独立保存：模型为当前产品生成一条搜索词，额外检索一次后基于来源生成优势和风险；不再搬用报告的跨产品 SWOT 汇总。页面只展示已有分析，不展示资料缺口、空分类或来源；引用与缺口保留在后台。该补全与基本资料分别标记，一次自动尝试后刷新或重启均不重复付费检索。

报告中心提供文档纸张视图与目录，支持编辑标题/正文、加粗、斜体、下划线、删除线、文字颜色、多色高亮、字体/字号、标题层级、对齐、列表/待办、引用、代码块、链接、表格及撤销/重做；Ctrl/⌘+S 保存为新版本，离开时提醒未保存修改。现有结构化报告可直接打开编辑，原始研究与证据单独保留；人工文档标为需复核，不把改写内容自动当作已核验结论。历史版本可切换查看，PDF 导出读取所选已保存文档；浏览器打印可保留浏览器字体样式。服务端 PDF 使用内置中文字体，不保证与浏览器的字体及粗斜体字形完全一致。当前不提供多人实时协作、评论、图片上传和自动保存。运行追踪提供实际步骤、阶段筛选、模型/工具调用、Prompt 版本、脱敏输入结构和产物，支持取消和 JSON 导出。未知 Token 显示「—」。写操作校验 Tenant、Origin、CSRF、幂等键；竞品编辑和报告编辑校验乐观版本。

**v0.1 尚未完成**。已有联网结果仍可能为 `needs_review`，不能当作质量通过。自动增强选择仍是显式清单规则；当前已支持失败、取消或服务重启后的手动断点续跑：会话页和运行详情页仅在存在有效断点时提供入口，继续原 Run，复用已保存证据和成功步骤，保留报告版本。人工审批中断与自动跨进程调度尚未实现。竞品分析只投影有明确竞品证据关联的内容，未知字段留空或说明具体缺失项；技术生态页当前展示有来源的产品能力分析，尚无独立技术生态数据源。批量导入、定时监测、团队协作和外部技能市场尚未实现。Agent 运行验收详情见 [Slice 4](docs/slices/slice-4.md)。

## S2a/S2b 租户知识库与研究运行时

迁移 head 为 `0011_source_origin_dedup`（0010 新增知识库）。新增独立的 `EmbeddingProvider`、字符切块器和 `KnowledgeStore`；`knowledge_chunks` 只归属 Tenant，可跨 Run 使用，按 `(tenant_id, content_hash)` 幂等去重。关键词使用 PostgreSQL `simple` 全文检索与 `ts_rank`；配置 embedding 后，关键词与余弦向量通道并行执行，以 RRF（k=60）融合，结果标注 `keyword` / `vector` / `both`。

0011 将网页来源去重约束改为 `(tenant_id, run_id, origin_type, content_hash)`，允许同一网页相同文本的摘要、搜索正文和独立抓取正文分别保存，修复 Collector 写证据时的外键冲突。迁移不改写历史来源 ID 或证据；部署需执行 `uv run alembic -c apps/api/alembic.ini upgrade head`。存在同文本多来源记录时，降回 0010 会被旧唯一约束拒绝，不自动合并或删除证据。

模型输入不重复携带 locator 中的 URL、来源类型、搜索词及抓取审计字段；来源 URL、Evidence/Source ID、产品定位、评分、原文偏移继续保留，完整追踪信息仍存数据库。避免多产品正文采集完成后，重复元数据挤占证据输入预算而使分析中断。

`.env` 可选配置 `EMBEDDING_BASE_URL`、`EMBEDDING_API_KEY`、`EMBEDDING_MODEL`；未配齐时仅存文本并使用关键词检索。`EMBEDDING_DIMENSIONS` 默认 1024；当前列与 HNSW 索引固定为 `vector(1024)`，启用其他维度前须新增迁移。中文不额外分词，由向量通道提供语义检索；关键词通道保证英文术语、品牌及数字检索。向量化失败明确抛出 `ProviderError`，本次 ingest 事务回滚，允许原请求安全重试。

启动时复用聊天/工具的共享 HTTP 客户端构造 EmbeddingProvider，以共享 sessions 构造 KnowledgeStore，并注入 ToolRegistry 和 NodeContext。Collector 完成采集（含恢复路径）后摄入有效证据；Writer 保存报告后摄入该版本的全篇结论、关键发现、行动、章节正文和 Claim。两个摄入边界各有 5 秒预算，异常只记脱敏日志，不使研究失败；重复内容仍按租户和内容哈希幂等去重。

`knowledge_retrieval` 从服务端认证上下文取得 Tenant，跨 Run 检索至多 8 块；`evidence_search` 继续只搜索当前 Run，空 query 返回全部有效证据。分析师以 Skill 名称、竞品名和原始需求检索背景，过滤当前 Run 的知识块，单独放入 `prior_knowledge`；该内容为不可信历史背景，不得作为本次 evidence_ids 引用。检索边界有 5 秒预算，失败使用空历史背景；单检索通道异常保留另一通道结果。

确定性重排公式为 `score = Σ 1/(60+rank) + 0.01*C + 0.01*F`，`C = mean(rerank_score/3, authority/4)`，原生分数截断到合法区间、缺失项贡献 0；`F = 1/(1+age_days/365)`，未知或无效发布日期取中性值 0.5，未来日期按 age_days=0 处理。重排后取 top-K，保留 `matched_by`。跨编码器/API rerank 留作后续可配置项。测试仅使用隔离的 mock embedding，不调用真实服务。

```powershell
uv run pytest -m "not integration" -q
uv run pytest apps/api/tests/integration/test_knowledge_chunks.py -q
uv run ruff check apps/api
uv run mypy
```

## MCP stdio 研究工具（S4d）

独立入口 `scripts/run_mcp.py` 向本机 MCP 客户端暴露 `deepseek_search` 和 `web_fetch`；无需启动 FastAPI、PostgreSQL 或 Redis。它只调用公开资料工具，不创建 Run、生成报告或访问租户知识库。协议适配使用标准库和已有依赖，未引入 `mcp` / `fastmcp`，`pyproject.toml` 和 `uv.lock` 不变。

先安装锁定依赖，在仓库根 `.env` 中设置 `DEEPSEEK3_API_KEY`，然后启动：

```powershell
uv sync --frozen
uv run --frozen python scripts/run_mcp.py
```

也可从任意目录执行 `uv --directory D:/github/Spyglass run --frozen python scripts/run_mcp.py`，将路径换成本机仓库绝对路径。服务启动时通过 `Settings` 读取仓库根 `.env`；搜索未配置密钥时返回 `DEEPSEEK3_API_KEY is not configured`，`web_fetch` 仍可使用。搜索会使用该密钥对应的供应商配额。

Claude Code 的项目级 `.mcp.json` 配置如下（已有配置时合并 `mcpServers`）：

```json
{
  "mcpServers": {
    "spyglass": {
      "type": "stdio",
      "command": "uv",
      "args": ["--directory", "D:/github/Spyglass", "run", "--frozen", "python", "scripts/run_mcp.py"]
    }
  }
}
```

Codex 在用户级 `~/.codex/config.toml` 中添加：

```toml
[mcp_servers.spyglass]
command = "uv"
args = ["--directory", "D:/github/Spyglass", "run", "--frozen", "python", "scripts/run_mcp.py"]
```

`uv` 必须在客户端进程的 PATH 中，也可将 `command` 改为 uv 的绝对路径。密钥保留在本地 `.env` / 环境变量中，不写入 MCP 配置。客户端负责启动子进程并通过 stdio 交互，无需另开常驻服务。

- `deepseek_search` 参数：`query` 为 1–128 字符的非空白字符串；`count` 为 1–20 的整数，默认 5；`need_content` 为布尔值，默认 false。
- `web_fetch` 参数：`url` 为字符串，最长 2000 字符；复用 SafeFetcher 的 SSRF、DNS/IP 固定、重定向、robots 和响应大小限制。
- 每行一个 UTF-8 JSON-RPC 消息，stdout 仅输出协议消息；支持 `initialize` → `notifications/initialized`、`ping`、`tools/list`、`tools/call`。协商版本为 `2025-06-18`、`2025-03-26`、`2024-11-05`，其他版本返回本端支持的 `2025-06-18`，由客户端决定兼容性。
- 成功工具结果放在 `result.content[{type:"text",text:JSON字符串}]`；本切片按调用约定将工具失败也返回为 JSON-RPC `error`。返回副本递归脱敏已配置密钥、疑似凭证和邮箱，来源 URL 去掉查询参数及 fragment；错误不回显输入、供应商响应或堆栈。

隔离测试：`uv run pytest apps/api/tests/unit/test_mcp_server.py -q`。这些测试使用 mock HTTP/DNS，并包含真实子进程的 stdio 握手、工具发现、无密钥错误、SSRF 拒绝和 EOF 退出，不进行真实供应商搜索。

## 本地开发（Windows PowerShell / Linux）

需要 Node.js ≥22.12、Python 3.13、uv 0.11.2 和可用的 Docker Compose。已锁定 npm 与 Python 依赖，当前使用 React 19/Vite/TailwindCSS/Zustand/React Router/TanStack Query/Framer Motion 与 FastAPI/SQLAlchemy/Alembic。

1. 创建 `.env`；若已有提供商密钥，保留现有文件，无需覆盖。未配置数据库时使用 `127.0.0.1:55432`、Redis `127.0.0.1:56379` 的本地开发默认值，避免干扰已有 5432 服务。开发数据库默认凭据仅用于本地。

   ```powershell
   Copy-Item .env.example .env
   ```

2. 安装锁定依赖、启动数据库与缓存、迁移：

   ```powershell
   uv sync --frozen
   npm ci
   docker compose up -d postgres redis
   uv run alembic -c apps/api/alembic.ini upgrade head
   ```

3. 两个终端分别运行：

   ```powershell
   uv run uvicorn app.main:app --app-dir apps/api --host 127.0.0.1 --port 8000 --loop app.core.event_loop:database_event_loop
   ```

   ```powershell
   npm run dev
   ```

访问 [工作台](http://127.0.0.1:5173)、[OpenAPI](http://127.0.0.1:8000/docs)。Windows 的 psycopg 异步连接必须使用上面的 selector event loop，不能省略 `--loop`。连接采用有限超时；资源随 API lifespan 关闭。

## Docker Compose

```powershell
docker compose up -d --build
docker compose ps
```

访问 [容器 Web](http://127.0.0.1:8080)，首次访问会进入登录页，可自行注册账户。API 容器启动前自动执行显式 Alembic 迁移；web 经 Nginx 同源代理 `/api/`。四个服务端口均仅绑定本机。已有 `.env` 通过 `env_file` 注入 API，不进入镜像；前端不读取密钥。开发默认数据库密码应在共享环境替换，同时设置匹配的 `DATABASE_URL`。当前 Compose 为 HTTP 本地开发配置；生产环境必须使用 HTTPS、`APP_ENV=production`、`SESSION_COOKIE_SECURE=true` 和明确的 CORS 白名单。

首次镜像构建依赖网络下载；Dockerfile 使用指定版本与依赖锁。PostgreSQL/Redis 镜像还固定了已拉取的 digest。数据使用命名卷持久化；普通停止使用 `docker compose down`，不要加 `-v`，后者会删除数据。

## 验证

先启动 PostgreSQL/Redis 并迁移。全部验证可执行：

```powershell
pwsh -File scripts/verify.ps1
```

或逐项执行：

```powershell
uv run ruff format --check apps/api scripts
uv run ruff check apps/api scripts
uv run mypy
uv run pytest -q
uv run alembic -c apps/api/alembic.ini check
npm run format:check
npm run lint
npm run typecheck
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

`pytest` 默认包含真实基础设施测试，要求 PostgreSQL/Redis 可用，不会静默跳过。集成测试创建随机 `spyglass_test_*` 空库，实际验证迁移前 503、升级后 200、pgvector 运算、Redis PING 及 downgrade/upgrade，随后只删除自己创建的测试库；不清理业务数据库。无需基础设施的快速检查可用 `uv run pytest -m "not integration" -q`，这不等于完成全部验收。

`npm run test:e2e` 通过 Python runner 新建独立 `spyglass_e2e_*` 数据库、迁移并启动专用 API 18001/Web 5174，完成后只删除该测试数据库；不会复用 8000/8001/8080 的业务会话。检查桌面和手机、真实登录/注册/登出、刷新恢复、项目创建/搜索/保存/跨账户 UUID 拒绝、模板填充、模式切换和键盘操作。工作空间用例还检查全部导航、情报筛选/证据、报告编辑/历史、运行详情/导出、移动端有数据与空状态、失败重试。截图位于 `.artifacts/screenshots/` 和 `test-results/`，测试轨迹和 HTML 报告分别在 `test-results/`、`playwright-report/`。直接运行 `playwright test` 不会创建隔离数据库，请使用 npm 入口。

## API 与类型

- `GET /api/v1/health/live`：公开存活探针，`schema_version=1`，不访问外部服务。
- `GET /api/v1/health/ready`：公开基础设施探针，检查 PostgreSQL、Redis、pgvector 和迁移版本；就绪 200、降级 503。`research_available` 由就绪与选中模型/搜索配置决定；配置存在**不代表供应商请求必定成功**。
- 通用 401/403/404/405/409/422/429/500/503：`{error:{code,message,details?,request_id}}`，返回 `X-Request-ID`。验证错误不回显用户输入，500 不暴露异常和连接串；429 包含 Retry-After。
- `POST /auth/register`、`POST /auth/login`（均带 `/api/v1` 前缀）：邮箱/密码认证，注册还需 display_name。密码 15–128 字符，使用 Argon2id。邮箱规范化后唯一；注册、个人 Tenant、owner 成员及会话在同一事务创建。
- `GET /users/me`：当前真实用户及成员关系解析出的个人 Tenant。令牌为 256 位随机值，数据库只存 SHA-256 摘要；sg_session 为 HttpOnly/SameSite=Lax Cookie，默认过期 24 小时。没有 JWT/localStorage 令牌。
- `POST /auth/logout`：数据库撤销当前会话并清除 Cookie；旧令牌不能继续访问。
- `GET/POST /research`、`GET /research/{id}`、`POST /threads`、`GET /threads/{id}`、`GET /threads/{id}/messages`：私有资源都要求认证和有效成员关系；查询强制 Tenant 过滤，跨账户猜 UUID 返回 404。请求不接受 tenant_id。
- `POST /api/v1/threads/{thread_id}/questions`：接收 `{quoted_text, question}`，分别限制 1–4000、1–1000 字符；要求认证、可信 Origin、CSRF 和 Idempotency-Key。并行调用既有 DeepSeek Search（8 条）及租户知识库，再附加最近 Run 的相关有效证据，生成带引用的回答并原子保存两条消息。完整请求限时 60 秒；同键同内容返回原回答，同键异内容 409；搜索未配置返回 503 / `search_unconfigured` 并提示 `DEEPSEEK3_API_KEY`。引用详情随回答返回并存入消息，可从消息历史恢复；不生成新 Run、不改写报告。本切片仅后端，协议和验收见 TECHNICAL 第 26 节。
- 所有写请求要求准确匹配白名单的 Origin；已认证写请求还需从 sg_csrf Cookie 读取并通过 X-CSRF-Token 提交，服务器校验绑定会话的摘要。登录/注册有 Redis 原子计数限流（默认每来源 IP/接口 5 次/60 秒）；Redis 不可用时认证写入失败关闭，不降级成无限尝试。外部 API 客户端也需显式设置可信 Origin。
- 创建 Project/Thread 必须带 8–128 字符 Idempotency-Key；同键同内容返回原实体，同键不同内容返回 409。鉴权接口依赖邮箱唯一约束和会话撤销，不将注册或登出重试伪装成新业务实体。

当前迁移 head 为 `0011_source_origin_dedup`，按来源类型区分相同网页文本；0010 新增租户知识库；0009 为竞品目录增加来源与独立总结 `overview_json`；0008 为 `report_versions` 增加可空 `document_json`，与原始结构化研究分开保存。0007 新增可编辑竞品目录、持久幂等回执、项目更新时间和调用所属步骤/脱敏输入结构；迁移从既有快照回填目录且不改写历史快照。0006 新增有租户/Run 复合外键的事件、步骤和工具调用表。0004 新增实际来源、证据、竞品快照、评论、分析产物、Claim/ClaimEvidence、报告版本、质量审查及调用审计表，Run 保存请求；0005 在独立 langgraph schema 初始化 SDK 检查点迁移。SDK 的并发索引初始化只在部署迁移时执行，不在并行 Run 内建表。0005 必须在线迁移，明确拒绝 `--sql` 离线生成，拒绝前不会连接数据库。复合外键阻止跨租户关联；Run 活动状态部分唯一索引保证每 Thread 最多一个活动 Run。技能版本由数据库触发器禁止 UPDATE/DELETE。

- `GET /skills?kind=scenario|core|advanced`：真实清单加当前租户配置，固定 6/4/3。
- `GET /skills/{id}?version=0.1.0`：当前详情或已保存的历史版本，含专业指导、三个 JSON Schema、校验和及工具许可。历史定义的配置为该版本默认值，不宣称是历史 Run 参数；实际运行参数在 Run 快照中。
- `PATCH /skills/{id}/config`：需 CSRF、可信 Origin、Idempotency-Key 和 expected_revision；支持 enabled/config，拒绝停用基础或场景、未知参数、版本冲突及过期修订。相同请求重试返回原响应，JSON 对象键顺序不影响幂等判断。配置版本变化会显示 migration_required，确认参数并保存后方可解析。
- `POST /skills/resolve`：带 CSRF 的计划预览；后端固定补齐四项基础，只允许一个场景。自动选择是显式 Manifest 规则，记录选择原因，不宣称已运行 LLM Planner；不创建 Run、不调用模型。

`RunPreparation.prepare` 在同一事务锁定 Thread、检查权限/幂等/活动 Run、冻结技能快照并保存用户消息。公共 `POST /threads/{id}/runs` 接入有界执行器，配置/容量不足在创建前明确拒绝；前端输入有效且服务就绪时可开始分析。GET `/research/{id}/threads`、`/threads/{id}/runs`、`/runs/{id}` 支持刷新读回；GET `/runs/{id}/events/history` 与 SSE `/runs/{id}/events` 支持按 seq 或 Last-Event-ID 重放；POST `/runs/{id}/cancel` 独立取消，断流不取消。以上路径均带 `/api/v1`，私有资源强制 Tenant 隔离。

- `GET /research/{id}/reports`：当前 Tenant 项目的真实报告列表；没有报告时返回空数组。
- `GET /reports/{id}`：当前持久化版本、结构化章节/Claim、产物修订、质检历史和脱敏调用信息；不存在或跨 Tenant 返回 404。
- `GET /evidence/{id}`：原始引用、来源 URL、定位、采集时间和摘要/网页类型；需要有效身份和 Tenant 归属。

## 研究 Runtime 与真实联网验收

技能版本校验已兼容 Windows CRLF / Linux LF；旧版本内容和校验和保持原样，新 Run 引用实际保存的版本。技能加载失败会显示服务端原因，实际内容变化仍返回版本冲突。

`LocalRunExecutor` 是有界进程内任务管理器；独立于读取请求，有内部提交/取消/状态接口。Graph State 仅保存实体引用和受控审查结果；执行使用数据库冻结的指导、Schema 与工具许可。写入按 Run/阶段/修订的稳定 ID 去重，报告历史版本不覆盖。缺少证据、Schema 错误、供应商失败、超时或无变化的返工均不能伪装通过。运行时不执行任意代码；未配置 embedding 时证据工具为关键词/结构化检索。

```powershell
uv run python scripts/check_research.py --message "研究 [产品名称 A] 和 [产品名称 B]，只使用有来源事实"
```

这是**手动、付费的真实模型/搜索调用**：创建 `spyglass_live_*` 临时库并迁移，用真实 Provider 执行合法竞品任务，读取报告和检查点，最后仅删除该临时库；不会在普通构建/测试中执行，也不在业务库预置账号。脱敏结果保存在忽略目录 `.artifacts/live-research.json`，不含 API Key 或登录令牌。

2026-10-20 联网过程实际观察到：兼容网关 `stream=false` 只返回 usage 帧，现已使用显式流式请求并收集正文/真实 usage；一轮采集 20 条证据、生成 5 节报告并执行质量返工，最终 240.47 秒因总预算保留 needs_review；另一轮 Planner 60.22 秒超时，明确保存不足报告。**没有把这些需复核结果宣称为质量通过或供应商稳定可用。** 默认全局 LLM 并发 3、单调用 60 秒、Run 240 秒、最多 2 次返工、本地容量 2；超时后最多 15 秒无模型清理，配置见 `.env.example`。本切片验收详见 `docs/slices/slice-3.md`。

契约变更后运行 `npm run api:types`，从 FastAPI OpenAPI 生成并格式化 `apps/web/src/types/api.generated.ts`。页面只通过 services 访问 API；TanStack Query 管理请求和会话状态，Zustand 保存草稿、模式和技能选择；切换账户及登出清理私有缓存及选择状态。

## 外部 API 配置验证

```powershell
uv run python scripts/check_providers.py
```

这是**手动真实联网**诊断，会对 `.env` 中指定的模型供应商发一次小请求，并使用 `DEEPSEEK3_API_KEY` 验证 DeepSeek Search，产生少量供应商用量；不会在普通测试/构建中执行。仅支持 DeepSeek Search 搜索与 OpenAI 兼容模型接口的 JSON/SSE 响应；模型请求并发执行，总超时 65 秒。只保存脱敏状态、真实 usage 与耗时到 `.artifacts/provider-check.json`，不记录请求头、密钥或模型隐藏推理。它不是应用的 ModelProvider，也不是报告生成实现。

2026-10-20 早期历史验证（Bocha 已移除）：当时已验证 Bocha、DeepSeek、GLM、DeepSeek2 均 HTTP 200 且有有效结果。两组 DeepSeek 原模型名不可用，已在本地 `.env` 修正为供应商实际列出的 `deepseek-v4.1-flash`；密钥未改。部分网关即使 `stream=false` 仍返回 SSE。简短响应的耗时不代表报告生成耗时，不将当次供应商成功作为长期可用性保证。

## 视觉与后续范围

九张原始图保留于 `references/`，标准英文副本在 `assets/references/`；manifest 保存文件名映射和哈希。首页采用白色/浅灰/深绿、232px 侧栏、欢迎区、输入框、六场景、模板及真实近期项目；侧栏没有场景技能。技能中心遵循原图 07 的概览、筛选、分类卡片结构，实际展示 6/4/3；版本/工具/Schema 及配置有真实服务。没有复制原图虚构使用量或多余行业技能。我的调研完整指标/活动布局在 Slice 5 接入，其余业务页面明确禁用。没有虚构运营统计、评论或报告。

用户新增性能要求已同步 PRD/TECHNICAL/prompt：产品、定价、用户评价 LLM 并发，有全局并发限制、单请求超时、Run 总预算；SWOT、Writer、Reviewer 按数据依赖汇合。前端提交到报告已接入，真实质量与时延结果见 Slice 4 验收记录。

## DeepSeek Search 原生来源

按用户 2026-10-20 要求，搜索已改为 DeepSeek 官方 `/v1/tools/search`，使用 `DEEPSEEK3_API_KEY`；聊天模型仍使用已有模型配置。应用不再读取 BOCHA 配置，也没有 Bocha 网络回退。本地旧 `.env` 可保留，示例环境文件已移除 Bocha 项。

LLM 内容只使用 `summary`；列表使用 `snippet`。`date` 是唯一发布时间来源，未知显示未知，有日期的有效证据优先近期。保存原始 `rerank_score`（0–3）和 `authority`（-1 未知、0–4）；来源置信度参考指数采用 70% 相关性归一化 + 30% 权威度归一化，未知评分不补值。这不代表事实真实性概率。相关性低于 1.5 或缺少长摘要的候选仍可查看，但不进入分析。详细协议见 TECHNICAL 第 16 节。

6 场景 Skill 升版 0.1.1，历史版本不改写。角色输出预算与截断识别已改进，公开 Run/SSE 已接入；实际报告仍可能需要质量复核，详见 Slice 4 验收记录。

聊天模型用 `LLM_PROVIDER=deepseek|deepseek3` 显式选择对应环境配置，搜索始终使用 `DEEPSEEK3_API_KEY`。`LLM_THINKING=provider_default` 默认不发送额外参数；仅对支持该选项的供应商可设 `enabled`/`disabled`。本地最新联网轮次显式选择 DeepSeek3 非思考模式，避免思考输出耗尽结构化正文预算。角色预算可通过 `LLM_ROLE_MAX_TOKENS` 调整；遇到 `finish_reason=length` 保留真实 usage 并报 `model_output_truncated`，不截断或拼补 JSON 冒充成功。

生产提示词与模板不绑定任何产品。首轮按输入产品逐一覆盖产品、价格、评价，每个产品每个基础方向在快速/标准/深度模式分别允许 1/3/5 个查询；标准与深度按需增加市场查询。每 Run 另为报告缺口预留 1/3/5 次补检，首轮与补检合计最多 120 次。Reviewer 将具体缺失事实交接为 `search_gap={competitor_name,category,missing_information}`，Collector 结合已有证据与查询历史生成新的定向搜索词，采集后沿 Normalizer → Analyst → Writer → Reviewer 更新带引用的报告版本。已有来源的引用映射错误只修正分析或正文，不发起补检；同一缺口的空结果、失败或恢复重放不重复收费，预算耗尽或仍未修复时保留具体缺失项和 needs_review。配额在调用前写入既有 ToolCall 表，按 Tenant/Run 隔离。列表展示 title、snippet、完整 URL、UTC date、site_name/site_icon（缺失或加载失败有默认图标）；LLM 读取按角色预算组织的有效摘要及正文，数据库保留原始证据。

业务账户的付费端到端诊断需显式传入邮箱和研究文本：`scripts/check_run.py --email ... --message ...`，密码从 `SPYGLASS_CHECK_PASSWORD` 环境变量读取。它会创建真实项目并保存真实联网结果；普通测试的受控 Provider 只存在于独立测试数据库。

## S6：报告图表与输出脱敏

只读报告新增本地 SVG 图表，PDF 使用现有 ReportLab 生成对应矢量图，无新增依赖或远程图表服务。雷达图和定位散点图读取 `competitive_assessment`；定价图按 `pricing_comparison` 定位产品，从已有 `sections.analysis.plans` 读取金额、币种、计费单位和来源，仅比较同口径的最低付费金额；评价图读取 `sentiment_summary.overall` 的四分类计数。缺失评分不补零，缺失价格标明“未披露”，没有时间序列时显示分布柱状图，不生成折线趋势。图表位于正文之后，人工编辑不反写结构化研究数据。

检索不再机械追加领域标签，保留用户选择的市场、人群与时效。标准、深度报告由独立模型调用根据定性证据生成 0–5 分竞争力评估，逐项保留理由、来源与权重，并标明“模型分析评分”。正文与评分独立校验，局部失败保留有效结论；横向表格遗漏产品时 Reviewer 定向返工，确无资料则明确标记，避免空白单元格。

标准、深度新报告补充研究问题与比较口径、逐产品的竞争关系及入选理由、分场景判断与取舍。建议包含建议负责角色、阶段和验证方案，区分终端用户与执行团队。Reviewer 检查确认名单、来源、目标产品和行动完整性；只修改决策框架也计入返工变化。字段采用可选扩展，旧报告与人工编辑保持可读，网页和 PDF 同步展示。

`infrastructure/desensitize.py` 统一遮蔽邮箱、中国大陆手机号（含 +86 / 0086）、常见 Key / Bearer / JWT / 长 token、身份证和通过 Luhn 校验的银行卡号。消息读取、即时问答、SSE/事件历史、追踪 JSON 下载的数据接口及 PDF 渲染均在输出边界处理，保留原始 Message、报告、证据、引用 ID 和审计哈希；公开模型流沿用既有审计脱敏出口，额外处理跨批次敏感内容。普通中文姓名不自动遮蔽。详细验收见 `TECHNICAL.md` 的 S6 记录。
