import {
  Activity, ArrowLeft, ArrowRight, Bell, ChevronRight, CircleHelp, Clock3, Database, Download,
  Flame, LayoutGrid, Play, Radar, Radio, ShieldAlert, Square, SquareActivity, Star, TriangleAlert,
} from 'lucide-react';
import { Link, NavLink, Navigate, Route, Routes, useParams } from 'react-router-dom';
import { useEffect, useState } from 'react';
import { cleanText, dateLabel, departmentName, number, percent, pretty, useApi } from './data';
import { DepartmentChart, HeatmapChart, knownCount, ProductChart, TimingChart } from './charts';

const nav = [
  ['/', 'Overview', LayoutGrid],
  ['/heatmap', 'Monthly heatmap', Flame],
  ['/timing', 'Failure timing', Clock3],
  ['/alerts', 'Flagged products', ShieldAlert],
  ['/live', 'Live alert feed', Radio],
  ['/recalls', 'Recall checks', TriangleAlert],
];

function LoadState({ result, children, empty = 'No results available for this view.' }) {
  if (result.error) return <div role="alert" className="panel empty">{result.error}</div>;
  if (result.data == null) return <div role="status" className="panel empty">Loading…</div>;
  if (Array.isArray(result.data) && !result.data.length) return <div className="panel empty">{empty}</div>;
  return children(result.data);
}

function PageHeading({ label, title, description, action, className = '' }) {
  return (
    <header className={`page-heading ${className}`}>
      <div>
        {label && <div className="eyebrow">{label}</div>}
        <h1>{title}</h1>
        {description && <p>{description}</p>}
      </div>
      {action}
    </header>
  );
}

function Panel({ title, description, action, children, className = '' }) {
  return <section className={`panel ${className}`}>
    <div className="panel-heading">
      <div><h2>{title}</h2>{description && <p>{description}</p>}</div>
      {action}
    </div>
    {children}
  </section>;
}

function Metric({ label, value, detail, icon: Icon, alert }) {
  return (
    <section className="metric">
      <div className="metric-label"><span className={`metric-icon ${alert ? 'warning' : ''}`}><Icon size={17} /></span>{label}</div>
      <div className="metric-value">{value}</div>
      <div className="metric-detail">{detail}</div>
    </section>
  );
}

function AlertTable({ alerts }) {
  if (!alerts.length) return <p className="empty">No products match this view.</p>;
  return (
    <div className="table-scroll">
      <table>
        <thead><tr><th scope="col">Product</th><th scope="col">Department</th><th scope="col">First alert</th>
          <th scope="col" className="numeric">Problem share</th><th scope="col"><span className="sr-only">Details</span></th></tr></thead>
        <tbody>{alerts.map((row) => (
          <tr key={row.parent_asin}>
            <td><Link className="table-link" to={`/products/${encodeURIComponent(row.parent_asin)}`}>
              <strong>{row.product_title || row.parent_asin}</strong>
              <small>{row.store || row.parent_asin}</small>
            </Link></td>
            <td>{departmentName(row.department)}</td>
            <td>{dateLabel(row.alert_date)}</td>
            <td className="numeric"><span className="share-tag">{percent(row.problem_share_30d)}</span></td>
            <td><Link aria-label={`Open ${row.product_title || row.parent_asin}`} to={`/products/${encodeURIComponent(row.parent_asin)}`}><ChevronRight size={16} /></Link></td>
          </tr>
        ))}</tbody>
      </table>
    </div>
  );
}

const FEATURED = 'B07XC3NMS2'; // TCL TV, pinned first for the demo

