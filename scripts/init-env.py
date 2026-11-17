"""Append V3 local-only secrets, preserving legacy configuration. Never print passwords."""
from pathlib import Path
import secrets

root = Path(__file__).resolve().parents[1]
target = root / ".env"
existing = target.read_text("utf-8") if target.exists() else ""
keys = {line.split("=", 1)[0] for line in existing.splitlines() if "=" in line}
values = {"V3_PG_PASSWORD": secrets.token_hex(24), "V3_MIGRATOR_PASSWORD": secrets.token_hex(24)}
for role in ["API", "PLATFORM_ADMIN", "SYNC_WORKER", "EXPORT_WORKER", "CONNECTOR_ADMIN", "IDENTITY", "PROVISIONER", "SCHEDULER", "MONITOR"]:
    values[f"V3_BI_{role}_PASSWORD"] = secrets.token_hex(24)
values.update(V3_HTTP_PORT="18080", V3_APP_ORIGIN="http://localhost:18080")
for key in ['V3_KEYCLOAK_ADMIN_PASSWORD', 'V3_OIDC_TENANT_SECRET', 'V3_OIDC_PLATFORM_SECRET', 'V3_TENANT_SESSION_PASSWORD', 'V3_PLATFORM_SESSION_PASSWORD']:
    values[key] = secrets.token_hex(24)
with target.open("a", encoding="utf-8") as output:
    output.write("\n" + "".join(f"{k}={v}\n" for k, v in values.items() if k not in keys))
print("V3 local configuration ready; existing keys preserved, no secrets displayed")
source_dir = root / '.local' / 'sources'
source_dir.mkdir(parents=True, exist_ok=True)
registry = source_dir / 'registry.json'
if not registry.exists():
    registry.write_text('{"endpoints": {}}\n', encoding='utf-8')
print('P2 source registry ready; empty until operator approves source configuration')
