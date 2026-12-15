import { useEffect, useState } from 'react';
import { backtest } from './findings';

export const departments = {
  Electronics: 'Electronics',
  Home_and_Kitchen: 'Home & Kitchen',
  Clothing_Shoes_and_Jewelry: 'Clothing, Shoes & Jewelry',
  Toys_and_Games: 'Toys & Games',
  Beauty_and_Personal_Care: 'Beauty & Personal Care',
  Cell_Phones_and_Accessories: 'Cell Phones & Accessories',
  Tools_and_Home_Improvement: 'Tools & Home Improvement',
  Automotive: 'Automotive',
  Sports_and_Outdoors: 'Sports & Outdoors',
  Health_and_Household: 'Health & Household',
  Pet_Supplies: 'Pet Supplies',
  Patio_Lawn_and_Garden: 'Patio, Lawn & Garden',
  Office_Products: 'Office Products',
  Baby_Products: 'Baby Products',
  Appliances: 'Appliances',
};

export const departmentName = (id) => departments[id] || id || 'Unknown department';
export const number = (value) => Number(value).toLocaleString('en-US');
export const percent = (value, digits = 1) => value == null ? '—' : `${(100 * value).toFixed(digits)}%`;
// Review text can carry video tags and HTML line breaks; drop them for display.
export const cleanText = (value) => (value || '').replace(/\[\[VIDEOID:[^\]]*\]\]/g, '').replace(/<br\s*\/?>?/gi, ' ')
  .replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
export const pretty = (value) => value?.replaceAll('_', ' ') || '—';
export const sentence = (value) => value ? value.charAt(0).toUpperCase() + value.slice(1) : value;
export const clip = (value, max) => value && value.length > max ? `${value.slice(0, max - 1).trimEnd()}…` : value;
export const stars = (value, digits = 2) => value == null ? '—' : `${Number(value).toFixed(digits)}★`;

// "21 Oct 2019"
export const dateLabel = (value) => value ? new Date(`${value.slice(0, 10)}T12:00:00Z`)
  .toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' }) : '—';
const DAY = 86400000;
export const addDays = (value, days) => new Date(Date.parse(`${value.slice(0, 10)}T00:00:00Z`) + days * DAY).toISOString().slice(0, 10);

// Department order used on every page: highest overall problem share first.
export const rankDepartments = (summary) => [...summary].sort((a, b) => b.problem_share - a.problem_share);

// What happened after a flag (backtest outcome joined onto each alert by the API).
// First decide fell / too soon / no fall. "Already slipping" is extra context, not an outcome.
export function outcomeOf(row) {
  const slipping = Boolean(row.already_dropped);
  if (row.lead_days != null) return { kind: 'fell', text: `Rating fell ${row.lead_days} days later`, slipping };
  const flag = row.flag_date || row.alert_date;
  if (!flag) return { kind: 'unknown', text: '—', slipping };
  if (addDays(flag, backtest.horizonDays) > backtest.dataEnd) return { kind: 'unknown', text: 'Data ends too soon to tell', slipping };
  return { kind: 'none', text: 'No fall within a year', slipping };
}
export const SLIPPING_TEXT = `was already ${backtest.dropStars}★ below its best`;

// "Usual" is the higher of the product's own normal share and its department's normal share.
export function usualLabel(row) {
  if (row?.baseline_share == null) return null;
  const dept = row.dept_normal != null && Math.abs(row.baseline_share - row.dept_normal) < 1e-4;
  return { value: row.baseline_share, whose: dept ? 'department' : 'own', text: dept ? 'its department’s usual' : 'its own usual' };
}

// Plain-English story of one flagged product, from /api/products/{asin}/outcome.
export function storyOf(outcome) {
  if (!outcome?.found) return null;
  const parts = [`We flagged this on ${dateLabel(outcome.flag_date)}, when its overall rating was ${stars(outcome.rating_at_flag)}.`];
  if (outcome.lead_days != null) {
    parts.push(`Its rating fell ${backtest.dropStars} stars ${outcome.lead_days} days later, on ${dateLabel(outcome.fall_date)}.`);
  } else if (addDays(outcome.flag_date, backtest.horizonDays) > (outcome.data_end || backtest.dataEnd)) {
    parts.push('The data ends before a full year had passed, so we cannot tell what happened next.');
  } else {
    parts.push(`Its rating did not fall ${backtest.dropStars} stars within a year.`);
  }
  if (outcome.already_dropped) parts.push(`Its rating had already slipped ${backtest.dropStars} stars from its best before we flagged it.`);
  if (outcome.star_only_date && outcome.star_only_date > outcome.flag_date) {
    parts.push(`A rule that only watched stars would have waited until ${dateLabel(outcome.star_only_date)}.`);
  } else if (outcome.star_only_date === outcome.flag_date) {
    parts.push('A rule that only watched stars flagged it on the same day.');
  } else if (outcome.star_only_date) {
    parts.push(`A rule that only watched stars caught it first, on ${dateLabel(outcome.star_only_date)}.`);
  } else {
    parts.push('A rule that only watched stars never flagged it.');
  }
  return parts.join(' ');
}

export const ERROR_TEXT = "This part couldn't load because the results database didn't answer. Other pages still work.";

export function useApi(path, interval = 0) {
  const [result, setResult] = useState({ path, data: null, error: null, status: null });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!path) return;
    let timer;
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(`/api${path}`, { signal: controller.signal });
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          const error = new Error(body.detail || `Request failed (${response.status})`);
          error.status = response.status;
          throw error;
        }
        const data = await response.json();
        setResult({ path, data, error: null, status: response.status });
      } catch (error) {
        if (controller.signal.aborted) return;
        setResult((previous) => ({
          path, data: previous.path === path ? previous.data : null, error: error.message, status: error.status ?? null,
        }));
      }
      if (interval && !controller.signal.aborted) timer = window.setTimeout(load, interval);
    }
    load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [path, interval, attempt]);
  const retry = () => {
    setResult({ path, data: null, error: null, status: null });
    setAttempt((n) => n + 1);
  };
  return result.path === path ? { ...result, retry } : { data: null, error: null, status: null, retry };
}

// Sets the browser tab title for the current page.
export function useTitle(title) {
  useEffect(() => {
    document.title = title ? `${title} · Before the Bad Reviews Pile Up` : 'Before the Bad Reviews Pile Up';
  }, [title]);
}

export function useMedia(query) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const list = window.matchMedia(query);
    const update = () => setMatches(list.matches);
    update();
    list.addEventListener('change', update);
    return () => list.removeEventListener('change', update);
  }, [query]);
  return matches;
}
export const useNarrow = () => useMedia('(max-width: 760px)');
