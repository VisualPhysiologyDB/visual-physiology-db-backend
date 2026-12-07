"""Read-only download/copy checks. Target an isolated localhost VPOD server."""
import argparse
import csv
import io
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

parser=argparse.ArgumentParser()
parser.add_argument('--url',default='http://127.0.0.1:8776')
parser.add_argument('--output',default='/tmp/vpod-export-browser')
args=parser.parse_args()
if not args.url.startswith(('http://127.0.0.1:','http://localhost:')):
    raise SystemExit('Use an isolated localhost server.')
out=Path(args.output);out.mkdir(parents=True,exist_ok=True)
report={'checks':[],'exports':{},'javascript_errors':[]}

def check(name,condition):
    assert condition,name
    report['checks'].append(name);print('PASS',name,flush=True)

def parse(text):return list(csv.DictReader(io.StringIO(text)))

def old_headers(rows):
    headers=set()
    def flatten(row,prefix=''):
        for key,value in row.items():
            name=prefix+key
            if isinstance(value,dict) and key!='source_data':flatten(value,name+'.')
            else:headers.add(name)
    for row in rows:flatten(row)
    return len(headers)

with sync_playwright() as p:
    browser=p.chromium.launch(headless=True,args=['--no-sandbox'])
    context=browser.new_context(permissions=['clipboard-read','clipboard-write'])
    page=context.new_page();page.on('pageerror',lambda e:report['javascript_errors'].append(str(e)))
    page.on('dialog',lambda d:d.accept())
    page.goto(args.url,wait_until='domcontentloaded')
    expected_ids={'opsins':('opsinid','opsin_id'),'heterologous':('hetid','het_id'),'scp':('scpid','scp_id'),
                  'visual-acuity':('acuid','acuity_id'),'references':('refid','reference_id')}
    for tab,(api_id,csv_id) in expected_ids.items():
        page.locator('#tab-'+tab).click()
        page.wait_for_function("document.getElementById('recordCount').textContent.includes('Records Found') && !document.getElementById('exportDataButton').disabled")
        source=page.evaluate('filteredData');check(tab+': source population available',bool(source))
        with page.expect_download() as dl:page.locator('#exportDataButton').click()
        path=out/(tab+'.csv');dl.value.save_as(path);text=path.read_text();rows=parse(text)
        check(tab+': every filtered record exported once',{str(r[api_id]) for r in source}=={r[csv_id] for r in rows} and len(rows)==len(source))
        check(tab+': no internal or dotted columns',all('.' not in key and not any(key==word or key.endswith('_'+word) for word in ['online_date','print_date','identifier_kind','source_data','status','mom_raw']) for key in rows[0]))
        page.locator('#copyDataButton').click()
        check(tab+': copy and download are identical',parse(page.evaluate('navigator.clipboard.readText()'))==rows)
        report['exports'][tab]={'records':len(rows),'old_columns':old_headers(source),'new_columns':len(rows[0]),'columns':list(rows[0])}
        first=source[0];actual=rows[0]
        if tab in ('opsins','heterologous'):
            for src,dst in zip(source,rows):
                protein=src if tab=='opsins' else src.get('opsin') or {}
                for field in ['protein_sequence','dna_sequence','accession','gene_family','phylum','genus','species']:
                    assert dst[field]==(protein.get(field) or ''),(tab,field)
            check(tab+': all sequence/taxonomy/accession values preserved',True)
        if tab=='heterologous':
            for src,dst in zip(source,rows):
                assert dst['is_inferred']==str(src['is_inferred']).lower()
                assert dst['inference_source']==(src.get('inference_source') or '')
                for ref,prefix in [(src.get('reference') or {},''),((src.get('opsin') or {}).get('reference') or {},'sequence_')]:
                    assert dst[prefix+'doi']==(ref.get('doi') or '')
            check('Heterologous: inference flags and both source roles preserved',True)
            genus=next(r['opsin']['genus'] for r in source if r.get('opsin') and r['opsin'].get('genus'))
            page.locator('#searchInput').fill(genus)
            filtered=parse(page.evaluate('formatDataForExport()'))
            check('Filtering changes rows without changing column schema',0<len(filtered)<len(rows) and list(filtered[0])==list(rows[0]) and len(filtered)==page.evaluate('filteredData.length'))
            page.locator('#searchInput').fill('')
        if tab=='visual-acuity':
            check('Acuity: optional units, nulls and raw taxonomy support retained',all(k in actual for k in ['cpd','body_length_cm','interommatidial_angle_deg','acceptance_angle_deg','lens_diameter_mm','original_taxonomy','quality_flags']))
            check('Acuity: missing CPD remains blank',all(dst['cpd']=='' for src,dst in zip(source,rows) if src['cpd'] is None))

    # Pagination and unusual CSV content: fixture responses only, no database writes.
    fixture=[{'refid':900001,'doi':None,'title':None,'publication_date':None,'year_of_publication':None,
              'raw_citation':'Unresolved citation, volume 1','status':'APPROVED','identifier_kind':'citation','future_metadata':'DO NOT EXPORT'},
             {'refid':900002,'doi':'10.1234/example','title':'A title, with "quotes"\nand a newline','publication_date':'2022-03',
              'online_date':'2021-12-04','measurement_methods':[{'name':'MSP','kind':'experimental','uncertain':True}],'status':'APPROVED'}]
    def route(r):
        second='page=2' in r.request.url
        r.fulfill(json={'results':[fixture[1 if second else 0]],'next':None if second else '/api/references/?page=2'})
    page.route('**/api/references/**',route);page.locator('#tab-references').click();page.wait_for_function('filteredData.length===2')
    text=page.evaluate('formatDataForExport()');rows=parse(text)
    check('Paginated exports include both pages with stable headers',len(rows)==2 and set(rows[0])==set(rows[1]))
    check('Unresolved citations and partial dates preserved',rows[0]['citation']==fixture[0]['raw_citation'] and rows[0]['publication_date']=='' and rows[1]['publication_date']=='2022-03')
    check('Titles retain full text and CSV escaping',rows[1]['title']==fixture[1]['title'])
    check('Future API metadata stays out of downloads','DO NOT EXPORT' not in text)
    page.locator('#searchInput').fill('no such publication')
    check('Empty results do not export stale records',page.evaluate('formatDataForExport()')=='')
    check('No browser exceptions',not report['javascript_errors'])
    browser.close()
(out/'report.json').write_text(json.dumps(report,indent=2)+'\n')
print('Report:',out/'report.json')
