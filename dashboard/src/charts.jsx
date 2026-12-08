import { useEffect, useMemo, useRef, useState } from 'react';
import { addDays, departmentName, number, percent } from './data';

// Colour roles (mirrors the CSS variables in style.css).
export const C = {
  paper: '#faf8f5', ink: '#131921', ink2: '#5c5850', ink3: '#6f695f', rule: '#e6e1d8',
  base: '#c9c3b8', baseline: '#b3ada3', alert: '#ff9900', amber: '#febd69',
  warn: 'rgba(254, 189, 105, 0.35)', danger: '#b12704', link: '#007185', navy: '#131921',
};
const FONT = 'IBM Plex Sans, sans-serif';

const valueAxis = {
  gridcolor: C.rule, gridwidth: 1, zeroline: false, showline: false, ticks: '',
  tickfont: { size: 12, color: C.ink3 }, automargin: true,
};
// Category axes: no tick marks or axis line, and clear space between the label and the bars.
const categoryAxis = {
  ticks: '', showline: false, zeroline: false, showgrid: false, automargin: true,
  ticklabelstandoff: 12, tickfont: { size: 13, color: C.ink },
};

const layoutBase = {
  paper_bgcolor: 'rgba(0,0,0,0)', plot_bgcolor: 'rgba(0,0,0,0)',
  font: { family: FONT, size: 12, color: C.ink2 },
  margin: { l: 8, r: 56, t: 8, b: 36 },
  showlegend: false,
  xaxis: valueAxis,
  yaxis: valueAxis,
  hoverlabel: { bgcolor: C.navy, bordercolor: C.navy, align: 'left', font: { family: FONT, size: 13, color: '#ffffff' } },
};
const config = { displayModeBar: false, responsive: true, scrollZoom: false };
const staticConfig = { ...config, staticPlot: true };

// Deep-merge one level so a page's xaxis/yaxis settings add to the base instead of replacing it.
const NESTED = ['xaxis', 'yaxis', 'yaxis2', 'margin', 'font', 'hoverlabel'];
export function mergeLayout(base, layout) {
  const out = { ...base, ...layout };
  for (const key of NESTED) {
    const from = key === 'yaxis2' ? base.yaxis : base[key];
    if (layout[key] || base[key]) out[key] = { ...(from || {}), ...(layout[key] || {}) };
  }
  if (!layout.yaxis2) delete out.yaxis2;
  return out;
}

function Chart({ traces, layout, label, height, still = false }) {
  const element = useRef(null);
  const plotly = useRef(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        if (!plotly.current) plotly.current = (await import('plotly.js-cartesian-dist-min')).default;
        if (document.fonts?.ready) await document.fonts.ready;
        if (cancelled || !element.current) return;
        await plotly.current.react(element.current, traces, mergeLayout(layoutBase, { ...layout, height, autosize: true }), still ? staticConfig : config);
      } catch (reason) {
        if (!cancelled) setError(String(reason));
      }
    })();
    return () => { cancelled = true; };
  }, [traces, layout, height, still]);
  useEffect(() => {
    const chart = element.current;
    if (!chart) return undefined;
    const observer = new ResizeObserver(() => {
      if (plotly.current && chart.data && chart.clientWidth) plotly.current.Plots.resize(chart).catch(() => {});
    });
    observer.observe(chart);
    return () => {
      observer.disconnect();
      plotly.current?.purge(chart);
    };
  }, []);
  if (error) return <p className="note" title={error}>The chart could not be drawn.</p>;
  return <div ref={element} className="chart" role="img" aria-label={label} style={{ height }} />;
}

const shortName = (id, narrow) => {
  const name = departmentName(id);
  if (!narrow) return name;
  return name.replace('Clothing, Shoes & Jewelry', 'Clothing, Shoes<br>& Jewelry').replace('Beauty & Personal Care', 'Beauty &<br>Personal Care');
};

