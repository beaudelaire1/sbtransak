"""Journaux JSON sur la sortie standard, avec `request_id` (ARCHITECTURE.md §8.5)."""

import json
import logging
from datetime import UTC, datetime

from apps.core.context import current_request_id
from apps.core.redaction import redact


class RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": redact(record.getMessage()),  # jetons des URL (ex. « Not Found: /paiement/<jeton>/ »)
            "request_id": getattr(record, "request_id", "-"),
        }
        if record.exc_info:
            data["exc"] = redact(self.formatException(record.exc_info))
        return json.dumps(data, ensure_ascii=False)
