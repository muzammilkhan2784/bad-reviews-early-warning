import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import {
  AlertList, BigFinding, Empty, FactLine, Figure, LoadState, Note, OutcomeSummary, PageHeader, QuoteCard, RepairNote,
  RuleSteps, Section, ShareBar,
} from './components';
import {
  backtest, badReviewCount, complaintTypes, exampleAsin, recallCheck, recalledModel, recallReview, rule as defaultRule, actionCardCount,
} from './findings';
import {
  cleanText, clip, dateLabel, departmentName, number, outcomeOf, percent, rankDepartments, SLIPPING_TEXT, stars, storyOf,
  usualLabel, useApi, useNarrow, useTitle,
} from './data';
import { darkestCells, DepartmentChart, HEAT_COLORS, HEATMAP_MIN_REVIEWS, HeatmapChart, knownCount, StoryChart, TimingChart, timingBuckets } from './charts';

/* ---------- 1. Overview ---------- */

export function Overview() {
  const aggregate = useApi('/departments');
  const latest = useApi('/alerts?limit=6');
  const live = useApi('/live');
  const narrow = useNarrow();
  const rule = { ...defaultRule, ...(live.data?.run?.rule || {}) };
  return <article className="article">
    <PageHeader kicker="Final project · December 2026" title="Can bad reviews warn us before the stars drop?"
      dek={`We read ${number(badReviewCount)} one- and two-star Amazon reviews to spot products that start breaking before their star rating shows it.`} />

    <BigFinding />

    <FactLine items={[
      { value: `${backtest.medianLeadDays} days`, text: 'median warning, for the 1 in 5 alerts where the rating did fall' },
      { value: `${backtest.ratingAtFlag.toFixed(1)}★`, text: `typical star rating when we flagged; a stars-only rule waits until ${backtest.starOnlyRatingAtFlag}★` },
      { value: number(backtest.flagged), text: 'products flagged' },
    ]} />

    <Section kicker="How the alert works">
      <h2 className="headline">One rule, four steps</h2>
      <RuleSteps rule={rule} />
    </Section>

    <ExampleProduct narrow={narrow} />

    <Section kicker="Where">
      <LoadState result={aggregate}>{({ summary }) => {
        const ranked = rankDepartments(summary);
        const top = ranked[0];
        const total = summary.reduce((n, r) => n + r.n_reviews, 0);
        const headline = `${departmentName(top.department)} gets the most “it broke” or “it’s unsafe” complaints`;
        return <Figure headline={headline}
          dek={`Share of each department's reviews that report a defect or safety problem. In ${departmentName(top.department)}, about ${Math.round(top.problem_share * 100)} of every 100 reviews do.`}
          note={`Based on ${number(total)} reviews of all star ratings, 2003–2023. A review counts as a problem when it is 1–2★ and our word lists tag it as a defect or safety complaint.`}>
          <DepartmentChart ranked={ranked} narrow={narrow} label={headline} />
          <Link className="more-link" to="/heatmap">See how it changes month by month →</Link>
        </Figure>;
      }}</LoadState>
    </Section>

    <Section kicker="What people complain about">
      <ComplaintMix />
    </Section>

    <Section kicker="Latest flags">
      <h2 className="headline">The last products we flagged before the data ends (2023)</h2>
      <p className="dek">Open one to see its story.</p>
      <LoadState result={latest}>{(rows) => <AlertList rows={rows} label="Latest flagged products" />}</LoadState>
      <Link className="more-link" to="/alerts">See all {number(backtest.flagged)} flagged products →</Link>
    </Section>
  </article>;
}

function ExampleProduct({ narrow }) {
  const example = useApi(`/products/${exampleAsin}/outcome`);
  const product = useApi(`/products/${exampleAsin}`);
  const story = storyOf(example.data);
  const history = product.data?.history;
  return <Section kicker="See one in action" className="example">
    <div className="example-grid">
      <div>
        <p className="example-story">{story || (example.error ? '' : 'Loading the example…')}</p>
        <Link className="more-link" to={`/products/${exampleAsin}`}>Read this product’s full story →</Link>
      </div>
      {history?.length > 0 && example.data?.found && <div className="example-chart">
        <StoryChart history={history} outcome={example.data} alertDate={product.data.alert_date} narrow={narrow} compact
          label="Small chart of the example product: its rating and complaint share around the alert" />
        <p className="note">Line: overall star rating. Bars: share of reviews saying it broke; orange when the alert rule was met.</p>
      </div>}
    </div>
  </Section>;
}

