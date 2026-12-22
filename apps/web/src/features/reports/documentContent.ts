import type { JSONContent } from '@tiptap/core';
import type { components } from '../../types/api.generated';
import {
  citationLabel,
  citationNumbers,
  coveredStatements,
  remainingAnalysis,
} from './reportPresentation';

export type ReportData = components['schemas']['ReportRead'];
const text = (value: string): JSONContent => ({ type: 'text', text: value });
const paragraph = (value: string): JSONContent => ({
  type: 'paragraph',
  content: value ? [text(value)] : [],
});
function rows(value: unknown): Record<string, unknown>[] {
  return Array.isArray(value)
    ? value.filter(
        (item): item is Record<string, unknown> =>
          !!item && typeof item === 'object' && !Array.isArray(item),
      )
    : [];
}
const value = (input: unknown, fallback = '—') =>
  typeof input === 'string' || typeof input === 'number' ? String(input) : fallback;
function table(headers: string[], values: (string | JSONContent)[][]): JSONContent {
  return {
    type: 'table',
    content: [headers, ...values].map((row, index) => ({
      type: 'tableRow',
      content: row.map((cell) => ({
        type: index === 0 ? 'tableHeader' : 'tableCell',
        content: [typeof cell === 'string' ? paragraph(cell) : cell],
      })),
    })),
  };
}
const statuses: Record<string, string> = {
  supported: '已支持',
  partial: '部分支持',
  not_found: '未检索到资料',
  unsupported: '明确不支持',
  unverified: '资料不明确',
  positive: '正面',
  negative: '负面',
  neutral: '中性',
  mixed: '混合',
};

