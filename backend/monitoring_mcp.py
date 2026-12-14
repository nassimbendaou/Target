"""Local stdio MCP adapter; one parameterless read-only tool."""

import http.client
import json
import sys

from .monitoring import STATES, STATUS_PATH, load_token

VERSION = "2025-11-25"
TOOL = {
    "name": "target_job_status",
    "description": "Count stored Target Ansible runs by status, without logs or run details.",
    "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    "annotations": {"readOnlyHint": True, "openWorldHint": False},
}


def read_status(token):
    conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=3)
    try:
        conn.request("GET", STATUS_PATH, headers={"Authorization": f"Bearer {token}"})
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError("Unsuccessful status request")
            raw = response.read(4097)
            if len(raw) > 4096:
                raise ValueError("Oversized monitoring response")
            payload = json.loads(raw)
            if (
                not isinstance(payload, dict)
                or type(payload.get("schema_version")) is not int
                or payload["schema_version"] != 1
            ):
                raise ValueError("Invalid monitoring schema")
            states = payload.get("jobs_by_status")
            expected = (*STATES, "other")
            if (
                not isinstance(states, dict)
                or set(states) != set(expected)
                or any(type(count) is not int or count < 0 for count in states.values())
            ):
                raise ValueError("Invalid monitoring counters")
            return {
                "schema_version": 1,
                "jobs_by_status": {state: states[state] for state in expected},
            }
    finally:
        conn.close()


def serve(reader, writer, token):
    phase = "new"

    def send(payload):
        writer.write(json.dumps({"jsonrpc": "2.0", **payload}) + "\n")
        writer.flush()

    def error(request_id, code, message):
        send({"id": request_id, "error": {"code": code, "message": message}})

    while line := reader.readline(16385):
        if len(line) > 16384:
            error(None, -32600, "Message too large")
            return
        try:
            request = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            error(None, -32700, "Parse error")
            continue
        if (
            not isinstance(request, dict)
            or request.get("jsonrpc") != "2.0"
            or not isinstance(request.get("method"), str)
            or ("id" in request and type(request["id"]) not in (int, str))
        ):
            error(None, -32600, "Invalid Request")
            continue
        method = request["method"]
        request_id = request.get("id")
        if "id" not in request:
            if method == "notifications/initialized" and phase == "initializing":
                phase = "ready"
            continue
        params = request.get("params", {})
        if not isinstance(params, dict):
            error(request_id, -32602, "Invalid params")
            continue
        if method == "initialize" and phase == "new":
            phase = "initializing"
            result = {
                "protocolVersion": VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "target-monitoring", "version": "1.0.0"},
            }
        elif method == "ping":
            result = {}
        elif phase != "ready":
            error(request_id, -32002, "Server not initialized")
            continue
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        elif method == "tools/call":
            if params.get("name") != TOOL["name"] or params.get("arguments", {}) != {}:
                error(request_id, -32602, "Unknown tool or invalid arguments")
                continue
            try:
                status = read_status(token)
                result = {"content": [{"type": "text", "text": json.dumps(status)}]}
            except (OSError, ValueError, http.client.HTTPException):
                result = {
                    "isError": True,
                    "content": [
                        {
                            "type": "text",
                            "text": "Target monitoring unavailable. Check that the local API is running and uses the same token file.",
                        }
                    ],
                }
        else:
            error(request_id, -32601, "Method not found")
            continue
        send({"id": request_id, "result": result})


def main():
    try:
        token = load_token()
    except (OSError, ValueError):
        token = None
    if token is None:
        raise SystemExit("Set TARGET_MONITORING_TOKEN_FILE to a valid local token file")
    serve(sys.stdin.buffer, sys.stdout, token)


if __name__ == "__main__":
    main()
