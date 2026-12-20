"""Local HTTP routes and request/response safety checks."""

import json
import hmac
import sqlite3
import time
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qsl, urlsplit

from authlib.common.errors import AuthlibBaseError
from joserfc.errors import JoseError
from requests import RequestException

from .auth import FLOW_COOKIE, ORIGIN, can_manage_templates, can_operate, cookie
from . import diagnostics, monitoring, passages
from .schedules import (
    DEFAULT_JOURNAL_LIMIT,
    DEFAULT_PREVIEW_COUNT,
    ScheduleConflict,
)
from .templates import TemplateConflict


def _optional_count(query, name, default):
    if not query:
        return default
    if len(query) > 40:
        raise ValueError("Invalid schedule query")
    pairs = parse_qsl(
        query, strict_parsing=True, keep_blank_values=True, max_num_fields=1
    )
    if len(pairs) != 1 or pairs[0][0] != name:
        raise ValueError(f"Expected only the {name} parameter")
    count = pairs[0][1]
    if not 1 <= len(count) <= 2 or not count.isascii() or not count.isdecimal():
        raise ValueError(f"Invalid {name} parameter")
    return int(count)


def make_handler(
    app, auth, monitoring_token=None, diagnostics_token=None, passages_ranker=None
):
    diagnostics.require_distinct(monitoring_token, diagnostics_token)

    class Handler(BaseHTTPRequestHandler):
        def log_request(self, code="-", size="-"):
            self.log_message(
                '"%s %s" %s %s', self.command, urlsplit(self.path).path, code, size
            )

        def respond(
            self,
            status,
            body,
            content_type="application/json; charset=utf-8",
            headers=(),
        ):
            data = (
                json.dumps(body).encode()
                if content_type.startswith("application/json")
                else body
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for name, value in headers:
                self.send_header(name, value)
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def allowed_host(self):
            return self.headers.get("Host") in {
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            }

        def do_GET(self):
            if not self.allowed_host():
                return self.respond(403, {"error": "Invalid host"})
            url = urlsplit(self.path)
            path = url.path
            if path == diagnostics.PATH:
                return self.read_diagnostics(url.query)
            if path in monitoring.PATHS:
                return self.read_monitoring(path, url.query)
            if path in {"/api/auth/login", "/api/auth/callback"}:
                try:
                    if path == "/api/auth/login":
                        location, login_cookie = auth.begin_login()
                        headers = [("Location", location), ("Set-Cookie", login_cookie)]
                    else:
                        session_cookie = auth.complete_login(
                            urlsplit(self.path).query, self.headers.get("Cookie")
                        )
                        headers = [
                            ("Location", ORIGIN),
                            ("Set-Cookie", session_cookie),
                            ("Set-Cookie", cookie(FLOW_COOKIE, "", 0)),
                        ]
                    return self.respond(302, {}, headers=headers)
                except (
                    ValueError,
                    AuthlibBaseError,
                    JoseError,
                    RequestException,
                    KeyError,
                    TypeError,
                ):
                    return self.respond(
                        401,
                        {
                            "error": "Sign-in failed. Check local Keycloak and try again."
                        },
                    )
            session = auth.session(self.headers.get("Cookie"))
            if not session:
                return self.respond(401, {"error": "Sign in with Keycloak"})
            if path == "/api/auth/session":
                return self.respond(
                    200,
                    {
                        **session,
                        "can_operate": can_operate(session),
                        "can_manage_templates": can_manage_templates(session),
                        "can_manage_schedules": can_manage_templates(session),
                    },
                )
            if path == "/api/catalog":
                return self.respond(200, app.catalog_view())
            if path == "/api/schedules":
                return self.respond(200, {"schedules": app.schedules.list()})
            if path.startswith("/api/schedules/"):
                segment = path.removeprefix("/api/schedules/")
                schedule_id, _, suffix = segment.partition("/")
                if (
                    schedule_id.startswith("schedule-")
                    and len(schedule_id) == 45
                    and suffix in {"preview", "journal"}
                ):
                    return self.read_schedule_evidence(schedule_id, suffix, url.query)
            if path == "/api/jobs":
                return self.respond(200, app.jobs())
            if path.startswith("/api/jobs/"):
                job = app.job(path.removeprefix("/api/jobs/"))
                return (
                    self.respond(200, job)
                    if job
                    else self.respond(404, {"error": "Job not found"})
                )
            return self.respond(404, {"error": "Not found"})

        def read_schedule_evidence(self, schedule_id, kind, query):
            try:
                if kind == "preview":
                    count = _optional_count(query, "count", DEFAULT_PREVIEW_COUNT)
                    evidence = app.schedules.preview(schedule_id, time.time(), count)
                elif query.startswith(("start_for=", "origin_for=")):
                    if len(query) > 64:
                        raise ValueError("Invalid occurrence query")
                    pairs = parse_qsl(query, strict_parsing=True, max_num_fields=1)
                    if len(pairs) != 1 or pairs[0][0] not in {
                        "start_for",
                        "origin_for",
                    }:
                        raise ValueError("Expected only one occurrence parameter")
                    field, scheduled_for = pairs[0]
                    if field == "start_for":
                        evidence = app.schedules.occurrence_start(
                            schedule_id, scheduled_for
                        )
                    else:
                        evidence = app.schedules.occurrence_origin(
                            schedule_id, scheduled_for
                        )
                else:
                    limit = _optional_count(query, "limit", DEFAULT_JOURNAL_LIMIT)
                    evidence = app.schedules.journal(schedule_id, limit)
            except KeyError:
                return self.respond(404, {"error": "Schedule not found"})
            except ValueError as error:
                return self.respond(400, {"error": str(error)})
            except sqlite3.Error:
                return self.respond(503, {"error": "Schedule evidence unavailable"})
            return self.respond(200, evidence)

        def read_diagnostics(self, query):
            if diagnostics_token is None:
                return self.respond(404, {"error": "Not found"})
            if not diagnostics.authorized(self.headers, diagnostics_token):
                return self.respond(
                    401,
                    {"error": "Diagnostics bearer token required"},
                    headers=[("WWW-Authenticate", "Bearer")],
                )
            try:
                limit, cursor = diagnostics.query_args(query)
                page = diagnostics.snapshot(app.store, limit, cursor, diagnostics_token)
            except ValueError:
                return self.respond(400, {"error": "Invalid diagnostics pagination"})
            except sqlite3.Error:
                return self.respond(503, {"error": "Diagnostics snapshot unavailable"})
            return self.respond(200, page)

        def read_monitoring(self, path, query):
            if monitoring_token is None:
                return self.respond(404, {"error": "Not found"})
            if not monitoring.authorized(self.headers, monitoring_token):
                return self.respond(
                    401,
                    {"error": "Monitoring bearer token required"},
                    headers=[("WWW-Authenticate", "Bearer")],
                )
            if path == monitoring.HEALTH_PATH and query:
                return self.respond(
                    400, {"error": "Health does not accept query parameters"}
                )
            try:
                if path == monitoring.STATUS_PATH:
                    return self.respond(200, monitoring.snapshot(app.store))
                if path == monitoring.HEALTH_PATH:
                    return self.respond(
                        200,
                        monitoring.health(app.store, app.scheduler_last_success_age),
                    )
                body = monitoring.metrics(app.store, app.scheduler_last_success_age)
            except sqlite3.Error:
                return self.respond(503, {"error": "Monitoring snapshot unavailable"})
            return self.respond(200, body, "text/plain; version=0.0.4; charset=utf-8")

        def read_json(self, length):
            if not length or (
                self.headers.get("Content-Type", "").split(";")[0].strip()
                != "application/json"
            ):
                raise ValueError("Expected JSON")
            try:
                self.connection.settimeout(5)
                body = self.rfile.read(length)
                if len(body) != length:
                    raise ValueError("Incomplete JSON body")
                return json.loads(body)
            except (ValueError, UnicodeDecodeError, OSError):
                raise ValueError("Invalid JSON") from None

        def do_POST(self):
            self.mutate()

        def do_PUT(self):
            self.mutate()

        def mutate(self):
            if not self.allowed_host():
                return self.respond(403, {"error": "Invalid host"})
            url = urlsplit(self.path)
            path = url.path
            passage_scope = passages.schedule_id_for(path)
            if path in monitoring.PATHS or path == diagnostics.PATH:
                token = (
                    diagnostics_token if path == diagnostics.PATH else monitoring_token
                )
                if token is None:
                    return self.respond(404, {"error": "Not found"})
                return self.respond(
                    405, {"error": "Unsupported method"}, headers=[("Allow", "GET")]
                )
            origin = self.headers.get("Origin")
            if origin not in {
                f"http://127.0.0.1:{self.server.server_port}",
                f"http://localhost:{self.server.server_port}",
                "http://127.0.0.1:5173",
                "http://localhost:5173",
                "http://127.0.0.1:4173",
                "http://localhost:4173",
            }:
                return self.respond(403, {"error": "Invalid origin"})
            layout_path = path == "/api/templates" or path.startswith("/api/templates/")
            schedule_path = path == "/api/schedules" or path.startswith(
                "/api/schedules/"
            )
            limit = (
                4096 if (layout_path or schedule_path) and not passage_scope else 1024
            )
            length = self.headers.get("Content-Length", "0")
            if (
                self.headers.get("Transfer-Encoding")
                or len(length) > 4
                or not length.isascii()
                or not length.isdigit()
                or int(length) > limit
            ):
                return self.respond(400, {"error": "Unsupported request"})
            length = int(length)
            session = auth.session(self.headers.get("Cookie"))
            if not session:
                return self.respond(401, {"error": "Sign in with Keycloak"})
            if not hmac.compare_digest(
                self.headers.get("X-CSRF-Token", "").encode(), session["csrf"].encode()
            ):
                return self.respond(403, {"error": "Invalid CSRF token"})
            if passage_scope:
                return self.search_passages(passage_scope, length, url.query)
            if path.startswith("/api/schedules/") and path.endswith(
                passages.REQUEST_SUFFIX
            ):
                return self.respond(404, {"error": "Occurrence not found"})
            if layout_path:
                return self.mutate_template(path, length, session)
            if schedule_path:
                return self.mutate_schedule(path, length, session)
            if self.command != "POST":
                return self.respond(405, {"error": "Unsupported method"})
            if path == "/api/auth/logout":
                if length:
                    return self.respond(400, {"error": "Unsupported request"})
                return self.respond(
                    200,
                    {"signed_out": True},
                    headers=[("Set-Cookie", auth.logout(self.headers.get("Cookie")))],
                )
            if not can_operate(session):
                return self.respond(403, {"error": "Operator role required"})
            actor = {key: session["user"][key] for key in ("issuer", "sub", "name")}
            if path == "/api/jobs":
                template_id = "local-smoke"
                if length:
                    try:
                        parameters = self.read_json(length)
                    except ValueError as error:
                        return self.respond(400, {"error": str(error)})
                    if (
                        not isinstance(parameters, dict)
                        or set(parameters) != {"template_id"}
                        or not isinstance(parameters["template_id"], str)
                    ):
                        return self.respond(
                            400, {"error": "Choose an approved template"}
                        )
                    template_id = parameters["template_id"]
                try:
                    job = app.launch(template_id, actor=actor)
                except KeyError:
                    return self.respond(404, {"error": "Unknown job template"})
                except ValueError:
                    return self.respond(
                        409, {"error": "Template inputs are no longer approved"}
                    )
                return (
                    self.respond(201, job)
                    if job
                    else self.respond(409, {"error": "A job is already running"})
                )
            if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                if length:
                    return self.respond(400, {"error": "Unsupported request"})
                job_id = path.removeprefix("/api/jobs/").removesuffix("/cancel")
                if not job_id or "/" in job_id:
                    return self.respond(400, {"error": "Unsupported request"})
                status, job = app.cancel(job_id, actor=actor)
                if status == 404:
                    return self.respond(404, {"error": "Job not found"})
                if status == 409:
                    return self.respond(409, {"error": "Job is no longer running"})
                return self.respond(202, job)
            return self.respond(400, {"error": "Unsupported request"})

        def search_passages(self, schedule_id, length, query):
            if self.command != "POST":
                return self.respond(
                    405, {"error": "Unsupported method"}, headers=[("Allow", "POST")]
                )
            if query:
                return self.respond(
                    400, {"error": "Send the search in the request body"}
                )
            try:
                payload = self.read_json(length)
                result = passages.search(
                    app.store, schedule_id, payload, passages_ranker
                )
            except KeyError:
                return self.respond(404, {"error": "Occurrence not found"})
            except ValueError as error:
                return self.respond(400, {"error": str(error)})
            except sqlite3.Error:
                return self.respond(503, {"error": "Receipt passages unavailable"})
            return self.respond(200, result)

        def mutate_schedule(self, path, length, session):
            if not can_manage_templates(session):
                return self.respond(403, {"error": "Administrator role required"})
            if path == "/api/schedules/preview" and self.command == "POST":
                try:
                    result = app.schedules.preview_draft(
                        self.read_json(length), time.time()
                    )
                except KeyError:
                    return self.respond(404, {"error": "Schedule not found"})
                except ScheduleConflict as error:
                    return self.respond(409, {"error": str(error)})
                except ValueError as error:
                    return self.respond(400, {"error": str(error)})
                except sqlite3.Error:
                    return self.respond(503, {"error": "Schedule evidence unavailable"})
                return self.respond(200, result)
            schedule_id = None
            if path == "/api/schedules" and self.command == "POST":
                operation = "create"
            elif path.startswith("/api/schedules/"):
                segment = path.removeprefix("/api/schedules/")
                schedule_id, slash, action = segment.partition("/")
                if not schedule_id.startswith("schedule-") or len(schedule_id) != 45:
                    return self.respond(404, {"error": "Schedule not found"})
                if not slash and self.command == "PUT":
                    operation = "update"
                elif self.command == "POST" and action in {"pause", "resume", "remove"}:
                    operation = action
                else:
                    return self.respond(405, {"error": "Unsupported method"})
            else:
                return self.respond(405, {"error": "Unsupported method"})
            try:
                result = app.save_schedule(
                    self.read_json(length), schedule_id, operation
                )
            except KeyError:
                return self.respond(404, {"error": "Schedule not found"})
            except ScheduleConflict as error:
                return self.respond(409, {"error": str(error)})
            except ValueError as error:
                return self.respond(400, {"error": str(error)})
            return self.respond(201 if operation == "create" else 200, result)

        def mutate_template(self, path, length, session):
            if not can_manage_templates(session):
                return self.respond(403, {"error": "Administrator role required"})
            template_id = None
            if path == "/api/templates" and self.command == "POST":
                operation = "create"
            elif path.startswith("/api/templates/"):
                segment = path.removeprefix("/api/templates/")
                if self.command == "PUT":
                    template_id, operation = segment, "update"
                elif self.command == "POST" and segment.endswith("/archive"):
                    template_id, operation = segment.removesuffix("/archive"), "archive"
                else:
                    return self.respond(405, {"error": "Unsupported method"})
                if not template_id.startswith("custom-") or "/" in template_id:
                    return self.respond(404, {"error": "Custom template not found"})
            else:
                return self.respond(405, {"error": "Unsupported method"})
            try:
                payload = self.read_json(length)
                result = app.templates.save(payload, operation, template_id)
            except KeyError:
                return self.respond(404, {"error": "Custom template not found"})
            except TemplateConflict as error:
                return self.respond(409, {"error": str(error)})
            except ValueError as error:
                return self.respond(400, {"error": str(error)})
            return self.respond(201 if operation == "create" else 200, result)

    return Handler