// Overview: one bar per department, highest first. Only the top department is orange.
export function DepartmentChart({ ranked, narrow, label }) {
  const { traces, layout } = useMemo(() => {
    const rows = [...ranked].reverse();
    const largest = Math.max(...rows.map((r) => r.problem_share));
    return {
      traces: [{
        type: 'bar', orientation: 'h',
        y: rows.map((r) => shortName(r.department, narrow)), x: rows.map((r) => r.problem_share),
        marker: { color: rows.map((r) => (r.problem_share === largest ? C.alert : C.base)) },
        texttemplate: ' %{x:.1%}', textposition: 'outside', cliponaxis: false,
        textfont: { size: 12, color: C.ink2, family: FONT },
        customdata: rows.map((r) => [departmentName(r.department), number(r.n_problems), number(r.n_reviews)]),
        hovertemplate: '%{x:.1%} of reviews said it broke or is unsafe<br>%{customdata[0]} · %{customdata[1]} of %{customdata[2]} reviews<extra></extra>',
      }],
      layout: {
        bargap: 0.38, margin: { l: 8, r: 64, t: 4, b: 4 },
        xaxis: { visible: false, range: [0, largest * 1.12] },
        yaxis: categoryAxis,
      },
    };
  }, [ranked, narrow]);
  return <Chart traces={traces} layout={layout} height={narrow ? 320 : 280} label={label} />;
}

// Months with very few reviews give noisy shares (1 of 2 = 50%), so they are left blank.
export const HEATMAP_MIN_REVIEWS = 100;

