# Spyglass 调研系统 Benchmark

覆盖研究范围解析、Skill 路由、联网搜索、事实引用、报告质量、Reviewer 消融、并行优化和断点恢复。评测调用现有 Intake、Resolver、ToolRegistry、ResearchRunner 与恢复服务，不修改业务工作流，不增加运行时依赖。

| Module   | Full target | Scoring                                                          |
| -------- | ----------: | ---------------------------------------------------------------- |
| intent   |         200 | Intent Accuracy, Macro-F1, scope accuracy                        |
| skills   |         100 | exact selected Skill-set accuracy                                |
| search   |         100 | Precision@5, usable unique sources / 5                           |
| claims   |         300 | frozen-fact accuracy, evidence coverage, citation correctness    |
| reports  |          50 | task success, six-dimension rubric                               |
| reviewer |    30 pairs | repair-disabled/enabled quality delta, fixed errors, regressions |
| parallel |    30 pairs | measured sequential/parallel P50/P95, known token usage          |
| recovery |          30 | injected failure recovery, repeated successful calls             |

完整数据集共 **840 个 case**；两个配对模块各需两次运行，全部执行产生 **900 条 observation**。样本规模是计划，不等于已经完成的真实评测规模。

## 一、快速运行

在仓库根目录、现有 Python 开发环境中执行。运行器需要本地 PostgreSQL/pgvector、Redis，可先使用项目现有 Docker Compose 启动服务。

```powershell
# 验证已冻结的数据集、条数、SHA256 及分组切分
uv run --frozen python scripts/benchmark_research.py validate

# 每个模块一条；只用受控 Provider，不请求外部模型和搜索
uv run --frozen python scripts/benchmark_research.py run --mode controlled --limit 1 --output .artifacts/research-benchmark/my-controlled

# 少量真实模型和搜索，每个选中模块一条；读取 .env 的现有配置
uv run --frozen python scripts/benchmark_research.py run --mode live --modules intent search claims --limit 1 --output .artifacts/research-benchmark/my-live

# 只跑指定 case，覆盖研究请求、领域请求与问候
uv run --frozen python scripts/benchmark_research.py run --mode live --modules intent --case-id intent-001 --case-id intent-002 --case-id intent-151 --limit 0 --output .artifacts/research-benchmark/my-intent

# 完整的确定性路由/事实微基准；以及 30 个受控故障注入任务
uv run --frozen python scripts/benchmark_research.py run --mode controlled --modules skills claims recovery --limit 0 --output .artifacts/research-benchmark/my-contracts

# 真实报告任务，先逐条观察成本，再扩大；--limit 0 才执行完整模块
uv run --frozen python scripts/benchmark_research.py run --mode live --modules reports reviewer parallel --limit 1 --output .artifacts/research-benchmark/my-reports

# 单元测试与真实隔离数据库契约测试，不调用付费 Provider
uv run --frozen python -m pytest evaluation/tests -q
```

输出目录不能复用，以免覆盖已有结果。`--limit` 按模块限制 case 数，配对模块一条 case 会运行两次。`--split dev|test|all` 选择切分，默认 all；开发调参使用 dev，定版后再看 test。

## 二、样本与执行模式

`data/research-v1/` 保存八份 JSONL 和 manifest。`freeze` 只用于创建新目录的数据集，拒绝覆盖已冻结版本。每条 observation 绑定 case 的完整哈希；评分时也核对冻结数据集，避免更改标签后仍沿用原结果。

