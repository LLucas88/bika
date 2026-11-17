import json
import pytest
from test_api_all import payload
from api_all import parse_api_all
from crm_parser import Reject

def test_verified_title_variant_preserves_source_metadata():
    p=payload()
    d=next(d for d in p['datasets'] if d['tab']=='分城市分时段热销菜品')
    d['title']='近14天统计数据'
    sheets=parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')
    assert len(sheets)==36
    assert next(s for s in sheets if s['name']=='货品-分城市分时段热销菜品')['headers']['source_title']=='近14天统计数据'

def test_unknown_title_remains_rejected():
    p=payload()
    next(d for d in p['datasets'] if d['tab']=='分城市分时段热销菜品')['title']='近7天统计数据'
    with pytest.raises(Reject):
        parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')
