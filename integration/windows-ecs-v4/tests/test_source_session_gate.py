from source_session_store import login_blocked,publish_auth,fingerprint
from cloud_multi_daily import run_brands
from datetime import datetime,timezone
def test_only_same_rejected_generation_pauses():
    assert login_blocked({'reason':'LOGIN_REQUIRED','generation':'abc'},'abc')
    assert not login_blocked({'reason':'LOGIN_REQUIRED','generation':'abc'},'new')
    assert not login_blocked({},'abc')
    assert not login_blocked({'reason':'SOURCE_TIMEOUT','generation':'abc'},'abc')
def test_stale_state_cannot_replace_new_login(tmp_path):
    target=tmp_path/'auth';candidate=tmp_path/'candidate'
    target.write_bytes(b'old');candidate.write_bytes(b'worker')
    generation=fingerprint(target);target.write_bytes(b'new-login')
    assert not publish_auth(candidate,target,generation)
    assert target.read_bytes()==b'new-login'
def test_login_required_stops_other_brands_without_restart_storm():
    entries=[dict(source_brand_id='9000003',brand_name='演示品牌丙'),dict(source_brand_id='900001',brand_name='演示品牌甲')]
    states={};calls=[];reports=[]
    def collect(e):
        calls.append(e['source_brand_id'])
        states[e['source_brand_id']]=dict(status='blocked',error_code='LOGIN_REQUIRED',source_error_code='LOGIN_REQUIRED')
        return 2
    assert run_brands(entries,lambda e:states.get(e['source_brand_id'],{}),collect,datetime.now(timezone.utc),lambda r:reports.append(list(r)))==0
    assert calls==['9000003']
    assert reports[-1][0]['result']=='failed'
