import { useEffect, useRef, useState } from 'react';
import { departmentName, percent } from './data';

const green = '#277665';
const mint = '#75ac96';
const grid = '#e8eeea';
const orange = '#be6b42';
const layoutBase = {
  paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
  font: { family: 'system-ui, sans-serif', size: 12, color: '#52635d' },
  margin: { l: 165, r: 40, t: 15, b: 48 },
  xaxis: { gridcolor: grid, zeroline: false },
  yaxis: { automargin: true },
  hoverlabel: { bgcolor: '#152b24', font: { color: '#fff' }, bordercolor: '#152b24' },
};
const config = { displayModeBar: false, responsive: true, scrollZoom: false };

function Chart({ traces, layout, label, height }) {
  const element = useRef(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    const chart = element.current;
    let cancelled = false;
    let plotly;
    let observer;
    import('plotly.js-cartesian-dist-min').then(async (module) => {
      if (cancelled) return;
      plotly = module.default;
      await plotly.react(chart, traces, { ...layoutBase, ...layout, height, autosize: true }, config);
      if (cancelled) return;
      observer = new ResizeObserver(() => {
        if (chart.clientWidth) plotly.Plots.resize(chart).catch(() => {});
      });
      observer.observe(chart);
    }).catch(() => { if (!cancelled) setError('The chart could not be loaded.'); });
    return () => {
      cancelled = true;
      observer?.disconnect();
      if (plotly) plotly.purge(chart);
    };
  }, [traces, layout, height]);
  return error ? <p role="alert" className="empty">{error}</p> : (
    <div ref={element} className="chart" aria-label={label} />
  );
}

export function DepartmentChart({ summary }) {
  const rows = [...summary].sort((a, b) => a.problem_share - b.problem_share);
  const largest = Math.max(...rows.map((r) => r.problem_share));
  const traces = [{
    type: 'bar', orientation: 'h', y: rows.map((r) => departmentName(r.department)),
    x: rows.map((r) => r.problem_share), text: rows.map((r) => percent(r.problem_share)),
    textposition: 'outside', cliponaxis: false,
    marker: { color: rows.map((r) => r.problem_share === largest ? green : mint) },
    hovertemplate: '%{y}<br>%{x:.1%} of all reviews<extra></extra>',
  }];
  return <Chart traces={traces} height={304} label="Horizontal bars comparing department problem share"
    layout={{ bargap: 0.49, xaxis: { tickformat: '.0%', gridcolor: grid, range: [0, Math.max(largest * 1.27, 0.01)] } }} />;
}

export function HeatmapChart({ monthly }) {
  const months = [...new Set(monthly.map((r) => r.month))].sort();
  const firstMonth = new Date(`${months[0]}-01T00:00:00Z`);
  const lastMonth = months.at(-1);
  const timeline = [];
  while (firstMonth.toISOString().slice(0, 7) <= lastMonth) {
    timeline.push(firstMonth.toISOString().slice(0, 10));
    firstMonth.setUTCMonth(firstMonth.getUTCMonth() + 1);
  }
  const names = [...new Set(monthly.map((r) => r.department))].reverse();
  const lookup = new Map(monthly.map((r) => [`${r.department}:${r.month}`, r]));
  const values = names.map((name) => timeline.map((month) => lookup.get(`${name}:${month.slice(0, 7)}`)));
  return <Chart height={350} label="Heatmap of problem share by month and department"
    traces={[{
      type: 'heatmap', x: timeline, y: names.map(departmentName),
      z: values.map((row) => row.map((v) => v?.problem_share ?? null)),
      customdata: values.map((row) => row.map((v) => v ? [v.n_problems, v.n_reviews] : [0, 0])),
      colorscale: [[0, '#edf5f0'], [0.4, '#a5cebb'], [0.7, '#4e9d85'], [1, '#185c4b']],
      xgap: 3, ygap: 4, zmin: 0,
      colorbar: { tickformat: '.0%', thickness: 11, outlinewidth: 0 },
      hoverongaps: false,
      hovertemplate: '%{y}<br>%{x|%b %Y}<br>%{z:.1%} · %{customdata[0]} of %{customdata[1]} reviews<extra></extra>',
    }]}
    layout={{ margin: { l: 175, r: 45, t: 10, b: 55 }, xaxis: { type: 'date', tickformat: '%b %Y', nticks: 12 } }} />;
}

const timing = [
  ['dead_on_arrival', 'Dead on arrival', '#285e50'],
  ['early', 'Early failure', '#488a76'],
  ['durability', 'Durability', '#84b29d'],
  ['wear_out', 'Wear-out', '#c4dace'],
];
export const knownCount = (row) => timing.reduce((sum, [id]) => sum + row[id], 0);

export function TimingChart({ rows }) {
  const ordered = [...rows].reverse();
  const traces = timing.map(([id, name, color]) => ({
    type: 'bar', orientation: 'h', name, marker: { color },
    y: ordered.map((r) => departmentName(r.department)),
    x: ordered.map((r) => knownCount(r) ? r[id] / knownCount(r) : null),
    customdata: ordered.map((r) => r[id]),
    hovertemplate: '%{y}<br>%{x:.1%} · %{customdata} complaints<extra>%{fullData.name}</extra>',
  }));
  return <Chart traces={traces} height={330} label="Timing breakdown for defect and safety complaints with known timing"
    layout={{ barmode: 'stack', bargap: 0.37, xaxis: { tickformat: '.0%', range: [0, 1], gridcolor: grid },
      legend: { orientation: 'h', x: 0, y: -0.23 }, margin: { l: 175, r: 35, t: 10, b: 80 } }} />;
}

export function ProductChart({ history, alertDate }) {
  const dates = history.map((r) => r.date);
  const traces = [{
    type: 'scatter', mode: 'lines', name: 'Average rating', x: dates, y: history.map((r) => r.avg_rating_30d),
    line: { color: green, width: 2.5 }, hovertemplate: '%{y:.2f} stars<extra>30-day average</extra>',
  }, {
    type: 'scatter', mode: 'lines', name: 'Problem share', x: dates,
    y: history.map((r) => r.n_reviews_30d ? r.problem_share_30d : null), yaxis: 'y2',
    line: { color: orange, width: 2.5 }, hovertemplate: '%{y:.1%}<extra>30-day problem share</extra>',
  }];
  const marker = alertDate ? {
    shapes: [{ type: 'line', x0: alertDate, x1: alertDate, y0: 0, y1: 1, yref: 'paper',
      line: { color: '#906d59', dash: 'dot', width: 1.5 } }],
    annotations: [{ x: alertDate, y: 1, yref: 'paper', text: 'First alert', showarrow: false, yshift: 12 }],
  } : {};
  const maxShare = Math.max(0.15, ...history.map((r) => r.problem_share_30d || 0));
  return <Chart traces={traces} height={360} label="Rolling star rating and problem share with first alert marker"
    layout={{ ...marker, hovermode: 'x unified', margin: { l: 54, r: 58, t: 30, b: 75 },
      xaxis: { type: 'date', gridcolor: grid },
      yaxis: { range: [0.9, 5.1], dtick: 1, title: { text: 'Stars' }, gridcolor: grid },
      yaxis2: { range: [0, Math.min(1, maxShare * 1.16)], tickformat: '.0%', side: 'right', overlaying: 'y', showgrid: false },
      legend: { orientation: 'h', x: 0, y: -0.24 } }} />;
}