function ComplaintMix() {
  const rows = complaintTypes;
  const max = Math.max(...rows.map((r) => r.pct));
  const owners = { vendor: 'Seller', amazon: 'Amazon' };
  return <Figure headline="About one in three bad reviews says the product broke"
    dek={`What the ${number(badReviewCount)} one- and two-star reviews complain about. Each review gets one type.`}
    note="Source: our word-list labels on all one- and two-star reviews. “Who fixes it”: Amazon handles delivery and packaging; the seller or brand handles the product.">
    <ol className="mix">
      <li className="mix-head" aria-hidden="true">
        <span>Complaint type</span><span className="mix-head-share">Share of bad reviews</span><span>Who fixes it</span>
      </li>
      {rows.map((r) => <li key={r.id} className={r.id === 'other' ? 'mix-other' : ''}>
        <div className="mix-name">
          <strong>{r.name}</strong>
          <span>{r.plain}</span>
        </div>
        <div className="mix-bar">
          <ShareBar value={r.pct} max={max} tone={r.id === 'defect' ? 'alert' : r.id === 'safety' ? 'danger' : r.id === 'other' ? 'faint' : 'base'} />
          <span className="mix-pct">{r.pct.toFixed(1)}%</span>
        </div>
        <div className="mix-owner"><span className="cell-label">Who fixes it</span>{r.owner ? owners[r.owner] : <span className="muted">—</span>}</div>
      </li>)}
    </ol>
  </Figure>;
}

/* ---------- 2. Heatmap ---------- */

const monthLabel = (month) => new Date(`${month}-01T12:00:00Z`).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' });

export function Heatmap() {
  const aggregate = useApi('/departments');
  const narrow = useNarrow();
  return <article className="article">
    <LoadState result={aggregate}>{({ summary, monthly }) => {
      const order = rankDepartments(summary).map((r) => r.department);
      const topName = departmentName(order[0]);
      const span = narrow ? 24 : 96;
      const allMonths = [...new Set(monthly.map((r) => r.month))].sort();
      const months = allMonths.slice(-span);
      // One colour scale for every screen size, worked out from all months.
      const trusted = monthly.filter((r) => r.n_reviews >= HEATMAP_MIN_REVIEWS);
      const zmax = Math.max(0.15, Math.ceil(Math.max(...trusted.map((r) => r.problem_share)) * 20) / 20);
      const ticks = Array.from({ length: Math.round(zmax * 20) + 1 }, (_, i) => i * 0.05);
      // How often the top department has the highest share, among months where 2+ departments have enough reviews.
      const byMonth = new Map();
      trusted.forEach((r) => byMonth.set(r.month, [...(byMonth.get(r.month) || []), r]));
      const contested = [...byMonth.values()].filter((list) => list.length >= 2);
      const topWins = contested.filter((list) => list.reduce((a, b) => (b.problem_share > a.problem_share ? b : a)).department === order[0]).length;
      const [darkest] = darkestCells(monthly);
      const headline = darkest.department === order[0]
        ? `${topName} has the highest share in most months. Its worst was ${monthLabel(darkest.month)}, at ${percent(darkest.problem_share, 0)}.`
        : `${topName} has the highest share in most months. The darkest square is ${departmentName(darkest.department)}, ${monthLabel(darkest.month)}.`;
      const lastMonth = allMonths.at(-1);
      return <>
        <PageHeader kicker="2 · Where" title={headline}
          dek={`Each square is one department in one month. Darker means more of that month's reviews said the product broke or is unsafe. ${topName} was the highest in ${topWins} of ${contested.length} months. In ${monthLabel(darkest.month)}, ${number(darkest.n_problems)} of ${number(darkest.n_reviews)} ${departmentName(darkest.department)} reviews (${percent(darkest.problem_share, 0)}) did.`} />
        <Figure note={<>Sorted by overall problem share, highest first. Outlined: the three darkest squares on screen. Blank = fewer than {HEATMAP_MIN_REVIEWS} reviews that month, too few to trust.
          {' '}Showing {monthLabel(months[0])} to {monthLabel(lastMonth)}{narrow ? ' (last 24 months on small screens)' : ''}. The data ends on 12 {monthLabel(lastMonth)}, so that last month is only partly there. Hover a square for the counts.</>}>
          <div className="heat-key" aria-hidden="true">
            <span className="key-title">Share of reviews saying it broke or is unsafe</span>
            <span className="heat-scale">
              <span className="heat-gradient" style={{ background: `linear-gradient(to right, ${HEAT_COLORS.join(', ')})` }} />
              <span className="heat-ticks">{ticks.map((t) => <span key={t} style={{ left: `${(100 * t) / zmax}%` }}>{Math.round(t * 100)}%</span>)}</span>
            </span>
            <span className="key-blank"><span className="swatch blank" />Blank: too few reviews</span>
          </div>
          <HeatmapChart monthly={monthly} order={order} narrow={narrow} zmax={zmax} label={headline} />
        </Figure>
      </>;
    }}</LoadState>
  </article>;
}

