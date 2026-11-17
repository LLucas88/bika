"""Synthetic route bindings verify an authenticated collector cannot select a different tenant/brand."""
import json
import pytest
from fastapi import HTTPException
from receiver import collector_brand_scope


@pytest.mark.parametrize('case',['valid','tenant','collector','feed','duplicate','missing','production'])
def test_operator_binding_required(tmp_path,monkeypatch,case):
    row={'collector_id':'synthetic-collector','tenant_id':'synthetic-tenant','feed':'quark_all_v1',
         'source_brand_id':'900001','brand_name':'演示品牌甲'}
    principal={'id':row['collector_id'],'tenant_id':row['tenant_id'],'feed':row['feed'],'test_only':True}
    entries=[row]
    if case in ('tenant','collector','feed'):
        principal[{'tenant':'tenant_id','collector':'id','feed':'feed'}[case]]='wrong'
    if case=='duplicate':entries.append(row)
    if case=='production':principal['test_only']=False
    p=tmp_path/'bindings.json';monkeypatch.setenv('V4_COLLECTOR_BRANDS_FILE',str(p))
    if case!='missing':p.write_text(json.dumps({'version':1,'bindings':entries}))
    if case=='valid':assert collector_brand_scope(principal)==('900001','演示品牌甲')
    else:
        with pytest.raises(HTTPException) as e:collector_brand_scope(principal)
        assert e.value.status_code==503
