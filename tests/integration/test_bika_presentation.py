"""Real PG17/Redis, signed OIDC HTTP fixture; no authenticated dependency override."""

import os
from uuid import uuid4
import psycopg
from psycopg.types.json import Jsonb
from fastapi.testclient import TestClient
from test_p1_security import security  # noqa: F401
from test_report_login import report_app  # noqa: F401


def test_presentation_export_rls_and_revocation(security, report_app):  # noqa: F811 -- pytest fixtures
    s = security

    def row(n, values):
        return {
            "row_number": n,
            "cells": [
                {"value": str(v), "type": "n" if isinstance(v, int) else "s", "formula": None} for v in values
            ],
        }

    document = {
        "name": "经营-月度生意",
        "headers": ["品牌名", "统计月份", "当月累计净GMV"],
        "merges": [],
        "status": "available",
        "rows": [row(1, ["品牌名", "统计月份", "当月累计净GMV"]), row(2, ["合成甲", "202607", 123])],
    }
    with psycopg.connect(os.environ["ADMIN_DSN"]) as db:
        db.execute(
            "INSERT INTO bi_report.sheets(tenant_id,batch_hash,sheet_index,document) VALUES(%s,%s,1,%s)",
            (s["A"]["tenant"], "synthetic-bika", Jsonb(document)),
        )
    assert s["login"]().status_code == 303
    report_app.state.oidc_transport = s["app"].state.oidc_transport
    with TestClient(report_app, base_url="https://testserver") as c:
        root = "/api/v1/reports/" + str(s["A"]["tenant"])
        assert c.get(root + "/presentation").status_code == 401
        assert c.get('/api/v1/reports/workspaces').status_code == 401
        c.cookies.update(s["client"].cookies)
        workspaces = c.get('/api/v1/reports/workspaces')
        assert workspaces.status_code == 200
        assert [w['id'] for w in workspaces.json()] == [str(s['A']['tenant'])]
        r = c.get(root + "/presentation")
        assert r.status_code == 200, r.text
        assert r.json()["overview"]["当月累计净GMV"]["value"] == "123"
        assert c.get(root + "/presentation?brand=other").status_code == 422
        assert c.get(root + "/presentation?period=202613").status_code == 422
        assert c.get("/api/v1/reports/" + str(uuid4()) + "/presentation").status_code == 403
        other = c.get("/api/v1/reports/" + str(s["B"]["tenant"]) + "/presentation")
        assert other.status_code == 200 and other.json()["overview"] == {}
        export = c.get(root + "/sheets/1/export")
        assert export.status_code == 200, export.text
        assert "123" in export.text and export.headers["cache-control"] == "no-store"
        with psycopg.connect(os.environ["ADMIN_DSN"]) as db:
            db.execute(
                "DELETE FROM bi.role_permissions WHERE role_id=%s AND permission_key='data.export'",
                (s["A"]["owner"],),
            )
        assert c.get(root + "/sheets/1/export").status_code == 403
        with psycopg.connect(os.environ["ADMIN_DSN"]) as db:
            db.execute("UPDATE bi.tenant_memberships SET status='suspended' WHERE id=%s", (s["A"]["member"],))
        assert c.get(root + "/presentation").status_code == 403
        assert c.get('/api/v1/reports/workspaces').json() == []
    with psycopg.connect(os.environ["TEST_API_DSN"]) as db:
        assert db.execute("SELECT count(*) FROM bi_report.sheets").fetchone()[0] == 0
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(s["B"]["tenant"]),))
        assert (
            db.execute(
                "SELECT count(*) FROM bi_report.sheets WHERE tenant_id=%s", (s["A"]["tenant"],)
            ).fetchone()[0]
            == 0
        )
        assert db.execute(
            "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='bi_report.sheets'::regclass"
        ).fetchone() == (True, True)
        assert db.execute(
            "SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user"
        ).fetchone() == (False, False)
