"""Tenant dashboard lifecycle. Widget data always comes from the metric API."""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.dialects.postgresql import JSONB

from core.authz.authorization import authorized, require_global
from core.authz.identity import VerifiedIdentity, authenticated_identity
from core.authz.oidc import deny
from core.authz.routes import audit
from core.metrics.routes import MetricQuery
from core.config import settings

router = APIRouter(prefix="/api/v1/tenants/{tenant_id}")


class WidgetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    metric_id: UUID
    visualization: Literal["kpi", "line", "bar", "pie", "table"]
    title: str = Field(min_length=1, max_length=120)
    query: MetricQuery
    display: dict = Field(default_factory=dict)


class DashboardInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    layout: dict = Field(default_factory=dict)
    widgets: list[WidgetInput] = Field(min_length=1, max_length=24)


class DashboardEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=120)
    layout: dict = Field(default_factory=dict)
    widgets: list[WidgetInput] = Field(min_length=1, max_length=24)


class ExportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dashboard_id: UUID
    format: Literal["csv", "xlsx"]


def _export_path(key):
    from pathlib import Path
    root = Path(settings().export_storage_path).resolve()
    path = (root / key).resolve()
    if root not in path.parents:
        deny("RESOURCE_NOT_FOUND", 404)
    return path


def _authorized_widgets(db, tenant_id, scope, widgets):
    rows = []
    for widget in widgets:
        metric = db.execute(text("""SELECT v.id AS version_id,v.status,m.metric_key
          FROM bi.metric_definitions m JOIN bi.metric_versions v
            ON v.tenant_id=m.tenant_id AND v.metric_id=m.id
          WHERE m.tenant_id=:tenant AND m.id=:metric AND v.is_current=true"""),
          {"tenant": tenant_id, "metric": widget.metric_id}).mappings().first()
        if not metric or metric["status"] != "published":
            deny("METRIC_NOT_PUBLISHED", 409)
        if not set(widget.query.brand_ids) <= scope.brands or not set(widget.query.store_ids) <= scope.stores:
            deny("STORE_SCOPE_DENIED", 403)
        if metric["metric_key"] == "source.net_amount_sum" and "currency" not in widget.query.dimensions and len(widget.query.currencies) != 1:
            deny("CURRENCY_SCOPE_REQUIRED", 422)
        rows.append((widget, metric["version_id"]))
    return rows


def _materialize(db, tenant_id, dashboard_id, membership_id=None):
    dashboard = db.execute(text("SELECT id,title,status,layout_json,revision,owner_membership_id,updated_at FROM bi.dashboards WHERE tenant_id=:tenant AND id=:id"),
                           {"tenant": tenant_id, "id": dashboard_id}).mappings().first()
    if not dashboard:
        deny("RESOURCE_NOT_FOUND", 404)
    widgets = db.execute(text("""SELECT w.id,w.metric_version_id,v.metric_id,w.visualization,w.title,
          w.query_config,w.display_config,w.order_index
          FROM bi.dashboard_widgets w JOIN bi.metric_versions v
            ON v.tenant_id=w.tenant_id AND v.id=w.metric_version_id
          WHERE w.tenant_id=:tenant AND w.dashboard_id=:id ORDER BY w.order_index,w.id"""),
                         {"tenant": tenant_id, "id": dashboard_id}).mappings().all()
    favorite = bool(membership_id and db.execute(text("SELECT 1 FROM bi.dashboard_favorites WHERE tenant_id=:tenant AND membership_id=:member AND dashboard_id=:id"),
                                                {"tenant": tenant_id, "member": membership_id, "id": dashboard_id}).first())
    return {"id": dashboard["id"], "title": dashboard["title"], "status": dashboard["status"], "is_favorite": favorite,
            "layout": dashboard["layout_json"], "revision": dashboard["revision"],
            "owner_membership_id": dashboard["owner_membership_id"], "updated_at": dashboard["updated_at"],
            "widgets": [{"id": w["id"], "metric_id": w["metric_id"], "metric_version_id": w["metric_version_id"],
                         "visualization": w["visualization"], "title": w["title"], "query": w["query_config"],
                         "display": w["display_config"], "order_index": w["order_index"]} for w in widgets]}


