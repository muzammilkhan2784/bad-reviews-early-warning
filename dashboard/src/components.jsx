import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { backtest, classifierCheck } from './findings';
import { addDays, clip, dateLabel, departmentName, ERROR_TEXT, number, outcomeOf, percent, SLIPPING_TEXT } from './data';

export const chapters = [
  ['/', '1', 'The finding'],
  ['/heatmap', '2', 'Where'],
  ['/timing', '3', 'When it breaks'],
  ['/alerts', '4', 'Flagged products'],
  ['/live', '5', 'Live replay'],
  ['/recalls', '6', 'Recall check'],
];

export function Masthead() {
  const { pathname } = useLocation();
  const active = pathname.startsWith('/products/') ? '/alerts' : pathname;
  const strip = useRef(null);
  const chapter = chapters.find(([path]) => path === active);
  useEffect(() => {
    // Product pages set their own title (the product name).
    if (pathname.startsWith('/products/')) return;
    const name = chapter && chapter[0] !== '/' ? chapter[2] : null;
    document.title = name ? `${name} · Before the Bad Reviews Pile Up` : 'Before the Bad Reviews Pile Up';
  }, [pathname, chapter]);
  useEffect(() => {
    const link = strip.current?.querySelector('[aria-current="page"]');
    const row = strip.current;
    if (link && row && row.scrollWidth > row.clientWidth) {
      // Centre the current chapter so its neighbours show on both sides.
      row.scrollTo({ left: Math.max(0, link.offsetLeft - (row.clientWidth - link.offsetWidth) / 2), behavior: 'auto' });
    }
  }, [active]);
  return <header className="masthead">
    <div className="masthead-top">
      <div className="wrap masthead-row">
        <Link to="/" className="masthead-title">Before the Bad Reviews Pile Up</Link>
        <span className="masthead-course">NYU CS-GY 6513 · Big Data</span>
      </div>
    </div>
    <nav className="chapters" aria-label="Chapters">
      <div className="wrap chapters-row" ref={strip}>
        {chapters.map(([path, n, title]) => <Link key={path} to={path} aria-current={active === path ? 'page' : undefined}>
          <span className="chapter-n">{n}</span>{title}
        </Link>)}
      </div>
    </nav>
  </header>;
}

export function Footer() {
  return <footer className="footer">
    <div className="wrap">
      <p>Data: Amazon Reviews 2023 (McAuley Lab), a 0.3% sample of products with every review for each.
        Complaint types come from word lists run on the 1–2★ reviews. We checked them against {classifierCheck.handLabelled} reviews
        we labelled by hand: when the lists call a review a quality problem they are right {Math.round(classifierCheck.precision * 100)}% of
        the time (precision {classifierCheck.precision}), and they catch {Math.round(classifierCheck.recall * 100)}% of real ones (recall {classifierCheck.recall}).</p>
    </div>
  </footer>;
}

export function PageHeader({ kicker, title, dek, children }) {
  return <header className="page-header">
    {kicker && <div className="kicker">{kicker}</div>}
    <h1>{title}</h1>
    {dek && <p className="lede">{dek}</p>}
    {children}
  </header>;
}

export function Section({ kicker, children, className = '' }) {
  return <section className={`section ${className}`}>
    {kicker && <div className="kicker section-kicker">{kicker}</div>}
    {children}
  </section>;
}

export function Figure({ kicker, headline, dek, note, children, className = '' }) {
  return <figure className={`figure ${className}`}>
    {(kicker || headline || dek) && <div className="figure-head">
      {kicker && <div className="kicker">{kicker}</div>}
      {headline && <h2 className="headline">{headline}</h2>}
      {dek && <p className="dek">{dek}</p>}
    </div>}
    <div className="figure-body">{children}</div>
    {note && <figcaption className="note">{note}</figcaption>}
  </figure>;
}

export const Note = ({ children, className = '' }) => <p className={`note ${className}`}>{children}</p>;

export function Empty({ title, why, next }) {
  return <div className="empty">
    <p className="empty-title">{title}</p>
    {why && <p>{why}</p>}
    {next && <p className="empty-next">{next}</p>}
  </div>;
}

