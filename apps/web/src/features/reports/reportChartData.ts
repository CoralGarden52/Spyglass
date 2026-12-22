import type { ReportData } from './documentContent';

export const chartColors = ['#2563eb', '#187f5a', '#7c3aed', '#b45309', '#be185d', '#475569'];
export const emptyChart = '暂无足够数据生成图表';
export type ChartBar = { label: string; value: number | null; detail: string };

function record(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

export function assessmentData(report: ReportData) {
  const assessment = report.content.competitive_assessment;
  if (!assessment) return null;
  const dimensions = assessment.dimensions;
  if (
    !dimensions.length ||
    dimensions.some(
      (dimension) =>
        !Number.isFinite(assessment.weights[dimension]) ||
        assessment.weights[dimension] < 0 ||
        assessment.weights[dimension] > 1,
    )
  )
    return null;
  const names = Object.keys(assessment.scores[dimensions[0]] ?? {});
  const series = names.map((name) => ({
    name,
    values: dimensions.map((dimension) => {
      const cell = assessment.scores[dimension]?.[name];
      return cell &&
        typeof cell.score === 'number' &&
        Number.isFinite(cell.score) &&
        cell.score >= 0 &&
        cell.score <= 5 &&
        Array.isArray(cell.evidence_ids) &&
        cell.evidence_ids.length > 0
        ? cell.score
        : null;
    }),
  }));
  return { ...assessment, dimensions, series };
}

export function pricingData(report: ReportData) {
  const comparisons = report.content.sections.flatMap(
    (section) => section.pricing_comparison ?? [],
  );
  const groups = new Map<string, Map<string, ChartBar>>();
  for (const section of report.content.sections) {
    if (section.skill_id !== 'pricing_analysis' || !Array.isArray(section.analysis.plans)) continue;
    for (const value of section.analysis.plans) {
      const plan = record(value);
      const amount =
        typeof plan?.amount === 'string' && /^\d+(?:\.\d+)?$/.test(plan.amount)
          ? Number(plan.amount)
          : plan?.amount;
      if (
        !plan ||
        typeof plan.competitor_name !== 'string' ||
        typeof amount !== 'number' ||
        !Number.isFinite(amount) ||
        amount <= 0 ||
        typeof plan.currency !== 'string' ||
        !/^[A-Z]{3}$/.test(plan.currency) ||
        typeof plan.billing_unit !== 'string' ||
        !plan.billing_unit.trim() ||
        !Array.isArray(plan.evidence_ids) ||
        !plan.evidence_ids.length
      )
        continue;
      const unit = `${plan.currency} · ${plan.billing_unit.trim()}`;
      const group = groups.get(unit) ?? new Map<string, ChartBar>();
      const previous = group.get(plan.competitor_name);
      if (!previous || previous.value === null || amount < previous.value) {
        group.set(plan.competitor_name, {
          label: plan.competitor_name,
          value: amount,
          detail: [plan.plan_name, plan.observed_at]
            .filter((item) => typeof item === 'string')
            .join(' · '),
        });
      }
      groups.set(unit, group);
    }
  }
  return {
    groups: [...groups].map(([unit, group]) => ({
      unit,
      bars: [...new Set([...comparisons.map((item) => item.competitor_name), ...group.keys()])].map(
        (name) => group.get(name) ?? { label: name, value: null, detail: '未披露' },
      ),
    })),
    undisclosed: comparisons.filter(
      (item) => ![...groups.values()].some((group) => group.has(item.competitor_name)),
    ),
  };
}

export function sentimentData(report: ReportData): ChartBar[] {
  const summary = report.content.sentiment_summary;
  if (!summary) return [];
  const overall = record(summary.overall);
  const labels = { positive: '正面', negative: '负面', neutral: '中性', mixed: '混合' };
  const bars = Object.entries(labels).map(([key, label]) => {
    const count = record(overall?.[key])?.count;
    return {
      label,
      value: typeof count === 'number' && Number.isSafeInteger(count) && count >= 0 ? count : null,
      detail: '条',
    };
  });
  const classifiedSum = bars.every((bar) => bar.value !== null)
    ? bars.reduce((sum, bar) => sum + bar.value!, 0)
    : -1;
  if (typeof summary.sample_count !== 'number' || summary.sample_count <= 0 || classifiedSum < 0) {
    return [];
  }
  if (classifiedSum === summary.sample_count) {
    return bars;
  }
  const unclassified = record(summary)?.unclassified_count;
  if (
    classifiedSum > 0 &&
    typeof unclassified === 'number' &&
    Number.isSafeInteger(unclassified) &&
    unclassified > 0 &&
    classifiedSum + unclassified === summary.sample_count
  ) {
    return [...bars, { label: '未分类', value: unclassified, detail: '条' }];
  }
  return [];
}

export function scatterData(data: ReturnType<typeof assessmentData>) {
  if (!data) return null;
  for (let x = 0; x < data.dimensions.length; x++) {
    for (let y = x + 1; y < data.dimensions.length; y++) {
      const points = data.series.flatMap((series, color) => {
        const a = series.values[x],
          b = series.values[y];
        return a !== null && b !== null ? [{ name: series.name, x: a, y: b, color }] : [];
      });
      if (points.length >= 2) return { x: data.dimensions[x], y: data.dimensions[y], points };
    }
  }
  return null;
}
