export type Traffic = {sessions: number; engaged: number; rate: number};
type Entry = {traffic?: Traffic; modified?: string};
export type PageContext = {
  site: string;
  period?: string;
  partial: boolean;
  cms: boolean;
  entries: Map<string, Entry>;
};

export function isoDay(s: unknown): s is string {
  return typeof s === 'string' && /^\d{4}-\d\d-\d\d$/.test(s) &&
    Number.isFinite(Date.parse(s)) && new Date(s).toISOString().slice(0,10) === s;
}

export function readContext(source: string): PageContext {
  const data = JSON.parse(source);
  const invalid = () => { throw Error('Invalid page context'); };
  if (data?.format !== 'csip.pages.v1' || typeof data.site !== 'string' ||
      !data.site.startsWith('https://') || new URL(data.site).origin !== data.site ||
      (!data.ga4 && !data.wordpress)) invalid();
  const entries = new Map<string, Entry>();
  function pathKey(path: unknown) {
    if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//') ||
        /[?#\\\s\u0000-\u001f]/.test(path)) throw Error('Invalid path');
    const page = new URL(data.site + path);
    if (page.origin !== data.site || decodeURI(page.pathname) !== decodeURI(path)) invalid();
    return page.pathname;
  }
  let period;
  if (data.ga4) {
    const {start,end,pages,partial} = data.ga4;
    if (!isoDay(start) || !isoDay(end) || start>end || typeof partial !== 'boolean' ||
        !Array.isArray(pages) || pages.length>10000) invalid();
    period = start + ' to ' + end;
    for (const {path,sessions,engaged,rate} of pages) {
      const key = pathKey(path);
      if (entries.has(key) || !Number.isSafeInteger(sessions) || sessions<1 ||
          !Number.isSafeInteger(engaged) || engaged<0 || engaged>sessions ||
          !Number.isFinite(rate) || rate<0 || rate>1) invalid();
      entries.set(key, {traffic:{sessions,engaged,rate}});
    }
  }
  if (data.wordpress) {
    if (!Array.isArray(data.wordpress) || !data.wordpress.length || data.wordpress.length>10000) invalid();
    for (const {path,modified} of data.wordpress) {
      const key = pathKey(path);
      if (entries.get(key)?.modified || !isoDay(modified)) invalid();
      entries.set(key,{...entries.get(key),modified});
    }
  }
  return {site:data.site,entries,period,partial:data.ga4?.partial ?? false,cms:!!data.wordpress};
}

export function pageFacts(context: PageContext, page: string): string[] {
  if (!page) return ['Include Page in the search export to match landing pages.'];
  const url = new URL(page);
  if (url.origin !== context.site) return ['Different site. No page data joined.'];
  const entry = context.entries.get(url.pathname);
  const traffic = entry?.traffic;
  const facts: string[] = [];
  if (context.period) {
    facts.push('GA4 · Organic Search · ' + context.period + (context.partial ? ' · Partial coverage' : ''));
    facts.push(traffic ? traffic.sessions.toLocaleString('en-US') + ' sessions · ' +
      traffic.engaged.toLocaleString('en-US') + ' engaged · ' + (traffic.rate*100).toFixed(2) + '% session key event rate'
      : 'No GA4 row for this path.');
    facts.push('These figures cover the whole landing page across organic searches. Avoid adding them across queries.');
  }
  if (context.cms) facts.push(entry?.modified ? 'WordPress · Last edited ' + entry.modified + ' UTC' : 'No WordPress match.');
  return facts;
}
