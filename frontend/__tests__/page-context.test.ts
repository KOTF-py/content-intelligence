import {it, expect} from 'vitest';
import {pageFacts, readContext} from '@/lib/page-context';
import {readQueries} from '@/lib/search-review';
const site = 'https://relay.example';
const row = {path:'/a',sessions:70,engaged:50,rate:0.03};
const ga4 = {start:'2026-03-01',end:'2026-03-31',partial:true,pages:[row]};
const payload = {format:'csip.pages.v1',site,ga4,wordpress:[{path:'/a',modified:'2026-01-02'}]};

it('uses the exact origin and path and discloses partial page totals',()=>{
  const context = readContext(JSON.stringify(payload));
  const result = pageFacts(context, site+'/a?utm_source=email').join(' ');
  expect(result).toContain('3.00%');
  expect(result).toContain('2026-01-02');
  expect(result).toContain('Partial coverage');
  expect(pageFacts(context,'https://different.example/a').join(' ')).not.toContain('70 sessions');
  expect(pageFacts(context,site+'/a/').join(' ')).toContain('No GA4 row');
});
it('rejects duplicate paths, incorrect dates and malformed totals',()=>{
  for (const changes of [{pages:[row,row]},{start:'2026-02-29'},{pages:[{...row,engaged:80}]},
      {pages:[{...row,rate:12}]},{pages:[{...row,path:'//other.example'}]}]) {
    expect(()=>readContext(JSON.stringify({...payload,ga4:{...ga4,...changes}}))).toThrow();
  }
});
it('keeps dates from the connector and rejects mixed periods',()=>{
  const csv='Query,Clicks,Impressions,Position,Start,End\nCRM,1,100,6,2026-04-01,2026-04-20';
  expect(readQueries(csv)[0].period).toBe('2026-04-01 to 2026-04-20');
  expect(()=>readQueries(csv+'\nTest,2,100,7,2026-02-01,2026-02-20')).toThrow();
});

it('accepts a verified empty GA4 report without inventing traffic',()=>{
  const context = readContext(JSON.stringify({format:'csip.pages.v1',site,ga4:{...ga4,pages:[],partial:false}}));
  expect(context.entries.size).toBe(0);
  expect(pageFacts(context,site+'/').join(' ')).toContain('No GA4 row');
});