function Overview() {
  const aggregate = useApi('/departments');
  const alerts = useApi('/alerts?limit=5');
  const featured = useApi('/alerts?limit=200&department=Electronics');
  const dataset = useApi('/dataset');
  return <>
    <PageHeading label="MARKETPLACE MONITOR" title="Department overview"
      description="Where defect and safety complaints are rising across Amazon reviews, before the star rating drops."
      action={<Link className="button primary" to="/alerts">View flagged products <ArrowRight size={16} /></Link>} />
    <LoadState result={aggregate}>{({ summary, monthly }) => {
      const total = summary.reduce((n, row) => n + row.n_reviews, 0);
      const problems = summary.reduce((n, row) => n + row.n_problems, 0);
      const peak = [...summary].sort((a, b) => b.problem_share - a.problem_share)[0];
      const periods = [...new Set(monthly.map((r) => r.month))].sort();
      return <>
        <div className="metrics">
          <Metric label="Reviews analyzed" value={number(total)} detail={`Across ${summary.length} departments`} icon={Database} />
          <Metric label="Quality problem share" value={percent(total ? problems / total : null)}
            detail={`${number(problems)} defect or safety complaints`} icon={Activity} />
          <Metric label="Highest problem share" value={percent(peak?.problem_share)}
            detail={peak ? departmentName(peak.department) : 'No department data'} icon={TriangleAlert} alert />
        </div>
        <Panel title="Quality problems by department"
          description="Share of all reviews classified as defect or safety complaints."
          action={periods.length > 0 && <span className="panel-tag"><Clock3 size={14} />{periods[0]} to {periods.at(-1)}</span>}>
          {summary.length ? <DepartmentChart summary={summary} /> : <p className="empty">No department reviews yet.</p>}
        </Panel>
      </>;
    }}</LoadState>
    <Panel title="Recently flagged products" description="Most recent first alerts and the 30-day problem share at detection."
      action={<Link className="text-link" to="/alerts">All alerts <ArrowRight size={15} /></Link>}>
      <LoadState result={alerts} empty="No products have been flagged yet.">{(items) => {
        const pinned = featured.data?.find((row) => row.parent_asin === FEATURED);
        const rows = pinned ? [pinned, ...items.filter((row) => row.parent_asin !== FEATURED).slice(0, 4)] : items;
        return <AlertTable alerts={rows} />;
      }}</LoadState>
    </Panel>
    {dataset.data?.mode === 'demo' && <p className="footnote"><CircleHelp size={15} /> This workspace is using synthetic reviews and alerts.</p>}
  </>;
}

function Heatmap() {
  const aggregate = useApi('/departments');
  return <>
    <PageHeading label="DEPARTMENT ANALYSIS" title="Monthly heatmap"
      description="Find months and departments with a higher concentration of quality complaints." />
    <Panel title="Quality problem share by month" description="Share of reviews that are defect or safety complaints, last 8 years. Months with fewer than 100 reviews are left blank. Hover over a cell for the counts.">
      <LoadState result={aggregate}>{({ monthly }) => monthly.length
        ? <HeatmapChart monthly={monthly} /> : <p className="empty">No monthly review data yet.</p>}</LoadState>
    </Panel>
  </>;
}

function Timing() {
  const aggregate = useApi('/departments');
  return <>
    <PageHeading label="DEPARTMENT ANALYSIS" title="Failure timing"
      description="Compare how soon defect and safety issues appear in each department." />
    <Panel title="Time to failure by department" description="Percentages use complaints that reported a time to failure.">
      <LoadState result={aggregate}>{({ failure_timing }) => failure_timing.some(knownCount)
        ? <TimingChart rows={failure_timing} /> : <p className="empty">No complaints with known timing yet.</p>}</LoadState>
    </Panel>
    <Panel title="Timing coverage" description="The share of defect and safety complaints that say when the failure happened.">
      <LoadState result={aggregate}>{({ failure_timing }) => (
        <div className="table-scroll">
          <table><thead><tr><th>Department</th><th className="numeric">Known timing</th>
            <th className="numeric">Unknown timing</th><th className="numeric">Coverage</th></tr></thead>
            <tbody>{failure_timing.map((row) => {
              const known = knownCount(row);
              return <tr key={row.department}><td>{departmentName(row.department)}</td><td className="numeric">{number(known)}</td>
                <td className="numeric">{number(row.unknown)}</td><td className="numeric">{percent((known + row.unknown) ? known / (known + row.unknown) : null)}</td></tr>;
            })}</tbody>
          </table>
        </div>
      )}</LoadState>
    </Panel>
  </>;
}

