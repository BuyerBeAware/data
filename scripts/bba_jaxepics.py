"""Read public JAXEPICS details through the rendered public page; no login or challenge bypass."""
import argparse,asyncio,json,hashlib
from datetime import datetime,timezone
from pathlib import Path
from bba_filing_links import normalize,validate_seed
ROOT=Path(__file__).resolve().parents[1]

async def collect(page,seed):
    validate_seed(seed)
    await page.goto('https://jaxepics.coj.net/',wait_until='domcontentloaded',timeout=60000)
    await page.get_by_text('Tree Mitigation',exact=True).wait_for(timeout=30000)
    await page.goto(seed['url'],wait_until='domcontentloaded',timeout=60000)
    from playwright.async_api import expect
    await expect(page.locator('body')).to_contain_text(seed['number'],timeout=90000)
    await page.get_by_text('Overview',exact=True).click()
    await page.get_by_text('Issue Date',exact=True).wait_for(timeout=30000)
    overview=await page.locator('body').inner_text()
    await page.get_by_text('Location',exact=True).click()
    await page.get_by_label('RE Number',exact=True).wait_for(timeout=30000)
    parcel=await page.get_by_label('RE Number',exact=True).input_value()
    await page.get_by_text('Specs',exact=True).click()
    await page.get_by_label('Project Name',exact=True).first.wait_for(timeout=30000)
    fields={}
    for label in ['Project Name','Brief Description of Work']:
        fields[label]=await page.get_by_label(label,exact=True).first.input_value()
    specs=await page.locator('body').inner_text()
    now=datetime.now(timezone.utc).isoformat()
    record=normalize(seed,overview,specs,fields,now)
    record['parcelReference']=parcel
    raw={'overview':overview,'specs':specs,'fields':fields,'parcelReference':parcel}
    record['evidenceSHA256']=hashlib.sha256(json.dumps(raw,sort_keys=True).encode()).hexdigest()
    return record,raw

async def run(config,out):
    from playwright.async_api import async_playwright
    cfg=json.loads(config.read_text());records=[];errors=[];snapshots=[]
    if cfg['countyID']!='FL-12031':raise ValueError('JAXEPICS is Duval only')
    seeds=[s for p in cfg['projects'] for s in p.get('filingSeeds',[])]
    if not seeds or len(seeds)>30:raise ValueError('Expected 1..30 approved detail seeds')
    out.mkdir(parents=True,exist_ok=True)
    async with async_playwright() as p:
        browser=await p.chromium.launch()
        try:
            page=await browser.new_page()
            failures=[]
            page.on('requestfailed',lambda request: failures.append({'url':request.url.split('?')[0],'failure':request.failure}))
            page.on('response',lambda response: failures.append({'url':response.url.split('?')[0],'status':response.status}) if response.status>=400 else None)
            for seed in seeds:
                try:
                    record,raw=await collect(page,seed);records.append(record);snapshots.append({'sourceURL':seed['url'],**raw})
                except Exception as e:
                    errors.append({'recordID':seed['number'],'error':type(e).__name__,'message':str(e)[:400]})
                    snapshots.append({'sourceURL':seed['url'],'status':'failed','renderedURL':page.url,'pageText':(await page.locator('body').inner_text())[:16000],'networkErrors':failures[-30:]})
                    await page.screenshot(path=str(out/'FL-12031.filing-error.png'),full_page=True)
        finally:await browser.close()
    out.mkdir(parents=True,exist_ok=True)
    result={'countyID':cfg['countyID'],'status':'failed' if errors else 'configured_seeds_checked',
      'coverageComplete':False,'publicationAllowed':False,'records':records,'errors':errors,
      'followupQueue':[{'parentRecordID':r['recordID'],'recordNumber':n,'countyID':r['countyID'],'phaseReviewRequired':True} for r in records for n in r['relatedRecordNumbers']],
      'remainingGaps':['Bounded seeded pilot; county-wide address/entity search and ERP district adapters still needed','Parcel geometry and actual physical commencement are not established by permit issuance']}
    (out/'FL-12031.filings.json').write_text(json.dumps(result,indent=2)+'\n')
    (out/'FL-12031.filing-evidence.json').write_text(json.dumps(snapshots,indent=2)+'\n')
    print(json.dumps({'records':len(records),'errors':len(errors),'status':result['status']}))
    return 1 if errors else 0

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('--config',type=Path,default=ROOT/'config/community-watchlists/FL-12031.json');a.add_argument('--out',type=Path,default=ROOT/'research-output/county-agents');v=a.parse_args()
    raise SystemExit(asyncio.run(run(v.config,v.out)))
