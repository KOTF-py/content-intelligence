import Papa from 'papaparse';
import { isoDay } from './page-context';
import type { ContentGap } from './api/gaps';

export type SearchRow = {
  query: string;
  page: string;
  clicks: number;
  impressions: number;
  position: number;
  period?: string;
};
export const maxBytes = 2_000_000;
const maxRows = 10_000;
const normalize = (text: string) => text.normalize('NFC').trim().replace(/\s+/g, ' ').toLowerCase();

export function readQueries(source: string): SearchRow[] {
  if (source.length > maxBytes) throw Error('Use an export up to 2 MB.');
  const result = Papa.parse<string[]>(source.replace(/^\uFEFF/, ''), {
    skipEmptyLines: 'greedy', delimitersToGuess: [',', ';', '\t'], preview: maxRows + 2,
  });
  const [headers, ...records] = result.data;
  if (!headers || !records.length || records.length > maxRows)
    throw Error('Choose a single period with 1 to 10,000 rows.');
  if (result.errors.length) throw Error('Check the CSV delimiter and quoted fields.');
  const names = headers.map(normalize);
  function column(aliases: string[], optional = false) {
    const matches = names.map((value, i) => aliases.includes(value) ? i : -1).filter(i => i >= 0);
    if (matches.length > 1 || (!optional && !matches.length))
      throw Error('Use one column each for Query, Clicks, Impressions and Position. Page is optional.');
    return matches[0] ?? -1;
  }
  const q = column(['top queries','query','queries','requêtes les plus fréquentes','requêtes','requête']);
  const c = column(['clicks','clics']);
  const m = column(['impressions']);
  const p = column(['position','average position','position moyenne']);
  const url = column(['page','url','landing page','top pages','pages','page de destination'],true);
  const start = column(['start'],true), end = column(['end'],true);
  const seen = new Set<string>();
  let period: string | undefined;
  const integer = (s:string) => /^\d+$/.test(s) ? Number(s) : NaN;
  return records.map((fields, i) => {
    const line = 'Data row ' + (i + 1);
    if (fields.length !== headers.length) throw Error(line + ' has an unexpected number of columns.');
    const values = fields.map(v => v.trim());
    if (start >= 0 || end >= 0) {
      const a = values[start], b = values[end];
      const dates = a + ' to ' + b;
      if (!isoDay(a) || !isoDay(b) || a>b || (period && period!==dates)) throw Error('Use one valid reporting period.');
      period = dates;
    }
    const query = values[q], page = values[url] ?? '';
    const clicks = integer(values[c]), impressions = integer(values[m]);
    const raw = values[p].replace(',', '.');
    const position = /^\d+(\.\d+)?$/.test(raw) ? Number(raw) : NaN;
    if (!query || query.length > 1024 || /[\u0000-\u001f]/.test(query) ||
        !Number.isSafeInteger(clicks) || !Number.isSafeInteger(impressions) || impressions < 1 ||
        clicks > impressions || !Number.isFinite(position) || position < 1)
      throw Error(line + ' needs a query, valid counts and an average position of at least 1.');
    if (url >= 0) {
      let valid = false;
      try {
        const parsed = new URL(page);
        valid = /^https?:\/\//i.test(page) && !parsed.username && !parsed.password && !/\s/.test(page);
      } catch { /* Report a row number without echoing private input. */ }
      if (!valid) throw Error(line + ' needs a valid HTTP or HTTPS page URL.');
    }
    const key = JSON.stringify([normalize(query),page]);
    if (seen.has(key)) throw Error(line + ' repeats a query and page. Use one period without other dimensions.');
    seen.add(key);
    return { query, page, clicks, impressions, position, ...(period ? {period} : {}) };
  }).sort((a,b) => b.impressions - a.impressions);
}

type Gap = Pick<ContentGap, 'id' | 'topic' | 'sample_queries' | 'suggested_doc_title'>;
export function indexGaps(gaps: Gap[]) {
  const index = new Map<string, Gap[]>();
  for (const gap of gaps) {
    const keys = new Set([gap.topic, ...(gap.sample_queries ?? [])].map(normalize));
    for (const key of keys) {
      if (!key) continue;
      const matches = index.get(key) ?? [];
      matches.push(gap);
      index.set(key, matches);
    }
  }
  return (query:string) => index.get(normalize(query)) ?? [];
}

export function reviewBrief(row: SearchRow, matches: Gap[], project: string) {
  return [
    'Content review for ' + project,
    'Search query: ' + row.query,
    'Page: ' + (row.page || 'Confirm the ranking URL in Search Console'),
    'Search Console · ' + (row.period || 'Confirm the property and date range before acting.'),
    row.clicks + ' clicks / ' + row.impressions + ' impressions. CTR ' +
      (100 * row.clicks / row.impressions).toFixed(2) + '%. Average position ' + row.position + '.',
    ...matches.map(gap => 'Matching brief: ' + (gap.suggested_doc_title || gap.topic)),
    '',
    'Check whether the ranking page answers the query. Refresh it if the intent matches.',
    'Commission a new page only if the existing pages serve a different intent.',
    'Owner and review date: ',
    'Follow-up: compare clicks and qualified actions across equivalent periods.',
  ].join('\n');
}

export function displayPeriod(period: string) {
  const format = new Intl.DateTimeFormat('en-GB', {
    day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC',
  });
  const [start, end] = period.split(' to ');
  return format.formatRange(new Date(start), new Date(end));
}