/* ---------- 3. Timing ---------- */

export function Timing() {
  const aggregate = useApi('/departments');
  const narrow = useNarrow();
  return <article className="article">
    <LoadState result={aggregate}>{({ summary, failure_timing: timing }) => {
      const order = rankDepartments(summary).map((r) => r.department);
      const rows = order.map((id) => timing.find((r) => r.department === id)).filter(Boolean);
      // Most common time to fail, department by department.
      const leader = (r) => timingBuckets.reduce((best, b) => (r[b.id] > r[best.id] ? b : best));
      const leaders = rows.map((r) => [r, leader(r)]);
      const counts = timingBuckets.map((b) => [b, leaders.filter(([, l]) => l.id === b.id).length]);
      const [main, mainCount] = counts.reduce((best, item) => (item[1] > best[1] ? item : best));
      const others = leaders.filter(([, l]) => l.id !== main.id);
      const known = rows.reduce((n, r) => n + knownCount(r), 0);
      const all = known + rows.reduce((n, r) => n + r.unknown, 0);
      const headline = mainCount === rows.length
        ? `In every department, the most common time to fail is ${main.short}.`
        : `In ${mainCount} of ${rows.length} departments, the most common time to fail is ${main.short}.${others.length === 1
          ? ` In ${departmentName(others[0][0].department)} it's ${others[0][1].short}.` : ''}`;
      if (!known) return <Empty title="No complaints say when the product failed yet." />;
      return <>
        <PageHeader kicker="3 · When it breaks" title={headline}
          dek="Most complaints never say when the product failed. These bars count only the ones that do. Darker means sooner." />
        <Figure note={`${number(known)} of ${number(all)} defect and safety complaints (${percent(known / all, 0)}) say when it failed, for example “stopped after two weeks”. Each bar adds up to 100% of those. Sorted by overall problem share, highest first.`}>
          <ul className="key" aria-label="Colour key">
            {timingBuckets.map((b) => <li key={b.id}><span className="swatch" style={{ background: b.color }} />{b.name}</li>)}
          </ul>
          <TimingChart rows={rows} narrow={narrow} label={headline} />
        </Figure>
      </>;
    }}</LoadState>
  </article>;
}

/* ---------- 4. Flagged products ---------- */

const PAGE = 50;
const sorts = [
  ['newest', 'Newest flag', (a, b) => (b.alert_date || '').localeCompare(a.alert_date || '')],
  ['share', 'Highest problem share', (a, b) => b.problem_share_30d - a.problem_share_30d],
  ['warning', 'Longest warning', (a, b) => (b.lead_days ?? -1) - (a.lead_days ?? -1)],
];

