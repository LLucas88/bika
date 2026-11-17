"""Linux-only relay of complete isolated snapshots through HTTPS, without DB access."""

import json
from pathlib import Path
import httpx
import agent
from api_queue import enqueue_api
from cloud_ingestion_status import publish_status


def main(
    root=Path("/state"), config_path=Path("/run/config.json"), token_path=Path("/run/secrets/ingest_token")
):
    cfg = json.loads(config_path.read_text())
    if cfg["endpoint"] != "https://192.0.2.17" or cfg["test_only"] is not True:
        raise ValueError("unapproved_cloud_relay")
    with agent.queue(root / "sender", cfg["endpoint"], cfg["collector_id"]) as db:
        status_path = root / "collector/collection-status.json"
        if status_path.exists():
            status = json.loads(status_path.read_text())
            if status.get("status") == "exported" and status.get("test_only") is True:
                enqueue_api(db, root / "sender", root / "collector/api-datasets.json", "quark_all_v1",
                            cfg.get('source_brand_id', '9000003'), cfg.get('brand_name', '演示品牌丙'))
        token = token_path.read_text().strip()
        with httpx.Client(
            headers={"Authorization": "Bearer " + token},
            verify=True,
            follow_redirects=False,
            trust_env=False,
            timeout=120,
        ) as client:
            result = agent.run_once(db, root / "sender", client, cfg["endpoint"])
        try:
            publish_status(db, root / 'collector/ingestion-status.json')
        except OSError:
            # Receipt projection failure must not change an already accepted upload.
            print('RECEIPT_METADATA_NOT_UPDATED')
        print(json.dumps(result))
        return (
            2
            if db.execute(
                "SELECT 1 FROM uploads WHERE status IN ('blocked','failed','quarantined') LIMIT 1"
            ).fetchone()
            else 0
        )


if __name__ == "__main__":
    try:
        result = main()
    except agent.AlreadyRunning:
        print("SENDER_ALREADY_RUNNING")
        result = 0
    except Exception:
        # No exception objects: HTTP/client/parser errors may contain credentials or source rows.
        print("SENDER_FAILED_SEE_RESTRICTED_QUEUE_STATUS")
        result = 2
    raise SystemExit(result)