def _replace_widgets(db, tenant_id, dashboard_id, rows):
    db.execute(text("DELETE FROM bi.dashboard_widgets WHERE tenant_id=:tenant AND dashboard_id=:id"),
               {"tenant": tenant_id, "id": dashboard_id})
    for order, (widget, version_id) in enumerate(rows):
        db.execute(text("""INSERT INTO bi.dashboard_widgets
          (tenant_id,dashboard_id,metric_version_id,visualization,title,query_config,display_config,order_index)
          VALUES (:tenant,:dashboard,:version,:visualization,:title,:query,:display,:order)""").bindparams(
            __import__("sqlalchemy").bindparam("query", type_=JSONB), __import__("sqlalchemy").bindparam("display", type_=JSONB)),
            {"tenant": tenant_id, "dashboard": dashboard_id, "version": version_id,
             "visualization": widget.visualization, "title": widget.title,
             "query": widget.query.model_dump(mode="json"), "display": widget.display, "order": order})


@router.get("/dashboards")
def listing(tenant_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.read") as (db, ctx, _):
        ids = db.execute(text("""SELECT id FROM bi.dashboards WHERE tenant_id=:tenant
          AND (status='published' OR owner_membership_id=:member) ORDER BY updated_at DESC LIMIT 100"""),
                         {"tenant": tenant_id, "member": ctx.membership_id}).scalars().all()
        return [_materialize(db, tenant_id, value, ctx.membership_id) for value in ids]


@router.post("/dashboards", status_code=201)
def create(tenant_id: UUID, value: DashboardInput, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.create", write=True) as (db, ctx, scope):
        rows = _authorized_widgets(db, tenant_id, scope, value.widgets)
        dashboard_id = db.execute(text("""INSERT INTO bi.dashboards(tenant_id,title,owner_membership_id,layout_json)
          VALUES (:tenant,:title,:member,:layout) RETURNING id""").bindparams(
            __import__("sqlalchemy").bindparam("layout", type_=JSONB)),
            {"tenant": tenant_id, "title": value.title, "member": ctx.membership_id, "layout": value.layout}).scalar_one()
        _replace_widgets(db, tenant_id, dashboard_id, rows)
        audit(db, ctx, "dashboard.create", dashboard_id)
        return _materialize(db, tenant_id, dashboard_id)


@router.get("/dashboards/{dashboard_id}")
def detail(tenant_id: UUID, dashboard_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.read") as (db, ctx, _):
        result = _materialize(db, tenant_id, dashboard_id, ctx.membership_id)
        if result["status"] != "published" and result["owner_membership_id"] != ctx.membership_id:
            deny("RESOURCE_NOT_FOUND", 404)
        return result


@router.patch("/dashboards/{dashboard_id}")
def edit(tenant_id: UUID, dashboard_id: UUID, value: DashboardEdit,
         identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.edit", write=True) as (db, ctx, scope):
        old = db.execute(text("SELECT owner_membership_id,status FROM bi.dashboards WHERE tenant_id=:tenant AND id=:id FOR UPDATE"),
                         {"tenant": tenant_id, "id": dashboard_id}).first()
        if not old or old.status == "archived":
            deny("RESOURCE_NOT_FOUND", 404)
        if old.owner_membership_id != ctx.membership_id:
            require_global(scope)
        rows = _authorized_widgets(db, tenant_id, scope, value.widgets)
        db.execute(text("UPDATE bi.dashboards SET title=:title,layout_json=:layout,revision=revision+1,updated_at=now(),status='draft' WHERE tenant_id=:tenant AND id=:id").bindparams(
            __import__("sqlalchemy").bindparam("layout", type_=JSONB)),
            {"tenant": tenant_id, "id": dashboard_id, "title": value.title, "layout": value.layout})
        _replace_widgets(db, tenant_id, dashboard_id, rows)
        audit(db, ctx, "dashboard.edit", dashboard_id)
        return _materialize(db, tenant_id, dashboard_id)


@router.post("/dashboards/{dashboard_id}/publish")
def publish(tenant_id: UUID, dashboard_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.publish", write=True) as (db, ctx, scope):
        row = db.execute(text("SELECT owner_membership_id,status FROM bi.dashboards WHERE tenant_id=:tenant AND id=:id FOR UPDATE"),
                         {"tenant": tenant_id, "id": dashboard_id}).first()
        if not row:
            deny("RESOURCE_NOT_FOUND", 404)
        if row.owner_membership_id != ctx.membership_id:
            require_global(scope)
        db.execute(text("UPDATE bi.dashboards SET status='published',revision=revision+1,updated_at=now() WHERE tenant_id=:tenant AND id=:id"),
                   {"tenant": tenant_id, "id": dashboard_id})
        audit(db, ctx, "dashboard.publish", dashboard_id)
        return _materialize(db, tenant_id, dashboard_id)


@router.delete("/dashboards/{dashboard_id}", status_code=204)
def remove(tenant_id: UUID, dashboard_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.delete", write=True) as (db, ctx, scope):
        row = db.execute(text("SELECT owner_membership_id FROM bi.dashboards WHERE tenant_id=:tenant AND id=:id FOR UPDATE"),
                         {"tenant": tenant_id, "id": dashboard_id}).first()
        if not row:
            deny("RESOURCE_NOT_FOUND", 404)
        if row.owner_membership_id != ctx.membership_id:
            require_global(scope)
        db.execute(text("UPDATE bi.dashboards SET status='archived',revision=revision+1,updated_at=now() WHERE tenant_id=:tenant AND id=:id"),
                   {"tenant": tenant_id, "id": dashboard_id})
        audit(db, ctx, "dashboard.delete", dashboard_id)
        return None


@router.post("/dashboards/{dashboard_id}/favorite", status_code=204)
def favorite(tenant_id: UUID, dashboard_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.read", write=True) as (db, ctx, _):
        db.execute(text("""INSERT INTO bi.dashboard_favorites(tenant_id,membership_id,dashboard_id)
          SELECT :tenant,:member,id FROM bi.dashboards WHERE tenant_id=:tenant AND id=:id AND status='published'
          ON CONFLICT DO NOTHING"""), {"tenant": tenant_id, "member": ctx.membership_id, "id": dashboard_id})
        if not db.execute(text("SELECT 1 FROM bi.dashboard_favorites WHERE tenant_id=:tenant AND membership_id=:member AND dashboard_id=:id"),
                          {"tenant": tenant_id, "member": ctx.membership_id, "id": dashboard_id}).first():
            deny("RESOURCE_NOT_FOUND", 404)
        return None


@router.delete("/dashboards/{dashboard_id}/favorite", status_code=204)
def unfavorite(tenant_id: UUID, dashboard_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "dashboard.read", write=True) as (db, ctx, _):
        db.execute(text("DELETE FROM bi.dashboard_favorites WHERE tenant_id=:tenant AND membership_id=:member AND dashboard_id=:id"),
                   {"tenant": tenant_id, "member": ctx.membership_id, "id": dashboard_id})
        return None


@router.post("/exports", status_code=202)
def create_export(tenant_id: UUID, value: ExportInput, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "data.export", write=True) as (db, ctx, scope):
        dashboard = db.execute(text("SELECT id,status FROM bi.dashboards WHERE tenant_id=:tenant AND id=:id"),
                               {"tenant": tenant_id, "id": value.dashboard_id}).first()
        if not dashboard:
            deny("RESOURCE_NOT_FOUND", 404)
        if dashboard.status != "published":
            deny("DASHBOARD_NOT_PUBLISHED", 409)
        widgets = db.execute(text("""SELECT w.metric_version_id,v.metric_id,w.visualization,w.title,
          w.query_config,w.display_config,w.order_index FROM bi.dashboard_widgets w
          JOIN bi.metric_versions v ON v.tenant_id=w.tenant_id AND v.id=w.metric_version_id
          WHERE w.tenant_id=:tenant AND w.dashboard_id=:dashboard ORDER BY w.order_index"""),
                             {"tenant": tenant_id, "dashboard": value.dashboard_id}).mappings().all()
        if not widgets:
            deny("DASHBOARD_EMPTY", 422)
        snapshot = []
        for row in widgets:
            query = MetricQuery.model_validate(row["query_config"])
            metric = db.execute(text("SELECT status FROM bi.metric_versions WHERE tenant_id=:tenant AND id=:id"),
                                {"tenant": tenant_id, "id": row["metric_version_id"]}).first()
            if not metric or metric.status != "published":
                deny("METRIC_NOT_PUBLISHED", 409)
            if not set(query.brand_ids) <= scope.brands or not set(query.store_ids) <= scope.stores:
                deny("STORE_SCOPE_DENIED", 403)
            snapshot.append({"metric_id": str(row["metric_id"]), "metric_version_id": str(row["metric_version_id"]),
                             "visualization": row["visualization"], "title": row["title"],
                             "query": query.model_dump(mode="json"), "order_index": row["order_index"]})
        row = db.execute(text("""INSERT INTO bi.export_jobs
          (tenant_id,requested_by_membership_id,dashboard_id,export_format,request_payload,access_scope_snapshot,expires_at)
          VALUES (:tenant,:member,:dashboard,:format,:payload,:scope,now()+interval '1 day') RETURNING id,status,expires_at""").bindparams(
            __import__("sqlalchemy").bindparam("payload", type_=JSONB),
            __import__("sqlalchemy").bindparam("scope", type_=JSONB)),
            {"tenant": tenant_id, "member": ctx.membership_id, "dashboard": value.dashboard_id,
             "format": value.format, "payload": {"widgets": snapshot},
             "scope": {"brands": sorted(map(str, scope.brands)), "stores": sorted(map(str, scope.stores))}}).mappings().one()
        audit(db, ctx, "export.create", row["id"])
        job_id = row["id"]
    from core.pipelines.celery_app import app
    app.send_task("export.render", args=[str(tenant_id), str(job_id)], queue="exports")
    return {"id": job_id, "status": "queued", "expires_at": row["expires_at"]}


@router.get("/exports/{export_id}")
def export_status(tenant_id: UUID, export_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "data.export") as (db, ctx, _):
        row = db.execute(text("""SELECT id,status,export_format,created_at,finished_at,expires_at
          FROM bi.export_jobs WHERE tenant_id=:tenant AND id=:id AND requested_by_membership_id=:member"""),
                         {"tenant": tenant_id, "id": export_id, "member": ctx.membership_id}).mappings().first()
        if not row:
            deny("RESOURCE_NOT_FOUND", 404)
        return dict(row)


@router.get("/exports/{export_id}/download")
def download_export(tenant_id: UUID, export_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, "data.export") as (db, ctx, _):
        row = db.execute(text("""SELECT storage_object_key,export_format,expires_at FROM bi.export_jobs
          WHERE tenant_id=:tenant AND id=:id AND requested_by_membership_id=:member AND status='succeeded'"""),
                         {"tenant": tenant_id, "id": export_id, "member": ctx.membership_id}).mappings().first()
        if not row or not row["storage_object_key"] or not row["expires_at"]:
            deny("RESOURCE_NOT_FOUND", 404)
        if row["expires_at"] <= datetime.now(timezone.utc):
            deny("EXPORT_EXPIRED", 410)
        path = _export_path(row["storage_object_key"])
        if not path.is_file():
            deny("RESOURCE_NOT_FOUND", 404)
        suffix = row["export_format"]
        content_type = "text/csv; charset=utf-8" if suffix == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        return FileResponse(path, media_type=content_type, filename=f"bi-export-{export_id}.{suffix}")


