# Redis 运行期接入前后性能对比

实测结论：本次接入主要改善 SSE 的数据库查询开销和事件可见延迟；单实例搜索批次耗时增加约 4.8%，换来跨实例共享配额。不能把这次变更概括为“所有执行都更快”。

测量完成时间：2026-11-29 11:07:56，Asia/Shanghai。

## 对比对象与方法

- “接入前”指搜索准入与 SSE 尚未使用 Redis 的实现，原项目的认证限流已经使用 Redis。
- 旧实现直接从 Git 提交 `59a0539fefa44d3318b7dd055fc9869b28818ec4` 加载 `ToolRegistry`、`EventStore` 和 `stream_run_events` 三个模块；新实现读取当前工作区。没有覆盖工作区，也没有整套部署历史版本。
- PostgreSQL 16.15、Redis 7.4.2、Python 3.13.9；Python 运行于 Windows 11，主机 28 个逻辑 CPU。
- 使用真实 PostgreSQL 和 Redis、随机命名的隔离测试数据库与 Redis 命名空间；退出时清理。SQL 数量由 SQLAlchemy 驱动执行事件计数，包含认证、事件历史、Run 状态及报告关联查询。
- 共 3 轮，执行顺序为前→后、后→前、前→后。表中数字为三轮均值；P95 为每轮各自 P95 的均值，不是合并样本后的 P95。
- 外部搜索通过 `httpx.MockTransport` 返回受控响应，成功响应固定耗时 800ms；没有调用模型或付费搜索。
- SSE 延迟从真实数据库 `after_commit` 到应用 SSE 生成器产出事件帧计时，不包含 HTTP 代理、浏览器网络与 React 渲染耗时。Python CPU 时间不包含 PostgreSQL、Redis 服务端 CPU。

## 1. 空闲 SSE 的数据库开销

负载：10 条同时保持的 SSE 订阅，连接与初始历史预热后，每轮观察 8 秒；期间不写新事件。

| 指标 | 接入前 | 接入后 | 变化 |
| --- | ---: | ---: | ---: |
| SELECT 总次数 / 8 秒 | 1,197.3 | 120.0 | 减少 90.0% |
| SELECT / 秒 | 149.6 | 15.0 | 减少约 90.0% |
| 事件历史 SELECT 次数 / 8 秒 | 239.3 | 10.0 | 减少 95.8% |
| Python 进程 CPU 时间 / 8 秒 | 1,895.8ms | 250.0ms | 减少 86.8% |

这里统计了认证查询，所以总 SQL 不会减少到零。接入前每个循环都检查认证、读取事件、读取 Run 状态及报告关联，再等待 250ms；接入后空闲时约每秒检查认证，事件和状态每 5 秒校验一次，其余时间等待 Redis 唤醒。

8 秒窗口内的历史补读只有一个周期。这里的百分比是本次固定采样窗口的结果，不代表所有事件频率、订阅数量和观察时长都保持同一比例。

## 2. 事件提交到 SSE 可见的延迟

负载：1 条 SSE 订阅，每轮依次写入并等待收到 30 条事件；两版各测 90 条事件。写入间隔使用相同随机种子生成。

| 指标 | 接入前 | 接入后 | 变化 |
| --- | ---: | ---: | ---: |
| 提交→SSE 平均延迟 | 142.89ms | 9.01ms | 缩短 93.7% |
| 提交→SSE P95（三轮均值） | 252.47ms | 12.30ms | 缩短 95.1% |
| 单条事件完整写入平均耗时 | 8.56ms | 9.76ms | 增加 1.20ms，约 14.0% |

旧版需要等待下一次轮询；新版事务提交后发布 Redis 通知，SSE 被唤醒后立即按序号读取持久化事件。写入路径增加了 Redis 发布，因此完整写入耗时略增；读取方的轮询等待显著缩短。

## 3. 搜索准入的收益与代价

### 单实例、同样全部成功的负载

每轮一个 ToolRegistry，同时提交 12 个请求，每个模拟上游响应耗时 800ms，两版均完成 12 次 HTTP 200。

| 指标 | 接入前 | 接入后 | 变化 |
| --- | ---: | ---: | ---: |
| 12 请求批次总耗时 | 3.672 秒 | 3.849 秒 | 增加 177ms，约 4.8% |

本次 Redis 接入没有缩短单实例搜索完成时间。新路径增加准入 EVAL、结束 ZREM；满并发时每 100ms 重新申请额度，也会增加排队等待。原来单实例的内存 Semaphore 可以在请求释放后直接唤醒等待者。

### 双实例、模拟共享上游配额

每轮两个独立 ToolRegistry 同时提交共 24 个请求；模拟上游限制最多 3 个成功在途请求、滚动 1 秒最多 5 次请求启动，超限返回 HTTP 429，失败请求不自动重试。请求启动统计包含被拒绝的尝试。

