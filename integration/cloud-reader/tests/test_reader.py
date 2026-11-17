import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from cloud_reader import sheet_key, validate_query, require_brand
from fastapi import HTTPException
from types import SimpleNamespace
from uuid import uuid4

def test_sheet_key_stable_and_name_distinct():
 assert sheet_key('A')==sheet_key('A')
 assert len(sheet_key('A'))==64 and sheet_key('A')!=sheet_key('B')
def test_scope_is_not_implied_by_store_access():
 bid=uuid4()
 with pytest.raises(HTTPException) as e:require_brand(SimpleNamespace(brands=set(),stores={bid}),bid)
 assert e.value.status_code==403
 require_brand(SimpleNamespace(brands={bid}),bid)
@pytest.mark.parametrize('keys',[['sql'],['tenant'],['limit','limit'],['offset','unknown']])
def test_unknown_or_duplicate_query_rejected(keys):
 with pytest.raises(HTTPException):validate_query(keys,{'limit','offset'})
def test_allowed_query():
 validate_query(['limit','offset'],{'limit','offset'})