- **intent：** 75 条产品请求、75 条领域请求、50 条问候/能力询问，由明确模板展开；不是 200 条独立真实用户日志。按目标产品、领域或问候家族切分。
- **skills：** 六场景、三模式、手动/自动与增强项配置的 100 个固定组合。gold 使用独立冻结的选择政策，实际预测来自生产 `resolve()`。
- **search：** 20 个真实产品 × 定价、功能、评价、市场、变化五方向。查询不附加统一领域后缀；语义相关性需要按检索时保存的实际内容标注。
- **claims：** 100 个明确命名为 CONTROLLED 的虚构产品，每个三种属性，含年付和其他产品干扰项。300 条冻结事实用于验证抽取和引用，不代表 300 条真实业务事实审核。
- **reports：** 十组真实产品对 × 五种研究重点。live 模式执行对应真实需求；报告结论不预填 gold，另行标注质量。
- **reviewer / parallel：** 各 30 个配对任务，继承真实产品研究需求。受控模式统一使用 Alpha fixture 验证流程；不能把重复 fixture 计作 30 种真实产品效果。
- **recovery：** 五个节点 × RuntimeError、TimeoutError、取消三类故障 × 两次，共 30 条。受控故障在 Provider 入口首次注入，使用真实 PostgreSQL checkpoint 和 `RunService.resume()` 恢复。

`controlled` 使用测试目录已有的 `ControlledModel/Tools` 与 `FeeModel/Tools`，只验证结构化交接、检索返工、持久化、评分和恢复契约。真实模型对冻结事实的抽取使用 `live`，同样明确保留合成来源属性。

所有需要持久化的运行都创建随机命名的隔离数据库并执行现有 Alembic 迁移，结束后删除该库；不启动应用 lifespan，避免竞品自动补全等后台任务额外收费。live 搜索沿用部署配置的 Redis namespace 和搜索账号指纹，通过原有共享准入，不绕过全局限流。

## 三、指标定义

| 指标                   | 口径                                                                                                     |
| ---------------------- | -------------------------------------------------------------------------------------------------------- |
| Intent Accuracy        | 正确 intent / 选中请求数；失败和缺失预测算错误                                                           |
| Macro-F1               | 固定 greeting、research 两类的 F1 均值；小样本只有一类时，另一类按 0 计                                  |
| Scope Accuracy         | 在研究请求中，scope_type 正确且包含指定目标产品；不固定模型扩展出的全部竞品                              |
| Skill Routing Accuracy | 场景、五个必选核心及可选增强项的集合完全一致                                                             |
| Precision@5            | 前五个位置中语义相关结果数 / 5；不足五条不缩小分母。未标注请求单独显示 pending                           |
| 有效来源率@5           | HTTP(S) 合法地址、包含非空内容且 URL 不重复的结果数 / 5；不等于网页事实真实率或已完成 HTTP 全文抓取      |
| 事实准确率             | 冻结的产品、属性、数值三元组全部正确 / case 数                                                           |
| 证据覆盖率             | 输出了引用的事实数 / case 数；单独保留引用正确率，防止把“有引用”等同“有依据”                             |
| 引用正确率             | 正确来源、原文逐字可定位且 quote 能完整支持正确事实的引用数 / 输出引用数；本数据集 quote 是完整事实 JSON |
| Task Success Rate      | Rubric ≥ 0.75、必检项通过且无严重错误的报告数 / 已评分报告数；运行失败计 0，待标注项另外列出             |
| Rubric Score           | 六维度各 0–4 分，均值除以 4；不是把 JSON 完整度当语义质量                                                |
| Reviewer 错误修复率    | 基线 error_ids 中在开启返工后消失的数量 / 基线错误数；新增错误另计                                       |
| 质量变化               | 同一任务的开启返工评分 − 禁用返工评分，只有两边均有语义标注才计算                                        |
| P50/P95                | 实测运行耗时的 nearest-rank 分位数；不会用各步骤耗时相加冒充串行耗时                                     |
| 重复调用率             | 恢复后再次执行的此前成功模型/工具调用次数 / 中断前成功模型/工具调用次数；以输入指纹识别相同调用          |

未知 Token 保留 `null`，不估算收费 Token；只有配对两端都有实际 usage 时才比较 Token。每份结果列出 execution_kind、选中数、实际观察数和待标注数。

## 四、Reviewer 与并行消融

