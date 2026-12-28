import { describe, expect, it } from 'vitest';
import { indexGaps, readQueries, reviewBrief } from '@/lib/search-review';

const header = 'Top queries,Clicks,Impressions,CTR,Position\n';
describe('Search Console reviews', () => {
  it('handles localized decimals and quoted fields, sorts on site impressions and recomputes CTR', () => {
    const rows = readQueries('\ufeff'+header+'short,0,10,0%,1\r\n"crm, ""team""",7,140,99%,8.6');
    expect(rows[0].query).toBe('crm, "team"');
    expect(reviewBrief(rows[0], [], 'Team')).toContain('CTR 5.00%');
    expect(readQueries('Requêtes;Clics;Impressions;Position moyenne\nsite;0;23;7,1')[0].position).toBe(7.1);
  });
  it('keeps pages separate and flags duplicate keys', () => {
    const source = 'query,page,clicks,impressions,position\ncrm,https://example.org/a,1,80,5';
    expect(readQueries(source+'\ncrm,https://example.org/b,2,70,6')).toHaveLength(2);
    expect(() => readQueries(source+'\nCRM,https://example.org/a,0,10,3')).toThrow(/repeats/);
  });
  it.each(['a,11,10,0,4','a,3,7,0,0','a,-1,22,10%,7','a,NaN,5,0%,7','a,1,1,1','"unclosed,1,1,0,1'])('rejects invalid data %s', row=>{
    expect(()=>readQueries(header+row)).toThrow();
  });
  it('rejects unsafe URLs, excessive rows and ambiguous headers',()=>{
    expect(()=>readQueries('query,page,clicks,impressions,position\nx,javascript:alert(1),0,1,2')).toThrow();
    expect(()=>readQueries(header+'x,0,1,0,2\n'.repeat(10001))).toThrow(/10,000/);
    expect(()=>readQueries('queries,query,clicks,impressions,position\nx,y,1,1,2')).toThrow();
  });
  it('matches exact topics or questions and preserves ambiguous matches without duplicate entries',()=>{
    const gap = {id:'g',topic:'CRM setup',sample_queries:['crm setup','How do I migrate?'],suggested_doc_title:null};
    const lookup=indexGaps([gap,{...gap,id:'other'}]);
    expect(lookup('CRM   Setup')).toHaveLength(2);
    expect(lookup('How do I migrate?')).toHaveLength(2);
    expect(lookup('CRM')).toEqual([]);
  });
});