export function Alerts() {
  const result = useApi('/alerts?limit=500');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState('newest');
  const [shown, setShown] = useState(PAGE);
  const count = result.data?.length ?? backtest.flagged;
  const rows = useMemo(() => {
    if (!result.data) return [];
    const words = query.trim().toLowerCase();
    const found = words ? result.data.filter((r) => `${r.product_title} ${r.store} ${r.parent_asin}`.toLowerCase().includes(words)) : result.data;
    return [...found].sort(sorts.find(([id]) => id === sort)[2]);
  }, [result.data, query, sort]);
  return <article className="article">
    <PageHeader kicker="4 · Flagged products" title={`${number(count)} products were flagged`}
      dek="Flagged means that in 30 days, the share of reviews saying it broke or is unsafe reached at least twice its usual level (the product's own past share, or its department's if that is higher). Most flagged products did not drop in rating afterwards, and that is expected: about 1 in 5 did, compared with 1 in 9 by chance." />
    {result.data && <OutcomeSummary rows={result.data} />}
    <div className="controls">
      <label className="search">
        <span className="sr-only">Search product names</span>
        <input type="search" placeholder="Search product names" value={query} onChange={(e) => { setQuery(e.target.value); setShown(PAGE); }} />
      </label>
      <div className="sort" role="group" aria-label="Sort by">
        <span className="sort-label" aria-hidden="true">Sort</span>
        {sorts.map(([id, label]) => <button key={id} type="button" aria-pressed={sort === id}
          className={sort === id ? 'on' : ''} onClick={() => { setSort(id); setShown(PAGE); }}>{label}</button>)}
      </div>
    </div>
    <LoadState result={result}>{() => <>
      <p className="count-line">{query ? `${rows.length} of ${number(count)} products match “${query}”. ` : ''}{rows.length ? `Showing ${number(Math.min(shown, rows.length))} of ${number(rows.length)}, ${sorts.find(([id]) => id === sort)[1].toLowerCase()} first.` : ''}</p>
      {rows.length ? <>
        <AlertList rows={rows.slice(0, shown)} />
        {rows.length > shown && <button type="button" className="show-more" onClick={() => setShown(shown + PAGE)}>
          Show {Math.min(PAGE, rows.length - shown)} more ({number(rows.length - shown)} left)
        </button>}
      </> : <Empty title="No product names match that search." next="Try one word, such as a brand or “charger”." />}
    </>}</LoadState>
  </article>;
}

/* ---------- Product ---------- */

