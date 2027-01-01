"""Log formatting of the application: the JSON the deployed logs are written in."""

import re

import structlog


def drop_celery_task_data(_logger, _method_name, event_dict):
    """Drop the task context that Celery adds to its logs, whose arguments can hold user data."""
    if event_dict["_record"].name.startswith("celery."):
        event_dict.pop("data", None)
    return event_dict


def drop_color_message(_logger, _method_name, event_dict):
    """Drop the copy of its message with terminal colours that uvicorn adds to its logs."""
    event_dict.pop("color_message", None)
    return event_dict


def redact_access_token(_logger, _method_name, event_dict):
    """Hide the access token that WOPI clients send in the query string of the requests."""
    # "request" for django-structlog, "event" for the server's own logs
    for key in ("request", "event"):
        if isinstance(event_dict.get(key), str):
            event_dict[key] = re.sub(r"(access_token=)[^&\s]*", r"\1[redacted]", event_dict[key])
    return event_dict


JSON_FORMATTER = {
    "()": structlog.stdlib.ProcessorFormatter,
    "foreign_pre_chain": [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.ExtraAdder(),
        drop_color_message,
        drop_celery_task_data,
        redact_access_token,
        structlog.stdlib.add_logger_name,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ],
    "processors": [
        structlog.stdlib.ProcessorFormatter.remove_processors_meta,
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(default=str),
    ],
}