export function documentForReport(report: ReportData, linkToSources = false): JSONContent {
  const numbers = citationNumbers(report.references ?? []);
  const sources = new Map(report.references?.map((ref) => [ref.evidence_id, ref.url]));
  function citations(ids: string[]): JSONContent[] {
    return ids.map((id) => ({
      type: 'text',
      text: ` ${citationLabel(numbers, id)}`,
      marks: [
        {
          type: 'link',
          attrs: { href: `#evidence-${id}`, target: '_self', rel: 'noopener noreferrer nofollow' },
        },
      ],
    }));
  }
  function citedParagraph(statement: string, ids: string[]): JSONContent {
    return { type: 'paragraph', content: [text(statement), ...citations(ids)] };
  }
  function itemReferences(item: Record<string, unknown>): string[] {
    return (
      Array.isArray(item.evidence_ids)
        ? item.evidence_ids
        : typeof item.evidence_id === 'string'
          ? [item.evidence_id]
          : []
    ).filter((id): id is string => typeof id === 'string');
  }
  function normalize(node: JSONContent): JSONContent {
    const link = node.marks?.find(
      (mark) =>
        mark.type === 'link' &&
        typeof mark.attrs?.href === 'string' &&
        mark.attrs.href.startsWith('#evidence-'),
    );
    const id = link?.attrs?.href.slice('#evidence-'.length);
    const nextText = id && numbers.has(id) ? ` ${citationLabel(numbers, id)}` : node.text;
    const url = id && sources.get(id);
    const marks =
      linkToSources && url && /^https?:\/\//i.test(url)
        ? node.marks?.map((mark) =>
            mark === link
              ? { ...mark, attrs: { ...mark.attrs, href: url, target: '_blank' } }
              : mark,
          )
        : node.marks;
    const children = node.content?.map(normalize);
    if (
      nextText === node.text &&
      marks === node.marks &&
      (!children || children.every((child, index) => child === node.content?.[index]))
    )
      return node;
    return {
      ...node,
      ...(nextText === undefined ? {} : { text: nextText }),
      ...(marks ? { marks } : {}),
      ...(children ? { content: children } : {}),
    };
  }
  if (report.document) return normalize(report.document as JSONContent);
  const content: JSONContent[] = [
    {
      type: 'heading',
      attrs: { level: 2, anchor: 'report-section-overview' },
      content: [text('全篇结论')],
    },
  ];
  if (report.content.executive_summary)
    content.push(paragraph(report.content.executive_summary.statement));
  else content.push(paragraph('全篇结论尚未生成。'));
  if (report.content.key_findings?.length) {
    content.push({ type: 'heading', attrs: { level: 3 }, content: [text('关键发现')] });
    content.push({
      type: 'bulletList',
      content: report.content.key_findings.map((finding) => ({
        type: 'listItem',
        content: [citedParagraph(finding.statement, finding.evidence_ids)],
      })),
    });
  }
  if (report.content.actions?.length) {
    content.push({ type: 'heading', attrs: { level: 3 }, content: [text('优先建议')] });
    content.push({
      type: 'orderedList',
      content: report.content.actions.map((action) => ({
        type: 'listItem',
        content: [
          paragraph(`${action.priority} · ${action.action}`),
          paragraph(`目标用户：${action.target_user}；解决问题：${action.problem}`),
          citedParagraph(
            `预期改善：${action.expected_impact}；观察指标：${action.success_metric}；投入取舍：${action.tradeoff}`,
            action.evidence_ids,
          ),
          ...(action.owner_role && action.time_horizon && action.validation_plan
            ? [
                paragraph(
                  `建议负责：${action.owner_role}；建议阶段：${action.time_horizon}；验证方案：${action.validation_plan}`,
                ),
              ]
            : []),
        ],
      })),
    });
  }
  const scope = report.content.research_scope;
  const frame = report.content.decision_frame;
  if (scope || frame) {
    content.push({
      type: 'heading',
      attrs: { level: 2, anchor: 'report-section-decision-frame' },
      content: [text('研究范围与比较口径')],
    });
    if (scope)
      content.push(
        paragraph(
          `${scope.scope_type === 'product' ? '目标产品' : '研究主题'}：${scope.subject}；市场：${scope.market}；用户：${scope.target_user}；视角：${scope.perspective}；资料时效：${scope.freshness}`,
        ),
      );
    if (frame) {
      content.push(paragraph(`研究问题：${frame.research_question}`));
      content.push(paragraph(`比较口径：${frame.comparison_basis}`));
      const relationships = {
        focal: '目标产品',
        direct: '直接竞品',
        indirect: '间接竞品',
        substitute: '替代方案',
      };
      content.push({ type: 'heading', attrs: { level: 3 }, content: [text('竞品入选与竞争定位')] });
      for (const item of frame.competitor_selection) {
        content.push(
          citedParagraph(
            `${item.competitor_name}（${relationships[item.relationship]}）：${item.rationale}`,
            item.evidence_ids,
          ),
        );
      }
      content.push({ type: 'heading', attrs: { level: 3 }, content: [text('场景化竞争判断')] });
      for (const item of frame.scenario_decisions) {
        content.push(
          paragraph(
            `${item.scenario} · ${item.target_user} · 优先考虑：${item.preferred_products.join('、')}`,
          ),
        );
        content.push(
          citedParagraph(`${item.rationale}；取舍：${item.tradeoff}`, item.evidence_ids),
        );
      }
    }
  }
  for (const section of report.content.sections) {
    content.push({
      type: 'heading',
      attrs: { level: 2, anchor: `report-section-${section.skill_id}` },
      content: [text(section.heading)],
    });
    const comparison = report.comparisons?.find((item) => item.skill_id === section.skill_id);
    const covered = coveredStatements(comparison, section, !!report.content.actions?.length);
    for (const item of section.narrative ?? []) {
      if (item.heading) {
        content.push({
          type: 'heading',
          attrs: { level: 3 },
          content: [text(item.heading)],
        });
      }
      content.push(citedParagraph(item.statement, item.evidence_ids));
      covered.add(item.statement);
    }
    for (const claim of section.claims.filter(
      (item) => !covered.has(item.statement) && item.status !== 'insufficient_evidence',
    )) {
      content.push({
        type: 'paragraph',
        content: [text(claim.statement), ...citations(claim.evidence_ids)],
      });
    }
    const analysis = remainingAnalysis(
      section.analysis,
      comparison,
      !!section.pricing_comparison?.length,
      !!report.content.actions?.length,
    );
    const features = rows(analysis.features).filter(
      (item) => item.evidence_status !== 'insufficient_evidence',
    );
    if (features.length) {
      content.push({ type: 'heading', attrs: { level: 3 }, content: [text('核心能力拆解')] });
      content.push({
        type: 'bulletList',
        content: features.map((item) => ({
          type: 'listItem',
          content: [
            citedParagraph(
              `${value(item.feature_name)}（${statuses[value(item.feature_status)] ?? '未记录'}）：${value(item.statement)}`,
              itemReferences(item),
            ),
          ],
        })),
      });
    }
    const plans = rows(analysis.plans).filter(
      (item) => item.evidence_status !== 'insufficient_evidence',
    );
    if (plans.length)
      content.push(
        table(
          ['套餐', '公开价格', '计费单位', '采集时间'],
          plans.map((item) => [
            citedParagraph(
              `${value(item.plan_name)}\n${value(item.statement)}`,
              itemReferences(item),
            ),
            item.amount == null
              ? '见套餐说明'
              : `${value(item.currency, '')} ${value(item.amount)}`,
            value(item.billing_unit),
            value(item.observed_at, '未知'),
          ]),
        ),
      );
    const reviews = rows(analysis.reviews);
    if (reviews.length)
      content.push(
        table(
          ['样本平台', '整体情感', '方面评价'],
          reviews.map((item) => [
            value(item.source_platform),
            statuses[value(item.overall_sentiment)] ?? '未分类',
            citedParagraph(
              rows(item.aspects)
                .map(
                  (aspect) =>
                    `${value(aspect.aspect_key)} · ${statuses[value(aspect.sentiment)] ?? '未分类'}：${value(aspect.opinion_span)}`,
                )
                .join('\n'),
              itemReferences(item),
            ),
          ]),
        ),
      );
    const groups: Record<string, string> = {
      positioning: '产品定位',
      strengths: '优势',
      weaknesses: '劣势',
      opportunities: '机会',
      threats: '威胁',
      participants: '市场参与者',
      positioning_differences: '定位差异',
      revenue_paths: '收入路径',
      channels_and_costs: '渠道与成本',
      risks: '风险',
      recommendations: '行动建议',
    };
    for (const [key, label] of Object.entries(groups)) {
      const items = rows(analysis[key]).filter(
        (item) => item.evidence_status !== 'insufficient_evidence',
      );
      if (!items.length) continue;
      content.push({ type: 'heading', attrs: { level: 3 }, content: [text(label)] });
      content.push({
        type: 'bulletList',
        content: items.map((item) => ({
          type: 'listItem',
          content: [citedParagraph(value(item.statement), itemReferences(item))],
        })),
      });
    }
    if (comparison) {
      if (section.narrative?.length) {
        content.push({ type: 'heading', attrs: { level: 3 }, content: [text('横向对比参考')] });
      }
      content.push({
        type: 'table',
        content: [
          {
            type: 'tableRow',
            content: ['比较维度', ...comparison.competitors].map((name) => ({
              type: 'tableHeader',
              content: [paragraph(name)],
            })),
          },
          ...comparison.rows.map((row) => ({
            type: 'tableRow',
            content: [
              { type: 'tableCell', content: [paragraph(row.dimension)] },
              ...row.cells.map((cell) => ({
                type: 'tableCell',
                content: cell.length
                  ? cell.map((entry) => citedParagraph(entry.statement, entry.evidence_ids))
                  : [paragraph('—')],
              })),
            ],
          })),
        ],
      });
    }
  }
  if (report.references?.length) {
    content.push({ type: 'heading', attrs: { level: 2 }, content: [text('参考来源')] });
    for (const ref of report.references)
      content.push({
        type: 'paragraph',
        content: [
          ...citations([ref.evidence_id]),
          text(` ${ref.title} `),
          {
            type: 'text',
            text: ref.url,
            marks: [
              {
                type: 'link',
                attrs: { href: ref.url, target: '_blank', rel: 'noopener noreferrer nofollow' },
              },
            ],
          },
        ],
      });
  }
  return normalize({ type: 'doc', content: content.length ? content : [paragraph('')] });
}

export function documentText(node: JSONContent): string {
  if (node.type === 'text') return node.text ?? '';
  return (node.content ?? [])
    .map(documentText)
    .join(node.type === 'paragraph' || node.type === 'heading' ? '' : '\n');
}
