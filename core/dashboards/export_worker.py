"""Export renderer running under the dedicated, RLS-limited export role."""
import csv
import os
import tempfile
import zipfile
from decimal import Decimal
from pathlib import Path
from uuid import UUID
from xml.sax.saxutils import escape

import psycopg
from psycopg.rows import dict_row

from core.metrics.routes import MetricQuery, TEMPLATES


def _safe_cell(value):
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    value = "" if value is None else str(value)
    if value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _write_xlsx(path, rows):
    headers = ["图表", "维度", "值"]
    all_rows = [headers] + [[_safe_cell(row.get(k)) for k in ("widget", "dimension", "value")] for row in rows]
    def col(index):
        result = ""
        while index:
            index, remainder = divmod(index - 1, 26)
            result = chr(65 + remainder) + result
        return result
    body = []
    for row_index, row in enumerate(all_rows, 1):
        cells = []
        for col_index, value in enumerate(row, 1):
            address = f"{col(col_index)}{row_index}"
            cells.append(f'<c r="{address}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
        body.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        archive.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="数据" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        sheet = '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>' + "".join(body) + "</sheetData></worksheet>"
        archive.writestr("xl/worksheets/sheet1.xml", sheet)


def _allowed_stores(db, member_id):
    grants = db.execute("""SELECT a.scope_type,a.brand_id,a.store_id FROM bi.role_assignments a
      JOIN bi.role_permissions p ON p.tenant_id=a.tenant_id AND p.role_id=a.role_id
      WHERE a.membership_id=%s AND p.permission_key='data.export'
        AND (a.expires_at IS NULL OR a.expires_at>now())""", (member_id,)).fetchall()
    if not grants:
        raise ValueError("EXPORT_PERMISSION_REVOKED")
    all_tenant = any(row["scope_type"] == "tenant" for row in grants)
    brand_ids = {row["brand_id"] for row in grants if row["brand_id"]}
    store_ids = {row["store_id"] for row in grants if row["store_id"]}
    active = db.execute("""SELECT s.id,s.brand_id FROM bi.stores s JOIN bi.brands b
      ON b.tenant_id=s.tenant_id AND b.id=s.brand_id
      WHERE s.status='active' AND b.status='active'""").fetchall()
    for row in active:
        if all_tenant or row["brand_id"] in brand_ids:
            store_ids.add(row["id"])
    active_ids = {row["id"] for row in active}
    return store_ids & active_ids


def _query_widget(db, tenant_id, member_id, allowed, widget):
    metric = db.execute("""SELECT m.metric_key,v.version,v.status,v.definition
      FROM bi.metric_definitions m JOIN bi.metric_versions v
        ON v.tenant_id=m.tenant_id AND v.metric_id=m.id
      WHERE m.tenant_id=%s AND m.id=%s AND v.id=%s""",
      (tenant_id, widget["metric_id"], widget["metric_version_id"])).fetchone()
    if not metric or metric["status"] != "published" or metric["metric_key"] not in TEMPLATES:
        raise ValueError("EXPORT_METRIC_UNAVAILABLE")
    query = MetricQuery.model_validate(widget["query"])
    if metric["metric_key"] == "source.net_amount_sum" and "currency" not in query.dimensions and len(query.currencies) != 1:
        raise ValueError("CURRENCY_SCOPE_REQUIRED")
    if not set(query.store_ids) <= allowed:
        raise ValueError("EXPORT_PERMISSION_REVOKED")
    permitted_brands = {row["brand_id"] for row in db.execute("SELECT id,brand_id FROM bi.stores WHERE id=ANY(%s)", (list(allowed),)).fetchall()}
    if not set(query.brand_ids) <= permitted_brands:
        raise ValueError("EXPORT_PERMISSION_REVOKED")
    dataset = db.execute("""SELECT id,data_source_id,entity_type,status FROM bi.datasets
      WHERE tenant_id=%s AND id=%s""", (tenant_id, UUID(metric["definition"]["dataset_id"]))).fetchone()
    if not dataset or dataset["status"] != "active" or dataset["entity_type"] not in ("order_detail", "store_day_aggregate"):
        raise ValueError("EXPORT_DATASET_UNAVAILABLE")
    table = {"order_detail": "bi.fact_orders", "store_day_aggregate": "bi.fact_store_day"}[dataset["entity_type"]]
    fields = {"business_date": "f.business_date", "brand_id": "f.brand_id", "store_id": "f.store_id", "currency": "f.currency"}
    group = [fields[name] for name in query.dimensions]
    select = [f"{fields[name]} AS {name}" for name in query.dimensions]
    select.append("count(*)::bigint AS value" if metric["metric_key"] == "source.record_count" else "sum(f.net_amount)::numeric(30,2) AS value")
    pipelines = db.execute("SELECT id FROM bi.sync_pipelines WHERE tenant_id=%s AND dataset_id=%s", (tenant_id, dataset["id"])).fetchall()
    pipeline_ids = [row["id"] for row in pipelines]
    stores = allowed & (set(query.store_ids) if query.store_ids else allowed)
    if not stores:
        return []
    brands = query.brand_ids
    currencies = query.currencies
    sql = f"""SELECT {','.join(select)} FROM {table} f
      WHERE f.tenant_id=%s AND f.data_source_id=%s AND f.sync_pipeline_id=ANY(%s)
        AND f.store_id=ANY(%s) AND f.business_date>=%s AND f.business_date<%s
        AND f.is_deleted IS NOT TRUE
        AND (cardinality(%s::uuid[])=0 OR f.brand_id=ANY(%s))
        AND (cardinality(%s::text[])=0 OR f.currency=ANY(%s))"""
    if group:
        sql += " GROUP BY " + ",".join(group)
        sql += " ORDER BY value DESC" if query.order_by == "value_desc" else " ORDER BY value ASC" if query.order_by == "value_asc" else " ORDER BY " + ",".join(group)
    sql += " LIMIT %s"
    rows = db.execute(sql, (tenant_id, dataset["data_source_id"], pipeline_ids, list(stores), query.date_from,
                            query.date_to, brands, brands, currencies, currencies, query.limit)).fetchall()
    result = []
    for row in rows:
        dimension = ", ".join(f"{key}={row[key]}" for key in query.dimensions) or "合计"
        result.append({"widget": widget["title"], "dimension": dimension, "value": row["value"]})
    return result


def execute_export(tenant_id, job_id, database_url, storage_root):
    dsn = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    root = Path(storage_root).resolve()
    with psycopg.connect(dsn, row_factory=dict_row) as db:
        role = db.execute("SELECT current_user,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb FROM pg_roles WHERE rolname=current_user").fetchone()
        if tuple(role.values()) != ("bi_export_worker_login", False, False, False, False):
            raise RuntimeError("UNSAFE_EXPORT_ROLE")
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(tenant_id),))
        db.execute("SET LOCAL statement_timeout='30s'")
        job = db.execute("""SELECT id,requested_by_membership_id,export_format,status,request_payload
          FROM bi.export_jobs WHERE tenant_id=%s AND id=%s FOR UPDATE""", (tenant_id, job_id)).fetchone()
        if not job:
            return "missing"
        if job["status"] in ("succeeded", "expired"):
            return job["status"]
        if job["status"] != "queued":
            return job["status"]
        member = db.execute("""SELECT m.status,t.status AS tenant_status FROM bi.tenant_memberships m
          JOIN bi.tenants t ON t.id=m.tenant_id WHERE m.tenant_id=%s AND m.id=%s""",
                            (tenant_id, job["requested_by_membership_id"])).fetchone()
        if not member or member["status"] != "active" or member["tenant_status"] != "active":
            db.execute("UPDATE bi.export_jobs SET status='failed',finished_at=now() WHERE tenant_id=%s AND id=%s", (tenant_id, job_id))
            return "failed"
        try:
            allowed = _allowed_stores(db, job["requested_by_membership_id"])
            rows = []
            for widget in job["request_payload"]["widgets"]:
                rows.extend(_query_widget(db, tenant_id, job["requested_by_membership_id"], allowed, widget))
            relative = Path(str(tenant_id)) / f"{job_id}.{job['export_format']}"
            target = (root / relative).resolve()
            if root not in target.parents:
                raise ValueError("EXPORT_PATH_INVALID")
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, temp_name = tempfile.mkstemp(prefix=".export-", dir=target.parent)
            os.close(fd)
            try:
                if job["export_format"] == "csv":
                    with open(temp_name, "w", newline="", encoding="utf-8-sig") as stream:
                        writer = csv.writer(stream)
                        writer.writerow(["图表", "维度", "值"])
                        for row in rows:
                            writer.writerow([_safe_cell(row[k]) for k in ("widget", "dimension", "value")])
                elif job["export_format"] == "xlsx":
                    _write_xlsx(temp_name, rows)
                else:
                    raise ValueError("EXPORT_FORMAT_INVALID")
                os.replace(temp_name, target)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)
            db.execute("UPDATE bi.export_jobs SET status='succeeded',storage_object_key=%s,finished_at=now() WHERE tenant_id=%s AND id=%s",
                       (relative.as_posix(), tenant_id, job_id))
            return "succeeded"
        except Exception:
            db.execute("UPDATE bi.export_jobs SET status='failed',finished_at=now() WHERE tenant_id=%s AND id=%s", (tenant_id, job_id))
            return "failed"
