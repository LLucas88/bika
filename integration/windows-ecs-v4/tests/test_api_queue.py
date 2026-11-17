"""Synthetic transport failures; real parser contract, no claim of cloud acceptance."""
import json
import uuid
import httpx
import pytest
from agent import queue, run_once
from api_queue import enqueue_api
from test_api_table import fixture
from test_api_all import payload


@pytest.mark.parametrize('feed', ['quark_monthly_v1','quark_all_v1'])
def test_api_queue_restart_retry_and_idempotency(tmp_path, feed):
    source = tmp_path/'input.json'
    data=payload() if feed=='quark_all_v1' else fixture()
    if feed=='quark_all_v1':data['datasets'][0]['rows'][0][-1]='1.234567890123456789'
    source.write_text(json.dumps(data), encoding='utf-8')
    state = tmp_path/'state'
    endpoint='https://example.test'
    with queue(state,endpoint,'fixture') as db:
        key=enqueue_api(db,state,source,feed)
        assert enqueue_api(db,state,source,feed)==key
        assert db.execute('SELECT count(*) FROM uploads').fetchone()[0]==1
    def offline(request):
        raise httpx.ReadTimeout('synthetic lost acknowledgement',request=request)
    with queue(state,endpoint,'fixture') as db:
        with httpx.Client(transport=httpx.MockTransport(offline)) as client:
            result=run_once(db,state,client,endpoint,now=1000,jitter=lambda:0)
        assert result[0]['error']=='NETWORK_RETRY'
    batch=str(uuid.uuid4())
    def accepted(request):
        assert b'filename="'+key.encode()+b'.json"' in request.content
        assert b'application/json' in request.content
        assert b'1.234567890123456789' in request.content
        return httpx.Response(202,json={'batch_id':batch,'status':'received'})
    with queue(state,endpoint,'fixture') as db:
        with httpx.Client(transport=httpx.MockTransport(accepted)) as client:
            assert run_once(db,state,client,endpoint,now=1100)[0]['status']=='received'
        with httpx.Client(transport=httpx.MockTransport(lambda r:httpx.Response(200,json={'id':batch,'status':'succeeded'}))) as client:
            assert run_once(db,state,client,endpoint,now=1200)[0]['status']=='succeeded'


def test_api_cannot_enter_production_queue(tmp_path):
    source=tmp_path/'input.json';source.write_text(json.dumps(fixture()),encoding='utf-8')
    with queue(tmp_path/'state','https://example.test','fixture') as db:
        db.execute("INSERT INTO config VALUES('mode','production')");db.commit()
        with pytest.raises(ValueError):enqueue_api(db,tmp_path/'state',source)
