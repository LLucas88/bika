"""Synthetic cloud relay boundary tests; not real-source acceptance."""

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
import cloud_sender
from test_api_all import payload


def setup(tmp_path, status="exported"):
    root = tmp_path / "state"
    (root / "collector").mkdir(parents=True)
    (root / "collector/collection-status.json").write_text(json.dumps({"status": status, "test_only": True}))
    (root / "collector/api-datasets.json").write_text(json.dumps(payload()), encoding="utf8")
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"endpoint": "https://192.0.2.17", "test_only": True, "collector_id": "fixture"})
    )
    token = tmp_path / "token"
    token.write_text("synthetic-not-a-real-token")
    return root, config, token


@pytest.mark.parametrize("status", ["collecting", "blocked", "preflight_passed"])
def test_no_partial_snapshot_enqueued(tmp_path, monkeypatch, status):
    args = setup(tmp_path, status)
    monkeypatch.setattr(cloud_sender.agent, "run_once", lambda *a: [])
    assert cloud_sender.main(*args) == 0
    with sqlite3.connect(args[0] / "sender/queue.sqlite") as db:
        assert db.execute("SELECT count(*) FROM uploads").fetchone()[0] == 0


def test_complete_isolated_handoff_idempotent_and_tls(tmp_path, monkeypatch):
    args = setup(tmp_path)
    real_client = httpx.Client
    requests = []

    def send(req):
        requests.append(req)
        assert req.url.host == "192.0.2.17"
        assert b'name="test_only"\r\n\r\ntrue' in req.content
        return httpx.Response(
            202, json={"batch_id": "00000000-0000-0000-0000-000000000001", "status": "received"}
        )

    def factory(**kw):
        assert kw["verify"] is True and kw["trust_env"] is False and kw["follow_redirects"] is False
        return real_client(transport=httpx.MockTransport(send), **kw)

    monkeypatch.setattr(cloud_sender.httpx, "Client", factory)
    assert cloud_sender.main(*args) == 0
    assert cloud_sender.main(*args) == 0
    assert len(requests) == 1
    with sqlite3.connect(args[0] / "sender/queue.sqlite") as db:
        assert db.execute("SELECT feed,test_only,status FROM uploads").fetchall() == [
            ("quark_all_v1", 1, "received")
        ]


@pytest.mark.parametrize("change", [{"test_only": False}, {"endpoint": "https://other.invalid"}])
def test_other_destination_or_production_rejected(tmp_path, change):
    args = setup(tmp_path)
    cfg = json.loads(args[1].read_text())
    cfg.update(change)
    args[1].write_text(json.dumps(cfg))
    with pytest.raises(ValueError, match="unapproved_cloud_relay"):
        cloud_sender.main(*args)


def test_incomplete_table_set_rejected(tmp_path):
    args = setup(tmp_path)
    data = payload()
    data["datasets"].pop()
    (args[0] / "collector/api-datasets.json").write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError):
        cloud_sender.main(*args)


def test_timer_contracts():
    root = Path(__file__).parents[1] / "deploy/cloud-collector"
    assert "01:00:00 Asia/Shanghai" in (root / "bi-source-collector.timer").read_text()
    assert "Persistent=true" in (root / "bi-source-collector.timer").read_text()
    service = (root / "bi-source-collector.service").read_text()
    assert "Restart=on-failure" in service and "RestartSec=15min" in service
    assert "StartLimitBurst=3" in service
    assert "ExecStartPost=/usr/bin/systemctl start --no-block bi-source-sender.service" in service
    assert "ExecStart=/usr/bin/docker compose run --rm sender" not in service
