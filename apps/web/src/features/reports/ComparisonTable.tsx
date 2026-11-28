import { citationLabel, type Comparison } from './reportPresentation';
import { CitationLink } from './CitationLink';

interface Props {
  table: Comparison;
  numbers: Map<string, number>;
  onEvidence: (id: string) => void;
  sourceUrls?: Map<string, string>;
}

export function ComparisonTable({ table, numbers, onEvidence, sourceUrls }: Props) {
  return (
    <div
      className="analysis-table-wrap comparison-table-wrap"
      tabIndex={0}
      role="region"
      aria-label="竞品横向对比"
    >
      <table className="analysis-table comparison-table">
        <thead>
          <tr>
            <th scope="col">比较维度</th>
            {table.competitors.map((name) => (
              <th scope="col" key={name}>
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, index) => (
            <tr key={index}>
              <th scope="row">{row.dimension}</th>
              {row.cells.map((cell, cellIndex) => (
                <td key={cellIndex}>
                  {cell.length
                    ? cell.map((entry, entryIndex) => (
                        <p key={entryIndex}>
                          {entry.statement}
                          {entry.evidence_ids.map((id) => (
                            <CitationLink
                              key={id}
                              id={id}
                              label={citationLabel(numbers, id)}
                              url={sourceUrls?.get(id)}
                              onEvidence={onEvidence}
                            />
                          ))}
                        </p>
                      ))
                    : '—'}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
