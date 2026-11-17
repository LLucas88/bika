"""Operator-only recovery; never bypass validation, version ordering or test-only boundaries."""
import json


def replay(db, batch_id, reason):
    if len(reason.strip()) < 8:
        raise ValueError('Explicit review reason required')
    row = db.execute("SELECT tenant_id,status,test_only FROM ingest.batches WHERE id=%s FOR UPDATE", (batch_id,)).fetchone()
    if not row or row[1] not in ('failed', 'quarantined') or not row[2]:
        raise ValueError('Only reviewed isolated failed/quarantined batches can replay')
    db.execute("INSERT INTO ingest.worker_audit(tenant_id,event,reason,details) VALUES(%s,'replay',%s,%s::jsonb)",
               (row[0], reason, json.dumps({'batch_id': str(batch_id), 'previous_status': row[1]})))
    db.execute("UPDATE ingest.batches SET status='received',attempts=0,claim_id=NULL,lease_until=NULL,error_code=NULL,next_attempt_at=now() WHERE id=%s", (batch_id,))
