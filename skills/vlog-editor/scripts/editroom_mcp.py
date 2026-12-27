"""Discover a local Editroom installation and talk to that process's MCP server."""
from __future__ import annotations

import base64
import http.client
import json
import math
import os
import plistlib
import re
import subprocess
from pathlib import Path


def installation(app=None):
    """An explicit path wins. Never pick an arbitrary app from the process list."""
    selected = app or os.environ.get("EDITROOM_APP")
    candidates = ([Path(selected).expanduser()] if selected else
                  [Path("/Applications/Editroom.app"), Path.home() / "Applications/Editroom.app"])
    for bundle in candidates:
        info = bundle / "Contents/Info.plist"
        if info.is_file():
            data = plistlib.loads(info.read_bytes())
            exe = bundle / "Contents/MacOS/Editroom"
            if (data.get("CFBundleIdentifier") != "com.wonderassembly.Editroom"
                    or data.get("CFBundleExecutable") != exe.name or not exe.is_file()
                    or not os.access(exe, os.X_OK)):
                raise ValueError("Check Editroom's bundle identifier and executable")
            return exe.resolve(), {"version": data.get("CFBundleShortVersionString"),
                                   "build": data.get("CFBundleVersion")}
    raise ValueError("Cannot find Editroom.app. Set EDITROOM_APP to its .app path.")


def output(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, text=True).splitlines()


def listeners(*args):
    try:
        return output("lsof", "-nP", *args, "-sTCP:LISTEN", "-Fpn")
    except subprocess.CalledProcessError as exc:
        if exc.returncode == 1:
            return []
        raise


def identify(exe, pid=None, port=None):
    processes = []
    for row in output("ps", "-axww", "-o", "pid=,comm="):
        fields = row.strip().split(maxsplit=1)
        if len(fields) == 2 and fields[1] == str(exe):
            processes.append(int(fields[0]))
    if pid is None and len(processes) == 1:
        pid = processes[0]
    if pid not in processes:
        raise ValueError(f"Open the selected Editroom.app or specify --pid. Matching PIDs: {processes}")
    ports = {int(line.rsplit(":", 1)[1]) for line in
             listeners("-a", "-p", str(pid), "-iTCP")
             if line.startswith(("n*:", "n127.0.0.1:", "n[::]:"))}
    if port is None and len(ports) == 1:
        port = ports.pop()
    elif port not in ports:
        raise ValueError(f"Check the app's local MCP listener or specify --port. Ports: {sorted(ports)}")
    return pid, port


def validate(value, schema, key="arguments"):
    """Reject unknown tool arguments and type/enum mistakes before an edit."""
    kind = schema.get("type")
    valid = {"object": isinstance(value, dict), "array": isinstance(value, list),
             "string": isinstance(value, str), "boolean": type(value) is bool,
             "integer": type(value) is int,
             "number": type(value) in (float, int) and math.isfinite(value)}
    if not valid.get(kind, False) or ("enum" in schema and value not in schema["enum"]):
        raise ValueError(f"Invalid {key} for the installed tool")
    if kind == "object" and "properties" in schema:
        props = schema["properties"]
        missing = set(schema.get("required", [])) - value.keys()
        unknown = value.keys() - props.keys()
        if missing or unknown:
            raise ValueError(f"{key}: missing {sorted(missing)}, unsupported {sorted(unknown)}")
        for name, item in value.items():
            validate(item, props[name], name)
    if kind == "array":
        if len(value) < schema.get("minItems", 0):
            raise ValueError(f"Too few entries for {key}")
        for item in value:
            validate(item, schema["items"], key)
        if schema.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in value}) != len(value):
            raise ValueError(f"Duplicate entries for {key}")