function Alerts() {
  const [department, setDepartment] = useState('');
  const aggregate = useApi('/departments');
  const alerts = useApi(`/alerts?limit=200${department ? `&department=${encodeURIComponent(department)}` : ''}`);
  return <>
    <PageHeading label="EARLY WARNING" title="Flagged products"
      description="Products whose share of defect or safety reviews jumped to at least twice their usual level. Open one to see its history and what to fix." />
    <Panel title="First alerts" description="Up to 200 products, ordered by most recent first alert."
      action={<label className="select-label"><span className="sr-only">Department</span>
        <select aria-label="Department" value={department} onChange={(event) => setDepartment(event.target.value)}>
          <option value="">All departments</option>
          {aggregate.data?.summary.map((r) => <option key={r.department} value={r.department}>{departmentName(r.department)}</option>)}
        </select></label>}>
      <LoadState result={alerts} empty="No products have been flagged in this department.">{(items) => <AlertTable alerts={items} />}</LoadState>
    </Panel>
  </>;
}

function Product() {
  const { asin } = useParams();
  const result = useApi(`/products/${encodeURIComponent(asin)}`);
  return <>
    <Link className="text-link back-link" to="/alerts"><ArrowLeft size={15} /> Flagged products</Link>
    <LoadState result={result}>{({ product, history, action_card: card, alert_date: alertDate }) => {
      // Show the numbers on the alert day: the latest window is often one or two reviews.
      const latest = history.find((r) => r.date === alertDate) ?? history.findLast((r) => r.n_reviews_30d >= 10) ?? history.at(-1);
      return <>
        <PageHeading label={departmentName(product.department).toUpperCase()}
          title={product.product_title || asin} description={[product.store, asin].filter(Boolean).join(' · ')} className="product-title" />
        <div className="metrics">
          <Metric label="First alert" value={dateLabel(alertDate)} detail="Date of first detection" icon={Bell} alert />
          <Metric label="Rating when flagged" value={latest?.avg_rating_30d?.toFixed(2) ?? '—'} detail="30-day average on the alert day" icon={Star} />
          <Metric label="Problem share when flagged" value={percent(latest?.problem_share_30d ?? product.problem_share_30d)}
            detail={latest?.n_reviews_30d ? `${latest.n_problem_30d} of ${latest.n_reviews_30d} reviews in 30 days` : 'Defect or safety reviews, 30 days'} icon={Activity} />
        </div>
        <Panel title="Rating and problem share" description="Top, in blue: how many stars buyers gave. Bottom, in red: how many of those reviews said it broke or is unsafe. When red jumps, we raise an alert.">
          {history.length ? <ProductChart history={history} alertDate={alertDate} />
            : <p className="empty">This live product has no imported batch history yet.</p>}
        </Panel>
        <Panel title="What to fix" description="Action card for the team responsible.">
          {card ? <div className="action-card">
            <dl className="details">
              <div><dt>Responsible team</dt><dd>{card.owner === 'amazon' ? 'Amazon' : card.owner === 'vendor' ? 'Seller' : '—'}</dd></div>
              <div><dt>Main complaint</dt><dd>{pretty(card.main_problem)}</dd></div>
              <div><dt>Failed part</dt><dd>{pretty(card.failed_part)}</dd></div>
              <div><dt>Failure timing</dt><dd>{pretty(card.failure_bucket)}</dd></div>
            </dl>
            <p className="recommendation">{checkHeadline[card.main_problem] && <strong>{checkHeadline[card.main_problem]} </strong>}{card.recommendation}</p>
            {Array.isArray(card.steps) && card.steps.length > 0 && <div className="fix-steps">
              <h4>What to do</h4>
              <ol>{card.steps.map((step) => <li key={step}>{step}</li>)}</ol>
            </div>}
            {card.quote && <blockquote className="fix-quote">“{card.quote}”<span>One buyer’s review</span></blockquote>}
            {card.written_by === 'llm' && <p className="fix-source">Written for this product from its own reviews, then checked: every number and the quote come from its data.</p>}
            {card.written_by === 'rules' && <p className="fix-source">Built by rules (no AI) from this product's numbers and the phrases its complaints repeat.</p>}
          </div> : <p className="empty">No defect or safety complaints about this product yet, so there is nothing to fix.</p>}
        </Panel>
        {history.length > 0 && <SimilarComplaints asin={asin} />}
      </>;
    }}</LoadState>
  </>;
}

const checkHeadline = {
  defect: 'Check the defect.',
  safety: 'Check the safety.',
  fit: 'Check the fit.',
  not_as_described: 'Check the listing.',
  expired: 'Check the stock dates.',
  fake: 'Check the supply chain.',
  price: 'Check the price.',
  packaging: 'Check the packaging.',
  shipping: 'Check the shipping.',
};

function SimilarComplaints({ asin }) {
  const evidence = useApi(`/products/${encodeURIComponent(asin)}/similar-complaints?limit=5`, 12000);
  return <Panel title="Similar complaints" description="Review excerpts ranked by similarity to that product’s main issue.">
    <LoadState result={evidence}>{({ status, complaints }) => {
      if (status === 'not_indexed') return <p className="empty">The vector index is still being prepared or has yet to be imported.</p>;
      if (!complaints.length) return <p className="empty">No matching complaints were found.</p>;
      return <ul className="evidence-list">
        {complaints.map((item) => <li key={item.review_id}>
          <strong>{item.title || pretty(item.complaint_type)}</strong>
          <p>{cleanText(item.text)}</p>
        </li>)}
      </ul>;
    }}</LoadState>
  </Panel>;
}

function useReplayControl() {
  const [control, setControl] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let timer;
    let alive = true;
    async function load() {
      try {
        const response = await fetch('/control/status', { cache: 'no-store' });
        if (alive) setControl(response.ok ? await response.json() : { phase: 'offline' });
      } catch {
        if (alive) setControl({ phase: 'offline' });
      }
      if (alive) timer = window.setTimeout(load, 1500);
    }
    load();
    return () => { alive = false; window.clearTimeout(timer); };
  }, []);
  async function send(action) {
    setBusy(true);
    try {
      const response = await fetch(`/control/${action}`, { method: 'POST' });
      if (response.ok) setControl(await response.json());
    } finally {
      setBusy(false);
    }
  }
  return { control, busy, start: () => send('start'), stop: () => send('stop') };
}