export function LoadState({ result, children, empty, loading = 'Loading…', notFound, errorText = ERROR_TEXT }) {
  if (result.error && result.data == null) {
    if (result.status === 404 && notFound) return notFound;
    return <div role="alert" className="load-error" title={result.error}>
      <p>{errorText}</p>
      {result.retry && <button type="button" className="show-more retry" onClick={result.retry}>Try again</button>}
    </div>;
  }
  if (result.data == null) return <p role="status" className="loading">{loading}</p>;
  if (Array.isArray(result.data) && !result.data.length) return empty || <Empty title="Nothing to show yet." />;
  return children(result.data);
}

const tagText = { safety: 'Unsafe', defect: 'It broke', amazon: 'Amazon', vendor: 'Seller' };
export function Tag({ kind, children, title }) {
  return <span className={`tag tag-${kind}`} title={title}>{children || tagText[kind] || kind}</span>;
}

export function ShareBar({ value, max = 1, tone = 'base', label }) {
  const width = Math.max(0, Math.min(100, (100 * value) / max));
  return <span className="sharebar" role={label ? 'img' : undefined} aria-label={label} aria-hidden={label ? undefined : true}>
    <span className={`sharebar-fill ${tone}`} style={{ width: `${width}%` }} />
  </span>;
}

export function BigFinding() {
  const rows = [
    ['After an alert', backtest.hitRate, 'alert'],
    ['Any random day', backtest.randomRate, 'base'],
  ];
  const scale = 25;
  return <section className="big-finding">
    <div className="kicker">What we found</div>
    <h2 className="headline headline-lg">When our alert fires, the rating falls within a year about 1 in 5 times. On a random day it's about 1 in 9.</h2>
    <div className="duel" role="img" aria-label={`After an alert ${backtest.hitRate}%, any random day ${backtest.randomRate}%`}>
      {rows.map(([label, value, tone]) => <div className="duel-row" key={label}>
        <div className="duel-label">{label}</div>
        <div className="duel-figure">{value}%</div>
        <div className="duel-track" style={{ '--grid': `${100 / (scale / 5)}%` }}><span className={`duel-bar ${tone}`} style={{ width: `${(100 * value) / scale}%` }} /></div>
      </div>)}
    </div>
    <p className="duel-foot">So the alert does <strong>{backtest.lift.toFixed(1)}×</strong> better than chance.</p>
    <Note>"The rating falls" means the product's overall star rating drops {backtest.dropStars} stars or more within {backtest.horizonDays} days.
      Measured on the {backtest.withFullYear} flagged products that had a full year of data after the flag; the true rate is likely
      between {backtest.hitRateCi.replace('–', '% and ')}%. "Random day" is a random day for any product with enough reviews
      ({number(backtest.randomProducts)} products). Almost half ({backtest.alreadyDroppedPct}%) of flagged products had already
      dropped {backtest.dropStars}★ from their best by the time we flagged them.</Note>
  </section>;
}

export function FactLine({ items }) {
  return <dl className="factline">
    {items.map(({ value, text }) => <div key={value} className="fact">
      <dt>{value}</dt>
      <dd>{text}</dd>
    </div>)}
  </dl>;
}

function RuleSketch() {
  // A problem-share line that wanders, then crosses the "2x usual" line once: that is the alert.
  return <svg className="rule-sketch" viewBox="0 0 680 160" role="img" aria-label="Sketch: the share of reviews saying it broke rises, crosses the 2 times usual line, and an alert fires">
    <text x="0" y="12" className="sketch-label">share of reviews saying it broke or is unsafe</text>
    <line x1="0" x2="560" y1="114" y2="114" stroke="#6f695f" strokeWidth="1.5" strokeDasharray="2 4" />
    <text x="570" y="119" className="sketch-label">usual</text>
    <line x1="0" x2="560" y1="66" y2="66" stroke="#131921" strokeWidth="1.5" strokeDasharray="7 5" />
    <text x="570" y="71" className="sketch-label strong">2× usual</text>
    <polyline fill="none" stroke="#c9c3b8" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round"
      points="0,122 40,112 80,118 120,106 160,114 200,102 240,110 280,98 320,104 360,88 400,80 432,66" />
    <polyline fill="none" stroke="#ff9900" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round"
      points="432,66 470,44 520,34 560,38" />
    <circle cx="432" cy="66" r="7" fill="#ff9900" stroke="#faf8f5" strokeWidth="2.5" />
    <text x="432" y="98" textAnchor="middle" className="sketch-label strong">alert</text>
    <text x="0" y="152" className="sketch-label muted">time →</text>
  </svg>;
}

