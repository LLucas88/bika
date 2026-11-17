"""Publish only isolated sender receipt metadata; the login service never opens the queue."""
import json
from datetime import datetime, timezone


def snapshot(db):
    def row(success_only=False):
        sql = "SELECT captured_at,status,batch_id FROM uploads WHERE feed='quark_all_v1' AND test_only=1"
        if success_only:
            sql += " AND status='succeeded'"
        value = db.execute(sql + ' ORDER BY captured_at DESC LIMIT 1').fetchone()
        return dict(zip(['captured_at', 'status', 'batch_id'], value)) if value else None
    return dict(queue_available=True, latest=row(), last_success=row(True))


def publish_status(db, target):
    result = snapshot(db)
    result['checked_at'] = datetime.now(timezone.utc).isoformat()
    temp = target.with_suffix('.partial')
    temp.write_text(json.dumps(result))
    temp.chmod(0o600)
    temp.replace(target)
