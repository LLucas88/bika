"""Relay each approved brand through its own credential and durable queue."""
import json
from pathlib import Path
from brand_scope import approved_scope
import cloud_sender
import agent


def main():
    cfg=json.loads(Path('/run/multi-brand-runtime.json').read_text())
    if cfg.get('test_only') is not True:raise ValueError('isolated_only')
    failed=False
    for entry in cfg['brands']:
        bid=entry['source_brand_id'];approved_scope(bid,entry['brand_name'])
        root=Path('/state') if bid=='9000003' else Path('/state/brands')/bid
        config=Path('/run/config.json') if bid=='9000003' else Path('/run/brand-secrets')/bid/'config.json'
        token=Path('/run/secrets/ingest_token') if bid=='9000003' else Path('/run/brand-secrets')/bid/'ingest_token'
        try:
            c=json.loads(config.read_text())
            if bid!='9000003' and (c['source_brand_id']!=bid or c['brand_name']!=entry['brand_name']):raise ValueError('relay_scope_mismatch')
            failed=bool(cloud_sender.main(root,config,token)) or failed
        except agent.AlreadyRunning:pass
        except Exception:
            print(json.dumps({'source_brand_id':bid,'error_code':'BRAND_SENDER_FAILED'}));failed=True
    return 2 if failed else 0


if __name__=='__main__':raise SystemExit(main())