export function Product() {
  const { asin } = useParams();
  const navigate = useNavigate();
  const result = useApi(`/products/${encodeURIComponent(asin)}`);
  const outcome = useApi(`/products/${encodeURIComponent(asin)}/outcome`);
  const narrow = useNarrow();
  const canGoBack = (window.history.state?.idx ?? 0) > 0;
  useTitle(result.data?.product ? clip(result.data.product.product_title || asin, 60) : result.status === 404 ? 'Product not found' : 'Product');
  return <article className="article">
    {canGoBack
      ? <button type="button" className="back-link" onClick={() => navigate(-1)}>← Back</button>
      : <Link className="back-link" to="/alerts">← All flagged products</Link>}
    <LoadState result={result} notFound={<Empty title="We couldn't find a product with that ID."
      why={`“${asin}” is not one of the products in our sample.`} next={<Link to="/alerts">See all flagged products</Link>} />}>
      {({ product, history, action_card: card, alert_date: alertDate }) => {
        const o = outcome.data?.found ? outcome.data : null;
        const atFlag = history.find((r) => r.date === alertDate) ?? history.findLast((r) => r.n_reviews_30d >= 10) ?? history.at(-1);
        const title = clip(product.product_title || asin, 90);
        const next = o ? outcomeOf(o) : null;
        const usual = usualLabel(o);
        const leadFact = !o ? null
          : next.kind === 'fell' ? { value: `${o.lead_days} days`, text: 'warning before the overall rating fell' }
            : next.kind === 'unknown' ? { value: 'Too soon', text: 'less than a year of data came after the flag' }
              : { value: 'No fall', text: `the rating did not fall ${backtest.dropStars}★ within a year of the flag` };
        if (leadFact && next.slipping) leadFact.text += `; it ${SLIPPING_TEXT} when flagged`;
        const facts = [
          o ? { value: stars(o.rating_at_flag), text: 'overall star rating when flagged, the number shoppers saw' }
            : { value: stars(atFlag?.avg_rating_30d), text: '30-day average when flagged' },
          atFlag?.n_reviews_30d && { value: percent(atFlag.problem_share_30d), text: `${atFlag.n_problem_30d} of ${atFlag.n_reviews_30d} reviews in 30 days said it broke or is unsafe${usual ? `, vs ${usual.text} ${percent(usual.value)}` : ''}` },
          leadFact,
        ].filter(Boolean);
        const headline = o?.lead_days != null
          ? `Complaints jumped ${o.lead_days} days before the rating fell`
          : 'Complaints and star rating around the alert';
        return <>
          <PageHeader kicker={`Flagged product · ${departmentName(product.department)}`} title={title}>
            <p className="asin">Amazon ID {asin} <span className="muted">(ASIN, Amazon’s product code){product.store ? ` · sold by ${product.store}` : ''}</span></p>
            {o && <p className="story">{storyOf(o)}</p>}
          </PageHeader>
          <FactLine items={facts} />
          {history.length ? <Figure kicker="The story in one chart" headline={headline}
            dek={`Top: the overall star rating shoppers saw, and the average of the last 30 days of reviews. Bottom: the share of the last 30 days' reviews saying it broke or is unsafe. Bars turn orange on days the alert rule was met: above the alert line, with at least ${defaultRule.min_reviews} reviews and ${defaultRule.min_problems} problem reviews.`}
            note={<>{usual ? `“Usual” here is ${usual.whose === 'department' ? `the department's normal share (${percent(usual.value)}), because it was higher than this product's own` : `this product's own normal share (${percent(usual.value)}), because it was higher than its department's`} on the day of the alert. ` : ''}
              “Rating fell” marks the day the overall rating was {backtest.dropStars} stars below where it was at the flag. The stars-only rule is a simpler alert that watches the rating alone.
              Days with fewer than 5 reviews in the last 30 days have no bar, and fewer than 3 no 30-day average, because a single review would swing them.</>}>
            <StoryChart history={history} outcome={o} alertDate={alertDate} narrow={narrow} label={headline} />
          </Figure> : <Empty title="This product has no saved daily history." why="So there is no chart for it." />}

          <Section kicker="What to fix">
            <h2 className="headline">What the seller could change</h2>
            {card ? <RepairNote card={card} />
              : <Empty title="No repair note for this product yet."
                why={`Repair notes exist for ${actionCardCount} of the ${backtest.flagged} flagged products so far, and this isn't one of them yet.`}
                next="The complaints below show what buyers said." />}
          </Section>
          {history.length > 0 && <SimilarComplaints asin={asin} />}
        </>;
      }}
    </LoadState>
  </article>;
}

function SimilarComplaints({ asin }) {
  const evidence = useApi(`/products/${encodeURIComponent(asin)}/similar-complaints?limit=6`);
  return <Section kicker="In buyers’ words">
    <h2 className="headline">What buyers of this product said</h2>
    <p className="dek">The complaints closest in meaning to this product’s main problem. Found by meaning, not exact wording, using a vector search (Milvus) over its reviews.</p>
    <LoadState result={evidence} loading="Searching complaints…" errorText="The complaint search didn't answer. Try again in a moment."
      notFound={<Empty title="This product has no complaints to search." />}>{({ status, complaints }) => {
      if (status === 'not_indexed') return <Empty title="The complaint search isn't ready yet." why="Its index is still being built." />;
      if (!complaints.length) return <Empty title="No matching complaints were found." />;
      return <div className="quotes">{complaints.map((item) => <QuoteCard key={item.review_id} item={item} clean={cleanText} />)}</div>;
    }}</LoadState>
  </Section>;
}

