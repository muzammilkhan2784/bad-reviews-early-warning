import { useEffect, useState } from 'react';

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
export const percent = (value) => value == null ? '—' : `${(100 * value).toFixed(1)}%`;
// Review text can carry video tags and HTML line breaks; drop them for display.
export const cleanText = (value) => (value || '').replace(/\[\[VIDEOID:[^\]]*\]\]/g, '').replace(/<br\s*\/?>?/gi, ' ').replace(/\s+/g, ' ').trim();
export const pretty = (value) => value?.replaceAll('_', ' ') || '—';
export const dateLabel = (value) => value ? new Date(`${value.slice(0, 10)}T12:00:00Z`)
  .toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }) : '—';

export function useApi(path, interval = 0) {
  const [result, setResult] = useState({ path, data: null, error: null });
  useEffect(() => {
    if (!path) return;
    let timer;
    const controller = new AbortController();
    async function load() {
      try {
        const response = await fetch(`/api${path}`, { signal: controller.signal });
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.detail || `Request failed (${response.status})`);
        }
        const data = await response.json();
        setResult({ path, data, error: null });
      } catch (error) {
        if (controller.signal.aborted) return;
        setResult((previous) => ({
          path, data: previous.path === path ? previous.data : null, error: error.message,
        }));
      }
      if (interval && !controller.signal.aborted) timer = window.setTimeout(load, interval);
    }
    load();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [path, interval]);
  return result.path === path ? result : { data: null, error: null };
}
