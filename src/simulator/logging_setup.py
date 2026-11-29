"""JSON-lines logging. Message traffic goes to logger 'simulator.msg' (one JSON object per line)."""
from __future__ import annotations

import json
import logging
import sys
import time
from typing import Optional

from simulator.adapters.base import Message


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        data = {"ts": time.time(), "level": record.levelname, "logger": record.name,
                "msg": record.getMessage()}
        extra = getattr(record, "msg_info", None)
        if extra:
            data.update(extra)
        return json.dumps(data, ensure_ascii=False)


def configure(level: str = "INFO", path: Optional[str] = None) -> None:
    handler: logging.Handler = logging.FileHandler(path, encoding="utf-8") if path else logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("simulator")
    root.handlers[:] = [handler]
    root.setLevel(level)
    root.propagate = False


_msg_log = logging.getLogger("simulator.msg")


def message_log_hook(direction: str, msg: Message) -> None:
    _msg_log.info("%s %s", direction, msg.sf, extra={"msg_info": {
        "dir": direction, "sf": msg.sf, "wbit": msg.wbit, "system_bytes": msg.system_bytes,
        "conn": msg.connection_id, "sml": msg.sml()}})
