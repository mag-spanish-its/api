"""How the backend logs. The rules are in README.md, section Logging.

    log = structlog.get_logger()
    log.info("words_met", new=3)

The request id and the learner are added by themselves.
"""

import logging
import re
import secrets
import sys
import traceback
from time import perf_counter
from typing import TextIO

import structlog
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings

log = structlog.get_logger()

# A safety net only: do not log these in the first place.
NEVER_LOGGED = {"access_code", "admin_key", "code", "cookie", "email", "password", "token"}


def hide_secrets(_, __, event: dict) -> dict:
    return {name: "[hidden]" if name in NEVER_LOGGED else value for name, value in event.items()}


def describe_error(exc_info) -> str:
    """The traceback, without the row that Postgres quotes in its DETAIL line: it can hold an email or an answer."""
    return re.sub(r"DETAIL:.*", "DETAIL:  [hidden]", "".join(traceback.format_exception(*exc_info))).rstrip()


# Run for our own lines and for those of libraries such as uvicorn.
FOR_EVERY_LINE = [structlog.contextvars.merge_contextvars, structlog.stdlib.add_log_level, hide_secrets]


def make_handler(stream: TextIO, as_json: bool) -> logging.Handler:
    """Writes one line per event. Errors come without the values of variables, which may be secret."""
    if as_json:
        write = [structlog.processors.TimeStamper(fmt="iso", utc=True), structlog.processors.ExceptionRenderer(describe_error),
                 structlog.processors.JSONRenderer(ensure_ascii=False)]
    else:
        write = [structlog.processors.TimeStamper(fmt="%H:%M:%S", utc=False),
                 structlog.dev.ConsoleRenderer(
                     sort_keys=False, exception_formatter=lambda out, exc_info: out.write("\n" + describe_error(exc_info)))]
    handler = logging.StreamHandler(stream)
    handler.setFormatter(structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=FOR_EVERY_LINE,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *write],
    ))
    return handler


def set_up_logging() -> None:
    structlog.configure(
        processors=[*FOR_EVERY_LINE, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    root = logging.getLogger()
    root.handlers = [make_handler(sys.stdout, settings.log_json)]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):  # write through our handler instead of their own
        logging.getLogger(name).handlers = []
        logging.getLogger(name).propagate = True
    access = logging.getLogger("uvicorn.access")  # replaced by request_finished
    access.handlers, access.propagate = [], False
    for name in ("httpx", "httpx2", "openai"):  # log full addresses, which can contain API keys
        logging.getLogger(name).setLevel(logging.WARNING)


class RequestLog:
    """Gives every request an id, logs it when it ends, and turns a crash into an answer with that id."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        request_id = secrets.token_hex(6)
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request=request_id)
        started = perf_counter()
        status = None

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            log.exception("request_failed")
            if status is not None:  # part of the answer is already sent
                raise
            answer = JSONResponse({"detail": "Something went wrong on our side", "request_id": request_id}, 500)
            await answer(scope, receive, send_with_id)
        finally:
            log.info("request_finished", method=scope["method"], path=scope["path"], status=status,
                     ms=round((perf_counter() - started) * 1000, 1))