export function RuleSteps({ rule }) {
  const steps = [
    ['Sort each bad review', 'Word lists put every 1–2★ review into a type: it broke (defect), it’s unsafe (safety), wrong size (fit), and others.'],
    [`Look at the last ${rule.window_days} days`, 'For each product, what share of its recent reviews say it broke or is unsafe?'],
    ['Compare with its usual level', `Is that share at least ${rule.ratio}× its usual level? Usual is the product’s own past share, or its department’s if that is higher.`],
    ['Raise an alert', `Only with at least ${rule.min_reviews} reviews and ${rule.min_problems} problem reviews in the window, so one angry buyer can’t trigger it.`],
  ];
  return <>
    <ol className="rule-steps">
      {steps.map(([title, text], i) => <li key={title}>
        <span className="step-n" aria-hidden="true">{i + 1}</span>
        <h3>{title}</h3>
        <p>{text}</p>
      </li>)}
    </ol>
    <RuleSketch />
  </>;
}

export const typeTag = (row) => (row.n_safety_30d > 0 ? 'safety' : 'defect');

export function AlertList({ rows, label = 'Flagged products' }) {
  return <div className="alert-list" role="table" aria-label={label}>
    <div className="alert-row alert-head" role="row">
      <span role="columnheader">Product</span>
      <span role="columnheader">Type</span>
      <span role="columnheader">Problem reviews when flagged</span>
      <span role="columnheader">What happened next</span>
    </div>
    {rows.map((row) => {
      const next = outcomeOf(row);
      const kind = typeTag(row);
      return <div className="alert-row" role="row" key={row.parent_asin}>
        <span role="cell" className="alert-product">
          <Link className="alert-title" to={`/products/${encodeURIComponent(row.parent_asin)}`}>{row.product_title || row.parent_asin}</Link>
          <span className="alert-meta">{departmentName(row.department)} · flagged {dateLabel(row.alert_date)}</span>
        </span>
        <span role="cell" className="alert-cell"><span className="cell-label">Type</span>
          <Tag kind={kind} title={kind === 'safety' ? `${row.n_safety_30d} review(s) in the 30 days before the flag reported a safety problem` : 'The problem reviews were about it breaking'} />
        </span>
        <span role="cell" className="alert-cell"><span className="cell-label">Problems</span>
          <span className="alert-share">{row.n_problem_30d} of {row.n_reviews_30d} reviews <span className="muted">({percent(row.problem_share_30d, 0)})</span></span>
        </span>
        <span role="cell" className="alert-cell alert-outcome"><span className="cell-label">Afterwards</span>
          <span className={`outcome outcome-${next.kind}`}>{next.text}</span>
          {next.slipping && <span className="outcome-note">{SLIPPING_TEXT} when flagged</span>}
        </span>
      </div>;
    })}
  </div>;
}

export function RepairNote({ card }) {
  const owner = card.owner === 'amazon' ? 'Amazon (delivery and packaging)' : card.owner === 'vendor' ? 'The seller or brand' : '—';
  return <dl className="repair">
    <div><dt>Part that failed</dt><dd>{card.failed_part ? card.failed_part.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase()) : '—'}</dd></div>
    <div><dt>Who should fix it</dt><dd>{owner}</dd></div>
    <div><dt>Suggested fix</dt><dd>{repairText(card.recommendation)}
      {Array.isArray(card.steps) && card.steps.length > 0 && <ol className="repair-steps">
        {card.steps.map((step) => <li key={step}>{step}</li>)}</ol>}
      {card.quote && <p className="repair-quote">One buyer wrote: “{card.quote}”</p>}
      <span className="repair-source">{card.written_by === 'llm'
        ? 'Written for this product from its own reviews and checked against them: every number and the quote come from its data.'
        : card.written_by === 'rules'
          ? 'Built by rules (no AI) from this product’s numbers and the phrases its complaints repeat.'
          : 'Written automatically from this product’s reviews, not by hand.'}</span></dd></div>
  </dl>;
}

