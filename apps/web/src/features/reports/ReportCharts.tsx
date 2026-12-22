import { useId, type ReactNode } from 'react';
import type { ReportData } from './documentContent';
import {
  assessmentData,
  chartColors,
  emptyChart,
  pricingData,
  scatterData,
  sentimentData,
  type ChartBar,
} from './reportChartData';
import '../../styles/report-charts.css';

function Chart({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  const id = useId();
  return (
    <figure className="report-chart" aria-labelledby={id}>
      <figcaption id={id}>{title}</figcaption>
      {note && <p className="report-chart-note">{note}</p>}
      {children}
    </figure>
  );
}

function Bars({ bars, label }: { bars: ChartBar[]; label: string }) {
  const max = Math.max(...bars.flatMap((bar) => (bar.value === null ? [] : [bar.value])));
  const width = 520,
    row = 46;
  return (
    <svg role="img" aria-label={label} viewBox={`0 0 ${width} ${bars.length * row + 25}`}>
      <text x="166" y="14" className="chart-muted">
        0
      </text>
      <text x="447" y="14" textAnchor="end" className="chart-muted">
        {max}
      </text>
      {bars.map((bar, index) => (
        <g key={bar.label}>
          <title>
            {bar.label}：{bar.value ?? '未披露'} {bar.detail}
          </title>
          <text x="4" y={index * row + 43}>
            {bar.label.length > 16 ? `${bar.label.slice(0, 15)}…` : bar.label}
          </text>
          {bar.value !== null && (
            <rect
              data-chart-bar="true"
              x="166"
              y={index * row + 25}
              width={max > 0 ? (bar.value / max) * 280 : 0}
              height="25"
              rx="3"
              fill={chartColors[index % chartColors.length]}
            />
          )}
          <text x="458" y={index * row + 43}>
            {bar.value ?? '未披露'}
          </text>
        </g>
      ))}
    </svg>
  );
}

function Radar({ data }: { data: NonNullable<ReturnType<typeof assessmentData>> }) {
  const point = (index: number, value: number, radius = 112) => {
    const angle = (index * Math.PI * 2) / data.dimensions.length - Math.PI / 2;
    return [
      260 + (Math.cos(angle) * radius * value) / 5,
      155 + (Math.sin(angle) * radius * value) / 5,
    ];
  };
  return (
    <>
      <svg role="img" aria-label="竞品能力雷达图，评分范围 0 至 5" viewBox="0 0 520 315">
        {[1, 2, 3, 4, 5].map((level) => (
          <polygon
            key={level}
            points={data.dimensions.map((_, index) => point(index, level).join(',')).join(' ')}
            fill="none"
            stroke="#e2e8f0"
          />
        ))}
        {data.dimensions.map((dimension, index) => {
          const [x, y] = point(index, 5, 140),
            end = point(index, 5);
          return (
            <g key={dimension}>
              <title>
                {dimension} · 权重 {data.weights[dimension] * 100}%
              </title>
              <line x1="260" y1="155" x2={end[0]} y2={end[1]} stroke="#e2e8f0" />
              <text x={x} y={y} textAnchor={x < 255 ? 'end' : x > 265 ? 'start' : 'middle'}>
                {dimension.length > 12 ? `${dimension.slice(0, 11)}…` : dimension}
              </text>
            </g>
          );
        })}
        {data.series.map((series, color) => (
          <g key={series.name} fill={chartColors[color % chartColors.length]}>
            {series.values.every((score) => score !== null) && (
              <polygon
                data-chart-series={series.name}
                points={series.values
                  .map((score, index) => point(index, score!).join(','))
                  .join(' ')}
                fillOpacity="0.08"
                stroke={chartColors[color % chartColors.length]}
                strokeWidth="2"
              />
            )}
            {series.values.map((score, index) =>
              score === null ? null : (
                <circle
                  key={data.dimensions[index]}
                  cx={point(index, score)[0]}
                  cy={point(index, score)[1]}
                  r="4"
                >
                  <title>
                    {series.name} · {data.dimensions[index]}：{score}/5 · 权重{' '}
                    {data.weights[data.dimensions[index]] * 100}%
                  </title>
                </circle>
              ),
            )}
          </g>
        ))}
      </svg>
      <ul className="report-chart-legend">
        {data.series.map((series, index) => (
          <li key={series.name}>
            <i style={{ backgroundColor: chartColors[index % chartColors.length] }} />
            {series.name}
            {series.values.some((score) => score === null) && '（含未评分维度）'}
          </li>
        ))}
      </ul>
      <details>
        <summary>查看评分与权重</summary>
        <div className="report-chart-table">
          <table>
            <thead>
              <tr>
                <th>维度</th>
                <th>权重</th>
                {data.series.map((series) => (
                  <th key={series.name}>{series.name}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.dimensions.map((dimension, index) => (
                <tr key={dimension}>
                  <th>{dimension}</th>
                  <td>{(data.weights[dimension] * 100).toFixed(1)}%</td>
                  {data.series.map((series) => (
                    <td key={series.name}>{series.values[index] ?? '未披露'}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}

export function ReportCharts({ report }: { report: ReportData }) {
  const data = assessmentData(report),
    prices = pricingData(report),
    sentiment = sentimentData(report);
  const scatter = scatterData(data);
  return (
    <section className="report-charts" aria-label="报告图表">
      <h2>数据图表</h2>
      <p className="report-chart-mobile-hint">可横向滚动查看完整图表</p>
      <Chart title="竞品能力雷达图" note="模型分析评分 0–5，依据检索内容评定；缺失评分不补零。">
        {data &&
        data.dimensions.length >= 3 &&
        data.series.some((series) => series.values.some((score) => score !== null)) ? (
          <Radar data={data} />
        ) : (
          <p>{emptyChart}</p>
        )}
      </Chart>
      <Chart
        title="定价对比"
        note="取已有套餐中同币种、同计费单位的最低付费金额；不同口径分图展示。"
      >
        {prices.groups.length ? (
          prices.groups.map((group) => (
            <div key={group.unit}>
              <h3>{group.unit}</h3>
              <Bars bars={group.bars} label={`定价对比 ${group.unit}`} />
            </div>
          ))
        ) : (
          <p>{emptyChart}</p>
        )}
        {prices.undisclosed.map((item) => (
          <p key={item.competitor_name}>
            {item.competitor_name}：未披露可比数值（{item.paid_entry}）
          </p>
        ))}
      </Chart>
      <Chart
        title="用户评价分布"
        note="未提供可比时间序列，展示去重后的评论级四分类计数，混合评价仅计一次。"
      >
        {sentiment.length ? (
          <Bars bars={sentiment} label="用户评价四分类分布" />
        ) : (
          <p>{emptyChart}</p>
        )}
      </Chart>
      <Chart
        title="竞品定位散点图"
        note={scatter ? `横轴：${scatter.x}；纵轴：${scatter.y}（均为 0–5 分）` : undefined}
      >
        {scatter ? (
          <svg role="img" aria-label="竞品定位散点图" viewBox="0 0 520 300">
            <path d="M50 20V250H485" fill="none" stroke="#94a3b8" />
            {[0, 1, 2, 3, 4, 5].map((tick) => (
              <g key={tick}>
                <text x={50 + tick * 78} y="272" textAnchor="middle">
                  {tick}
                </text>
                <text x="35" y={254 - tick * 42} textAnchor="end">
                  {tick}
                </text>
              </g>
            ))}
            {(() => {
              const slotCounts = new Map<string, number>();
              const slotSeen = new Map<string, number>();
              for (const pt of scatter.points) {
                const k = `${pt.x}:${pt.y}`;
                slotCounts.set(k, (slotCounts.get(k) ?? 0) + 1);
              }
              const placedBoxes: Array<{ x1: number; y1: number; x2: number; y2: number }> = [];
              return scatter.points.map((point) => {
                const k = `${point.x}:${point.y}`;
                const total = slotCounts.get(k) ?? 1;
                const slotIdx = slotSeen.get(k) ?? 0;
                slotSeen.set(k, slotIdx + 1);
                const dotShift = total > 1 ? (slotIdx - (total - 1) / 2) * 10 : 0;
                const cx = 50 + point.x * 78 + dotShift;
                const cy = 250 - point.y * 42;
                const labelWidth = Math.max(36, point.name.length * 7.5);
                const preferRight = point.x <= 3;
                const primaryX = preferRight ? cx + 9 : cx - 9;
                const primaryAnchor = preferRight ? ('start' as const) : ('end' as const);
                const altX = preferRight ? cx - 9 : cx + 9;
                const altAnchor = preferRight ? ('end' as const) : ('start' as const);
                const yOffsets =
                  slotIdx % 2 === 1 ? [18, -12, 34, -28, 50, -44] : [-12, 18, -28, 34, -44, 50];
                const candidates: Array<{ x: number; y: number; anchor: 'start' | 'end' }> = [
                  ...yOffsets.map((dy) => ({ x: primaryX, y: cy + dy, anchor: primaryAnchor })),
                  ...yOffsets.slice(0, 4).map((dy) => ({ x: altX, y: cy + dy, anchor: altAnchor })),
                ];
                let chosen = candidates[0];
                let minOverlap = Infinity;
                for (const cand of candidates) {
                  const x1 = cand.anchor === 'start' ? cand.x : cand.x - labelWidth;
                  const x2 = x1 + labelWidth;
                  const y1 = cand.y - 12;
                  const y2 = cand.y + 2;
                  const overlapArea = placedBoxes.reduce((sum, b) => {
                    const ox = Math.max(0, Math.min(x2 + 4, b.x2) - Math.max(x1 - 4, b.x1));
                    const oy = Math.max(0, Math.min(y2 + 2, b.y2) - Math.max(y1 - 2, b.y1));
                    return sum + ox * oy;
                  }, 0);
                  if (overlapArea === 0) {
                    chosen = cand;
                    break;
                  }
                  if (overlapArea < minOverlap) {
                    minOverlap = overlapArea;
                    chosen = cand;
                  }
                }
                const bx1 = chosen.anchor === 'start' ? chosen.x : chosen.x - labelWidth;
                placedBoxes.push({
                  x1: bx1,
                  y1: chosen.y - 12,
                  x2: bx1 + labelWidth,
                  y2: chosen.y + 2,
                });
                return (
                  <g key={point.name}>
                    <circle
                      data-chart-point={point.name}
                      cx={cx}
                      cy={cy}
                      r="6"
                      fill={chartColors[point.color % chartColors.length]}
                    >
                      <title>
                        {point.name} · {scatter.x}：{point.x} · {scatter.y}：{point.y}
                      </title>
                    </circle>
                    <text x={chosen.x} y={chosen.y} textAnchor={chosen.anchor}>
                      {point.name}
                    </text>
                  </g>
                );
              });
            })()}
          </svg>
        ) : (
          <p>{emptyChart}：缺少两个共同评分维度，已省略散点。</p>
        )}
      </Chart>
    </section>
  );
}
