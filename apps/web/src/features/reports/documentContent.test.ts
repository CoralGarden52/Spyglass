import { describe, expect, test } from 'vitest';
import { documentForReport, documentText, type ReportData } from './documentContent';

describe('commercial report presentation', () => {
  const evidence = '00000000-0000-0000-0000-000000000001';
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
          limitations: ['未检索到企业版最低采购席位。'],
        },
      ],
    },
  } as unknown as ReportData;

  test('preserves decisions, business risks, specific gaps, original quotes and citations', () => {
    const document = documentForReport(report);
    const body = documentText(document);
    expect(body).toContain('优先面向需要集中权限管理的研发团队。');
    expect(body).toContain('上游接口按量收费，调用量翻倍将直接增加交付成本。');
    expect(body).toContain('未检索到企业版最低采购席位。');
    expect(body).toContain('容易上手，仅供参考');
    expect(body).toContain('见套餐说明');
    expect(body).not.toContain('旧版本的通用研究说明');
    expect(body).not.toContain('研究限制与说明');
    expect(JSON.stringify(document)).toContain(`#evidence-${evidence}`);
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

  test('shows the empty-section note only when no comparison or other content exists', () => {
    const empty = {
      ...report,
      content: {
        ...report.content,
        sections: [{ ...report.content.sections[0], claims: [], analysis: {}, limitations: [] }],
      },
    } as ReportData;
    expect(documentText(documentForReport(empty))).toContain('本节未检索到相关资料。');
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
    expect(links.map((link) => link.label)).toEqual(['[1]', '[2]', '[1]', '[1]', '[2]']);
    expect(
      links
        .filter((link) => link.href === `#evidence-${evidence}`)
        .every((link) => link.label === '[1]'),
    ).toBe(true);
    expect(documentText(body)).not.toContain('证据 1');
  });
});
