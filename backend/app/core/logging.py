import re
import logging
import structlog

# Patterns and their safe replacement templates
REDACTION_PATTERNS = [
    (re.compile(r"(?i)(bearer\s+)[a-zA-Z0-9_\-\.]{15,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(api[_-]?key[\s:=]+)[a-zA-Z0-9_\-]{12,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(token[\s:=]+)[a-zA-Z0-9_\-\.]{12,}"), r"\1[REDACTED]"),
    (re.compile(r"(?i)(secret[\s:=]+)[a-zA-Z0-9_\-\.]{12,}"), r"\1[REDACTED]"),
    (re.compile(r"[0-9]{8,10}:[a-zA-Z0-9_-]{35}"), "[REDACTED_BOT_TOKEN]"),
    (re.compile(r"AIza[0-9A-Za-z\-_]{35}"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_ACCESS_KEY]"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9_]{36,}"), "[REDACTED_GH_TOKEN]"),
    (re.compile(r"(?i)cloudinary://[^@\s]+@[^\s]+"), "cloudinary://[REDACTED]"),
    (re.compile(r"\bsk-[a-zA-Z0-9_\-]{16,}\b"), "[REDACTED_SK_KEY]"),
]

_SENSITIVE_KEY_NAMES = {
    "password", "password_hash", "token", "access_token", "refresh_token",
    "secret", "api_key", "apikey", "authorization", "cookie", "set-cookie",
    "vault_key", "session_token", "csrf_token", "private_key",
}


def _redact_value(val):
    if isinstance(val, str):
        for pattern, repl in REDACTION_PATTERNS:
            try:
                val = pattern.sub(repl, val)
            except Exception:
                pass
        return val
    if isinstance(val, dict):
        out = {}
        for k, v in val.items():
            if str(k).lower() in _SENSITIVE_KEY_NAMES:
                out[k] = "[REDACTED]"
            else:
                out[k] = _redact_value(v)
        return out
    if isinstance(val, list):
        return [_redact_value(item) for item in val]
    return val


def redact_sensitive_data(_, __, event_dict):
    for key, value in list(event_dict.items()):
        if str(key).lower() in _SENSITIVE_KEY_NAMES:
            event_dict[key] = "[REDACTED]"
        else:
            event_dict[key] = _redact_value(value)
    return event_dict


class _StdlibSecretRedactingFilter(logging.Filter):
    """Scrub secrets/tokens from third-party stdlib log messages (e.g. httpx URLs)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
            redacted = _redact_value(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()
        except Exception:
            pass
        return True


def configure_logging(debug: bool = False):
    logging.basicConfig(
        format="%(message)s",
        level=logging.DEBUG if debug else logging.INFO,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

    root_logger = logging.getLogger()
    for h in root_logger.handlers:
        if not any(isinstance(f, _StdlibSecretRedactingFilter) for f in h.filters):
            h.addFilter(_StdlibSecretRedactingFilter())

    structlog.configure(
        processors=[
            structlog.stdlib.add_log_level,
            structlog.stdlib.add_logger_name,
            structlog.processors.TimeStamper(fmt="iso"),
            redact_sensitive_data,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer() if not debug else structlog.dev.ConsoleRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )


logger = structlog.get_logger("autopilot")
