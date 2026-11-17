import json
from pathlib import Path
import pytest
from api_table import parse_api_table
from crm_parser import Reject

def fixture():
    headers=json.loads(Path('workbook-contract.json').read_text(encoding='utf-8'))['sheets']['经营-生意-月度生意']
    return {'schema_version':1,'test_only':True,'source_kind':'quark_observed_widget','brand_name':'演示品牌丙',
      'captured_at':'2026-10-28T00:00:00Z','precision':'source_unchanged','row_count':1,
      'columns':[{'cells':[{'props':{'label':h,'hasPermission':True}}]} for h in headers],
      'rows':[[{'v':'演示品牌丙'},{'v':'2026-10-01 00:00:00'}]+[{'v':'1.234567890123456789'} for _ in headers[2:]]]}

def test_precision():
    result=parse_api_table(json.dumps(fixture()).encode(),'9000003','演示品牌丙')
    assert result[0]['rows'][0]['cells'][2]['v']=='1.234567890123456789'

@pytest.mark.parametrize('mutation',['brand','row_brand','count','column','denied','production','width'])
def test_rejections(mutation):
    x=fixture()
    if mutation=='brand':x['brand_name']='other'
    if mutation=='row_brand':x['rows'][0][0]['v']='other'
    if mutation=='count':x['row_count']=2
    if mutation=='column':x['columns'][0]['cells'][0]['props']['label']='other'
    if mutation=='denied':x['columns'][0]['cells'][0]['props']['hasPermission']=False
    if mutation=='production':x['test_only']=False
    if mutation=='width':x['rows'][0].pop()
    with pytest.raises(Reject):parse_api_table(json.dumps(x).encode(),'9000003','演示品牌丙')