/* ---------- 5. Live replay ---------- */

const eventTime = (id) => parseInt(String(id).slice(0, 8), 16) * 1000;

// Rows that arrived since the page opened stay highlighted for 3 seconds.
function useFresh(ids) {
  const seen = useRef(null);
  const [fresh, setFresh] = useState(() => new Set());
  const key = ids.join(',');
  useEffect(() => {
    if (!ids.length) return undefined;
    if (seen.current == null) {
      seen.current = new Set(ids);
      return undefined;
    }
    const added = ids.filter((id) => !seen.current.has(id));
    if (!added.length) return undefined;
    added.forEach((id) => seen.current.add(id));
    setFresh((old) => new Set([...old, ...added]));
    const timer = window.setTimeout(() => setFresh((old) => new Set([...old].filter((id) => !added.includes(id)))), 3000);
    return () => window.clearTimeout(timer);
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return fresh;
}

export function Live() {
  const result = useApi('/live', 2500);
  const alerts = result.data?.alerts || [];
  const fresh = useFresh(alerts.map((r) => r._id));
  return <article className="article">
    <PageHeader kicker="5 · Live replay" title="Reviews arriving, alerts firing"
      dek={<>We replay old Beauty &amp; Personal Care reviews through Kafka (a message queue) and Spark (which counts them as they arrive), as if they were coming in today.
        Alerts use the same rule as in <Link to="/">chapter 1</Link>: at least {defaultRule.ratio}× the usual share of “it broke” or “it’s unsafe” reviews in {defaultRule.window_days} days, with at least {defaultRule.min_reviews} reviews and {defaultRule.min_problems} problem reviews.</>} />
    <LoadState result={result}>{({ status, run }) => {
      const newest = alerts[0];
      const recent = newest && Date.now() - eventTime(newest._id) < 120000;
      const state = status === 'unavailable' ? 'Not connected'
        : recent ? 'Running'
          : status === 'replaying' && newest ? 'No new alerts in the last 2 minutes'
            : status === 'replaying' ? 'Running, waiting for the first alert' : 'Not running: showing the last run';
      const groups = [];
      const byProduct = new Map();
      for (const row of alerts) {
        const group = byProduct.get(row.parent_asin);
        if (group) group.earlier += 1;
        else {
          const item = { row, earlier: 0 };
          byProduct.set(row.parent_asin, item);
          groups.push(item);
        }
      }
      return <>
        <div className="status-strip">
          <span className={`status ${recent ? 'running' : ''}`}><span className="status-dot" aria-hidden="true" />{state}</span>
          {run && <>
            <span>Replay date <strong>{newest ? dateLabel(newest.date) : dateLabel(run.start)}</strong> <span className="muted">(review dates, not today)</span></span>
            {run.products_in_history != null && <span><strong>{number(run.products_in_history)}</strong> products watched</span>}
            {run.dept_normal != null && <span>Department usual <strong>{percent(run.dept_normal)}</strong></span>}
          </>}
        </div>
        {!alerts.length ? <Empty title="The replay isn't running right now."
          why="When it runs, each new alert appears here within seconds." />
          : <ol className="livelog" aria-live="polite">
            {groups.map(({ row, earlier }) => {
              const usual = usualLabel(row);
              return <li key={row._id} className={fresh.has(row._id) ? 'fresh' : ''}>
                <time className="log-time" dateTime={row.date}>{dateLabel(row.date)}</time>
                <div className="log-body">
                  <Link className="log-title" to={`/products/${encodeURIComponent(row.parent_asin)}`}>{clip(row.product_title, 110) || row.parent_asin}</Link>
                  <p className="log-facts"><span className="alert-dot" aria-hidden="true" />Alert · <strong>{row.n_problem_30d} of {row.n_reviews_30d} reviews ({percent(row.problem_share_30d, 0)})</strong> said it broke or is unsafe
                    {usual ? <> · {usual.whose === 'department' ? 'department usual' : 'its usual'} {percent(usual.value)}</> : null}
                    {earlier > 0 && <span className="earlier"> · +{earlier} earlier {earlier === 1 ? 'alert' : 'alerts'}</span>}</p>
                  {row.last_problem && <p className="log-quote">“{clip(cleanText(row.last_problem), 180)}”</p>}
                </div>
              </li>;
            })}
          </ol>}
      </>;
    }}</LoadState>
  </article>;
}

/* ---------- 6. Recalls ---------- */

const modelWord = (title) => (title || '').split(/[\s,()]+/).find((w) => /^[A-Za-z]{1,3}\d{1,3}$/.test(w));
const methodText = (row) => {
  if (row.match_method === 'brand + model') {
    const word = modelWord(row.product_title);
    return word ? `Same brand (${row.store}), model word “${word}”` : `Same brand (${row.store}) and model`;
  }
  if (row.match_method === 'brand + product name') return `Same brand (${row.store}) and product name`;
  return row.match_method || '—';
};

export function Recalls() {
  const result = useApi('/recalls');
  return <article className="article">
    <PageHeader kicker="6 · Recall check" title="Did the alert catch products that were later recalled?" />
    <p className="answer">We can't tell yet with this sample.</p>
    <p className="body-text">We checked {number(recallCheck.recalls)} U.S. safety recalls (CPSC, {recallCheck.years}) against our products. Our sample holds only 0.3% of Amazon products, so just 3 listings were possible matches by brand and model name, all Lenovo ThinkPads and one 2018 fire recall.
      On a closer look none of them is the recalled model ({recalledModel}), so the sample has no real recalled products to test. Our alert never flagged them either. A fair test needs the full dataset.</p>
    <LoadState result={result}>{({ source, matches }) => {
      if (!source) return <Empty title="No recall check has been run for this data yet." next="Run python -m api.recalls to fill this table." />;
      if (!matches.length) return <Empty title="No product matched a recall." />;
      return <Section kicker={`The ${matches.length} possible matches`}>
        <div className="recall-table" role="table" aria-label="Products that matched a recall">
          <div className="recall-row recall-head" role="row">
            <span role="columnheader">Product</span><span role="columnheader">Recall</span>
            <span role="columnheader">Possible match, and our check</span><span role="columnheader">Our alert</span>
          </div>
          {matches.map((row) => <div className={`recall-row ${recallReview[row.parent_asin] ? 'recall-wrong' : ''}`} role="row" key={`${row.parent_asin}:${row.recall_id}`}>
            <span role="cell"><span className="cell-label">Product</span>
              {row.alert_date ? <Link to={`/products/${encodeURIComponent(row.parent_asin)}`}>{clip(row.product_title, 90)}</Link>
                : <span className="plain-title">{clip(row.product_title, 90)}</span>}
            </span>
            <span role="cell"><span className="cell-label">Recall</span>
              <span>{row.recall_title}</span>
              <span className="small">{row.recall_url
                ? <a href={row.recall_url} target="_blank" rel="noreferrer" aria-label={`CPSC recall notice, ${dateLabel(row.recall_date)} (opens in a new tab)`}>CPSC notice, {dateLabel(row.recall_date)} ↗</a>
                : dateLabel(row.recall_date)}</span>
            </span>
            <span role="cell"><span className="cell-label">Match</span>
              <span>{methodText(row)}</span>
              {recallReview[row.parent_asin] && <span className="wrong-match">Likely a wrong match: {recallReview[row.parent_asin]}</span>}
            </span>
            <span role="cell"><span className="cell-label">Our alert</span>
              {row.alert_date ? `Flagged ${dateLabel(row.alert_date)}${row.lead_days != null ? `, ${Math.abs(row.lead_days)} days ${row.lead_days >= 0 ? 'before' : 'after'} the recall` : ''}` : 'Never flagged'}
            </span>
          </div>)}
        </div>
        <Note>Matching is by brand and model name, so it can be wrong; the grey notes are our own reading of each product title against the recall notice. <a href="/api/recalls.csv">Download the matches (CSV)</a></Note>
      </Section>;
    }}</LoadState>
  </article>;
}

