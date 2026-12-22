# Spyglass Benchmark 执行记录

日期：2026-11-30。评测入口、冻结样本和评分器已实现；本轮完成受控契约验证及用户授权的少量真实模型/搜索冒烟，尚未执行全量真实报告质量评测。

## 1. 已落地的评测范围

| 模块          | 冻结 case 数 | 本轮执行与结果                                                                              |
| ------------- | -----------: | ------------------------------------------------------------------------------------------- |
| 意图与范围    |          200 | 真实模型 3 条，包含产品研究、领域研究和问候；intent 3/3，Macro-F1 1.0，研究范围 2/2         |
| Skill 路由    |          100 | 真实生产 Resolver 执行 100 条；完全匹配 100/100                                             |
| 搜索质量      |          100 | 真实搜索 1 条，返回 5 个结果；主题相关 5/5，非空且唯一来源 5/5                              |
| 事实与引用    |          300 | 受控抽取器验证 300 条冻结事实；真实模型额外抽取 1 条，通过事实、覆盖和引用检查              |
| 报告质量      |           50 | 受控图执行 3 个 case，保存报告/证据/版本；语义 Rubric 与 Task Success Rate 保留待标注       |
| Reviewer 消融 |        30 对 | 实际执行 3 对受控独立 Run；关闭返工时各有 1 个费用缺口，开启后修复 3/3，无新增 fixture 错误 |
| 并行消融      |        30 对 | 实际执行 3 对受控 Run，保存各侧 P50/P95；引用来源不完全相同，同产物提速收益未计算           |
| 断点恢复      |           30 | 五节点 × 三故障 × 两次全部执行；恢复 30/30，模型及外部搜索重复率均为 0                      |

840 是冻结输入 case 数，不是本轮真实任务执行量。完整执行两个配对模块时，预期总计 900 条 observation。模板展开请求、合成事实和受控 Alpha fixture 均在输入及执行记录中保留来源类型。

## 2. 真实模型与搜索冒烟

使用当前 `.env` 配置的 `deepseek-flash`，实际调用生产 `ResearchIntakeService`、`ChatProvider`、`ToolRegistry` 和 Redis 共享搜索准入。

| case       | 场景                     |   实测耗时 | Provider 返回的 Token |
| ---------- | ------------------------ | ---------: | --------------------: |
| intent-001 | Notion 产品研究          | 2,278.05ms |                 2,129 |
| intent-002 | AI 代码编辑器领域研究    | 1,653.73ms |                 2,141 |
| intent-151 | 问候                     | 1,920.34ms |                 2,163 |
| claims-001 | 冻结来源的事实与引用抽取 |   864.25ms |                   792 |
| search-001 | Notion 定价信息搜索      | 6,091.81ms |                未提供 |

共 4 次模型调用与 1 次搜索；模型返回的 Token 合计 **7,225**。这是模型调用 usage，不包含搜索供应商未返回的用量，也不等于账单费用。

搜索的五份保存文本均包含 Notion 套餐、价格或计费信息，由本轮执行助手逐条检查并保存 `assistant_semantic_review_v1` 标注，Precision@5 = 1.0。该指标只评主题相关性，没有把价格正确性或官网身份算作已经通过。五条均为第三方页面，说明该条查询虽然含 official，仍未命中官网；不能据此声称官方来源覆盖充分。

事实抽取的来源是冻结的合成 JSON，不是真实 Notion 价格。完整观察及标注的哈希保存在 [真实冒烟摘要](results/2026-11-30/live-smoke-01.json) 与 [搜索标注](results/2026-11-30/search-relevance-annotations.jsonl)。

## 3. Reviewer 返工消融验证了什么

对三个 case 分别创建两个独立 Run：一侧将 `research_max_repairs` 设为 0，另一侧沿用当前配置的 2。两侧都保留原有结构/引用校验。受控来源在首轮刻意缺少 `enterprise implementation fee`。

以 reviewer-001 为例：

| 检查点                     | 关闭返工     | 开启返工                                              |
| -------------------------- | ------------ | ----------------------------------------------------- |
| 最终运行状态               | needs_review | completed                                             |
| 缺口新查询                 | 0            | 1                                                     |
| 实际查询                   | 无           | Alpha enterprise implementation fee official one-time |
| 有效证据条数               | 9            | 10                                                    |
| 保存报告版本               | 2            | 3                                                     |
| 定价章节有新费用及有效引用 | 否           | 是                                                    |