class Client:
    """No discovery by trial edits, proxy environment, redirects or automatic retries."""

    def __init__(self, *, app=None, pid=None, port=None):
        self.exe, self.build = installation(app)
        self.pid, self.port = identify(self.exe, pid, port)
        self.started = self.process()
        self.session = None
        self.serial = 0
        meta = self.request("initialize", protocolVersion="2025-03-26",
                            clientInfo={"name": "vlog-editor", "version": "1"}, capabilities={})
        if meta["serverInfo"]["name"] != "editroom":
            raise ValueError("Unexpected MCP server")
        self.request("notifications/initialized")
        self.tools = {}
        params = {}
        while True:
            page = self.request("tools/list", **params)
            for tool in page["tools"]:
                self.tools[tool["name"]] = tool
            if not page.get("nextCursor"):
                break
            params = {"cursor": page["nextCursor"]}
        if not {"get_project", "list_media"} <= self.tools.keys():
            raise ValueError("Project and media inspection are required")

    def process(self):
        row, = output("ps", "-ww", "-o", "lstart=,comm=", "-p", str(self.pid))
        if not row.endswith(" " + str(self.exe)):
            raise ValueError("Editroom executable changed")
        return row

    def check_owner(self):
        owners = {s[1:] for s in listeners(f"-iTCP:{self.port}") if s.startswith("p")}
        if owners != {str(self.pid)} or self.process() != self.started:
            raise ValueError("Editroom process or listener changed. Recheck before continuing.")

    def request(self, method, **params):
        self.serial += 1
        payload = dict(jsonrpc="2.0", method=method, params=params)
        notification = method.startswith("notifications/")
        if not notification:
            payload["id"] = self.serial
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if method != "initialize":
            if not self.session:
                raise ValueError("No live Editroom session. Reconnect and check the project.")
            headers["Mcp-Session-Id"] = self.session
        self.check_owner()
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=300)
        try:
            connection.request("POST", "/mcp", json.dumps(payload, allow_nan=False).encode(), headers)
            response = connection.getresponse()
            raw = response.read()
            returned = response.getheader("Mcp-Session-Id")
            if method == "initialize":
                if not returned or not re.fullmatch(r"[!-~]+", returned):
                    raise ValueError("Editroom did not establish a project-bound MCP session")
                self.session = returned
            elif (not notification or returned is not None) and returned != self.session:
                self.session = None
                raise ValueError("Editroom MCP session changed. Recheck the active project.")
            if notification and response.status in (200, 202, 204):
                return
            if response.status != 200:
                raise ValueError(f"MCP HTTP {response.status}. Check state before retrying.")
            body = json.loads(raw)
            if body.get("id") != self.serial or body.get("jsonrpc") != "2.0":
                raise ValueError("Mismatched MCP response")
            if "error" in body:
                raise ValueError(body["error"].get("message", "MCP request failed"))
            return body["result"]
        finally:
            connection.close()

    def _content(self, tool, args):
        if tool not in self.tools:
            raise ValueError(f"Unsupported Editroom tool: {tool}")
        schema = self.tools[tool]["inputSchema"]
        if args and not schema.get("properties"):
            raise ValueError(f"No advertised arguments for {tool}")
        validate(args, schema)
        result = self.request("tools/call", name=tool, arguments=args)
        content = result["content"]
        if result.get("isError"):
            raise ValueError(content[0].get("text", "Editroom failed"))
        return content

    def picture(self, tool, **args):
        content = self._content(tool, args)
        image, = [c for c in content if c.get("type") == "image"]
        mime = "image/png" if tool == "get_frame" else "image/jpeg"
        data = base64.b64decode(image["data"], validate=True)
        if image.get("mimeType") != mime or not data.startswith(
                b"\x89PNG\r\n\x1a\n" if mime == "image/png" else b"\xff\xd8\xff"):
            raise ValueError("Unexpected Editroom preview format")
        return data, [c["text"] for c in content if c.get("type") == "text"]

    def call(self, tool, **args):
        content = self._content(tool, args)
        if len(content) > 1 and any('"overwrote"' in c.get("text", "") for c in content[1:]):
            raise ValueError("Editroom reports an overwrite. Inspect before continuing: "
                             + content[-1]["text"])
        if len(content) != 1 or content[0].get("type") != "text":
            raise ValueError(f"Unexpected response for {tool}. Read back before retrying.")
        text = content[0]["text"]
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return text
