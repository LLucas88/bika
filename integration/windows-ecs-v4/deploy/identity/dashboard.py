"""Isolated acceptance dashboard, using existing OIDC and controlled query endpoint."""
import json
import os
from pathlib import Path
from uuid import UUID

from fastapi import Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy import text
from core.authz.identity import authenticated_identity
from core.authz.authorization import authorized
from oidc_metrics import source_brand
from crm_parser import HEADERS


def options(identity):
    try:
        bindings = json.loads(Path(os.environ['V4_OIDC_BINDINGS_FILE']).read_text())['bindings']
    except (OSError, KeyError, ValueError):
        raise HTTPException(503, 'approved_identity_binding_required') from None
    result = []
    for row in bindings:
        tenant, brand = UUID(row['tenant_id']), UUID(row['brand_id'])
        try:
            with authorized(identity, tenant, 'data.query') as (db, _, scope):
                if brand not in scope.brands:
                    continue
                source_brand(tenant, brand)
                name = db.execute(text('SELECT name FROM bi.brands WHERE id=:id'), {'id': brand}).scalar_one()
                result.append({'tenant': str(tenant), 'brand': str(brand), 'name': name})
        except HTTPException as exc:
            if exc.status_code != 403:
                raise
    return result


def render(choices):
    boot = json.dumps({'choices': choices, 'metrics': list(HEADERS[3:])}, ensure_ascii=True).replace('<', '\\u003c')
    return Path(__file__).with_name('dashboard.html').read_text(encoding='utf-8').replace('__BOOTSTRAP_JSON__', boot)


def install(app):
    @app.get('/access', response_class=HTMLResponse)
    def access(identity=Depends(authenticated_identity)):
        choices = options(identity)
        boot = json.dumps({'choices': choices}, ensure_ascii=True).replace('<', '\\u003c')
        return Path(__file__).with_name('data_dashboard.html').read_text(encoding='utf-8').replace('__BOOTSTRAP_JSON__', boot)