const imperative = { asking: 'Ask', adding: 'Add', using: 'Use', fixing: 'Fix', making: 'Make', improving: 'Improve', checking: 'Check' };
export function repairText(text) {
  const body = (text || '').replace(/^As a seller, I would suggest\s+/i, '');
  return body.replace(/^(\w+)/, (word) => imperative[word.toLowerCase()] || word.charAt(0).toUpperCase() + word.slice(1));
}

export function Stars({ value }) {
  if (value == null) return null;
  return <span className="stars" aria-label={`${value} out of 5 stars`}>
    {[1, 2, 3, 4, 5].map((n) => <span key={n} className={n <= value ? 'on' : 'off'} aria-hidden="true">★</span>)}
  </span>;
}

export function QuoteCard({ item, clean }) {
  const [open, setOpen] = useState(false);
  const text = clean(item.text);
  const long = text.length > 280;
  return <article className="quote">
    <div className="quote-top"><Stars value={item.rating} /><Tag kind={item.complaint_type === 'safety' ? 'safety' : 'defect'} /></div>
    {item.title && <h3 className="quote-title">{clean(item.title)}</h3>}
    <p className="quote-text">“{open || !long ? text : clip(text, 280)}”
      {long && <button type="button" className="text-button" onClick={() => setOpen(!open)}>{open ? 'Show less' : 'Read more'}</button>}
    </p>
    <p className="quote-meta">{Math.round(100 * item.similarity_score)}% similar to this product’s main complaint
      {item.helpful_vote > 0 ? ` · ${number(item.helpful_vote)} found it helpful` : ''}</p>
  </article>;
}

// One stacked bar: what happened after every flag, worked out from the rows.
export function OutcomeSummary({ rows }) {
  const groups = [
    ['fell', 'Rating fell within a year'],
    ['none', 'No fall within a year'],
    ['unknown', 'Too soon to tell (data ends)'],
  ].map(([kind, name]) => [kind, name, rows.filter((r) => outcomeOf(r).kind === kind).length]);
  const total = rows.length;
  const slipping = rows.filter((r) => r.already_dropped).length;
  const fullYear = rows.filter((r) => addDays(r.flag_date || r.alert_date, backtest.horizonDays) <= backtest.dataEnd);
  const fellFullYear = fullYear.filter((r) => r.lead_days != null).length;
  return <div className="outcomes">
    <div className="outcome-bar" role="img" aria-label={groups.map(([, name, n]) => `${name}: ${n}`).join(', ')}>
      {groups.map(([kind, , n]) => n > 0 && <span key={kind} className={`seg seg-${kind}`} style={{ flexGrow: n }} />)}
    </div>
    <ul className="outcome-key">
      {groups.map(([kind, name, n]) => <li key={kind} className={`ok-${kind}`}>
        <span className={`swatch seg-${kind}`} aria-hidden="true" /><strong>{number(n)}</strong> {name.toLowerCase()} <span className="muted">({percent(n / total, 0)})</span>
      </li>)}
    </ul>
    <p className="note">“Rating fell” means the overall star rating dropped {backtest.dropStars} stars or more within a year of the flag.
      “Too soon to tell” means less than a year of reviews came after the flag (the data stops in September 2023).
      Of the {number(fullYear.length)} with a full year of data, {number(fellFullYear)} fell ({percent(fellFullYear / fullYear.length)}), the rate on page 1.
      Separately, {number(slipping)} of the {number(total)} ({percent(slipping / total, 0)}) had already slipped {backtest.dropStars}★ from their best rating at some point before the flag; their rows say so in grey.</p>
  </div>;
}
