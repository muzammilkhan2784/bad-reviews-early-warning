import { useEffect, useRef, useState } from 'react';
import { departmentName, percent } from './data';

// Amazon colours: navy, orange, teal links, red for problems.
const navy = '#232f3e';
const amber = '#febd69';
const grid = '#e7eaea';
const orange = '#ff9900';
const red = '#b12704';
const teal = '#007185';
const layoutBase = {
  paper_bgcolor: 'transparent', plot_bgcolor: 'transparent',
  font: { family: 'system-ui, sans-serif', size: 12, color: '#565959' },
  margin: { l: 165, r: 40, t: 15, b: 48 },
  xaxis: { gridcolor: grid, zeroline: false },
  yaxis: { automargin: true },
  hoverlabel: { bgcolor: '#131921', font: { color: '#fff' }, bordercolor: '#131921' },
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
    marker: { color: rows.map((r) => r.problem_share === largest ? orange : amber) },
    hovertemplate: '%{y}<br>%{x:.1%} of all reviews<extra></extra>',
  }];
  return <Chart traces={traces} height={304} label="Horizontal bars comparing department problem share"
    layout={{ bargap: 0.49, xaxis: { tickformat: '.0%', gridcolor: grid, range: [0, Math.max(largest * 1.27, 0.01)] } }} />;
}

// Months with very few reviews give noisy shares (1 of 2 = 50%), so they are left blank,
// and the view covers the most recent years, where every department has enough reviews.
const HEATMAP_MIN_REVIEWS = 100;
const HEATMAP_MONTHS = 96;

export function HeatmapChart({ monthly: allMonths }) {
  const everyMonth = [...new Set(allMonths.map((r) => r.month))].sort();
  const firstShown = everyMonth[Math.max(0, everyMonth.length - HEATMAP_MONTHS)];
  const monthly = allMonths.filter((r) => r.month >= firstShown);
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
      z: values.map((row) => row.map((v) => (v && v.n_reviews >= HEATMAP_MIN_REVIEWS ? v.problem_share : null))),
      customdata: values.map((row) => row.map((v) => v ? [v.n_problems, v.n_reviews] : [0, 0])),
      colorscale: [[0, '#fff8ec'], [0.35, '#febd69'], [0.65, '#ff9900'], [1, '#b12704']],
      xgap: 1, ygap: 4, zmin: 0,
      colorbar: { tickformat: '.0%', thickness: 11, outlinewidth: 0 },
      hoverongaps: false,
      hovertemplate: '%{y}<br>%{x|%b %Y}<br>%{z:.1%} · %{customdata[0]} of %{customdata[1]} reviews<extra></extra>',
    }]}
    layout={{ margin: { l: 175, r: 45, t: 10, b: 55 }, xaxis: { type: 'date', tickformat: '%b %Y', nticks: 12 } }} />;
}

export const palette = { navy, orange, red, teal };
const timing = [
  ['dead_on_arrival', 'Dead on arrival', '#131921'],
  ['early', 'Early failure', '#37475a'],
  ['durability', 'Durability', '#ff9900'],
  ['wear_out', 'Wear-out', '#febd69'],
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

// Two panels on one timeline instead of two lines on one chart with two scales:
// each line sits under its own heading, in its own color, with its own axis.
export function ProductChart({ history, alertDate }) {
  const dates = history.map((r) => r.date);
  const traces = [{
    type: 'scatter', mode: 'lines', name: 'Average star rating', x: dates, y: history.map((r) => (r.n_reviews_30d ? r.avg_rating_30d : null)),
    line: { color: teal, width: 2.5, shape: 'hv' }, hovertemplate: '%{y:.2f} stars<extra>Average rating, last 30 days</extra>',
  }, {
    type: 'scatter', mode: 'lines', name: 'Problem reviews', x: dates,
    y: history.map((r) => r.n_reviews_30d ? r.problem_share_30d : null), yaxis: 'y2', fill: 'tozeroy', fillcolor: 'rgba(190, 50, 20, 0.10)',
    line: { color: red, width: 2.5, shape: 'hv' }, hovertemplate: '%{y:.1%}<extra>Reviews reporting a problem, last 30 days</extra>',
  }];
  const heading = (y, text, color) => ({ x: 0, y, xref: 'paper', yref: 'paper', xanchor: 'left', yanchor: 'bottom',
    text: `<b>${text}</b>`, showarrow: false, font: { color, size: 14 } });
  const marker = alertDate ? {
    shapes: [[0.56, 1], [0, 0.44]].map(([y0, y1]) => ({ type: 'line', x0: alertDate, x1: alertDate, y0, y1, yref: 'paper',
      line: { color: orange, dash: 'dot', width: 2.5 } })),
  } : {};
  const notes = [
    heading(1.02, 'BLUE: average star rating (last 30 days)', teal),
    heading(0.46, 'RED: share of reviews saying it broke or is unsafe (last 30 days)', red),
    ...(alertDate ? [{ x: alertDate, y: 0.56, yref: 'paper', xanchor: 'left', yanchor: 'bottom', xshift: 6,
      text: '<b>Our alert</b>', showarrow: false, font: { color: '#a85f00', size: 13 }, bgcolor: 'rgba(255,255,255,0.85)' }] : []),
  ];
  // Open on the weeks before and the year after the first alert; the range buttons show more.
  const day = 86400000;
  const start = alertDate ? Math.max(Date.parse(alertDate) - 365 * day, Date.parse(dates[0]) - 7 * day) : undefined;
  const focus = alertDate ? [new Date(start).toISOString().slice(0, 10),
    new Date(Date.parse(alertDate) + 365 * day).toISOString().slice(0, 10)] : undefined;
  const shown = focus ? history.filter((r) => r.date >= focus[0] && r.date <= focus[1]) : history;
  const maxShare = Math.max(0.15, ...shown.map((r) => (r.n_reviews_30d >= 5 ? r.problem_share_30d : 0) || 0));
  return <Chart traces={traces} height={470} label="Two charts on one timeline: the average star rating in blue, and below it the share of reviews reporting a problem in red, with the first alert marked"
    layout={{ ...marker, annotations: notes, showlegend: false, hovermode: 'x unified', margin: { l: 54, r: 24, t: 34, b: 40 },
      xaxis: { type: 'date', gridcolor: grid, range: focus, anchor: 'y2' },
      yaxis: { domain: [0.56, 1], range: [0.9, 5.1], dtick: 1, ticksuffix: ' ★', gridcolor: grid },
      yaxis2: { domain: [0, 0.44], range: [0, Math.min(1, maxShare * 1.16)], tickformat: '.0%', gridcolor: grid, nticks: 5 } }} />;
}