// The darkest squares (enough reviews only), highest first.
export function darkestCells(monthly, count = 3) {
  return monthly.filter((r) => r.n_reviews >= HEATMAP_MIN_REVIEWS)
    .sort((a, b) => b.problem_share - a.problem_share).slice(0, count);
}
export const HEAT_COLORS = ['#f3efe8', '#febd69', '#ff9900', '#9a5200'];
const monthName = (month) => new Date(`${month}-01T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' });
const nextMonth = (month) => {
  const d = new Date(`${month}-01T00:00:00Z`);
  d.setUTCMonth(d.getUTCMonth() + 1);
  return d.toISOString().slice(0, 10);
};

export function HeatmapChart({ monthly: allMonths, order, narrow, label, zmax }) {
  const { traces, layout } = useMemo(() => {
    const span = narrow ? 24 : 96;
    const everyMonth = [...new Set(allMonths.map((r) => r.month))].sort();
    const firstShown = everyMonth[Math.max(0, everyMonth.length - span)];
    const monthly = allMonths.filter((r) => r.month >= firstShown);
    const cursor = new Date(`${firstShown}-01T00:00:00Z`);
    const lastMonth = everyMonth.at(-1);
    const timeline = [];
    while (cursor.toISOString().slice(0, 7) <= lastMonth) {
      timeline.push(cursor.toISOString().slice(0, 10));
      cursor.setUTCMonth(cursor.getUTCMonth() + 1);
    }
    const lookup = new Map(monthly.map((r) => [`${r.department}:${r.month}`, r]));
    const names = order.map((id) => shortName(id, narrow));
    const cells = order.map((id) => timeline.map((month) => lookup.get(`${id}:${month.slice(0, 7)}`)));
    const gaps = { xgap: narrow ? 1 : 0, ygap: 2 };
    // Outline the darkest squares on screen and name the darkest one.
    const darkest = darkestCells(monthly).filter((r) => order.includes(r.department));
    const shapes = darkest.map((r) => {
      const row = order.indexOf(r.department);
      return { type: 'rect', x0: `${r.month}-01`, x1: nextMonth(r.month), y0: row - 0.5, y1: row + 0.5,
        line: { color: C.ink, width: 2 }, fillcolor: 'rgba(0,0,0,0)', layer: 'above' };
    });
    const plotHeight = (narrow ? 320 : 300) - 30 - 32;
    const rowPx = plotHeight / order.length;
    const annotations = darkest.slice(0, 1).map((r) => {
      const row = order.indexOf(r.department);
      const fromLeft = timeline.indexOf(`${r.month}-01`) / Math.max(1, timeline.length - 1);
      return {
        x: `${r.month}-15`, y: row, showarrow: true, arrowhead: 0, arrowwidth: 1, arrowcolor: C.ink, ax: 0,
        ay: -((row + 0.5) * rowPx + 12), xanchor: fromLeft > 0.8 ? 'right' : fromLeft < 0.2 ? 'left' : 'center',
        text: `<b>${percent(r.problem_share, 0)}</b> · ${departmentName(r.department)}, ${monthName(r.month)}`,
        font: { size: 12, color: C.ink, family: FONT }, bgcolor: C.paper, borderpad: 2,
      };
    });
    return {
      traces: [{
        // Paper-coloured cells behind the data, so blank months read as empty paper.
        type: 'heatmap', x: timeline, y: names, z: cells.map((row) => row.map(() => 1)),
        colorscale: [[0, C.paper], [1, C.paper]], showscale: false, hoverinfo: 'skip', ...gaps,
      }, {
        type: 'heatmap', x: timeline, y: names,
        z: cells.map((row) => row.map((v) => (v && v.n_reviews >= HEATMAP_MIN_REVIEWS ? v.problem_share : null))),
        customdata: cells.map((row, i) => row.map((v) => [departmentName(order[i]), v ? number(v.n_problems) : 0, v ? number(v.n_reviews) : 0])),
        colorscale: HEAT_COLORS.map((c, i) => [i / (HEAT_COLORS.length - 1), c]),
        zmin: 0, zmax, showscale: false, hoverongaps: false, ...gaps,
        hovertemplate: '%{z:.1%} of reviews said it broke or is unsafe<br>%{customdata[0]} · %{x|%b %Y} · %{customdata[1]} of %{customdata[2]} reviews<extra></extra>',
      }],
      layout: {
        plot_bgcolor: C.rule, margin: { l: 8, r: 8, t: 30, b: 32 }, shapes, annotations,
        xaxis: narrow
          ? { type: 'date', tickformat: '%b %Y', nticks: 4, tickangle: 0, showgrid: false, ticklabelstandoff: 6 }
          : { type: 'date', tickformat: '%Y', dtick: 'M12', ticklabelmode: 'period', tickangle: 0, showgrid: false, ticklabelstandoff: 6 },
        yaxis: { ...categoryAxis, autorange: 'reversed' },
      },
    };
  }, [allMonths, order, narrow, zmax]);
  return <Chart traces={traces} layout={layout} height={narrow ? 320 : 300} label={label} />;
}

// Buckets match classify/rules.py failure_bucket(): <7 days, <90 days, <=730 days, longer.
export const timingBuckets = [
  { id: 'dead_on_arrival', name: 'First week', short: 'the first week', phrase: 'in the first week', color: '#131921', text: '#ffffff' },
  { id: 'early', name: '1 week to 3 months', short: '1 week to 3 months', phrase: 'between 1 week and 3 months', color: '#3d4b5e', text: '#ffffff' },
  { id: 'durability', name: '3 months to 2 years', short: '3 months to 2 years', phrase: 'between 3 months and 2 years', color: '#8592a3', text: C.ink },
  { id: 'wear_out', name: 'After 2 years', short: 'after 2 years', phrase: 'after 2 years', color: C.base, text: C.ink },
];
export const knownCount = (row) => timingBuckets.reduce((sum, b) => sum + row[b.id], 0);

export function TimingChart({ rows, narrow, label }) {
  const { traces, layout } = useMemo(() => {
    const ordered = [...rows].reverse();
    const ticks = ordered.map((r) => {
      const known = knownCount(r);
      const cover = known + r.unknown ? known / (known + r.unknown) : 0;
      return `${shortName(r.department, narrow)}<br><span style="color:${C.ink3};font-size:11px">${Math.round(100 * cover)}% say when</span>`;
    });
    return {
      traces: timingBuckets.map((b) => {
        const shares = ordered.map((r) => (knownCount(r) ? r[b.id] / knownCount(r) : 0));
        return {
          type: 'bar', orientation: 'h', name: b.name, y: ticks, x: shares,
          marker: { color: b.color, line: { color: C.paper, width: 1 } },
          text: shares.map((s) => (s >= (narrow ? 0.12 : 0.08) ? percent(s, 0) : '')), textposition: 'inside', insidetextanchor: 'middle', textangle: 0,
          textfont: { size: 12, color: b.text, family: FONT }, constraintext: 'none',
          customdata: ordered.map((r) => [departmentName(r.department), number(r[b.id]), number(knownCount(r))]),
          hovertemplate: `%{x:.0%} failed ${b.phrase}<br>%{customdata[0]} · %{customdata[1]} of %{customdata[2]} complaints that say when<extra></extra>`,
        };
      }),
      layout: {
        barmode: 'stack', bargap: 0.34, margin: { l: 8, r: 8, t: 4, b: 4 },
        xaxis: { visible: false, range: [0, 1] },
        yaxis: categoryAxis,
      },
    };
  }, [rows, narrow]);
  return <Chart traces={traces} layout={layout} height={narrow ? 340 : 330} label={label} />;
}

const DAY = 86400000;
const latestOnOrBefore = (rows, date) => rows.findLast((r) => r.date <= date);
const fraction = (date, x0, x1) => (Date.parse(date) - Date.parse(x0)) / (Date.parse(x1) - Date.parse(x0));
const MIN_BAR_REVIEWS = 5;
const MIN_STAR_REVIEWS = 3;

// Product story: stars on top, problem share below, sharing one time axis.
// compact = the small, non-interactive copy used on the overview page.
export function StoryChart({ history, outcome, alertDate, narrow, compact = false, label }) {
  const small = narrow || compact;
  const { traces, layout, legend } = useMemo(() => {
    const flag = outcome?.flag_date || alertDate;
    const fall = outcome?.fall_date;
    const starOnly = outcome?.star_only_date;
    const baseline = outcome?.baseline_share;
    const overall = (outcome?.overall_rating || []).map(([date, rating]) => ({ date, rating }));
    const first = history[0].date;
    const lastEvent = [fall, starOnly, flag && addDays(flag, 120)].filter(Boolean).sort().at(-1) || history.at(-1).date;
    const x0 = addDays(first, -15);
    const x1 = addDays(lastEvent, 60);
    const inRange = (r) => r.date >= x0 && r.date <= x1;
    const shown = history.filter(inRange);
    const dates = history.map((r) => r.date);
    const widths = history.map((r, i) => {
      const next = history[i + 1]?.date || addDays(r.date, 1);
      return Math.min(Date.parse(next) - Date.parse(r.date), 30 * DAY);
    });
    const alertLine = baseline != null ? 2 * baseline : null;
    // Too few reviews give noisy values (1 of 1 = 100%), so those days are left out.
    const avg30 = (r) => (r.n_reviews_30d >= MIN_STAR_REVIEWS ? r.avg_rating_30d : null);
    const share30 = (r) => (r.n_reviews_30d >= MIN_BAR_REVIEWS ? r.problem_share_30d : null);
    const ruleMet = (r) => alertLine && r.problem_share_30d >= alertLine && r.n_reviews_30d >= 10 && r.n_problem_30d >= 3;
    const ratings = [...shown.map(avg30), ...overall.filter(inRange).map((r) => r.rating)].filter((v) => v != null);
    const low = Math.max(1, Math.floor((Math.min(...ratings, 4) - 0.25) * 2) / 2);
    const maxShare = Math.max(0.1, alertLine ? alertLine * 1.3 : 0, ...shown.map((r) => share30(r) || 0));
    const shareTop = maxShare * 1.15;
    const top = [0.5, 1];
    const bottom = [0, 0.36];
    const fallPoint = fall && (overall.length ? latestOnOrBefore(overall, fall) : null);
    const flagPoint = flag && (overall.length ? latestOnOrBefore(overall, flag) : null);

    const t = [];
    if (overall.length) {
      t.push({
        type: 'scatter', mode: 'lines', x: dates, y: history.map(avg30),
        line: { color: '#aaa499', width: 1.25, shape: 'hv' }, connectgaps: false, name: '30-day average',
        hovertemplate: '%{y:.2f}★ average of the last 30 days of reviews<extra></extra>',
      }, {
        type: 'scatter', mode: 'lines', x: overall.map((r) => r.date), y: overall.map((r) => r.rating),
        line: { color: C.ink, width: 2.5, shape: 'hv' }, name: 'Overall rating',
        hovertemplate: '%{y:.2f}★ overall rating (all reviews so far)<extra></extra>',
      });
    } else {
      t.push({
        type: 'scatter', mode: 'lines', x: dates, y: history.map(avg30),
        line: { color: C.ink, width: 2, shape: 'hv' }, connectgaps: false, name: '30-day average',
        hovertemplate: '%{y:.2f}★ average of the last 30 days of reviews<extra></extra>',
      });
    }
    t.push({
      type: 'bar', x: dates, y: history.map(share30), yaxis: 'y2',
      width: widths, offset: 0, name: 'Problem share',
      marker: { color: history.map((r) => (ruleMet(r) ? C.alert : C.base)) },
      customdata: history.map((r) => [r.n_problem_30d, r.n_reviews_30d]),
      hovertemplate: '%{y:.0%} said it broke or is unsafe (%{customdata[0]} of %{customdata[1]} reviews in 30 days)<extra></extra>',
    });
    const dots = [flagPoint && { ...flagPoint, color: C.ink }, fallPoint && { ...fallPoint, color: C.danger }].filter(Boolean);
    if (dots.length) {
      t.push({
        type: 'scatter', mode: 'markers', x: dots.map((d) => d.date), y: dots.map((d) => d.rating), hoverinfo: 'skip',
        marker: { color: dots.map((d) => d.color), size: 9, line: { color: C.paper, width: 2 } },
      });
    }

    const shapes = [];
    const notes = [];
    const text = { showarrow: false, font: { size: 12, color: C.ink2, family: FONT }, borderpad: 2 };
    const masked = { ...text, bgcolor: 'rgba(250,248,245,.92)' };
    // Vertical marks are drawn once per panel, so the gap between panels stays clear for labels.
    const vertical = (x, line) => ['y domain', 'y2 domain'].forEach((yref) => shapes.push({ type: 'line', x0: x, x1: x, yref, y0: 0, y1: 1, line }));
    if (flag && fall) {
      ['y domain', 'y2 domain'].forEach((yref) => shapes.push({ type: 'rect', layer: 'below', x0: flag, x1: fall, yref, y0: 0, y1: 1, fillcolor: C.warn, line: { width: 0 } }));
      const wide = fraction(fall, x0, x1) - fraction(flag, x0, x1) >= (small ? 0.3 : 0.09);
      notes.push(wide
        ? { ...text, x: new Date((Date.parse(flag) + Date.parse(fall)) / 2).toISOString().slice(0, 10), xanchor: 'center', yref: 'y domain', y: 0.02, yanchor: 'bottom',
          text: `<b>${outcome.lead_days} days</b><br>of warning`, font: { size: 12, color: C.ink, family: FONT } }
        : { ...masked, x: fall, xanchor: 'left', xshift: 6, yref: 'y domain', y: 0.02, yanchor: 'bottom',
          text: `<b>${outcome.lead_days} days</b> of warning`, font: { size: 12, color: C.ink, family: FONT } });
    }
    shapes.push({ type: 'line', xref: 'paper', x0: 0, x1: 1, yref: 'y2', y0: 0, y1: 0, line: { color: '#b3ada3', width: 1.5 } });
    if (baseline != null) {
      shapes.push({ type: 'line', xref: 'paper', x0: 0, x1: 1, yref: 'y2', y0: baseline, y1: baseline, line: { color: C.ink3, width: 1.5, dash: 'dot' } });
      shapes.push({ type: 'line', xref: 'paper', x0: 0, x1: 1, yref: 'y2', y0: alertLine, y1: alertLine, line: { color: C.ink, width: 1.5, dash: 'dash' } });
      if (!small) {
        // Wide screens: labels sit just right of the plot, at the end of each line.
        const close = baseline / shareTop < 0.12;
        const side = { ...text, xref: 'paper', x: 1, xanchor: 'left', xshift: 8, yref: 'y2', yanchor: 'middle' };
        if (close) {
          notes.push({ ...side, y: alertLine, text: `<b>alert line ${percent(alertLine, 0)}</b><br>= 2× usual ${percent(baseline, 0)}`, font: { size: 12, color: C.ink, family: FONT } });
        } else {
          notes.push({ ...side, y: alertLine, text: `<b>alert line ${percent(alertLine, 0)}</b> (2× usual)`, font: { size: 12, color: C.ink, family: FONT } });
          notes.push({ ...side, y: baseline, text: `usual ${percent(baseline, 0)}` });
        }
      }
    }
    // Event labels sit in the top margin, so they never cover the data.
    const above = { ...text, yref: 'paper', y: 1, yanchor: 'bottom', yshift: 4 };
    if (starOnly) {
      vertical(starOnly, { color: C.ink3, width: 1.5, dash: 'dash' });
      const f = fraction(starOnly, x0, x1);
      notes.push({ ...above, x: starOnly, xanchor: f > 0.85 ? 'right' : 'left', xshift: f > 0.85 ? 4 : -4, text: 'Stars-only rule' });
    }
    if (flag) {
      vertical(flag, { color: C.alert, width: 2.5 });
      const f = fraction(flag, x0, x1);
      notes.push({ ...above, x: flag, xanchor: f < 0.12 ? 'left' : 'right', xshift: f < 0.12 ? -4 : 4, text: '<b>Alert fired</b>', font: { size: 12, color: C.ink, family: FONT } });
    }
    if (fallPoint) {
      notes.push({ ...text, x: fall, xanchor: 'left', xshift: 4, y: fallPoint.rating, yanchor: 'top', yshift: -6,
        text: small ? `Fell to ${fallPoint.rating.toFixed(2)}★` : `Rating fell to ${fallPoint.rating.toFixed(2)}★`, font: { size: 12, color: C.danger, family: FONT } });
    }
    if (flagPoint) {
      notes.push({ ...text, x: flag, xanchor: 'right', xshift: -4, y: flagPoint.rating, yanchor: 'top', yshift: -6,
        text: `${flagPoint.rating.toFixed(2)}★`, font: { size: 12, color: C.ink, family: FONT } });
    }
    notes.push({ ...text, xref: 'paper', x: 0, xanchor: 'left', yref: 'y2 domain', y: 1, yanchor: 'bottom', yshift: 6,
      text: small ? 'Share saying it broke or is unsafe' : 'Share of reviews saying it broke or is unsafe (last 30 days)', font: { size: 12, color: C.ink2, family: FONT } });

    const legendItems = [
      overall.length && { key: 'line-ink', text: 'Overall star rating, the number shoppers saw' },
      { key: overall.length ? 'line-faint' : 'line-ink', text: 'Average of the last 30 days of reviews' },
      { key: 'bar-base', text: 'Share of the last 30 days’ reviews saying it broke or is unsafe' },
      alertLine && { key: 'bar-alert', text: 'Days the alert rule was met' },
      alertLine && { key: 'dash-ink', text: `Alert line: 2× usual (${percent(alertLine, 0)})` },
    ].filter(Boolean);

    return {
      legend: legendItems,
      traces: t,
      layout: {
        hovermode: compact ? false : 'x unified', bargap: 0, shapes, annotations: notes,
        margin: { l: 8, r: small ? 12 : 176, t: 30, b: 34 },
        xaxis: { type: 'date', range: [x0, x1], anchor: 'y2', showgrid: false, ticklabelstandoff: 8,
          tickformat: narrow ? '%b<br>%Y' : '%b %Y', nticks: narrow ? 5 : compact ? 6 : 9 },
        yaxis: { domain: top, range: [low, 5.1], dtick: low <= 2 ? 1 : 0.5, tickformat: '.1f', ticksuffix: '★', ticklabelstandoff: 10 },
        yaxis2: { domain: bottom, range: [0, shareTop], tickformat: '.0%', nticks: 3, ticklabelstandoff: 10 },
      },
    };
  }, [history, outcome, alertDate, small, compact]);
  return <>
    {!compact && <ul className="key story-key" aria-label="Chart key">
      {legend.map((item) => <li key={item.key}><span className={`mark ${item.key}`} aria-hidden="true" />{item.text}</li>)}
    </ul>}
    <Chart traces={traces} layout={layout} height={compact ? 320 : narrow ? 440 : 480} label={label} still={compact} />
  </>;
}