**Reviewer 返工消融：** 同一需求分别使用返工预算 0 与当前配置的预算，两个独立 Run、独立模型/工具状态，比较各自最终报告。该实验测的是反馈返工闭环收益，基础结构校验在两侧都保留。记录生成新查询、成功搜索、证据列表和报告版本；受控 fixture 进一步验证补充的实施费用确实出现在定价章节且引用新证据。真实模式保留模型随机性，不声称是完全确定的反事实实验。

**并行消融：** 在相同生产图中分别把模型调用并发上限设为 1 和 3，交替执行顺序。包含真实图执行、入库及 checkpoint 的端到端耗时；不代表所有 I/O 都改为串行。全部有效配对各自报告 P50/P95；报告规范化哈希保留事实文本、来源与引用对应关系，只有内容和来源相同的配对才进入时延收益统计。输出不同的配对仍报告数量，不强行计算提速。

配对还校验输入、模型、Prompt / Skill / 源码配置指纹。受控 Provider 的调用延迟很小，数据库、checkpoint 和系统抖动可能覆盖并行收益；负收益原样保留。

恢复统计同时拆分模型重复调用、付费搜索重复调用与本地工具重读。重建节点上下文时再次调用本地 `evidence_search` 可以是正常行为，不能为了展示零重复率将其隐去；应结合分项判断是否重复付费。

## 五、语义标注与复算

```powershell
# 从真实预测导出待填模板；不会覆盖已有模板
uv run --frozen python scripts/benchmark_research.py annotation-template --output .artifacts/research-benchmark/my-live

# 填完另存 annotations.jsonl，再复算；原始 observation 保持不变
uv run --frozen python scripts/benchmark_research.py score --output .artifacts/research-benchmark/my-live --annotations .artifacts/research-benchmark/my-live/annotations.jsonl
```

标注包含 `case_id`、`variant`、`prediction_hash`、`annotator` 和 `labels`，可另外记录依据与备注。搜索使用 `relevance_by_url`，每个已返回 URL 都必须明确 true/false；报告使用完整六维 rubric、必检项布尔值和严重错误数；Reviewer 再补跨配对一致命名的 `error_ids`。不要给模板里的 null 赋默认通过值。

六个 Rubric 维度为：scope 研究范围、completeness 必选维度覆盖、grounding 事实证据、comparison 同口径比较、actionability 建议可执行性、clarity 表达清晰度。统一锚点：0 缺失或主要结论错误；1 关键内容大面积缺失；2 有可用内容但存在重要缺陷；3 完整且可用，只有次要问题；4 完整、准确且结论清晰。事实错误、张冠李戴的引用、虚构价格或口碑计严重错误。

人工或独立模型均可标注，但必须填写真实 evaluator 身份；LLM judge 还应保存模型/Prompt 版本，抽样人工复核。此轮不自动付费调用第二个评审模型，也不让被测模型自评生成高分。

## 六、产物与本次验收

每个目录保存：

- `metadata.json`：运行时间、Git HEAD、数据集 manifest、模型配置及源码/Skill 指纹，不输出密钥或连接串。
- `cases.jsonl`：本次实际选中的样本。
- `observations.jsonl`：原始预测、实际耗时/usage、报告版本、证据、搜索记录与恢复状态，逐条落盘。
- `summary.json` / `summary.md`：可重复评分的机器和人工摘要。
- `annotations.jsonl`：独立标注，可选；输出摘要保留其 SHA256。

2026-11-30 的执行记录与边界见 [BENCHMARK_RESULTS.zh-CN.md](BENCHMARK_RESULTS.zh-CN.md)。本评测中的 search 是联网搜索，不把之前的 RRF 排序模拟改称知识库检索实测，也不据此声称线上 RAG 的 Recall/MRR 已被验证。

Implementation follows the dataset/observation separation used by
[LangSmith evaluation](https://docs.langchain.com/langsmith/evaluation) and separates
retrieval, grounding and generation metrics as in
[Ragas](https://github.com/explodinggradients/ragas). No new runtime dependency is needed.
