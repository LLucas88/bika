import json
import logging

logger = logging.getLogger("bi.events")


def event(name: str, **fields):
    allowed = {key: value for key, value in fields.items() if key in {"service", "request_id", "status", "route", "code"}}
    logger.warning(json.dumps({"event": name, **allowed}, ensure_ascii=False))