新证据明确提供一次性 USD 250 实施费用；检查器要求这条事实进入 **pricing_analysis 的 narrative**，并引用真正包含该事实的证据。只在其他章节或来源列表出现相同文字不会通过。

三对 fixture 错误修复率 **100%**，新增错误 0。这验证了“缺口 → 新查询 → 实检 → 证据入库 → 对应章节更新”的工程闭环。真实报告六维语义质量差值仍为 `null`，不把 fixture 成功率改称真实业务报告质量提升。

## 4. 并行耗时与结果可比性

同一生产图分别以模型调用并发 1 和 3 运行，三组配对交替顺序。下面统计所有完成的配对：

| 模型调用并发 |        P50 |        P95 |       均值 |
| ------------ | ---------: | ---------: | ---------: |
| 1            | 1,713.37ms | 1,848.74ms | 1,755.53ms |
| 3            | 1,706.64ms | 1,890.81ms | 1,730.16ms |

三个配对在规范化 UUID 后仍有不同的来源引用，严格同产物配对数为 **0**。因此 `latency_reduction` 为 `null`，不据此报告性能提升；受控模型的短延迟也不足以代表真实模型场景的并行收益。原始耗时仍保留，便于之后扩大实验和排查引用选择差异。

受控模型没有实际 usage，Token 对比为 `null`。这里没有编造“节省 30% Token”或将未知 Token 置为 0。

## 5. 故障注入与恢复

故障节点：product_capability、pricing_analysis、market_landscape、writer、reviewer。故障类型：RuntimeError、TimeoutError、CancelledError；每种组合执行两次。

- **恢复成功：30/30。** 记录实际检查点并调用原有恢复服务，没有重新创建业务 Run 冒充续跑。
- **重复模型调用率：0%。** 已成功模型调用没有被重复执行。
- **重复外部搜索率：0%。** 没有重放已完成的搜索请求。
- **全部调用的重复率：54/1,014 = 5.33%。** 其中 `evidence_search` 本地重读 36 次、`knowledge_retrieval` 本地重读 18 次，web_fetch 和 deepseek_search 重复数均为 0。

这一区分比笼统声称“恢复无重复调用”更准确：节点重建上下文会重读本地证据，重复读取与重复付费调用分开统计。受控知识检索返回 fixture 数据，不代表线上向量召回能力已经被本轮验证。

## 6. 验证命令与产物

实际执行：

```powershell
uv run --frozen ruff format --check apps/api scripts evaluation
uv run --frozen ruff check apps/api scripts evaluation
uv run --frozen mypy
uv run --frozen pytest evaluation/tests apps/api/tests/unit/test_skill_registry.py apps/api/tests/unit/test_research_brief.py -q
uv run --frozen python scripts/benchmark_research.py validate
```

专项与相关回归测试 **49 passed**，其中新增评测测试 21 条，包含真实 PostgreSQL 的返工消融及三类故障恢复；mypy 检查现有 116 个应用源码文件。评测目录同时接入默认 pytest 收集和 `scripts/verify.ps1` 的 lint 范围。临时数据库执行现有 Alembic 全部迁移，结束后删除，没有将 fixture 写入业务数据库。

已保存的摘要：

- [100 条路由与 300 条受控事实，以及首轮 30 个恢复任务](results/2026-11-30/contracts-final-01.json)
- [进一步拆分模型、外部搜索与本地重读的 30 个恢复任务](results/2026-11-30/recovery-final-02.json)
- [3 对 Reviewer、3 对并行及 3 个报告 case](results/2026-11-30/controlled-final-01.json)
- [少量真实模型与搜索结果](results/2026-11-30/live-smoke-01.json)

摘要保存数据集 manifest、源码/Skill 配置、评分器和原始产物哈希。完整 case、observation、报告、证据与查询在相应 `.artifacts/research-benchmark/<目录>/` 中，摘要的 `artifacts.directory` 可定位；这些本地原始文件不提交到版本库。

下一阶段是执行完整真实样本、完成独立语义标注与复核，尤其是 50 个报告和 30 组真实 Reviewer 消融。目前不能从少量冒烟推断全量任务成功率，也没有把先前 RRF 排序模拟数据写成本轮 RAG 实测成绩。
