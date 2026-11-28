import type { components } from '../../types/api.generated';

export type Comparison = components['schemas']['ComparisonTable'];
export type Reference = components['schemas']['ReportReference'];

export function citationNumbers(references: Reference[]) {
  return new Map(references.map((ref) => [ref.evidence_id, ref.number]));
}

export function analysisCitationNumbers(analysis: Record<string, unknown>) {
  const result = new Map<string, number>();
  function visit(value: unknown) {
    if (Array.isArray(value)) value.forEach(visit);
    else if (value && typeof value === 'object') {
      for (const [key, item] of Object.entries(value)) {
        const refs =
          key === 'evidence_ids' && Array.isArray(item)
            ? item
            : key === 'evidence_id'
              ? [item]
              : [];
        for (const id of refs)
          if (typeof id === 'string' && !result.has(id)) result.set(id, result.size + 1);
        if (!key.startsWith('evidence_')) visit(item);
      }
    }
  }
  visit(analysis);
  return result;
}

export function citationLabel(numbers: Map<string, number>, id: string) {
  const number = numbers.get(id);
  if (number === undefined) throw new Error('报告引用未关联来源编号');
  return `[${number}]`;
}

export function coveredStatements(
  table: Comparison | undefined,
  section?: components['schemas']['ReportSection'],
  hasActions = false,
) {
  const covered = new Set(
    table?.rows.flatMap((row) =>
      row.cells.flatMap((cell) =>
        cell.flatMap((entry) =>
          entry.original_statement == null ? [] : [entry.original_statement],
        ),
      ),
    ),
  );
  for (const group of [
    ...(section?.pricing_comparison?.length ? ['plans'] : []),
    ...(hasActions ? ['recommendations'] : []),
  ]) {
    const items = section?.analysis[group];
    if (Array.isArray(items))
      for (const item of items)
        if (typeof item?.statement === 'string') covered.add(item.statement);
  }
  return covered;
}

export function remainingAnalysis(
  analysis: Record<string, unknown>,
  table: Comparison | undefined,
  hidePlans = false,
  hasActions = false,
) {
  return Object.fromEntries(
    Object.entries(analysis)
      .filter(
        ([key]) => !(hidePlans && key === 'plans') && !(hasActions && key === 'recommendations'),
      )
      .map(([key, value]) => [
        key,
        Array.isArray(value)
          ? value.filter(
              (item) =>
                typeof item !== 'object' ||
                item === null ||
                !table?.competitors.includes(item.competitor_name),
            )
          : value,
      ]),
  );
}