const replayPhase = {
  resetting: 'Clearing the feed and getting Spark ready…',
  replaying: 'Sending reviews through Kafka',
  pausing: 'Replay done, starting again shortly',
  stopping: 'Stopping…',
  stopped: 'Not running. Press Start live replay.',
  offline: 'Replay control is not reachable.',
};

function ReplayControl() {
  const { control, busy, start, stop } = useReplayControl();
  const phase = control?.phase || 'stopped';
  const running = ['resetting', 'replaying', 'pausing'].includes(phase);
  return <div className="replay-control">
    {running
      ? <button type="button" className="button secondary" onClick={stop} disabled={busy}><Square size={14} /> Stop replay</button>
      : <button type="button" className="button primary" onClick={start} disabled={busy || phase === 'offline' || phase === 'stopping'}><Play size={15} /> Start live replay</button>}
    <div className="replay-status" role="status">
      <strong>{running && <span className="badge-live" />} {replayPhase[phase] || phase}{running && control?.cycle ? ` · round ${control.cycle}` : ''}</strong>
      {phase === 'replaying' && control?.progress && <small>{control.progress}</small>}
      {phase === 'pausing' && control?.progress && <small>{control.progress}</small>}
      {control?.error && <small className="replay-error">{control.error}</small>}
    </div>
  </div>;
}

function Live() {
  const result = useApi('/live', 2500);
  return <>
    <PageHeading label="KAFKA REPLAY" title="Live alert feed"
      description="Watch alerts as historical reviews are replayed through Kafka and Spark. The replay runs on a loop until you stop it."
      action={<ReplayControl />} />
    <LoadState result={result}>{({ status, run, alerts }) => (
      <Panel title={run?.department ? departmentName(run.department) : 'Replay alerts'}
        description={run?.start ? `Replay starts ${dateLabel(run.start)}` : 'Updates every few seconds.'}
        action={<span className={`panel-tag ${status === 'replaying' ? 'active-tag' : ''}`}>{status === 'replaying' ? <span className="badge-live" /> : <Radio size={15} />}
          {status === 'replaying' ? 'Replay connected' : status === 'unavailable' ? 'Source unavailable' : 'Waiting for replay'}</span>}>
        {!alerts.length ? <p className="empty">
          {status === 'replaying' ? 'Waiting for the first alert.' : status === 'unavailable'
            ? 'The streaming MongoDB connection is unavailable.' : 'Start the Kafka replay to see alerts here.'}
        </p> : <div className="event-list">
          {alerts.map((row) => <article key={row._id} className="event">
            <span className="event-icon"><Bell size={17} /></span>
            <div>
              <Link to={`/products/${encodeURIComponent(row.parent_asin)}`} className="table-link">
                <strong>{row.product_title || row.parent_asin}</strong>
              </Link>
              <small>{dateLabel(row.date)} · {departmentName(row.department)}{row.n_reviews_30d ? ` · ${row.n_problem_30d} of ${row.n_reviews_30d} reviews in 30 days are problems (usual ${percent(row.baseline_share)})` : ''}</small>
              {row.last_problem && <p>{cleanText(row.last_problem)}</p>}
            </div>
            <span className="share-tag">{percent(row.problem_share_30d)}</span>
          </article>)}
        </div>}
      </Panel>
    )}</LoadState>
  </>;
}

