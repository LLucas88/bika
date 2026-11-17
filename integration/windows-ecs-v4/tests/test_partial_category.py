import json
import pytest
from api_all import parse_api_all
from crm_parser import Reject
from test_api_all import payload

MISSING={'T1-品类人群运营效率','T1-人群时段-品类维度','T2-经营概览-品类环比TOP30','T2-时段下钻-品类环比TOP30','T2-城市下钻-品类环比TOP30'}
def partial():
 from pathlib import Path
 p=payload()
 p['brand_name']='演示品牌乙'
 p=json.loads(json.dumps(p,ensure_ascii=False).replace('演示品牌丙','演示品牌乙').replace('9000003','900002'))
 contract=json.loads(Path('quark-all-contract.json').read_text(encoding='utf8'))['tables']
 for i,t in enumerate(contract):
  if t['sheet_name'] in MISSING:
   p['datasets'][i]={'section':t['section'],'tab':t['tab'],'title':t['title'],
     'headers':t.get('api_headers',t['headers']),'status':'unavailable',
     'reason_code':'SOURCE_CATEGORY_MISSING','policy_id':'xia-category-missing-20261110',
     'schema_provenance':'approved_report_contract'}
 for d in p['datasets']:
  if d['title']=='TRUST2.0-经营概览--品牌':d['rows'][0][d['headers'].index('分类_1.5级品类')]=None
 return p

def test_partial_preserves_missing_without_empty_claim():
 s=parse_api_all(json.dumps(partial()).encode(),'900002','演示品牌乙')
 missing=[x for x in s if x['headers'].get('collection_status')=='unavailable']
 assert len(missing)==5 and len(s)==36
 assert all(x['rows']==[] and x['headers']['source_empty'] is False for x in missing)
 assert all(x['headers']['source_total'] is None for x in missing)

@pytest.mark.parametrize('case',['wrong_brand','wrong_table','fake_rows','missing_policy','fake_empty'])
def test_partial_fail_closed(case):
 p=partial();d=next(x for x in p['datasets'] if x['status']=='unavailable')
 if case=='wrong_brand':p['brand_name']='演示品牌丙'
 if case=='wrong_table':d['title']='其他'
 if case=='fake_rows':d['rows']=[['invented']]
 if case=='missing_policy':d.pop('policy_id')
 if case=='fake_empty':d['source_empty']=True
 with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'900002','演示品牌乙')


@pytest.mark.parametrize('category',['fixture-category','1.5级品类','-'])
def test_missing_policy_rejected_when_current_overview_does_not_confirm_blank(category):
 p=partial();d=next(x for x in p['datasets'] if x['title']=='TRUST2.0-经营概览--品牌')
 d['rows'][0][d['headers'].index('分类_1.5级品类')]=category
 with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'900002','演示品牌乙')
