"""Generate contracts from the same application factories used by HTTP services."""
import json
from pathlib import Path

from core.http import create_app

root = Path(__file__).resolve().parents[1] / "packages/contracts"
root.mkdir(parents=True, exist_ok=True)
for service in ["api", "platform-api"]:
    (root / f"{service}.openapi.json").write_text(
        json.dumps(create_app(service).openapi(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("Generated tenant and platform OpenAPI schemas")
