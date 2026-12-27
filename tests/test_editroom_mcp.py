"""Exercise process discovery and the project-bound MCP protocol with no app or sockets."""
import json
import plistlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/vlog-editor/scripts"))
import editroom_mcp as api


def reply(number, value, session="tab-session", status=200):
    response = Mock(status=status)
    response.read.return_value = json.dumps({"jsonrpc": "2.0", "id": number, "result": value}).encode()
    response.getheader.return_value = session
    return response


def definition(name):
    return {"name": name, "inputSchema": {"type": "object", "properties": {}}}


class ProcessTests(unittest.TestCase):
    def test_explicit_bundle_checked_by_identifier_and_executable(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / "Editroom.app"
            exe = bundle / "Contents/MacOS/Editroom"
            exe.parent.mkdir(parents=True)
            exe.touch(mode=0o700)
            record = {"CFBundleIdentifier": "com.wonderassembly.Editroom",
                      "CFBundleExecutable": "Editroom", "CFBundleVersion": "test"}
            info = bundle / "Contents/Info.plist"
            with patch.dict(api.os.environ, {"EDITROOM_APP": str(bundle)}):
                info.write_bytes(plistlib.dumps(record))
                found, build = api.installation()
                self.assertEqual((found, build["build"]), (exe.resolve(), "test"))
                info.write_bytes(plistlib.dumps({**record, "CFBundleIdentifier": "other"}))
                with self.assertRaises(ValueError):
                    api.installation()

    def test_choose_only_the_exact_process_and_its_listener(self):
        exe = Path("/Apps With Spaces/Editroom")
        with patch.object(api, "output", return_value=[f" 12 {exe}", " 23 /another/Editroom"]) as ps, \
                patch.object(api, "listeners", return_value=["p12", "n*:57231"]) as ports:
            self.assertEqual(api.identify(exe), (12, 57231))
            for pid, port in [(23, None), (12, 51725)]:
                with self.assertRaises(ValueError):
                    api.identify(exe, pid, port)
            ps.return_value.append(f" 48 {exe}")
            with self.assertRaises(ValueError):
                api.identify(exe)
            ports.return_value.append("n127.0.0.1:51234")
            with self.assertRaises(ValueError):
                api.identify(exe, 12)
            self.assertEqual(api.identify(exe, 12, 51234), (12, 51234))

    def test_reject_unknown_arguments_even_if_the_version_matches(self):
        schema = {"type": "object", "required": ["asset_id"], "properties": {
            "asset_id": {"type": "string"}, "track": {"enum": ["V1", "V2"], "type": "string"},
            "ids": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"type": "integer"}}}}
        api.validate({"asset_id": "clip", "ids": [2, 3]}, schema)
        for args in ({}, {"asset_id": "a", "track": "A1"}, {"asset_id": "a", "unknown": 3},
                     *({"asset_id": "a", "ids": v} for v in [[], [True], [2.0], [2, 2]])):
            with self.subTest(args=args), self.assertRaises(ValueError):
                api.validate(args, schema)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.exe = Path("/local/Editroom")
        self.enterContext(patch.object(api, "installation", return_value=(self.exe, {})))
        self.enterContext(patch.object(api, "identify", return_value=(77, 50300)))
        self.process = self.enterContext(patch.object(api, "output", return_value=[f"today {self.exe}"]))
        self.listeners = self.enterContext(patch.object(api, "listeners", return_value=["p77", "n*:50300"]))
        self.http = self.enterContext(patch.object(api.http.client, "HTTPConnection"))
        self.requests = self.http.return_value.request
        self.responses = self.http.return_value.getresponse
        self.init = reply(1, {"serverInfo": {"name": "editroom"}})
        self.first = [self.init, reply(2, {}, None, 202),
                      reply(3, {"tools": [definition("get_project")], "nextCursor": "more"}),
                      reply(4, {"tools": [definition("list_media"), definition("save_project")]})]

    def test_frame_response_separates_image_bytes_from_description(self):
        frame = [{"type": "image", "mimeType": "image/png", "data": "iVBORw0KGgo="},
                 {"type": "text", "text": "Frame at 2s."}]
        self.responses.side_effect = [*self.first, reply(5, {"content": frame})]
        client = api.Client()
        client.tools["get_frame"] = definition("get_frame")
        self.assertEqual(client.picture("get_frame"), (b"\x89PNG\r\n\x1a\n", ["Frame at 2s."]))

    def test_second_content_block_can_report_an_overwrite(self):
        result = [{"type": "text", "text": "{}"}, {"type": "text", "text": '{"overwrote":["prior"]}'}]
        self.responses.side_effect = [*self.first, reply(5, {"content": result})]
        client = api.Client()
        client.tools["move_clip"] = definition("move_clip")
        with self.assertRaisesRegex(ValueError, "overwrite"):
            client.call("move_clip")

    def test_session_returned_on_every_follow_up_and_never_rebound_on_error(self):
        self.responses.side_effect = [*self.first, reply(5, {"content": [{"type": "text", "text": "{}"}]}),
                                      reply(6, {"isError": True, "content": [{"type": "text", "text": "tab changed"}]})]
        client = api.Client()
        self.assertEqual(client.call("get_project"), {})
        with self.assertRaisesRegex(ValueError, "tab changed"):
            client.call("save_project")
        self.assertEqual(self.requests.call_count, len(self.first) + 2)
        for n, call in enumerate(self.requests.call_args_list, 1):
            method, path, body, headers = call.args
            self.assertEqual((method, path), ("POST", "/mcp"))
            self.assertEqual(headers.get("Mcp-Session-Id"), None if n == 1 else "tab-session")
            if n == 4:
                self.assertEqual(json.loads(body)["params"], {"cursor": "more"})
        self.assertEqual(self.http.call_args.args, ("127.0.0.1", 50300))

    def test_missing_or_replaced_session_is_not_accepted(self):
        self.responses.side_effect = [reply(1, {"serverInfo": {"name": "editroom"}}, None)]
        with self.assertRaisesRegex(ValueError, "session"):
            api.Client()
        for sid in [None, "another"]:
            self.responses.side_effect = [*self.first, reply(5, {}, sid)]
            client = api.Client()
            with self.assertRaisesRegex(ValueError, "session"):
                client.call("get_project")
            with self.assertRaisesRegex(ValueError, "session"):
                client.call("save_project")

    def test_listener_takeover_or_pid_reuse_stops_before_dispatch(self):
        self.responses.side_effect = self.first
        client = api.Client()
        self.listeners.return_value = ["p77", "p100"]
        with self.assertRaises(ValueError):
            client.call("save_project")
        self.listeners.return_value = ["p77"]
        self.process.return_value = [f"new-start {self.exe}"]
        with self.assertRaises(ValueError):
            client.call("save_project")
        self.assertEqual(self.requests.call_count, len(self.first))

    def test_refuse_wrong_response_and_unadvertised_tool(self):
        self.responses.side_effect = [*self.first, reply(42, {})]
        client = api.Client()
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            client.call("set_source_audio_tracks")
        with self.assertRaisesRegex(ValueError, "Mismatched"):
            client.call("get_project")

    def test_timeout_never_replays_a_mutation(self):
        self.responses.side_effect = [*self.first, TimeoutError()]
        client = api.Client()
        with self.assertRaises(TimeoutError):
            client.call("save_project")
        self.assertEqual(self.requests.call_count, len(self.first) + 1)


if __name__ == "__main__":
    unittest.main()
