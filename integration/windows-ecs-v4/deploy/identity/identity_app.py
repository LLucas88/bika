"""Minimal isolated login landing page; existing OIDC and authorization remain authoritative."""
from fastapi.responses import HTMLResponse
from dashboard import install
from oidc_metrics import create_app
from workbook_inventory import install as install_inventory
from api_table_inventory import install as install_api_inventory

app = create_app()

@app.get('/', response_class=HTMLResponse)
def welcome():
    return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>BI 隔离验收</title><h1>BI 隔离验收</h1><p>仅使用隔离测试样本，尚未发布正式经营数据。</p><p><a href="/auth/oidc/start">登录 BI</a></p><p><a href="/identity/realms/bi-isolated/account/">初始化账号、修改密码和绑定手机验证码</a></p></html>'

install(app)
install_inventory(app)
install_api_inventory(app)