| 指标 | 接入前，每轮 | 接入后，每轮 |
| --- | ---: | ---: |
| HTTP 200 | 3 / 24 | 24 / 24 |
| HTTP 429 | 21 / 24 | 0 / 24 |
| 批次总耗时，三轮均值 | 2.392 秒 | 7.329 秒 |
| 滚动 1 秒请求启动峰值，三轮最大值 | 10 | 4 |

新版耗时包含 24 次完整搜索，旧版大量请求失败后提前返回，因此必须结合成功数解释耗时。这里的 HTTP 200 表示工具请求完成，不表示检索到了有效证据。该场景使用受控配额模拟，不能将这里的拒绝率当作真实 DeepSeek 供应商统计。

双实例是同一 Python 进程内的两个独立 Registry，不是两个 OS 进程；测试验证了共享准入的行为，未测量跨机器部署开销。

## 三轮原始指标

| 轮次 | 版本 | 空闲 SELECT | 历史 SELECT | 提交→SSE 均值 | 提交→SSE P95 | 单实例搜索批次 | 双实例 HTTP 200 / 429 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 前 | 1,220 | 244 | 144.92ms | 250.51ms | 3.679s | 3 / 21 |
| 1 | 后 | 120 | 10 | 9.03ms | 11.59ms | 3.845s | 24 / 0 |
| 2 | 前 | 1,230 | 246 | 146.50ms | 255.58ms | 3.660s | 3 / 21 |
| 2 | 后 | 120 | 10 | 9.40ms | 12.77ms | 3.868s | 24 / 0 |
| 3 | 前 | 1,142 | 228 | 137.24ms | 251.31ms | 3.677s | 3 / 21 |
| 3 | 后 | 120 | 10 | 8.59ms | 12.54ms | 3.834s | 24 / 0 |

## 具体如何修改

### 搜索从进程内额度改为 Redis 共享准入

1. [main.py](apps/api/app/main.py) 在创建共享 ToolRegistry 时注入 `RedisSearchAdmission`。
2. [registry.py](apps/api/app/agent/tools/registry.py) 将搜索 HTTP 调用包在 `search_slot()` 内；API 走 Redis，独立 MCP 工具保留原来的本地限流入口。初始检索、Reviewer 补检索、即时问答及竞品资料补全复用这个入口。
3. [search_admission.py](apps/api/app/infrastructure/search_admission.py) 按部署命名空间和搜索密钥 SHA-256 指纹生成键；Lua 使用 Redis `TIME` 原子检查最多 3 个在途租约、至少 210ms 的准入间隔。
4. 请求结束、异常和取消时只删除自己的租约；31 秒租约覆盖 30 秒排队与请求硬超时。Redis 不可用时返回 `search_admission_unavailable`，不绕过额度发起外部搜索。

### 事件从固定轮询改为提交后通知

1. [event_store.py](apps/api/app/infrastructure/event_store.py) 在写事件后，将当前事务每个 Tenant/Run 的最新序号记入 Session。
2. [run_notifications.py](apps/api/app/infrastructure/run_notifications.py) 与 [resources.py](apps/api/app/infrastructure/resources.py) 接入 `NotifyingAsyncSession`：先提交 PostgreSQL，再有界发布 Redis 通知；回滚清理待通知项。频道按 Tenant/Run 隔离，只发布序号。
3. [run_events.py](apps/api/app/application/run_events.py) 先订阅再读历史，通知到达后读取新事件；保留每 5 秒补读和约每秒认证检查，支持漏通知、断线补读及终态尾页排空。
4. 前端 [useRunEvents.ts](apps/web/src/features/runs/useRunEvents.ts) 沿用原有 `report.updated` 处理，令报告查询失效并读取新版本；无需修改 SSE 协议。报告、证据和 LangGraph 检查点继续保存于 PostgreSQL。

业务链路为：Reviewer 缺口 → 新查询 → Redis 搜索准入 → 外部检索 → PostgreSQL 新证据/报告版本 → 提交后的 Redis 通知 → SSE 增量事件 → 前端读取新版报告。

## 复现方式

在仓库根目录运行，现有 PostgreSQL/Redis 需要可用，数据库用户需要创建临时数据库的权限：

```powershell
uv run --frozen python scripts/benchmark_redis_execution.py --repeats 3 --clients 10 --idle-seconds 8 --events 30
```

- [基准脚本](scripts/benchmark_redis_execution.py)
- [本次逐轮 JSON 指标、配置与源码指纹](.artifacts/redis-benchmark/latest.json)
- 降幅公式：`(接入前 - 接入后) / 接入前 × 100%`；增幅公式：`(接入后 - 接入前) / 接入前 × 100%`。
- 本次已执行一轮小样本冒烟和完整三轮基准，脚本 Ruff lint/format 及 `git diff --check` 通过。本次只新增基准脚本与说明文档，未调整业务运行时来改变测量结果。

本次没有测量完整报告的模型生成与真实供应商端到端耗时。若目标是进一步缩短搜索排队，下一项可测的改进是替换满并发时固定 100ms 重新申请额度的方式。
