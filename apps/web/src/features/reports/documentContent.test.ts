import { describe, expect, test } from 'vitest';
import { documentForReport, documentText, type ReportData } from './documentContent';

describe('commercial report presentation', () => {
  const evidence = '00000000-0000-0000-0000-000000000001';
  const gaps = [
    '钉钉、腾讯文档、Microsoft Teams 的价格页检索片段仅含零散金额或升级/续费入口，缺完整套餐权益与计费周期；企业微信未检索到本轮可用价格证据。',
    '飞书、钉钉、腾讯文档、Microsoft Teams 的本轮检索片段多为营销概述，缺三项目标任务的逐项文档说明。',
    '本轮未提供可定位的用户评价样本，用户口碑不在本技能判断范围内。',
  ];
  const report = {
    document: null,
    references: [{ number: 1, evidence_id: evidence, title: '来源', url: 'https://example.com' }],
    content: {
      limitations: ['旧版本的通用研究说明'],
      sections: [
        {
          skill_id: 'strategic_recommendation',
          heading: '战略建议',
          status: 'complete',
          claims: [
            {
              id: 'claim',
              statement: '优先面向需要集中权限管理的研发团队。',
              evidence_ids: [evidence],
            },
          ],
          analysis: {
            risks: [{ statement: '上游接口按量收费，调用量翻倍将直接增加交付成本。' }],
            plans: [{ plan_name: '企业版', amount: null, statement: '按合同报价' }],
            reviews: [
              {
                source_platform: '社区',
                overall_sentiment: 'mixed',
                aspects: [
                  {
                    aspect_key: '易用性',
                    opinion_span: '容易上手，仅供参考',
                    sentiment: 'positive',
                  },
                ],
              },
            ],
          },
          limitations: gaps,
        },
      ],
    },
  } as unknown as ReportData;

  test('keeps decisions, business risks, quotes and citations while leaving gaps internal', () => {
    const original = JSON.stringify(report);
    const document = documentForReport(report);
    const body = documentText(document);
    expect(body).toContain('优先面向需要集中权限管理的研发团队。');
    expect(body).toContain('上游接口按量收费，调用量翻倍将直接增加交付成本。');
    for (const gap of gaps) expect(body).not.toContain(gap);
    expect(body).toContain('容易上手，仅供参考');
    expect(body).toContain('见套餐说明');
    expect(body).not.toContain('旧版本的通用研究说明');
    expect(body).not.toContain('研究限制与说明');
    expect(JSON.stringify(document)).toContain(`#evidence-${evidence}`);
    expect(JSON.stringify(report)).toBe(original);
  });

  test('renders scope, competitor rationale, scenario tradeoffs and action validation', () => {
    const expanded: ReportData = {
      ...report,
      content: {
        ...report.content,
        research_scope: {
          scope_type: 'product',
          subject: 'Alpha',
          domain: 'Collaboration',
          scope_accuracy: '准确，继续',
          competitor_names: ['Alpha', 'Beta'],
          dimensions: ['功能对比'],
          perspective: '产品经理',
          market: '不限',
          target_user: '中小团队',
          freshness: '不限时间',
          extra: '',
        },
        decision_frame: {
          research_question: '应优先验证哪个共同编辑流程',
          comparison_basis: '同一用户任务，版本与价格口径单独核对',
          competitor_selection: [
            {
              competitor_name: 'Beta',
              relationship: 'direct',
              rationale: '覆盖同一类协作任务',
              evidence_ids: [evidence],
            },
          ],
          scenario_decisions: [
            {
              scenario: '共同编辑',
              target_user: '中小团队',
              preferred_products: ['Beta'],
              rationale: '已检索的协作工作流适合试点',
              tradeoff: '复杂审批需单独测试',
              evidence_ids: [evidence],
            },
          ],
        },
        actions: [
          {
            priority: 'P0',
            target_user: '中小团队',
            problem: '编辑流程适配未知',
            action: '开展共同编辑试点',
            expected_impact: '验证任务能否完成',
            success_metric: '任务完成情况',
            tradeoff: '延后全量上线',
            owner_role: '产品经理与研发',
            time_horizon: '建议探索阶段',
            validation_plan: '真实任务无法完成则停止推广并修正方案',
            evidence_ids: [evidence],
          },
        ],
      },
    };
    const document = documentForReport(expanded);
    const body = documentText(document);
    for (const expected of [
      '研究范围与比较口径',
      '直接竞品',
      '覆盖同一类协作任务',
      '场景化竞争判断',
      '优先考虑：Beta',
      '复杂审批需单独测试',
      '建议负责：产品经理与研发',
      '建议探索阶段',
      '真实任务无法完成则停止推广并修正方案',
    ])
      expect(body).toContain(expected);
    expect(JSON.stringify(document)).toContain(`#evidence-${evidence}`);
    expect(body.indexOf('场景化竞争判断')).toBeLessThan(body.indexOf('战略建议'));
  });

  test('returns a saved human document without rewriting its language', () => {
    const document = {
      type: 'doc',
      content: [
        { type: 'paragraph', content: [{ type: 'text', text: '人工保留的原始措辞：有待验证。' }] },
      ],
    };
    expect(documentForReport({ ...report, document } as ReportData)).toBe(document);
  });

  test('leads with plain conclusions, keeps cost cells concise and renders concrete actions once', () => {
    const summary = '市场分为个人效率与团队协作两类，关键差异是权限管理，建议先验证团队工作流。';
    const decision = {
      ...report,
      content: {
        ...report.content,
        executive_summary: { statement: summary, evidence_ids: [evidence] },
        key_findings: [
          '团队协作形成主要差异',
          '按席位付费需要控制闲置',
          '先验证核心流程再扩容',
        ].map((statement) => ({ statement, evidence_ids: [evidence] })),
        actions: ['先试点一条协作流程', '统一付费方案的测算口径', '复盘活跃席位后再扩容'].map(
          (action, index) => ({
            priority: ['P0', 'P1', 'P2'][index] as 'P0' | 'P1' | 'P2',
            target_user: '中小研发团队',
            problem: '付费席位闲置',
            action,
            expected_impact: '减少闲置席位',
            success_metric: '周活跃席位占比',
            tradeoff: '暂缓全员扩容',
            evidence_ids: [evidence],
          }),
        ),
        sections: [
          {
            ...report.content.sections[0],
            skill_id: 'pricing_analysis',
            heading: '价格分析',
            narrative: [],
            limitations: [],
            claims: [
              {
                id: 'plan',
                status: 'supported',
                statement: 'Enterprise complete catalogue',
                evidence_ids: [evidence],
              },
            ],
            analysis: {
              plans: [
                {
                  statement: 'Enterprise complete catalogue',
                  amount: null,
                  plan_name: 'Enterprise',
                },
              ],
            },
            pricing_comparison: [
              {
                competitor_name: 'Alpha',
                free_boundary: '未披露免费额度',
                paid_entry: '10 USD/月',
                typical_cost: '一席位月付10 USD',
                key_limits: '仅一席位',
                evidence_ids: [evidence],
              },
            ],
          },
        ],
      },
      comparisons: [
        {
          skill_id: 'pricing_analysis',
          competitors: ['Alpha'],
          rows: [
            {
              dimension: '可比使用成本',
              cells: [
                [
                  {
                    statement: '免费边界：未披露；典型使用成本：一席位月付10 USD',
                    evidence_ids: [evidence],
                  },
                ],
              ],
            },
          ],
        },
      ],
    } as ReportData;
    const document = documentForReport(decision);
    expect(documentText(document.content![0])).toBe('全篇结论');
    expect(document.content?.[1]).toEqual({
      type: 'paragraph',
      content: [{ type: 'text', text: summary }],
    });
    const body = documentText(document);
    expect(body).toContain('可比使用成本');
    expect(body).not.toContain('Enterprise complete catalogue');
    expect(body.match(/优先建议/g)).toHaveLength(1);
    expect(document.content?.find((node) => node.type === 'bulletList')?.content).toHaveLength(3);
    expect(document.content?.find((node) => node.type === 'orderedList')?.content).toHaveLength(3);
    expect(body.indexOf('关键发现')).toBeLessThan(body.indexOf('价格分析'));
    expect(body.indexOf('优先建议')).toBeLessThan(body.indexOf('价格分析'));
    expect(body).toContain('P0 · 先试点一条协作流程');
    expect(body).toContain('周活跃席位占比');
    expect(body).toContain('暂缓全员扩容');
    expect(JSON.stringify(document)).toContain(`#evidence-${evidence}`);
    const human = {
      type: 'doc',
      content: [{ type: 'paragraph', content: [{ type: 'text', text: '人工判断' }] }],
    };
    expect(documentForReport({ ...decision, document: human } as ReportData)).toBe(human);
  });

  test('renders cited explanatory prose alongside a compact table and preserves it for editing', () => {
    const statement = '集中权限管理降低团队成员变动时的访问管理成本。';
    const multi = {
      ...report,
      content: {
        ...report.content,
        sections: [
          {
            ...report.content.sections[0],
            analysis: {},
            claims: [{ id: 'same', statement, evidence_ids: [evidence] }],
            narrative: [{ statement, evidence_ids: [evidence] }],
          },
        ],
      },
      comparisons: [
        {
          skill_id: 'strategic_recommendation',
          competitors: ['Alpha', 'Beta'],
          rows: [
            {
              dimension: '行动建议',
              cells: [[{ statement: '企业权限管理', evidence_ids: [evidence] }], []],
            },
          ],
        },
      ],
    } as ReportData;
    const document = documentForReport(multi);
    expect(document.content?.filter((node) => node.type === 'table')).toHaveLength(1);
    const paragraphs = document.content?.filter((node) => node.type === 'paragraph');
    expect(paragraphs?.filter((node) => documentText(node).startsWith(statement))).toHaveLength(1);
    expect(JSON.stringify(paragraphs)).toContain(`#evidence-${evidence}`);
    expect(documentForReport({ ...multi, document } as ReportData)).toBe(document);
    const textOnly = documentForReport({ ...multi, comparisons: [] } as ReportData);
    expect(documentText(textOnly)).toContain(statement);
    expect(documentText(textOnly)).not.toContain('本节未检索到相关资料。');
  });

  test('leaves empty sections without retrieval notices and uses a dash for missing cells', () => {
    const empty = {
      ...report,
      content: {
        ...report.content,
        sections: [{ ...report.content.sections[0], claims: [], analysis: {}, limitations: [] }],
      },
    } as ReportData;
    expect(documentText(documentForReport(empty))).not.toContain('本节未检索到相关资料。');
    const compared = {
      ...empty,
      comparisons: [
        {
          skill_id: 'strategic_recommendation',
          competitors: ['Alpha', 'Beta'],
          rows: [
            {
              dimension: '行动建议',
              cells: [[{ statement: 'Alpha 聚焦团队协作。', evidence_ids: [evidence] }], []],
            },
          ],
        },
      ],
    } as ReportData;
    const body = documentText(documentForReport(compared));
    expect(body).toContain('Alpha 聚焦团队协作。');
    expect(body).not.toContain('本节未检索到相关资料。');
    expect(body).not.toContain('未检索到相关资料');
    expect(body).toContain('—');
  });

  test('does not render insufficient findings as prose for a single product', () => {
    const gap = '未检索到 Alpha 的报价金额与计费单位。';
    const missing = {
      competitor_name: 'Alpha',
      statement: gap,
      evidence_status: 'insufficient_evidence',
      evidence_ids: [evidence],
    };
    const sparse = {
      ...report,
      content: {
        ...report.content,
        sections: [
          {
            ...report.content.sections[0],
            claims: [{ id: 'missing', ...missing, status: 'insufficient_evidence' }],
            analysis: {
              features: [missing],
              plans: [missing],
              risks: [missing, { statement: '未开放数据导出会提高迁移成本。' }],
            },
          },
        ],
      },
    } as ReportData;
    const original = JSON.stringify(sparse);
    const body = documentText(documentForReport(sparse));
    expect(body).not.toContain(gap);
    expect(body).toContain('未开放数据导出会提高迁移成本。');
    expect(JSON.stringify(sparse)).toBe(original);
  });

  test('links reading citations to sources while retaining evidence IDs for editing', () => {
    const document = documentForReport(report);
    const saved = { ...report, document } as ReportData;
    const reading = documentForReport(saved, true);
    expect(JSON.stringify(reading)).not.toContain(`#evidence-${evidence}`);
    expect(JSON.stringify(reading)).toContain('https://example.com');
    expect(documentText(reading)).toContain('[1]');
    expect(JSON.stringify(documentForReport(saved))).toContain(`#evidence-${evidence}`);
    expect(JSON.stringify(documentForReport(report, true))).not.toContain(`#evidence-${evidence}`);
    expect(JSON.stringify(document)).toContain(`#evidence-${evidence}`);
  });

  test('uses a global source order in comparison tables and later paragraphs', () => {
    const second = '00000000-0000-0000-0000-000000000002';
    const multi = {
      ...report,
      references: [
        ...report.references!,
        { number: 2, evidence_id: second, title: '第二来源', url: 'https://example.org' },
      ],
      comparisons: [
        {
          skill_id: 'strategic_recommendation',
          competitors: ['Alpha', 'Beta'],
          rows: [
            {
              dimension: '协作',
              cells: [
                [
                  {
                    statement: 'Alpha shared work',
                    original_statement: 'Alpha shared work',
                    evidence_ids: [evidence],
                  },
                ],
                [
                  {
                    statement: 'Beta shared work',
                    original_statement: 'Beta shared work',
                    evidence_ids: [second],
                  },
                ],
              ],
            },
          ],
        },
      ],
    } as ReportData;
    const body = documentForReport(multi);
    expect(documentText(body)).toContain('比较维度\nAlpha\nBeta');
    const links: { label: string; href: string }[] = [];
    function visit(node: typeof body) {
      const mark = node.marks?.find(
        (item) => item.type === 'link' && item.attrs?.href.startsWith('#evidence-'),
      );
      if (mark) links.push({ label: node.text!.trim(), href: mark.attrs!.href });
      node.content?.forEach(visit);
    }
    visit(body);
    expect(links.map((link) => link.label)).toEqual(['[1]', '[1]', '[2]', '[1]', '[2]']);
    expect(
      links
        .filter((link) => link.href === `#evidence-${evidence}`)
        .every((link) => link.label === '[1]'),
    ).toBe(true);
    expect(documentText(body)).not.toContain('证据 1');
  });

  test('renders section narrative prose before comparison tables', () => {
    const second = '00000000-0000-0000-0000-000000000002';
    const proseFirst = {
      ...report,
      references: [
        ...report.references!,
        { number: 2, evidence_id: second, title: '第二来源', url: 'https://example.org' },
      ],
      content: {
        ...report.content,
        sections: [
          {
            ...report.content.sections[0],
            narrative: [
              {
                heading: '工作流协同深度',
                statement: '基于网页实测文档，研发团队更看重跨文档权限与版本追溯能力。',
                evidence_ids: [evidence],
              },
            ],
            analysis: {},
            claims: [],
          },
        ],
      },
      comparisons: [
        {
          skill_id: 'strategic_recommendation',
          competitors: ['Alpha', 'Beta'],
          rows: [
            {
              dimension: '协作',
              cells: [
                [
                  {
                    statement: 'Alpha 表格项',
                    original_statement: 'Alpha 表格项',
                    evidence_ids: [evidence],
                  },
                ],
                [
                  {
                    statement: 'Beta 表格项',
                    original_statement: 'Beta 表格项',
                    evidence_ids: [second],
                  },
                ],
              ],
            },
          ],
        },
      ],
    } as ReportData;
    const text = documentText(documentForReport(proseFirst));
    expect(text.indexOf('工作流协同深度')).toBeLessThan(text.indexOf('比较维度'));
    expect(text.indexOf('研发团队更看重跨文档权限')).toBeLessThan(text.indexOf('Alpha 表格项'));
  });
});