const recallOutcomes = {
  before_recall: 'Alert before recall',
  same_day: 'Same-day alert',
  after_recall: 'Alert after recall',
  no_alert: 'No alert',
};

function Recalls() {
  const result = useApi('/recalls');
  return <>
    <PageHeading label="HISTORICAL VALIDATION" title="Recall checks"
      description="Compare first alert dates with U.S. Consumer Product Safety Commission recall dates." />
    <LoadState result={result}>{({ source, total, matches }) => (
      <Panel title="Product and recall matches"
        description={source === 'demo' ? 'Synthetic matches for demonstrating the date comparison.'
          : source ? `Showing ${number(matches.length)} of ${number(total)} candidate matches by brand and product name.`
          : 'Matches appear after a recall check runs for the active dataset.'}
        action={source && <a className="text-link" href="/api/recalls.csv"><Download size={15} /> Download CSV</a>}>
        {matches.length ? <div className="table-scroll">
          <table>
            <thead><tr><th>Product and brand</th><th>Recall date</th><th>First alert</th><th>Result</th><th className="numeric">Lead days</th></tr></thead>
            <tbody>{matches.map((row) => <tr key={`${row.parent_asin}:${row.recall_id}`}>
              <td>{row.alert_date ? <Link className="table-link" to={`/products/${encodeURIComponent(row.parent_asin)}`}>
                <strong>{row.product_title}</strong><small>{row.store}</small>
              </Link> : <span className="table-link"><strong>{row.product_title}</strong><small>{row.store}</small></span>}</td>
              <td>{row.recall_url ? <a className="text-link" href={row.recall_url} target="_blank" rel="noreferrer">
                {dateLabel(row.recall_date)}
              </a> : dateLabel(row.recall_date)}</td>
              <td>{dateLabel(row.alert_date)}</td>
              <td><span className={row.alert_before_recall ? 'panel-tag active-tag' : 'panel-tag'}>{recallOutcomes[row.outcome]}</span></td>
              <td className="numeric">{row.lead_days ?? '—'}</td>
            </tr>)}</tbody>
          </table>
        </div> : <p className="empty">{source ? 'No product and recall pairs matched.' : 'No completed recall check yet.'}</p>}
      </Panel>
    )}</LoadState>
  </>;
}

export function App() {
  const dataset = useApi('/dataset');
  return <div className="shell">
    <a href="#main" className="skip-link">Skip to content</a>
    <aside className="sidebar">
      <Link className="brand" to="/"><span className="brand-icon"><Radar size={23} /></span>
        <span>Review Signal<small>Product quality monitor</small></span>
      </Link>
      <nav aria-label="Main navigation">
        <div className="nav-label">WORKSPACE</div>
        {nav.map(([path, title, Icon]) => <NavLink key={path} to={path} end={path === '/'}>
          <Icon size={18} /><span>{title}</span>
        </NavLink>)}
      </nav>
      <div className="sidebar-footer"><SquareActivity size={17} /><span>Amazon Reviews 2023<small>NYU Big Data Project</small></span></div>
    </aside>
    <div className="workspace">
      <div className="topbar"><span>Amazon review analytics</span>
        {dataset.data && <span className="dataset-tag"><span />{dataset.data.mode === 'demo' ? 'Demo dataset' : 'Imported dataset'}</span>}
      </div>
      <main id="main" className="page">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/heatmap" element={<Heatmap />} />
          <Route path="/timing" element={<Timing />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/products/:asin" element={<Product />} />
          <Route path="/live" element={<Live />} />
          <Route path="/recalls" element={<Recalls />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  </div>;
}
