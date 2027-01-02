"""Offline integration checks for the Python interpreter supplied by make."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from importlib.util import find_spec
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import shlex
import sys
from threading import Event
import unittest
from unittest.mock import Mock, mock_open, patch


def offline(event, args):
    # A check must never open a port, contact a provider, start a tool or write user data.
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        raise AssertionError(f"Unexpected write: {args[0]}")
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "subprocess.Popen",
                 "os.system", "os.mkdir", "os.remove", "os.rmdir", "os.rename"}:
        raise AssertionError(f"Unexpected operation: {event}")


ROOT = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(ROOT / "code"))
sys.addaudithook(offline)

from packaging.tags import Tag
from PIL import Image

from agent import agent_catalog as catalog, agent_history, agent_model, agent_service, webui_agent as agent
from bridge import bridge_chain
from chat import chat_context, chat_service
from core import common
from finetuning import finetune, finetune_data as ft_data, finetune_engine as ft_engine
from finetuning import finetune_sources as ft_src, webui_finetune as ft_web
from llm import context_workflow as compression, llm_models, llm_tools
from llm.agent_workflow import TurnMiddleware, character_stream, run_turn
from llm.llm_messages import ModelReply, TurnStopped, as_messages, wire_messages
from llm.turn_checkpoint import TurnSaver
from local_model import character_dialog as dialog
from providers import cli_client, openai_responses
from qq import qq_client, qq_service as qq
from rag import ragflow_client
from storage import webui_migration as migration, webui_sessions as sessions
from tools import (agent_tools, dlqq_results, mcp_builtin, mcp_client, webui_mcp,
                   webui_openai_tools as search, webui_permissions as permissions)
from training import train, training_checkpoint as checkpoint, training_records as records, webui_training as training_web
from web import webui_runtime, webui_server, webui_state

MODEL = "cli:codex/mock"
INFO = {"model": "mock", "label": "test", "context": 128000, "output": 2048}
WORKSPACE = {"id": "qq-test", "path": str(ROOT / "offline-test-workspace")}


def function(name="lookup", uid="a", arguments="{}"):
    return {"id": uid, "type": "function", "function": {"name": name, "arguments": arguments}}


def chunk(delta, finish=None):
    return {"choices": [{"delta": delta, "finish_reason": finish}]}


class OfflineModel(llm_models.ProviderModel):
    outputs: list[dict]

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        return llm_models._result(self.outputs.pop(0))


class OfflineTurn(TurnMiddleware):
    def __init__(self, label, outputs, emit, persist=None):
        super().__init__(emit)
        self.rows, self.label = [], label
        self.use_stream = False
        self.chat_model = OfflineModel(model=label, outputs=outputs)
        self.cancel = Event()
        self.saver = TurnSaver("offline", label, persist=persist)

    def build_request(self, step):
        tools = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
        return [{"role": "user", "content": self.label}, *self.rows], tools, {}

    def execute(self, call):
        return call.result(self.label)

    def record_intent(self, row):
        self.rows.append(row)

    def record_result(self, result):
        self.rows.extend(wire_messages([result]))

    def cancelled(self):
        return self.cancel.is_set()

    def snapshot(self):
        return {"messages": list(self.rows)} if self.rows else None


class WorkflowChecks(unittest.TestCase):
    def setUp(self):
        self.events = []

    def emit(self, name, payload):
        self.events.append((name, payload))

    def test_project_entry_points_and_shared_state(self):
        from web import webui_main

        self.assertEqual(Path(common.find_root()), ROOT)
        self.assertIs(webui_main.Handler, webui_server.Handler)
        self.assertIs(webui_server.STATE, webui_state.STATE)
        self.assertIs(training_web.STATE, ft_web.STATE)
        self.assertIs(qq.AGENT_INBOX, sessions.AGENT_INBOX)
        self.assertIs(qq.QQ_SPACES, sessions.QQ_SPACES)
        self.assertIs(agent_service.SESSION_STORE, sessions.SESSION_STORE)
        for module, script in (
            ("webui", webui_main.WEBUI_SCRIPT),
            ("training.train", webui_server.TRAIN_SCRIPT),
            ("finetuning.finetune", ft_web.FINETUNE_SCRIPT),
            ("chat.chat_worker", webui_server.CHAT_WORKER_SCRIPT),
            ("chat.chat_worker", webui_runtime.CHAT_WORKER_SCRIPT),
            ("bridge.http_server", webui_server.BRIDGE_SCRIPT),
            ("core.env_install", webui_server.ENV_INSTALL_SCRIPT),
            ("local_model.model_signature", webui_server.SIGN_SCRIPT),
        ):
            with self.subTest(module=module):
                self.assertTrue(Path(script).is_relative_to(ROOT / "code"))
                self.assertEqual(Path(script), Path(find_spec(module).origin))

    def test_platform_runtime_paths(self):
        root = ROOT / "with spaces"
        for system, folder, python, java in (
            ("win32", "win", "python/python.exe", "java/bin/java.exe"),
            ("linux", "linux", "python/bin/python3", "java/bin/java"),
            ("darwin", "mac", "python/bin/python3", "java/bin/java"),
        ):
            # 模拟各平台的完整运行时。无内置 MCP 的预设由专门的测试覆盖。
            with (self.subTest(system=system), patch.object(sys, "platform", system),
                  patch.object(common, "DEB_WITHOUT_MCP", False)):
                runtime = root / ".runtime" / folder
                self.assertEqual(common.runtime_dir(root), runtime)
                with patch.object(Path, "is_file", return_value=True):
                    self.assertEqual(common.resolve_python(root), (str(runtime / python), "project"))
                with patch.object(Path, "is_file", return_value=False):
                    exe, reason = common.resolve_python(root)
                    self.assertIsNone(exe)
                    self.assertIn(str(runtime / python), reason)
                defaults = mcp_builtin.form_defaults()
                command = defaults["http_command"].replace("\\", "/")
                self.assertTrue(command.startswith(f"./.runtime/{folder}/{java} "))
                self.assertIn(f" -jar ./.runtime/{folder}/dlqq_mcp_server.jar ", command)
                self.assertEqual(mcp_builtin.expand_runtime(defaults["command"], root), str(runtime / java))
                self.assertEqual(mcp_builtin.expand_runtime(defaults["cwd"], root), str(runtime / "default_workspace"))
                for suffix in ("java", "java.exe"):
                    saved = dict(defaults, command=mcp_builtin.RUNTIME + "/java/bin/" + suffix, enabled=False)
                    self.assertEqual(webui_mcp._normalize_mcp_server(saved),
                                     dict(mcp_builtin.stdio_config(), enabled=False))
                custom = dict(defaults, command="custom-java", enabled=False)
                self.assertEqual(webui_mcp._normalize_mcp_server(custom)["command"], "custom-java")
        with patch.object(sys, "platform", "unknown"):
            with self.assertRaises(RuntimeError):
                common.runtime_dir(root)
        self.assertEqual(Path(webui_state.LOGO_PATH), common.runtime_dir(ROOT) / "logo.ico")
        self.assertEqual(Path(webui_state.LOGO_PNG_PATH), common.runtime_dir(ROOT) / "logo.png")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux tray")
    def test_linux_tray_port_prompt(self):
        from web import linux_launcher
        occupied, available = Mock(), Mock()
        occupied.bind.side_effect = OSError(98, "occupied")
        prompt = Mock(side_effect=["invalid", "65536", "49200"])
        with patch.object(linux_launcher.socket, "socket", side_effect=[occupied, available]):
            self.assertIs(linux_launcher.listen(49134, prompt), available)
        occupied.close.assert_called_once()
        available.bind.assert_called_once_with(("127.0.0.1", 49200))
        available.listen.assert_called_once()
        self.assertEqual(prompt.call_count, 3)
        with patch.object(linux_launcher.socket, "socket", return_value=occupied):
            self.assertIsNone(linux_launcher.listen(49134, Mock(return_value="")))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux tray")
    def test_linux_tray_listener_reopen_and_shutdown(self):
        from web import webui_main as entry
        reader, writer = os.pipe()
        listener = Mock(family=entry.socket.AF_INET)
        listener.getsockname.return_value = ("127.0.0.1", 49134)
        listener.getsockopt.return_value = 1
        env = {"DLQQ_LAUNCHER": "tray", "DLQQ_LAUNCHER_ID": "a" * 48,
               "DLQQ_LAUNCHER_SOCKET": "a000", "DLQQ_LAUNCHER_REOPEN": f"{reader:x}"}
        with (patch.dict(os.environ, env), patch.object(entry, "_RESTART_STATE_FILE", ""),
              patch.object(entry.socket, "socket", side_effect=[listener, Mock()])):
            server = entry._launcher_server()
            try:
                self.assertIs(server.socket, listener)
                self.assertEqual(server.server_address, listener.getsockname())
                self.assertTrue(entry._RESTART_STATE_FILE.endswith("restart-state-" + "a" * 48 + ".json"))
                self.assertFalse(os.get_inheritable(reader))
                self.assertNotIn("DLQQ_LAUNCHER_SOCKET", os.environ)
                listener.bind.assert_not_called()
                self.assertFalse(server.reopen_requested())
                os.write(writer, b"OO")
                with patch.object(entry, "_RESTARTING", True):
                    self.assertFalse(server.reopen_requested())
                self.assertTrue(server.reopen_requested())
                self.assertFalse(server.reopen_requested())
                os.close(writer)
                writer = None
                with self.assertRaises(entry._TrayClosed):
                    server.service_actions()
            finally:
                if writer is not None:
                    os.close(writer)
                server.server_close()
            listener.close.assert_called_once()

    def test_flat_workspace_upgrade(self):
        root = ROOT / "earlier installation"
        legacy = root / ".runtime"
        runtime = common.runtime_dir(root)
        for name in ("default_workspace", "qqbot"):
            with self.subTest(name=name), patch.object(Path, "is_dir", return_value=True):
                with patch.object(Path, "exists", return_value=False):
                    self.assertEqual(common.runtime_workspace(root, name), legacy / name)
                    if name == "default_workspace":
                        cwd = mcp_builtin.stdio_config()["cwd"]
                        self.assertEqual(mcp_builtin.expand_runtime(cwd, root), str(legacy / name))
                with patch.object(Path, "exists", return_value=True):
                    self.assertEqual(common.runtime_workspace(root, name), runtime / name)

    def test_web_assets_match_index_and_static_routes(self):
        web = ROOT / "web"
        html = (web / "index.html").read_text(encoding="utf-8")
        for tag, attr, ext, last in (("script", "src", "js", "app/main.js"),
                                     ("link", "href", "css", "base/theme.css")):
            urls = re.findall(rf'<{tag}\b[^>]*\b{attr}="(/assert/[^"]+)"', html)
            files = (web / "assert").rglob(f"*.{ext}")
            self.assertCountEqual(urls, ["/" + f.relative_to(web).as_posix() for f in files])
            self.assertEqual(urls[-1], f"/assert/{ext}/{last}")
            for url in urls:
                with self.subTest(url=url):
                    handler = object.__new__(webui_server.Handler)
                    handler.path, handler.headers, handler.wfile = url, {}, BytesIO()
                    handler.send_response = Mock()
                    handler.send_header = Mock()
                    handler.end_headers = Mock()
                    handler.do_GET()
                    handler.send_response.assert_called_once_with(200)
                    self.assertEqual(handler.wfile.getvalue(), (web / url.lstrip("/")).read_bytes())

    def test_credits_read_only_selected_component(self):
        handler = object.__new__(webui_server.Handler)
        handler._auth = Mock(return_value=True)
        handler._json, handler._err = Mock(), Mock()
        for component in ("webui", "mcp"):
            with self.subTest(component=component):
                handler.path = "/api/licenses?component=" + component
                handler.do_GET()
                data = handler._json.call_args.args[0]
                self.assertTrue(data["ok"])
                self.assertEqual(data["component"], component)
                prefix = ".runtime/" + common.runtime_platform()
                self.assertEqual(data["runtime"], prefix)
                for doc in data["files"]:
                    self.assertEqual(doc["path"].startswith(prefix + "/"), component == "mcp")
                    self.assertEqual(doc["text"], (ROOT / doc["path"]).read_text(encoding="utf-8-sig"))
                if component == "mcp":
                    self.assertEqual(data["packages"], [])
                else:
                    self.assertTrue(all(not row["name"].lower().startswith(("bleak", "winrt-"))
                                        for row in data["packages"]))
        handler._err.assert_not_called()
        handler.path = "/api/licenses?component=../"
        handler.do_GET()
        self.assertEqual(handler._err.call_args.args[0], 400)
        self.assertEqual(handler._json.call_count, 2)

    def test_serial_turns_and_isolation(self):
        def invoke(label):
            outputs = [{"tool_calls": [function(uid=f"{label}{i}")]} for i in range(7)]
            turn = OfflineTurn(label, [*outputs, {"content": label}], self.emit)
            self.assertEqual(run_turn(turn).text, label)
            seen = turn.rows
            self.assertEqual([m["role"] for m in seen], ["assistant", "tool"] * 7)
            self.assertEqual([m["tool_call_id"] for m in seen[1::2]], [f"{label}{i}" for i in range(7)])

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(invoke, ("left", "right")))

    def test_stop_persists_result_before_next_call(self):
        commits = []
        turn = OfflineTurn("test", [{"tool_calls": [function(), function(uid="b"), function(uid="c")]}],
                           self.emit, lambda data, header: commits.append({**data, "graph": header}))

        def execute(call):
            self.assertEqual(commits[-1]["graph"]["node"], "intent")
            turn.cancel.set()
            return call.result("already sent")

        turn.execute = execute
        with self.assertRaises(TurnStopped):
            run_turn(turn)
        self.assertEqual(commits[-1]["graph"]["cursor"], 1)
        self.assertEqual(len(commits[-1]["messages"]), 2)
        saved = dict(commits[-1], started_tool_calls=["a", "b"])
        restored = TurnSaver("offline", "test", saved=saved)
        self.assertIsNone(TurnSaver("offline", "another", saved=saved).recovery())
        state = {}
        agent_history.restore_checkpoint(restored.recovery(), state)
        actual = state["model_history"][1:]
        self.assertEqual([m["tool_call_id"] for m in actual], ["a", "b", "c"])
        self.assertEqual(actual[0]["content"], "already sent")
        self.assertIn("outcome is unknown", actual[1]["content"])
        self.assertIn("before", actual[2]["content"])

    def test_wire_roundtrip_and_reserved_arguments(self):
        args = {"self": 1, "config": "v", "run_manager": False, "x": {"type": "tool_call"}}
        raw = json.dumps(args, indent=2)
        rows = [{"role": "system", "content": "rules"},
                {"role": "developer", "content": "more"},
                {"role": "user", "content": [{"type": "text", "text": " x\n "},
                                             {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]},
                {"role": "assistant", "content": None, "tool_calls": [function(arguments=raw)],
                 "reasoning_content": "summary"},
                {"role": "tool", "content": "ok", "name": "lookup", "tool_call_id": "a"}]
        self.assertEqual(wire_messages(as_messages(rows)), rows)
        calls = [function(arguments=raw), function(uid="b", arguments='{"n":1'), function("hidden", "c")]
        turn = OfflineTurn("args", [{"tool_calls": calls}, {"content": "ok"}], self.emit)
        turn.execute = Mock(side_effect=lambda call: call.result("ok"))
        run_turn(turn)
        turn.execute.assert_called_once()
        self.assertEqual(turn.execute.call_args.args[0].args, args)
        self.assertEqual([d["is_error"] for e, d in self.events if e == "tool_result"], [False, True, True])

    def test_persistence_failure_blocks_subsequent_calls(self):
        for node, expected in (("intent", []), ("tool", ["a"])):
            with self.subTest(node=node):
                seen = []

                def save(data, header):
                    if header["node"] == node:
                        raise OSError("disk full")

                def execute(call):
                    seen.append(call.id)
                    return call.result("sent")

                turn = OfflineTurn("disk", [{"tool_calls": [function(), function(uid="b")]}], self.emit, save)
                turn.execute = execute
                with self.assertRaisesRegex(OSError, "disk full"):
                    run_turn(turn)
                self.assertEqual(seen, expected)

    def test_stream_delivered_before_response_ends(self):
        arrived = Event()

        def events():
            yield chunk({"content": "first"})
            self.assertTrue(arrived.wait(2), "delta buffered until model completion")
            yield chunk({"content": "last"}, "stop")

        turn = OfflineTurn("stream", [], lambda name, data: arrived.set() if name == "token" else None)
        turn.chat_model = llm_models.ApiChatModel(model="stream", api={})
        turn.use_stream = True
        conn = Mock()
        with (patch.object(llm_models, "_open_chat_stream", return_value=(conn, Mock(status=200))),
              patch.object(llm_models, "_model_events", return_value=events())):
            self.assertEqual(run_turn(turn).text, "firstlast")
        conn.close.assert_called_once()

    def test_chat_disconnect_cancels_generation_but_agent_continues(self):
        for background in (False, True):
            with self.subTest(background=background):
                handler = object.__new__(webui_server.Handler)
                handler._sse_ignore_broken = background
                handler.wfile = Mock()
                handler.wfile.write.side_effect = BrokenPipeError("closed")
                turn = OfflineTurn("disconnect", [], handler._sse)
                turn.chat_model = llm_models.ApiChatModel(model="stream", api={}, cancel=turn.cancel)
                turn.use_stream = True
                observed = []

                def events():
                    yield chunk({"content": "first"})
                    if not background:
                        observed.append(turn.cancel.wait(2))
                    yield chunk({"content": "last"}, "stop")

                conn = Mock()
                with (patch.object(llm_models, "_open_chat_stream", return_value=(conn, Mock(status=200))),
                      patch.object(llm_models, "_model_events", return_value=events())):
                    if background:
                        self.assertEqual(run_turn(turn).text, "firstlast")
                        self.assertTrue(handler._sse_client_gone)
                        self.assertFalse(turn.cancelled())
                    else:
                        with self.assertRaises(BrokenPipeError):
                            run_turn(turn)
                        self.assertEqual(observed, [True])
                conn.close.assert_called_once()
                handler.wfile.write.assert_called_once()

    def test_claimed_steering_keeps_late_messages_on_stop(self):
        sid = "1" * 32
        with (patch.object(agent, "AGENT_INBOX", {}),
              patch.object(agent, "load_agent_pending_steering", return_value=[]),
              patch.object(agent, "_save_agent_pending") as save):
            runtime = agent._agent_runtime_register(sid)
            runtime["qq_turn"] = object()
            first = agent._agent_steer(sid, "first", expected=runtime)
            self.assertEqual(agent._agent_take_steering(sid, runtime), [first])
            late = agent._agent_steer(sid, "late", expected=runtime)
            self.assertEqual(save.call_args.args[1], [first, late])
            agent._agent_cancel(sid, expected=runtime)
            agent._agent_ack_steering(sid, runtime)
            agent._agent_cancel(sid, expected=runtime)
            self.assertEqual(save.call_args.args[1], [late])
            self.assertIsNone(agent._agent_steer(sid, "after", expected=runtime))
            agent._agent_runtime_unregister(sid, runtime)

    def test_session_checkpoint_scopes_started_ids(self):
        sid = "2" * 32
        marker = {"session_id": sid, "checkpoint_id": "graph-a", "started_tool_calls": ["reused"]}
        with (patch.object(sessions, "_agent_started_path", return_value="unused"),
              patch.object(sessions, "open", create=True,
                           side_effect=lambda *a, **kw: BytesIO(json.dumps(marker).encode()))):
            self.assertEqual(sessions.load_agent_started_calls(sid, "graph-a"), ["reused"])
            self.assertEqual(sessions.load_agent_started_calls(sid, "graph-b"), [])
            self.assertEqual(sessions.load_agent_started_calls("3" * 32, "graph-a"), [])
        with (patch.object(sessions, "_agent_started_path", return_value="unused"),
              patch.object(sessions, "_write_json_atomic", return_value=False)):
            with self.assertRaises(OSError):
                sessions.save_agent_started_calls(sid, ["reused"], checkpoint_id="graph-b")

    def test_compression_preserves_current_tool_group_and_steering(self):
        window = agent.ContextWindow(None, MODEL, cli_info={"usable_context": 4096, "output": 512})
        first = {"role": "user", "content": "本轮输入"}
        last = {"role": "user", "content": "插话\n "}
        rows = [{"role": "system", "content": "rules"}, {"role": "user", "content": "旧" * 10000}, first,
                {"role": "assistant", "content": "", "tool_calls": [function()]},
                {"role": "tool", "tool_call_id": "a", "content": "result"}, last]
        for output, mode in [({"content": "摘要"}, "summary"), ({"tool_calls": [function()]}, "trim")]:
            meta = {}
            with patch.object(cli_client, "reply", return_value=output) as model:
                result = compression.compact_for_context(window, rows, protected=[first, last], meta=meta)
            self.assertEqual(meta["mode"], mode)
            self.assertLess(meta["after"], meta["before"])
            self.assertEqual(result[-4:], rows[-4:])
            self.assertIs(result[-1], last)
            self.assertEqual(rows[1]["content"], "旧" * 10000)
            if mode == "summary":
                self.assertGreater(model.call_count, 1)
                self.assertIn("<compacted-summary>", result[1]["content"])
        with self.assertRaises(compression.CompactionCancelled):
            compression.compact_for_context(window, rows, protected=[first, last], poll=lambda: True)

    def test_nested_compaction_and_digest_reuse(self):
        sid = "4" * 32
        rows = [{"role": "user", "content": "旧" * 8100}, {"role": "assistant", "content": "旧答"},
                {"role": "user", "content": "本次"}]
        saved = {}
        sources = []

        def reply(*a, source, **kw):
            sources.append(source)
            return {"content": "摘要" if source == "上下文压缩" else "答复"}

        def persist(session, usage, kind, model, updates):
            saved.update(updates)

        with (patch.object(cli_client, "model_info", return_value=dict(INFO, context=4096, output=512)),
              patch.object(cli_client, "reply", side_effect=reply),
              patch.object(chat_service, "build_context", return_value=Mock(items=[], prefix=[], tools=[])),
              patch.object(chat_service, "merge_session_history", side_effect=lambda sid, rows, start: list(rows)),
              patch.object(chat_service, "load_session", return_value=saved),
              patch.object(chat_service, "update_session_usage", side_effect=persist)):
            body = {"messages": rows, "session_id": sid}
            chat_service.ChatService(MODEL, body, False, self.emit).run()
            self.assertEqual(sources[-1], "对话")
            self.assertGreater(sources.count("上下文压缩"), 1)
            self.assertEqual(saved["chat_checkpoint"]["graph"]["thread_id"], "chat:" + sid)
            turn = chat_service.ChatService(MODEL, body, False, self.emit)
            self.assertIn("<compacted-summary>", turn.messages[0]["content"])
            changed = {"messages": [dict(rows[0], content="已编辑"), *rows[1:]], "session_id": sid}
            turn = chat_service.ChatService(MODEL, changed, False, self.emit)
            self.assertEqual(turn.messages[0]["content"], "已编辑")
        self.assertEqual([name for name, _ in self.events].count("compaction"), 1)
        self.assertEqual([name for name, _ in self.events].count("inject"), 1)

    def test_stream_arguments_and_interruption(self):
        start = chunk({"reasoning_content": "summary", "content": "message",
                       "tool_calls": [dict(function(arguments='{"x":'), index=4)]})
        tail = chunk({"tool_calls": [{"index": 4, "function": {"arguments": " 1}"}}]}, "tool_calls")
        def collect(events):
            turn = OfflineTurn("stream", [], self.emit)
            turn.use_stream = True
            turn.chat_model = llm_models.ApiChatModel(model="test", api={})
            with (patch.object(llm_models, "_open_chat_stream", return_value=(Mock(), Mock(status=200))),
                  patch.object(llm_models, "_model_events", return_value=iter(events))):
                return ModelReply.from_message(turn.invoke_model(Mock(
                    model=turn.chat_model, tools=[], messages=as_messages([{"role": "user", "content": "ask"}]),
                    model_settings={"max_tokens": 512})).result[-1])
        reply = collect([start, tail])
        self.assertEqual(reply.requests()[0].args, {"x": 1})
        self.assertEqual(reply.requests()[0].index, 4)
        self.assertEqual(reply.wire_calls[0]["function"]["arguments"], '{"x": 1}')
        self.assertEqual([e for e, _ in self.events], ["reasoning", "token", "tool_pending"])
        with self.assertRaises(ValueError):
            collect([start])
        with self.assertRaises(ValueError):
            ModelReply.parse(calls=[function(), function()])
        with self.assertRaises(OSError):
            list(openai_responses.events([{"type": "response.output_text.delta", "delta": "partial"}]))

    def test_json_tool_arguments(self):
        for bad in ('{"x": NaN}', '{"x": [Infinity]}', '{"n": 1e400}', 'null', '[]'):
            item, = ModelReply.parse(calls=[function(arguments=bad)]).requests()
            self.assertTrue(item.error, bad)
        args = {"n": 3.14, "arr": [True, False, None, {"s": "好", "i": 7}]}
        item, = ModelReply.parse(calls=[function(arguments=args)]).requests()
        self.assertEqual(item.args, args)
        self.assertIs(item.args["arr"][0], True)

    def test_retry_only_while_safe(self):
        cancel, conn = Mock(), Mock()
        cancel.is_set.return_value = cancel.wait.return_value = False
        response = Mock(status=200)
        with patch.object(llm_models, "_open_chat_stream", side_effect=[OSError("offline"), (conn, response)]):
            self.assertEqual(llm_models._open_api({}, {}, None, cancel, self.emit), (conn, response))
        cancel.wait.assert_called_once()
        self.assertEqual(self.events[0][0], "retry")
        cancel.wait.return_value = True
        with patch.object(llm_models, "_open_chat_stream", side_effect=OSError("offline")):
            with self.assertRaises(TurnStopped):
                llm_models._open_api({}, {}, None, cancel, self.emit)

    def test_chat_web_batch_and_invalid_arguments(self):
        name = chat_context.CHAT_WEB_FETCH_TOOL
        calls = [function(name, arguments="{"), function(name, "b"), function("other", "c")]
        tools = [{"type": "function", "function": {"name": name}}]
        client = Mock(server_name=mcp_builtin.SERVER_INFO_NAME)
        obj = {"tool": name, "success": True, "code": "SUCCESS",
               "data": {"url": "https://example.invalid", "title": "example", "content": '中文\n"\\' * 6000,
                        "truncated": False, "untrusted": True}}
        client.call_tool.return_value = {"content": [], "isError": False, "structuredContent": obj}
        context = chat_context.ChatContext([], tools, {name: client}, [], "session")
        with (patch.object(chat_service, "build_context", return_value=context),
              patch.object(agent_model.ollama, "is_chat_model", return_value=True)):
            turn = chat_service.ChatService("ollama/mock", {"messages": [{"role": "user", "content": "question"}]},
                                            True, self.emit)
        turn.chat_model = OfflineModel(model="demo", outputs=[{"content": "checking", "tool_calls": calls},
                                                              {"content": "done"}])
        with patch.object(chat_context, "_default_workspace_dir", return_value=WORKSPACE["path"]):
            turn.run()
        client.call_tool.assert_called_once_with(name, {}, meta={
            "dsh/agentId": "dlqq-llm-chat", "dsh/sessionId": "session", "dsh/workspace": WORKSPACE["path"]})
        tool_result, = [d for e, d in self.events if e == "tool_result" and not d["is_error"]]
        self.assertEqual(tool_result["index"], 1)
        self.assertEqual(tool_result["dlqq_result"], obj)
        self.assertEqual(tool_result["tool_label"], "读取网页")
        self.assertFalse(obj["data"]["truncated"])
        reply = turn.messages[-2]["content"]
        self.assertLessEqual(len(reply), chat_context.CHAT_WEB_SEARCH_MAX_CHARS)
        self.assertTrue(json.loads(reply)["data"]["truncated"])
        self.assertTrue(json.loads(reply)["data"]["untrusted"])
        self.assertIn("中文", reply)
        self.assertEqual(turn.current_tools, [])
        self.assertEqual([m["tool_call_id"] for m in turn.messages[-3:]], ["a", "b", "c"])
        self.assertEqual([d["is_error"] for e, d in self.events if e == "tool_result"], [True, False, True])
        self.assertEqual(self.events[-1][1]["text"], "checkingdone")

    def test_chat_overflow_has_one_safe_retry(self):
        rows = [{"role": "user", "content": "long " * 1000}, {"role": "user", "content": "ask"}]
        def chat():
            with patch.object(cli_client, "model_info", return_value=INFO):
                return chat_service.ChatService(MODEL, {"messages": rows}, False, self.emit)

        with (patch.object(chat_service, "compact_request", side_effect=[rows, rows[1:]]),
              patch.object(cli_client, "reply", side_effect=[RuntimeError("context_length_exceeded"),
                                                             {"content": "ok"}]) as send):
            chat().run()
        self.assertEqual(send.call_count, 2)
        self.assertEqual(send.call_args.args[1][-1:], rows[1:])

        def visible(*args, on_event, **kwargs):
            on_event("token", {"text": "partial"})
            raise RuntimeError("context_length_exceeded")

        with patch.object(cli_client, "reply", side_effect=visible) as send, self.assertRaises(RuntimeError):
            chat().run()
        send.assert_called_once()
        self.assertEqual(sum(e == "token" for e, _ in self.events), 2)

    def test_openai_search_does_not_change_full_catalog(self):
        tools = [{"type": "function", "function": {"name": f"example_{i}"}} for i in range(149)]
        routes = {t["function"]["name"]: {"server_id": "demo"} for t in tools}
        index = search.ToolSearch()
        self.assertEqual(index.project(tools[:128], routes), tools[:128])
        self.assertEqual([t["function"]["name"] for t in index.project(tools, routes)], [search.SEARCH])
        for offset in range(0, len(tools), 16):
            _, failed = index.run({"query": "*", "offset": offset, "limit": 16}, str(offset))
            self.assertFalse(failed)
            self.assertLessEqual(len(index.definitions()), 128)
        self.assertEqual(len(tools), 149)

    def test_openai_search_only_exposes_matches_on_next_request(self):
        tools = [{"type": "function", "function": {"name": f"example_{i}"}} for i in range(149)]
        index = search.ToolSearch()
        index.project(tools, {t["function"]["name"]: {"server_id": "demo"} for t in tools})
        turn = OfflineTurn("search", [
            {"tool_calls": [function(search.SEARCH, "a", '{"query":"example_42"}'), function("example_42", "b")]},
            {"tool_calls": [function("example_42", "c")]},
            {"content": "done"},
        ], self.emit)
        performed = []

        def execute(call):
            if call.name == search.SEARCH:
                return call.result(*index.run(call.args, call.id))
            performed.append(call.id)
            return call.result("ran")

        turn.build_request = lambda step: ([{"role": "user", "content": "search"}, *turn.rows],
                                           index.definitions(), {})
        turn.execute = execute
        self.assertEqual(run_turn(turn).text, "done")
        self.assertEqual(performed, ["c"])
        results = [data for name, data in self.events if name == "tool_result"]
        self.assertEqual([r["is_error"] for r in results], [False, True, False])

    def test_permissions_and_mcp_workspace(self):
        client = Mock()
        client.list_tools.return_value = [{"name": "lookup", "inputSchema": {"type": "object"}}]
        client.call_tool.return_value = {"content": [{"type": "text", "text": "ok"}]}
        meta = agent_service.permissions.agent_meta("session", WORKSPACE)
        with (patch.object(catalog, "ensure_mcp_client", return_value=client),
              patch.object(catalog, "mcp_entry", return_value=None),
              patch.object(catalog, "save_agent_started_calls"),
              patch.object(catalog.permissions, "local_denial", return_value="denied"),
              patch.object(agent_tools, "read_image") as read):
            tools = catalog.ToolCatalog([{"id": "server"}], {"lookup"}, [], meta, {})
            name = next(iter(tools.routes))
            executor = catalog.ToolExecutor(tools, sid="session", workspace=WORKSPACE, vision=True,
                                            qq_key="", cancel=Event())
            executor.begin()
            executor.execute(ModelReply.parse(calls=[function(name)]).requests()[0])
            client.call_tool.assert_called_once_with("lookup", {}, meta=meta)
            denied = ModelReply.parse(calls=[function(agent_tools.READ_IMAGE)]).requests()[0]
            self.assertEqual(executor._local(denied)[:2], ("denied", True))
            read.assert_not_called()

    def test_permission_tools_use_server_workspace(self):
        meta = permissions.agent_meta("session", WORKSPACE)
        modes = {"workspace": WORKSPACE["path"], "resource_mode": "chat", "operation_mode": "approval"}
        client = Mock()
        client.call_tool.return_value = {"structuredContent": modes}
        self.assertEqual(permissions._read(client, meta)["resource_mode"], "chat")
        client.call_tool.assert_called_once_with("dlqq_workspace_permission_get", {}, meta=meta)
        changes = {"resource_mode": "readonly"}
        permissions._call(client, permissions.SET_TOOL, changes, meta)
        client.call_tool.assert_called_with("dlqq_workspace_permission_set", changes, meta=meta)
        client.call_tool.return_value = {"structuredContent": dict(modes, workspace="wrong-path")}
        with self.assertRaisesRegex(permissions.mcp_client.MCPError, "工作区"):
            permissions._read(client, meta)

    def test_cli_title_does_not_share_conversation_tools(self):
        with patch.object(cli_client, "reply", return_value={"content": "标题"}) as send:
            self.assertEqual(webui_server._generate_conversation_title("agent", MODEL, "问题"), "标题")
        self.assertEqual(send.call_args.args[2], [])
        self.assertEqual(send.call_args.kwargs["source"], "对话标题")
        self.assertIsNone(send.call_args.kwargs["on_event"])

    def test_chat_and_agent_events(self):
        handler = object.__new__(webui_server.Handler)
        handler._sse, handler._sse_start = self.emit, lambda: None
        handler._err = lambda *args: self.fail(str(args))

        def reply(*args, on_event, **kwargs):
            on_event("token", {"text": "progress", "commentary": True})
            on_event("token", {"text": "ok"})
            return {"content": "ok", "_sent_text": "ok", "usage": {"prompt_tokens": 123, "completion_tokens": 7}}

        with (patch.object(agent_service.permissions, "resolve_workspace", return_value=dict(WORKSPACE, id="test")),
              patch.object(agent, "_workspace_instruction_files", return_value=[]),
              patch.object(agent, "_runtime_context_sections", return_value=[]),
              patch.object(cli_client, "model_info", return_value=INFO),
              patch.object(cli_client, "reply", side_effect=reply)):
            body = {"messages": [{"role": "user", "content": "hi"}], "mcp_enabled": False, "local_tools": []}
            for entry, key in [(handler._agent_chat, "model"), (handler._chat, "config")]:
                self.events.clear()
                entry({**body, key: MODEL})
                self.assertEqual([d["text"] for e, d in self.events if e == "token"], ["progress", "ok"])
                self.assertEqual(self.events[-1][0], "done")

    def test_graph_provider_streams(self):
        handler = object.__new__(webui_server.Handler)
        handler._sse, handler._sse_start = self.emit, lambda: None
        handler._err = lambda *args: self.fail(str(args))
        body = {"messages": [{"role": "user", "content": "hi"}], "mcp_enabled": False, "local_tools": []}
        for mode in ("responses", "compatible", "ollama"):
            model = "gpt-5.4" if mode == "responses" else "mock"
            api = {"name": mode, "id": "test", "base_url": ("https://api.openai.com/v1" if mode == "responses"
                                                            else "https://example.invalid/v1")}
            config = "ollama/mock" if mode == "ollama" else "api:test/" + model
            forms = [dict(INFO, name=model, tool_use="native", output_default=False)]
            if mode == "responses":
                message = {"type": "message", "content": [{"type": "output_text", "text": "ok"}]}
                events = [{"type": "response.reasoning_summary_text.delta", "delta": "summary"},
                          {"type": "response.output_text.delta", "delta": "o"},
                          {"type": "response.completed", "response": {"output": [message]}}]
            else:
                events = [chunk({"reasoning_content": "summary"}), chunk({"content": "o"}),
                          chunk({"content": "k"}, "stop")]
            stream = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
            for entry, key in ((handler._agent_chat, "model"), (handler._chat, "config")):
                with self.subTest(config=config, entry=key), ExitStack() as stack:
                    self.events.clear()
                    conn, resp = Mock(), BytesIO((stream + "data: [DONE]\n\n").encode())
                    resp.status = 200
                    def replace(obj, name, value):
                        return stack.enter_context(patch.object(obj, name, return_value=value))

                    replace(agent_service.permissions, "resolve_workspace", dict(WORKSPACE, id="test"))
                    replace(agent, "_workspace_instruction_files", [])
                    replace(agent, "_runtime_context_sections", [])
                    replace(agent, "find_openai_api", api)
                    replace(agent, "openai_models_for", forms)
                    replace(agent_model.ollama, "model_capabilities", ["completion", "tools"])
                    replace(agent_model.ollama, "model_context", 128000)
                    replace(agent_model.ollama, "model_thinking", {})
                    local = replace(agent_model.ollama, "open_chat", (conn, resp))
                    remote = replace(agent_model.openai_client, "_post_chat", (conn, resp))
                    entry({**body, key: config})
                    self.assertEqual(self.events[-1][0], "done", self.events[-1])
                    self.assertEqual([d["text"] for e, d in self.events if e == "token"], ["o", "k"])
                    self.assertEqual([d["text"] for e, d in self.events if e == "reasoning"], ["summary"])
                    conn.close.assert_called_once()
                    if mode == "ollama":
                        local.assert_called_once()
                        remote.assert_not_called()
                    else:
                        local.assert_not_called()
                        remote.assert_called_once()
                        _, url, payload, _ = remote.call_args.args
                        if mode == "responses":
                            self.assertTrue(url.endswith("/responses"))
                            self.assertEqual(payload["max_output_tokens"], INFO["output"])
                            self.assertFalse(payload["store"])
                        else:
                            self.assertTrue(url.endswith("/chat/completions"))
                            self.assertEqual(payload["max_tokens"], INFO["output"])

    def test_qq_progress_two_tools_and_late_steering(self):
        sid, sent, completed = "f" * 32, [], []
        turn = qq.QQTurn(WORKSPACE["id"], sid, MODEL, send_text=sent.append)
        turn.show.update(reply="all", simple=False, think=True, inject=False, tools=False)
        requests = []

        def reply(model, rows, tools, poll, thinking, source, on_event):
            requests.append(source)
            if len(requests) == 1:
                events = cli_client._CodexEvents(on_event, True)

                def push(kind, uid, **data):
                    item = {"type": kind, "id": uid, **data}
                    events(json.dumps({"type": "item.completed", "item": item}))

                push("reasoning", "1", text="summary")
                for _ in range(2):
                    push("agent_message", "2", phase="commentary", text="progress")
                self.assertEqual(sent[-1], "progress")
                self.assertTrue(turn.steer("steering", "ts1"))
                name = "qq_send_reply"
                msg = {"content": "begin", "calls": [{"name": name}, {"name": name}]}
                push("agent_message", "3", text=json.dumps(msg))
                return {"content": "begin", "_sent_text": events.answer, "_sent_calls": events.pending,
                        "tool_calls": [function(name, i, json.dumps({"text": i})) for i in ("a", "b")]}
            if len(requests) == 2:
                self.assertTrue(turn.steer("late", "ts2"))
                return {"content": "mid"}
            return {"content": "done"}

        with ExitStack() as scope:
            def stub(module, name, value=None, **kwargs):
                return scope.enter_context(patch.object(module, name, return_value=value, **kwargs))

            for key, value in [("_servers", []), ("_tools", []), ("_local_tools", []), ("_active_requests", {sid: turn})]:
                scope.enter_context(patch.object(qq.QQ, key, value))
            sender = stub(qq.QQ, "send_qq_reply", ("sent", False))
            stub(qq.QQ, "log")
            stub(qq, "save_qq_turn", side_effect=lambda sid, msg: completed.append(msg))
            stub(qq.HUB, "push")
            stub(agent_service.permissions, "resolve_workspace", WORKSPACE)
            for name in ("_workspace_instruction_files", "_runtime_context_sections", "load_agent_pending_steering"):
                stub(agent, name, [])
            stub(agent, "_save_agent_pending")
            stub(sessions, "load_session", {})
            stub(sessions, "load_agent_checkpoint")
            stub(sessions, "save_session")
            stub(sessions, "save_agent_checkpoint", True)
            stub(sessions, "clear_agent_checkpoint")
            stub(catalog, "save_agent_started_calls")
            history = stub(sessions, "save_session_model_history", True)
            stub(cli_client, "model_info", INFO)
            stub(cli_client, "reply", side_effect=reply)
            qq.QQ._call_agent(turn, "hello", "medium")
        self.assertEqual(requests, ["QQ"] * 3)
        self.assertEqual(sender.call_count, 2)
        self.assertEqual(sent[1:], ["progress", "begin", "mid", "done"])
        steps = completed[-1]["steps"]
        self.assertEqual(sum(step["type"] == "think" for step in steps), 1)
        tools = [step for step in steps if step["type"] == "tool"]
        self.assertEqual(len(tools), 2)
        self.assertNotEqual(tools[0]["tool_id"], tools[1]["tool_id"])
        self.assertEqual([row["content"] for row in history.call_args.args[1][-7:]],
                         ["begin", "sent", "sent", "steering", "mid", "late", "done"])

    def test_gateway_uses_qq_heartbeat(self):
        bot = qq_client.QQBotClient("demo", "unused", None, None)
        bot.api = Mock()
        bot.api.token.return_value = "test"
        bot.api.gateway.return_value = "wss://example.invalid"
        bot._dispatch = Mock(side_effect=lambda payload: bot._stop.set())
        bot._stop.wait = Mock(side_effect=AssertionError("Unexpected gateway reconnect"))
        with patch.object(qq_client, "connect") as connect:
            ws = connect.return_value.__enter__.return_value
            ws.recv.side_effect = ['{"op":10,"d":{"heartbeat_interval":5000}}', '{"op":0,"s":1,"t":"READY"}']
            bot._run()
        self.assertIsNone(connect.call_args.kwargs["ping_interval"])
        self.assertEqual(json.loads(ws.send.call_args.args[0])["op"], 2)
        bot._dispatch.assert_called_once()
        self.assertIsNone(bot._ws)

    def test_rag_chains_and_retry(self):
        outputs = [{"content": "改写"}, {"content": '{"queries":["甲","乙"]}'}, {"content": '{"relevant":[1]}'}]
        with (patch.object(ragflow_client, "append_trace") as trace,
              patch.object(ragflow_client, "_request", return_value={
                  "data": {"chunks": [{"document_name": "d", "content": "x", "similarity": .26}]}}) as retrieve,
              patch.object(cli_client, "model_info", return_value=INFO),
              patch.object(cli_client, "reply", side_effect=outputs) as reply):
            data = agent_tools.llm_retrieve("假如同时比较这两个样本，结果如何？",
                                            cfg={"llm_model": MODEL, "dataset_ids": ["d"]})
        self.assertEqual((data["attempts"], data["fallback"], data["rerank_selected"]), (2, False, 1))
        self.assertEqual(data["subqueries"], ["甲", "乙"])
        self.assertEqual(reply.call_count, 3)
        self.assertEqual(retrieve.call_count, len(data["query_variants"]) * 2)
        self.assertEqual(data["chunks"][0]["document"], "d")
        self.assertEqual(data["chunks"][0]["content"], "x")
        trace.assert_called_once()

    def test_retrieval_tool_inside_checkpointed_graph(self):
        cfg = {"llm_model": MODEL, "dataset_ids": ["d"],
               "workflow": {"rewrite": False, "decompose": False, "rerank": False}}
        outputs = [{"tool_calls": [function(arguments='{"question":"示例"}')]}, {"content": "ok"}]
        commits = []
        turn = OfflineTurn("retrieval", outputs, self.emit, lambda data, header: commits.append(header))
        turn.execute = lambda call: call.result(*agent_tools.execute(agent_tools.LLM_TOOL_NAME, call.args))
        with (patch.object(ragflow_client, "load_config", return_value=cfg),
              patch.object(ragflow_client, "append_trace") as trace,
              patch.object(ragflow_client, "_request", return_value={"data": {"chunks": [
                  {"document_name": "file", "content": "body", "similarity": .95}]}})):
            self.assertEqual(run_turn(turn).text, "ok")
        self.assertEqual(json.loads(turn.rows[1]["content"])["chunks"][0]["document"], "file")
        self.assertEqual(trace.call_count, 1)
        self.assertEqual({header["thread_id"] for header in commits}, {"offline:retrieval"})
        self.assertEqual(sum(header["node"] == "tool" for header in commits), 1)

    def test_local_generation_and_training_schedule(self):
        prompt = "  提示\n下一行  "
        sample = Mock(return_value=iter([" ", "答", "", "\n"]))
        self.assertEqual(list(character_stream("demo", sample, prompt, limit=3)), [" ", "答", "\n"])
        sample.assert_called_once_with(prompt, limit=3)
        for start, maximum, interval, every in ((0, 0, 2, 0), (0, 10, 3, 2), (2, 8, 2, 1),
                                                (4, 5, 3, 0), (7, 5, 4, 1), (0, 1, 10, 0), (0, 8, 2, 2)):
            with self.subTest(start=start, limit=maximum, interval=interval, every=every):
                engine, actual, expected = Mock(), [], []
                engine.resume.return_value = start, 100, bool(start)
                engine.evaluate.side_effect = lambda: {"val": 1}
                engine.report.side_effect = lambda step, metrics, improved: actual.append(("report", step, improved))
                engine.train_block.side_effect = lambda a, b: actual.extend(("update", i) for i in range(a, b))
                engine.save.side_effect = lambda step, best, kind: actual.append((kind, step, best))
                best = 100
                for i in range(start + 1, maximum + 1):
                    expected.append(("update", i - 1))
                    improved = False
                    if i % interval == 0 or i == maximum or (start == 0 and i == every):
                        improved = best > 1
                        if improved:
                            best = 1
                            expected.append(("best", i, best))
                        expected.append(("report", i, improved))
                    if every and i % every == 0 and not improved:
                        expected.append(("forced", i, best))
                train.run_training(engine, dict(max_iters=maximum, eval_interval=interval, save_every=every))
                self.assertEqual(actual, expected)
                engine.prepare.assert_called_once()
                engine.initialize.assert_called_once()
                engine.sample.assert_called_once_with(best)

    def test_bridge_stream_is_transparent_and_closes(self):
        raw = b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\ndata: [DONE]\n\n'
        request = {"stream": True, "thinking": "high", "extension": {"k": "v"},
                   "tools": [{"type": "function", "function": {"name": "external"}}]}
        for abort in (True, False):
            conn, resp = Mock(), BytesIO(raw)
            resp.status, resp.getheader = 200, lambda key: "text/event-stream"
            with patch.object(bridge_chain.openai_client, "open_chat", return_value=(conn, resp)) as send:
                frames = bridge_chain.chat_frames(request, "selected", api={})
                self.assertIsNone(next(frames).body)
                if abort:
                    frames.close()
                else:
                    content = list(frames)
                    self.assertEqual(b"".join(frame.body for frame in content), raw)
                    self.assertEqual(content[0].text, "hi")
                payload = send.call_args.args[1]
                self.assertEqual(payload["tools"], request["tools"])
                self.assertEqual(payload["extension"], request["extension"])
                self.assertEqual(payload["reasoning_effort"], "high")
                self.assertEqual(request["thinking"], "high")
            conn.close.assert_called_once()

    def test_bridge_embeddings_preserve_api_encoding(self):
        raw = b'{"data":[{"embedding":"AACAPwAAAEA="}],"usage":{"prompt_tokens":2}}'
        conn, resp = Mock(), BytesIO(raw)
        resp.status = 200
        with patch.object(bridge_chain.openai_client, "open_embeddings", return_value=(conn, resp)) as send:
            model = bridge_chain.BridgeEmbeddings("test", api={}, options={"encoding_format": "base64"})
            self.assertEqual(model.embed_query("input"), [1.0, 2.0])
            self.assertEqual((model.body, model.tokens), (raw, 2))
            self.assertEqual(send.call_args.args[1]["encoding_format"], "base64")
        conn.close.assert_called_once()

    def test_image_formats_and_truncation(self):
        for fmt in ("JPEG", "PNG", "WEBP", "GIF"):
            with self.subTest(fmt=fmt), BytesIO() as buf:
                Image.new("RGB", (8, 5)).save(buf, fmt)
                raw = buf.getvalue()
                self.assertEqual(agent_tools._image_header(raw)[1:], (8, 5))
                with self.assertRaises(ValueError):
                    agent_tools._image_header(raw[:-1])

    def test_torch_wheel_selection(self):
        html = " ".join(f"torch-{x}.whl" for x in [
            "2.10.0%2Bcu128-cp314-cp314-win_amd64", "2.12.0rc1+cu128-cp314-cp314-win_amd64",
            "2.15.0+cu128-cp313-cp313-win_amd64", "2.11.0+cu128-cp314-cp314-linux_x86_64"])
        self.assertEqual(webui_runtime._torch_channel_wheel(html, "cu128", {Tag("cp314", "cp314", "win_amd64")}),
                         ("2.10.0", "2.10.0+cu128"))


class MCPChecks(unittest.TestCase):
    @staticmethod
    def response(name, data, *, code="SUCCESS"):
        obj = {"tool": name, "success": code == "SUCCESS", "code": code, "data": data}
        if not obj["success"]:
            obj["message"] = "无法完成"
        return {"content": [], "isError": not obj["success"], "structuredContent": obj}

    def test_builtin_transports_and_saved_overrides(self):
        bundled = not common.DEB_WITHOUT_MCP
        with patch("builtins.open", side_effect=FileNotFoundError):
            stdio, http = webui_mcp.load_mcp_servers()
            self.assertEqual(webui_mcp.enabled_mcp_servers(), [stdio] if bundled else [])
        self.assertEqual((stdio["id"], stdio["name"], stdio["transport"], stdio["enabled"]),
                         ("dlqq-mcp-stdio", "dlqq-mcp", "stdio", bundled))
        self.assertEqual(http, {"id": "dlqq-mcp-http", "name": "dlqq-mcp-http", "enabled": False,
                                "transport": "http", "url": "http://127.0.0.1:49129/mcp", "result_format": "json"})
        self.assertFalse(mcp_client.is_enabled({"id": http["id"]}))
        self.assertTrue(mcp_client.is_enabled({"id": "third-party"}))
        defaults = mcp_builtin.form_defaults()
        self.assertEqual(defaults["url"], http["url"])
        if bundled:
            self.assertIn('"-Dfile.encoding=UTF-8" -jar ', defaults["http_command"])
            self.assertIn("--transport http --host 127.0.0.1 --port 49129 --path /mcp -json", defaults["http_command"])
        else:
            self.assertEqual(defaults["http_command"], "")
        self.assertTrue(defaults["args"].endswith('" -json'))
        java = "java.exe" if sys.platform == "win32" else "java"
        self.assertEqual(Path(mcp_builtin.expand_runtime(defaults["command"], ROOT)),
                         common.runtime_dir(ROOT) / "java/bin" / java)
        previous = {"name": stdio["name"], "id": stdio["id"], "transport": "stdio",
                    "args": "-Dfile.encoding=UTF-8 -jar previous/.runtime/dlqq_mcp_server.jar",
                    "command": "previous/.runtime/java/bin/java.exe", "cwd": "previous/.runtime/default_workspace"}
        legacy = dict(previous, transport="http", managed=True, args="--transport http -json")
        url = "https://example.invalid/custom/mcp"
        for saved, expected in [(previous, [stdio, http]), (legacy, [stdio, http]),
                                (dict(legacy, name="custom"), [stdio, dict(http, name="custom")]),
                                (dict(legacy, url=url), [stdio, dict(http, url=url)]),
                                (dict(legacy, managed=False, url=url), [stdio, dict(http, url=url)]),
                                (dict(previous, managed=False), [dict(previous, enabled=True), http]),
                                (dict(previous, args="custom"), [dict(previous, args="custom", enabled=True), http]),
                                (dict(previous, name="renamed"), [dict(previous, name="renamed", enabled=True), http])]:
            with patch("builtins.open", mock_open(read_data=json.dumps([saved]))):
                servers = webui_mcp.load_mcp_servers()
            self.assertEqual(servers, expected)
            for server in servers:
                self.assertEqual(webui_mcp._normalize_mcp_server(server), server)
        with patch("builtins.open", mock_open(read_data='{"version":2,"servers":[]}')):
            self.assertEqual(webui_mcp.load_mcp_servers(), [])
        with patch("builtins.open", mock_open(read_data='{')):
            self.assertEqual(webui_mcp.load_mcp_servers(), [])
        with self.assertRaises(ValueError):
            webui_mcp._normalize_mcp_server(dict(stdio, enabled="false"))
        for bad in ("", "file:///tool", "http://", "http://localhost:70000"):
            with self.assertRaises(ValueError):
                webui_mcp._normalize_mcp_server(dict(http, url=bad))

    def test_disabled_mcp_never_connects_or_exposes_cached_tools(self):
        servers = [dict(s, enabled=False) for s in webui_mcp.builtin_mcp_servers()]
        stale = {s["id"]: {"ok": True, "state": "connected", "tools": [{"name": "old"}]} for s in servers}
        handler = object.__new__(webui_server.Handler)
        handler._auth, handler._json, handler._err = Mock(return_value=True), Mock(), Mock()
        stop = Event()
        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", stop),
              patch.object(webui_mcp, "open", create=True, side_effect=lambda *a, **kw: StringIO(
                  json.dumps({"version": 2, "servers": servers}))),
              patch.object(webui_mcp, "load_mcp_status", return_value=stale),
              patch.object(webui_mcp, "mcp_update_status"),
              patch.object(webui_server, "agent_models", return_value=[]),
              patch.object(webui_mcp.threading, "Thread") as thread,
              patch.object(mcp_client.subprocess, "Popen") as spawn,
              patch.object(mcp_client.HttpMCPClient, "_post") as post):
            webui_mcp.mcp_start_all()
            with patch.object(stop, "wait", side_effect=[False, True]):
                webui_mcp.mcp_supervise_loop()
            status = webui_mcp.detect_mcp_servers()
            handler.path = "/api/agent/configs"
            handler.do_GET()
            self.assertEqual(handler._json.call_args.args[0]["servers"], [])
            for server in servers:
                sid = server["id"]
                self.assertEqual(status[sid]["state"], "disabled")
                self.assertEqual(status[sid]["tools"], [])
                self.assertFalse(webui_mcp._mcp_start_reconnect(sid))
                webui_mcp.mcp_reconnect_worker(sid, server)
                webui_mcp.mcp_mark_unhealthy(sid, "late disconnect")
                with self.assertRaisesRegex(mcp_client.MCPError, "禁用"):
                    mcp_client.client_for(server)
                with self.assertRaisesRegex(mcp_client.MCPError, "禁用"):
                    webui_mcp.ensure_mcp_client(server)
                handler._err.reset_mock()
                handler._mcp_test({"server": dict(server, enabled=True)})
                handler._mcp_restart({"id": sid})
                handler.path = "/api/agent/tools?server=" + sid
                handler.do_GET()
                self.assertEqual([call.args[0] for call in handler._err.call_args_list], [409] * 3)
            self.assertEqual(chat_context._web_tools(), {})
            with patch.object(qq, "load_qq_config", return_value={}):
                bot = qq.QQService()
            with patch.object(bot, "log"):
                bot.refresh_tools()
            self.assertEqual((bot._servers, bot._tools), ([], []))
            with self.assertRaisesRegex(mcp_client.MCPError, "启用"):
                permissions._client({"dsh/workspace": str(ROOT)})
            self.assertEqual(webui_mcp.MCP_CLIENTS, {})
            thread.assert_not_called()
            spawn.assert_not_called()
            post.assert_not_called()

    def test_mcp_switch_persists_and_releases_only_its_client(self):
        stdio, http = webui_mcp.builtin_mcp_servers()
        # 此处测试用户配置的开关，独立于发行包是否提供本地服务端。
        stdio.update(command="test-stdio", enabled=True)
        sid, hid = stdio["id"], http["id"]
        stored = {"version": 2, "servers": [stdio, http]}
        clients = []

        def connect(server, timeout):
            client = Mock(config=server, server_name=mcp_builtin.SERVER_INFO_NAME)
            client.alive.return_value = True
            client.close.side_effect = lambda: setattr(client.alive, "return_value", False)
            client.list_tools.return_value = [{"name": "dlqq_read_file"}]
            clients.append(client)
            return client

        def persist(path, data, indent):
            self.assertEqual(path, webui_mcp.MCP_CONFIG_FILE)
            stored.update(data)

        def inline(*, target, args, daemon):
            return Mock(start=lambda: target(*args))

        def switch(server_id, enabled):
            handler._body = Mock(return_value={"id": server_id, "enabled": enabled})
            handler._dispatch_post("/api/mcp/enabled", {})
            handler._err.assert_not_called()
            self.assertIs(handler._json.call_args.args[0]["server"]["enabled"], enabled)
            self.assertIs(webui_mcp.find_mcp_server(server_id)["enabled"], enabled)

        handler = object.__new__(webui_server.Handler)
        handler._json, handler._err = Mock(), Mock()
        meta = {"dsh/workspace": str(ROOT)}
        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", Event()),
              patch.object(webui_mcp, "open", create=True, side_effect=lambda *a, **kw: StringIO(json.dumps(stored))),
              patch.object(webui_mcp.cache_layout, "atomic_json", side_effect=persist),
              patch.object(webui_mcp, "load_mcp_status", return_value={}),
              patch.object(webui_mcp, "mcp_update_status"),
              patch.object(webui_mcp.threading, "Thread", side_effect=inline),
              patch.object(mcp_client, "client_for", side_effect=connect)):
            webui_mcp.mcp_start_all()
            self.assertEqual([c.config for c in clients], [stdio])
            tools = catalog.ToolCatalog([stdio], {"dlqq_read_file"}, [], meta, {})
            self.assertTrue(tools.routes)
            switch(hid, True)
            self.assertIs(permissions._client(meta), clients[0])
            self.assertEqual(len(clients), 2)
            switch(sid, False)
            clients[0].close.assert_called_once()
            clients[1].close.assert_not_called()
            tools.refresh()
            self.assertFalse(tools.routes)
            self.assertIs(permissions._client(meta), clients[1])
            switch(hid, False)
            clients[1].close.assert_called_once()
            self.assertEqual(webui_mcp.enabled_mcp_servers(), [])
            with self.assertRaises(mcp_client.MCPError):
                webui_mcp.ensure_mcp_client(stdio)
            webui_mcp.mcp_reconnect_worker(hid, dict(http, enabled=True))
            self.assertEqual(len(clients), 2)
            switch(sid, True)
            self.assertEqual([c.config["transport"] for c in clients], ["stdio", "http", "stdio"])
            self.assertEqual(stored["servers"], [stdio, http])
            webui_mcp.mcp_stop_all()

    def test_stdio_exit_wakes_waiting_calls(self):
        client = mcp_client.StdioMCPClient(mcp_builtin.stdio_config())
        client.proc = Mock(stdout=[])
        waiter = [Event(), None]
        client._pending[1] = waiter
        client._read_stdout()
        self.assertTrue(waiter[0].is_set())
        self.assertIn("已退出", waiter[1]["error"]["message"])
        self.assertFalse(client._pending)

    def test_only_stdio_owns_a_child_process(self):
        cfg = dict(mcp_builtin.http_config(), enabled=True)
        with (patch.object(mcp_client.subprocess, "Popen") as spawn,
              patch.object(mcp_client, "_process_hook") as hook,
              patch.object(mcp_client.HttpMCPClient, "initialize") as init,
              patch.object(mcp_client.StdioMCPClient, "initialize"),
              patch.object(mcp_client.threading, "Thread")):
            with self.assertRaisesRegex(mcp_client.MCPError, "dlqq-mcp-server"):
                mcp_client.client_for(cfg)
            external = dict(cfg, url="https://example.invalid/mcp", command="ignored", managed=True)
            for transport in ("http", " HTTP ", ""):
                client = mcp_client.client_for(dict(external, transport=transport))
                self.assertEqual(client.url, external["url"])
                self.assertFalse(hasattr(client, "proc"))
                client.close()
            init.side_effect = OSError("offline")
            with self.assertRaisesRegex(OSError, "offline"):
                mcp_client.client_for(cfg)
            with self.assertRaises(mcp_client.MCPError):
                mcp_client.client_for(dict(external, url=""))
            spawn.assert_not_called()
            hook.assert_not_called()
            spawn.return_value.poll.return_value = None
            root = ROOT / "with spaces"
            with patch.object(common, "find_root", return_value=str(root)):
                stdio = mcp_client.client_for(dict(mcp_builtin.stdio_config(), enabled=True))
            runtime = common.runtime_dir(root)
            java = "java.exe" if sys.platform == "win32" else "java"
            self.assertEqual(spawn.call_args.args[0], [str(runtime / "java/bin" / java),
                             "-Dfile.encoding=UTF-8", "-jar", str(runtime / "dlqq_mcp_server.jar"), "-json"])
            self.assertEqual(spawn.call_args.kwargs["cwd"], str(runtime / "default_workspace"))
            self.assertNotIn("env", spawn.call_args.kwargs)
            hook.assert_called_once_with(spawn.return_value)
            stdio.close()
            spawn.return_value.terminate.assert_called_once()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Debian packaging")
    def test_deb_mcp_keeps_the_jar_in_the_installation(self):
        app = ROOT / "installed app"
        user = ROOT / "测试用户's data"
        data, runtime = common.runtime_dir(user), common.runtime_dir(app)
        java, jar = str(runtime / "java/bin/java"), str(runtime / "dlqq_mcp_server.jar")
        with (patch.object(common, "find_root", return_value=str(user)),
              patch.object(common, "resource_root", return_value=app),
              patch.object(common, "DEB_WITHOUT_MCP", False),
              patch.object(mcp_client.subprocess, "Popen") as spawn,
              patch.object(mcp_client.threading, "Thread"),
              patch.object(mcp_client, "_process_hook", None)):
            cfg = mcp_builtin.stdio_config()
            mcp_client.StdioMCPClient(cfg).start()
            self.assertEqual(spawn.call_args.args[0], [java, "-Dfile.encoding=UTF-8", "-jar", jar, "-json"])
            self.assertEqual(spawn.call_args.kwargs["cwd"], str(data / "default_workspace"))
            self.assertEqual(spawn.call_args.kwargs["env"]["DLQQ_MCP_DATA_ROOT"], str(data))
            command = shlex.split(mcp_builtin.form_defaults()["http_command"])
            self.assertEqual(command[:5], [f"DLQQ_MCP_DATA_ROOT={data}", java, "-Dfile.encoding=UTF-8", "-jar", jar])
            for custom in (dict(cfg, id="custom"), dict(cfg, command="custom"),
                           dict(cfg, args=cfg["args"].replace(".jar", ".jar.bak"))):
                mcp_client.StdioMCPClient(custom).start()
                self.assertNotIn("env", spawn.call_args.kwargs)

    @unittest.skipUnless(sys.platform.startswith("linux"), "Debian packaging")
    def test_deb_without_mcp_disables_only_the_bundled_preset(self):
        with patch.object(common, "DEB_WITHOUT_MCP", True):
            preset = mcp_builtin.stdio_config()
            self.assertFalse(preset["enabled"])
            self.assertFalse(mcp_builtin.form_defaults()["http_command"])
            saved = dict(preset, enabled=True)
            self.assertFalse(webui_mcp._normalize_mcp_server(saved)["enabled"])
            for custom in (dict(saved, command="custom"), dict(mcp_builtin.http_config(), enabled=True)):
                self.assertTrue(webui_mcp._normalize_mcp_server(custom)["enabled"])
            with patch.object(webui_mcp, "load_mcp_servers", return_value=[preset]):
                with self.assertRaisesRegex(ValueError, "不含内置 MCP"):
                    webui_mcp.set_mcp_enabled(preset["id"], True)

    def test_http_handshake_headers_session_workspace_and_close(self):
        cfg = dict(mcp_builtin.http_config(), enabled=True)
        name = "dlqq_read_file"
        answer = self.response(name, {"content": "原文"})
        requests = []

        def post(request, timeout):
            self.assertEqual(request.full_url, cfg["url"])
            rpc = json.loads(request.data)
            requests.append(rpc)
            if rpc["method"] == "initialize":
                data = {"serverInfo": {"name": "dlqq-mcp-server"}, "protocolVersion": "2025-11-25"}
            else:
                self.assertEqual(request.get_header("Mcp-session-id"), "mock-session")
                self.assertEqual(request.get_header("Mcp-protocol-version"), "2025-11-25")
                data = {"tools": [{"name": name}]} if rpc["method"] == "tools/list" else answer
            reply = BytesIO(json.dumps({"id": rpc["id"], "result": data}).encode() if "id" in rpc else b"")
            reply.headers = {"Content-Type": "application/json", "Mcp-Session-Id": "mock-session"}
            return reply

        opener = Mock()
        opener.open.side_effect = post
        with (patch.object(mcp_client.subprocess, "Popen") as spawn,
              patch.object(mcp_client, "build_opener", return_value=opener) as factory):
            client = mcp_client.client_for(cfg)
            self.assertEqual(factory.call_args.args[0].proxies, {})
            self.assertEqual(client.check_tools(), [{"name": name}])
            meta = permissions.agent_meta("session", WORKSPACE)
            result = llm_tools.mcp_result(client, name, {"file_path": "readme.txt"}, meta)
            self.assertEqual(result.structured, answer["structuredContent"])
            self.assertEqual([r["method"] for r in requests],
                             ["initialize", "notifications/initialized", "tools/list", "tools/call"])
            self.assertEqual(requests[-1]["params"]["_meta"], meta)
            client.close()
            self.assertFalse(client.alive())
            spawn.assert_not_called()

    def test_http_reconnects_after_each_disconnect_without_replaying_calls(self):
        cfg = dict(mcp_builtin.http_config(), enabled=True)
        sid, tool = cfg["id"], chat_context.CHAT_WEB_FETCH_TOOL
        stopping, methods, sessions = Event(), [], []
        online = False
        expired = set()

        def post(request, timeout):
            rpc = json.loads(request.data)
            method = rpc["method"]
            methods.append(method)
            self.assertEqual(request.full_url, cfg["url"])
            if not online:
                raise ConnectionResetError("offline")
            if request.get_header("Mcp-session-id") in expired:
                raise mcp_client.HTTPError(request.full_url, 404, "Session expired", {}, BytesIO(b"expired"))
            if method == "initialize":
                self.assertIsNone(request.get_header("Mcp-session-id"))
                sessions.append(f"session-{len(sessions) + 1}")
                data = {"serverInfo": {"name": mcp_builtin.SERVER_INFO_NAME}, "protocolVersion": "2025-11-25"}
            else:
                self.assertEqual(request.get_header("Mcp-session-id"), sessions[-1])
                data = {"tools": [{"name": tool}, {"name": sessions[-1]}]} if method == "tools/list" else {}
                if method == "tools/call":
                    data = self.response(tool, {"content": sessions[-1]})
            reply = BytesIO(json.dumps({"id": rpc["id"], "result": data}).encode() if "id" in rpc else b"")
            reply.headers = {"Content-Type": "application/json", "Mcp-Session-Id": sessions[-1]}
            return reply

        def tick(now):
            clock.return_value = now
            with patch.object(stopping, "wait", side_effect=[False, True]):
                webui_mcp.mcp_supervise_loop()

        def inline(*, target, args, daemon):
            return Mock(start=lambda: target(*args))

        opener = Mock()
        opener.open.side_effect = post
        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", stopping),
              patch.object(webui_mcp, "load_mcp_servers", return_value=[cfg]),
              patch.object(webui_mcp, "mcp_update_status") as status,
              patch.object(webui_server, "mcp_update_status"),
              patch.object(webui_mcp.threading, "Thread", side_effect=inline),
              patch.object(webui_mcp.time, "time", return_value=100.0) as clock,
              patch.object(mcp_client, "build_opener", return_value=opener),
              patch.object(mcp_client.subprocess, "Popen") as spawn):
            # WebUI 先启动，服务稍后上线，不需要手动点重连。
            webui_mcp.mcp_start_all()
            self.assertEqual(status.call_args.kwargs["state"], "reconnecting")
            self.assertEqual(sessions, [])
            online = True
            tick(100.5)
            self.assertEqual(status.call_args.kwargs["state"], "connected")
            self.assertEqual(sessions, ["session-1"])
            initial = webui_mcp.ensure_mcp_client(cfg)
            self.assertEqual(initial.session_id, "session-1")
            tools = catalog.ToolCatalog([cfg], {tool}, [], permissions.agent_meta("s", WORKSPACE), {})
            chat = chat_context.ChatContext([], [], {tool: initial}, [], "s")

            # 空闲探测遇到断线，首次重连仍失败。其他会话不应绕开重试计时。
            online = False
            tick(103)
            self.assertEqual(status.call_args.kwargs["state"], "reconnecting")
            self.assertFalse(initial.alive())
            with self.assertRaisesRegex(mcp_client.MCPError, "offline"):
                webui_mcp.ensure_mcp_client(cfg)
            online = True
            tick(103.4)
            self.assertEqual(len(sessions), 1)
            tick(103.5)
            second = webui_mcp.ensure_mcp_client(cfg)
            self.assertEqual(second.session_id, "session-2")
            self.assertEqual(status.call_args.kwargs["tools"][-1]["name"], "session-2")
            tools.refresh()
            self.assertIs(tools.clients[sid], second)
            with patch.object(chat_context, "_default_workspace_dir", return_value=WORKSPACE["path"]):
                message = chat.execute(llm_tools.ToolRequest("chat", tool, {}, 0))
            self.assertEqual(json.loads(message.content)["data"]["content"], "session-2")

            # 运行中的调用断线，重连只刷新工具目录，不重发这次调用。
            online = False
            with self.assertRaisesRegex(mcp_client.MCPError, "offline"):
                second.call_tool(tool)
            online = True
            tick(104)
            third = webui_mcp.ensure_mcp_client(cfg)
            self.assertEqual(third.session_id, "session-3")
            self.assertEqual(status.call_args.kwargs["state"], "connected")
            self.assertEqual(status.call_args.kwargs["attempts"], 0)
            self.assertEqual(status.call_args.kwargs["tools"][-1]["name"], "session-3")
            self.assertEqual(methods.count("tools/call"), 2)

            # 服务恢复后拒绝旧会话 ID，不等下次空闲探测就能重新握手。
            expired.add(third.session_id)
            with self.assertRaisesRegex(mcp_client.MCPError, "404"):
                third.call_tool(tool)
            self.assertFalse(third.alive())
            tick(104.5)
            fourth = webui_mcp.ensure_mcp_client(cfg)
            self.assertEqual(fourth.session_id, "session-4")
            self.assertEqual(status.call_args.kwargs["tools"][-1]["name"], "session-4")
            self.assertEqual(methods.count("tools/call"), 3)

            handler = object.__new__(webui_server.Handler)
            handler._json = Mock()
            handler._mcp_restart({"id": sid})
            self.assertFalse(fourth.alive())
            self.assertEqual(handler._json.call_args.args[0]["tools"][-1]["name"], "session-5")
            webui_mcp.mcp_stop_all()
            self.assertFalse(webui_mcp._mcp_start_reconnect(sid, cfg))
            self.assertEqual(len(sessions), 5)
            spawn.assert_not_called()

    def test_http_shared_handshake_does_not_block_other_servers(self):
        cfg = dict(mcp_builtin.http_config(), enabled=True)
        other = dict(cfg, id="other", url="http://example.invalid/mcp")
        started, resume = Event(), Event()

        def connect(server, timeout):
            if server == cfg:
                started.set()
                if not resume.wait(5):
                    raise TimeoutError("pending handshake")
            return Mock()

        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", Event()),
              patch.object(webui_mcp, "load_mcp_servers", return_value=[cfg, other]),
              patch.object(mcp_client, "client_for", side_effect=connect) as factory,
              ThreadPoolExecutor(max_workers=3) as pool):
            first = pool.submit(webui_mcp.ensure_mcp_client, cfg)
            try:
                self.assertTrue(started.wait(2))
                second = pool.submit(webui_mcp.ensure_mcp_client, cfg)
                available = pool.submit(webui_mcp.ensure_mcp_client, other).result(timeout=2)
                self.assertIs(available, webui_mcp.mcp_entry(other["id"])["client"])
            finally:
                resume.set()
            self.assertIs(first.result(timeout=2), second.result(timeout=2))
            self.assertEqual(factory.call_count, 2)
            webui_mcp.mcp_stop_all()

    def test_http_disable_during_reconnect_discards_late_handshake(self):
        active = dict(mcp_builtin.http_config(), enabled=True)
        sid = active["id"]
        saved = [active]
        late = Mock()

        def connect(server, timeout):
            self.assertEqual(webui_mcp.mcp_status_for(saved)[sid]["state"], "connecting")
            saved[0] = dict(server, enabled=False)
            webui_mcp.mcp_reconcile()
            self.assertEqual(webui_mcp.mcp_status_for(saved)[sid]["state"], "disabled")
            return late

        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", Event()),
              patch.object(webui_mcp, "load_mcp_servers", return_value=saved),
              patch.object(webui_mcp, "load_mcp_status", return_value={}),
              patch.object(webui_mcp, "mcp_update_status") as status,
              patch.object(mcp_client, "client_for", side_effect=connect) as factory):
            webui_mcp.mcp_reconnect_worker(sid, active)
            late.close.assert_called_once()
            late.list_tools.assert_not_called()
            self.assertEqual(status.call_args.kwargs["state"], "disabled")
            self.assertIsNone(webui_mcp.mcp_entry(sid))
            self.assertNotIn(sid, webui_mcp.MCP_RECONNECTING)
            self.assertFalse(webui_mcp._mcp_start_reconnect(sid))
            webui_mcp.mcp_reconnect_worker(sid, active)
            factory.assert_called_once()

    def test_http_shutdown_during_handshake_discards_late_session(self):
        cfg = dict(mcp_builtin.http_config(), enabled=True)
        late = Mock()

        def connect(server, timeout):
            webui_mcp.mcp_stop_all()
            return late

        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", Event()),
              patch.object(webui_mcp, "load_mcp_servers", return_value=[cfg]),
              patch.object(webui_mcp, "mcp_update_status") as status,
              patch.object(mcp_client, "client_for", side_effect=connect)):
            webui_mcp.mcp_reconnect_worker(cfg["id"], cfg)
            late.close.assert_called_once()
            late.list_tools.assert_not_called()
            status.assert_not_called()
            self.assertIsNone(webui_mcp.mcp_entry(cfg["id"]))
            self.assertNotIn(cfg["id"], webui_mcp.MCP_RECONNECTING)

    def test_stale_server_cannot_replace_http_or_relaunch_stdio(self):
        cfg = dict(mcp_builtin.http_config(), enabled=True)
        sid = cfg["id"]
        previous = dict(cfg, url="http://127.0.0.1:9999/mcp")
        old_stdio = {"id": sid, "name": cfg["name"], "transport": "stdio",
                     "command": "old-server", "enabled": True}
        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", Event()),
              patch.object(webui_mcp, "load_mcp_servers", return_value=[cfg]),
              patch.object(mcp_client, "client_for", return_value=Mock()) as connect,
              patch.object(webui_mcp, "mcp_update_status") as update):
            current = webui_mcp.ensure_mcp_client(cfg)
            for old in (previous, old_stdio):
                with self.assertRaisesRegex(mcp_client.MCPError, "配置已更改"):
                    webui_mcp.ensure_mcp_client(old)
            webui_mcp.mcp_mark_unhealthy(sid, "late response", source=Mock())
            self.assertIs(webui_mcp.ensure_mcp_client(cfg), current)
            connect.assert_called_once_with(cfg, timeout=30)
            current.close.assert_not_called()
            update.assert_not_called()
            webui_mcp.mcp_stop_all()

    def test_mcp_preview_keeps_the_live_catalog(self):
        saved = dict(mcp_builtin.http_config(), enabled=True)
        draft = dict(saved, url="http://example.invalid/mcp")
        preview = Mock(server_name="other")
        preview.list_tools.return_value = [{"name": "dlqq_read_file"}]
        handler = object.__new__(webui_server.Handler)
        handler._json = Mock()
        with (patch.object(webui_server, "find_mcp_server", return_value=saved),
              patch.object(webui_server, "mcp_update_status") as update,
              patch.object(webui_mcp, "save_mcp_status") as save,
              patch.object(mcp_client, "client_for", return_value=preview)):
            handler._mcp_test({"server": draft})
        reply, = handler._json.call_args.args
        self.assertFalse(reply["persistent"])
        self.assertNotIn("dlqq_tool", reply["tools"][0])
        update.assert_not_called()
        save.assert_not_called()
        preview.close.assert_called_once()

    def test_mcp_reconnect_respects_shutdown_and_config_changes(self):
        cfg = dict(mcp_builtin.http_config(), enabled=True)
        sid = cfg["id"]
        stopping = Event()
        with (patch.dict(webui_mcp.MCP_CLIENTS, clear=True),
              patch.object(webui_mcp, "MCP_MONITOR_STOP", stopping),
              patch.object(webui_mcp, "find_mcp_server", return_value=cfg) as saved,
              patch.object(webui_mcp, "mcp_update_status"),
              patch.object(webui_mcp.time, "time", return_value=100.0),
              patch.object(mcp_client, "client_for", side_effect=OSError("offline")) as start):
            for retry in [0.5, 1, 2, 4, 8, 16, 30, 30]:
                webui_mcp.mcp_reconnect_worker(sid, cfg)
                self.assertEqual(webui_mcp.mcp_entry(sid)["next_retry"], 100 + retry)
            start.reset_mock()
            saved.return_value = dict(cfg, url="http://example.invalid/mcp")
            webui_mcp.mcp_reconnect_worker(sid, cfg)
            saved.return_value = cfg
            webui_mcp.mcp_stop_all()
            webui_mcp.mcp_reconnect_worker(sid, cfg)
            self.assertFalse(webui_mcp._mcp_start_reconnect(sid, cfg))
            self.assertIsNone(webui_mcp.mcp_entry(sid))
            self.assertNotIn(sid, webui_mcp.MCP_RECONNECTING)
            start.assert_not_called()

    def test_native_agent_and_qq_share_the_same_result(self):
        raw = "dlqq_replace_lines_in_file"
        server = {"name": "custom-alias", "id": "custom"}
        client = Mock(server_name="dlqq-mcp-server")
        client.list_tools.return_value = [{"name": raw, "inputSchema": {"type": "object"}}]
        failed = self.response(raw, {"applied": False, "actual": "\t-原文\n"}, code="FAILURE")
        done = self.response(raw, {"applied": True, "changes": [{"type": "added", "text": "+追加", "new_line": 1}]})
        client.call_tool.side_effect = [failed, done]
        meta = permissions.agent_meta("session", WORKSPACE)
        events = []
        service = agent_service.AgentService(lambda event, data: events.append((event, data)))
        turn = service.qq_turn = qq.QQTurn(WORKSPACE["id"], "session")
        with (patch.object(catalog, "ensure_mcp_client", return_value=client),
              patch.object(catalog, "mcp_entry", return_value=None), patch.object(catalog, "save_agent_started_calls"),
              patch.object(qq, "save_qq_turn") as save, patch.object(qq.HUB, "push") as push):
            c = service.catalog = catalog.ToolCatalog([server], {raw}, [], meta, {})
            name, = c.routes
            self.assertEqual(name, mcp_client.public_tool_name(server["name"], raw))
            self.assertNotIn("tool_label", json.dumps(c.tools))
            executor = catalog.ToolExecutor(c, sid="session", workspace=WORKSPACE, vision=False,
                                            qq_key="", cancel=Event())
            graph = OfflineTurn("MCP", [{"tool_calls": [function(name, "a")]},
                                        {"tool_calls": [function(name, "b")]}, {"content": "done"}], service.progress)
            graph.build_request = lambda step: ([{"role": "user", "content": "test"}, *graph.rows], c.tools, {})
            graph.execute = executor.execute
            self.assertEqual(run_turn(graph).text, "done")
            expected = [failed["structuredContent"], done["structuredContent"]]
            self.assertEqual([json.loads(r["content"]) for r in graph.rows if r["role"] == "tool"], expected)
            updates = [c.args[1]["tool"] for c in push.call_args_list if "tool" in c.args[1]]
            self.assertEqual([s["dlqq_result"] for s in updates if "dlqq_result" in s], expected)
            steps = [s for s in save.call_args.args[1]["steps"] if s["type"] == "tool"]
        events = [(e, data) for e, data in events if e.startswith("tool")]
        self.assertEqual([s["status"] for s in steps], ["失败", "完成"])
        self.assertNotEqual(steps[0]["tool_id"], steps[1]["tool_id"])
        self.assertEqual([s["dlqq_result"] for s in steps], expected)
        self.assertEqual(len(events), 6)
        for event, data in events:
            self.assertEqual(data["tool_label"], "替换行")
            if event == "tool_result":
                self.assertEqual(data["text"], "")

    def test_mcp_visualization_requires_origin_and_native_result(self):
        name = "dlqq_read_file"
        real = Mock(server_name="dlqq-mcp-server")
        other = Mock(server_name="third-party")
        native = self.response(name, {"content": "  abc\r\n"})
        encoded = json.dumps(native["structuredContent"])
        for text in (encoded, "  \n  \t1: hello\r\n", "", "+add\n-old\n", "<b>text</b>"):
            real.call_tool.return_value = {"content": [{"type": "text", "text": text}]}
            result = llm_tools.mcp_result(real, name, {}, {})
            self.assertIsNone(result.structured)
            self.assertEqual(result.text, text)
        other.call_tool.return_value = native
        self.assertIsNone(llm_tools.mcp_result(other, name, {}, {}).structured)
        self.assertNotIn("tool_label", webui_mcp._mcp_public_tools(
            {"name": "dlqq-mcp"}, [{"name": name}], other)[0])
        for result in (dict(native, isError=True), dict(native, isError=0), self.response(name, []),
                       dict(native, structuredContent=dict(native["structuredContent"], code="FAILURE")),
                       self.response("dlqq_delete_file", {}), dict(native, structuredContent=encoded)):
            real.call_tool.return_value = result
            self.assertIsNone(llm_tools.mcp_result(real, name, {}, {}).structured)
        self.assertEqual(len(dlqq_results.TOOL_LABELS), 145)
        for raw, title in dlqq_results.TOOL_LABELS.items():
            self.assertRegex(title, r"[\u4e00-\u9fff]")
            self.assertEqual(dlqq_results.describe(real, raw)["tool_label"], title)

    def test_permission_envelope_and_denial(self):
        client = Mock(server_name="dlqq-mcp-server")
        meta = permissions.agent_meta("s1", WORKSPACE)
        modes = {"resource_mode": "chat", "operation_mode": "readonly"}
        client.call_tool.return_value = self.response(permissions.GET_TOOL, modes)
        self.assertEqual(permissions._read(client, meta), modes)
        with patch.object(permissions, "_client", return_value=client):
            self.assertIn("chat", permissions.local_denial(meta))
        client.call_tool.return_value = self.response(permissions.SET_TOOL, modes, code="DENIED")
        with self.assertRaisesRegex(mcp_client.MCPError, "无法完成"):
            permissions._call(client, permissions.SET_TOOL, {"resource_mode": "full"}, meta)
        client.call_tool.return_value = self.response(permissions.GET_TOOL, dict(modes, workspace="other"))
        with self.assertRaisesRegex(mcp_client.MCPError, "工作区"):
            permissions._read(client, meta)
        client.call_tool.return_value = dict(self.response(permissions.GET_TOOL, modes), isError=True)
        with self.assertRaises(mcp_client.MCPError):
            permissions._read(client, meta)
        client.call_tool.return_value = {"content": [{"type": "text", "text":
            "资源权限 (resource_mode): chat\n操作权限 (operation_mode): readonly"}]}
        self.assertEqual(permissions._read(client, meta), modes)

    def test_search_budget_preserves_complete_json(self):
        name = "dlqq_deepseek_web_search"
        rows = [{"title": "标题", "url": "https://example.invalid", "summary": "关键词", "content": "原文" * 10000}]
        source = self.response(name, {"query": "搜索", "untrusted": True, "results": rows})["structuredContent"]
        excerpt = json.loads(dlqq_results.web_excerpt(source, 12000))
        self.assertEqual(excerpt["data"]["results"][0]["summary"], "关键词")
        self.assertTrue(excerpt["data"]["truncated"])
        self.assertIn("content", rows[0])
        self.assertTrue(excerpt["data"]["results"][0]["content"].startswith("原文"))
        self.assertEqual(len(rows[0]["content"]), 20000)
        rows.append({"title": "另一条", "content": '字符\n"\\' * 3000})
        excerpt = dlqq_results.web_excerpt(source, 12000)
        self.assertLessEqual(len(excerpt), 12000)
        first, second = json.loads(excerpt)["data"]["results"]
        self.assertEqual(len(first["content"]), len(second["content"]))
        self.assertTrue(second["content"].startswith('字符\n"\\'))
        rows[0]["summary"] = "内容过长" * 5000
        excerpt = dlqq_results.web_excerpt(source, 12000)
        self.assertLessEqual(len(excerpt), 12000)
        self.assertTrue(json.loads(excerpt)["data"]["results"][0]["summary"].startswith("内容过长"))
        source["data"]["results"] = {"unexpected": "x" * 50000}
        self.assertTrue(json.loads(dlqq_results.web_excerpt(source, 12000))["data"]["truncated"])

    def test_json_pruning_survives_history_without_leaking_metadata(self):
        name = "dlqq_read_file"
        original = {"file_path": "a.txt", "start_line": 1, "content": '开头\n' + '"\\中文' * 5000 + '\n结尾'}
        native = self.response(name, original)
        client = Mock(server_name=mcp_builtin.SERVER_INFO_NAME)
        client.call_tool.return_value = native
        call = llm_tools.ToolRequest("uid", "mcp__alias__dlqq_read_file", {}, 0)
        result = llm_tools.mcp_result(client, name, {}, {}).message(call)
        row = llm_tools.model_tool_row(result)
        saved, = sessions._strip_ui_messages([row])
        self.assertEqual(saved, row)
        self.assertNotIn("dlqq_result", saved)
        smaller, = compression._prune_surface_tool_results([saved])
        self.assertLessEqual(len(smaller["content"]), 5120)
        reduced = json.loads(smaller["content"])["data"]
        self.assertTrue(reduced["truncated"])
        self.assertEqual(reduced["file_path"], "a.txt")
        self.assertTrue(reduced["content"].startswith("开头"))
        self.assertTrue(reduced["content"].endswith("结尾"))
        self.assertEqual(json.loads(row["content"])["data"], original)
        wire = wire_messages(as_messages([smaller]))
        self.assertEqual(wire, [{"role": "tool", "tool_call_id": "uid", "content": smaller["content"]}])
        self.assertEqual(agent.context_tokens([smaller]), agent.context_tokens(wire))
        window = agent.ContextWindow(None, MODEL, cli_info=INFO)
        self.assertEqual(window.measure([smaller]), window.measure(wire))
        self.assertIn("_dlqq_tool", smaller)
        unmarked = dict(row)
        del unmarked["_dlqq_tool"]
        plain, = compression._prune_surface_tool_results([unmarked])
        self.assertEqual(plain["content"], row["content"][:4096] +
                         "\n\n[... tool result middle pruned ...]\n\n" + row["content"][-1024:])
        self.assertIsNone(dlqq_results.history_excerpt(name, "broken", 4096, 1024))
        self.assertIsNone(dlqq_results.history_excerpt("dlqq_other", row["content"], 4096, 1024))

    def test_json_pruning_preserves_whole_rows_and_permission_errors(self):
        name = "dlqq_list_dir_tree"
        entries = [{"type": "file", "name": f"{i}.txt", "size": i} for i in range(500)]
        obj = self.response(name, {"entries": entries, "dir_count": 0, "file_count": len(entries)},
                            code="DENIED")["structuredContent"]
        text = dlqq_results.history_excerpt(name, dlqq_results.compact(obj), 4096, 1024)
        self.assertLessEqual(len(text), 5120)
        compacted = json.loads(text)
        self.assertFalse(compacted["success"])
        self.assertEqual(compacted["code"], "DENIED")
        self.assertEqual(compacted["message"], obj["message"])
        data = compacted["data"]
        self.assertTrue(data["truncated"])
        self.assertTrue(0 < len(data["entries"]) < len(entries))
        self.assertEqual(data["entries"], entries[:len(data["entries"])])
        self.assertEqual(data["file_count"], len(entries))


class ScratchChecks(unittest.TestCase):
    def test_config_and_scratch_boundary(self):
        cfg = train.CONFIG.copy()
        with patch.object(common, "load_properties", return_value={"model": "demo", "resume": "true"}), \
                patch("builtins.print"):
            self.assertFalse(train.load_settings(["--config", "demo.properties", "--check-config"])[0]["resume"])
            self.assertTrue(train.load_settings(["--config", "demo.properties", "resume=true"])[0]["resume"])
        for change in ({"out_path": "model/finetune"}, {"out_path": "model/finetune/other"},
                       {"block_size": 8}, {"batch_size": 0}, {"n_head": 3}, {"max_vocab": 65537},
                       {"qa_ramp_start": 1.0}, {"qa_focus_ratio": 0.0}, {"qa_ratio_end": 1.1},
                       {"val_frac": 0}, {"eval_iters": 0}, {"chat_repeat_penalty": 0.5}, {"lr": float("nan")}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                train.validate_settings({**cfg, **change})

    def test_resume_requires_complete_matching_scratch_run(self):
        out = ROOT / "model" / "fixture"
        folder = out / "checkpoint-20"
        with patch.object(checkpoint, "_json", return_value={"config": {}}), self.assertRaisesRegex(ValueError, "从零"):
            checkpoint.resume_candidate(out)
        with patch.object(checkpoint, "_json", return_value={"origin": "dlqq-scratch-v2"}), \
                self.assertRaisesRegex(ValueError, "旧断点"):
            checkpoint.resume_candidate(out)
        meta = {"origin": checkpoint.ORIGIN, "run_id": "a" * 32, "global_step": 20, "data_tag": "data",
                "best_metric": 2.0, "config": train.CONFIG}
        state = {**meta, "kind": "best", "positions": {"qa": 20 * train.CONFIG["batch_size"]}, "weights_sha256": "digest"}
        data = Mock(tag="data", chars=["甲", "乙"])
        with (patch.object(checkpoint, "_json", side_effect=lambda p: data.chars if p.name == "chars.json" else meta),
              patch.object(checkpoint, "safe_child", return_value=True),
              patch.object(checkpoint, "checkpoints", return_value=[(20, folder, state)]),
              patch.object(Path, "is_file", autospec=True, side_effect=lambda p: p.name != "scheduler.pt") as exists,
              patch.object(checkpoint, "weight_digest", return_value="digest") as digest):
            with self.assertRaisesRegex(ValueError, "不完整"):
                checkpoint.resume_candidate(out)
            exists.side_effect = lambda p: True
            path, record = checkpoint.resume_candidate(out)
            for change in ({"origin": "other"}, {"data_tag": "changed"}, {"run_id": "other"},
                           {"global_step": 1}, {"weights_sha256": "wrong"},
                           {"positions": {"qa": 32}}, {"positions": {"qa": 639, "focus": 1}}):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    checkpoint.validate_resume(path, {**record, **change}, data, train.CONFIG)
            for change in ({"block_size": 512}, {"out_path": "model/another"}):
                with self.assertRaisesRegex(ValueError, "不匹配"):
                    checkpoint.validate_resume(path, record, data, {**train.CONFIG, **change})
            data.restore.assert_not_called()
            checkpoint.validate_resume(path, record, data, train.CONFIG)
            data.restore.assert_called_once_with(state["positions"])
            digest.assert_called_with(path)

    def test_dialog_and_split(self):
        q, a, parse = dialog.question, dialog.answer, records.parse_row
        self.assertEqual(parse({"instruction": "甲", "input": "乙", "output": "丙"}),
                         [(q("甲\n乙"), a("丙"))])
        self.assertEqual(parse({"Q": "甲", "A": "乙\n丙"}), [(q("甲"), a("乙\n丙"))])
        self.assertEqual(parse({"text": "甲" + dialog.FINAL}), [("", "甲\n")])
        self.assertFalse(parse({"input": "甲", "target": "", "reasoning_content": "缺少回答"}))
        self.assertEqual(records.split_key(dialog.system_prompt("简短") + q(" A B "), "a"),
                         records.split_key(q("ab"), "different"))
        prompt = dialog.system_prompt("简短") + q("甲")
        history = [{"role": "system", "content": "简短"}, {"role": "user", "content": "甲"},
                   {"role": "assistant", "reasoning_content": "说明", "content": "乙"},
                   {"role": "user", "content": "丙"}]
        prefix = prompt + a("乙") + q("丙")
        self.assertEqual(parse({"messages": history + [{"role": "assistant", "content": "丁"}]}),
                         [(prompt, a("乙", "说明")), (prefix, a("丁"))])
        self.assertEqual(parse({"system": "简短", "x": "甲", "y": "乙", "reasoning_content": "说明"}, "x", "y"),
                         [(prompt, a("乙", "说明"))])
        self.assertEqual(dialog.display_prompt(prompt + a("乙", "说明")),
                         "<|system|>简短<|end|><|user|>甲<|end|><|assistant|><|reasoning|>说明<|final|>乙<|end|>")
        self.assertEqual(dialog.display_prompt(q("甲") + a("乙")), "<|user|>甲<|end|><|assistant|><|final|>乙<|end|>")
        self.assertEqual(len(q("甲") + a("乙")), 7)
        history[-1]["content"] = [{"type": "text", "text": "丙😀" + dialog.TURN_END}]
        vocab = set(prefix).union(dialog.SPECIAL.values())
        self.assertEqual(dialog.build_prompt(history, vocab, len(prefix), True), (prefix, 3))
        self.assertEqual(dialog.build_prompt(history, vocab, len(prefix) - 1, True),
                         (dialog.system_prompt("简短") + q("丙"), 1))
        self.assertEqual(dialog.build_prompt(history, vocab, 4, True), (q("丙"), 1))
        self.assertEqual(dialog.build_prompt(history, vocab, 16, False), ("丙", 1))
        self.assertEqual(dialog.build_prompt(history, set(q("甲")), 16, True), ("", 0))

    def test_model_template_and_plain_continuation(self):
        text = list(dict.fromkeys("用户：甲\n助手："))
        plain_meta = {"config": {"chat_mode": True}, "chat_template": dialog.format_metadata(text)}
        cfg = dialog.model_config(plain_meta, text)
        settings = dialog.sampling_settings(cfg, {"chat_mode": "true"})
        self.assertFalse(settings["chat_mode"])
        self.assertEqual(dialog.build_prompt([{"role": "user", "content": "甲"}], set(text), 32,
                                             settings["chat_mode"]), ("甲", 1))
        chars = text + list(dialog.SPECIAL.values())
        meta = {"chat_template": dialog.format_metadata(chars)}
        self.assertEqual(dialog.model_config(meta, chars)["dialog_format"], dialog.CHAT_FORMAT)
        with self.assertRaisesRegex(ValueError, "chars.json"):
            dialog.model_config(meta, list(reversed(chars)))
        self.assertEqual(dialog.model_config({"config": {"chat_mode": True}}, text), {"chat_mode": True})

    def test_decoding_never_mixes_annotation_and_content(self):
        raw = "".join(dialog.SPECIAL.values())
        body = "示例\n用户：你好\n助手：<|end|>"
        self.assertEqual(records.parse_row({"q": "甲" + raw, "a": body + raw, "think": raw}),
                         [(dialog.question("甲"), dialog.answer(body))])
        out = list(dialog.response_parts(dialog.answer(body, "乙") + "多余"))
        self.assertEqual(out, [("reasoning_content", "乙")] + [("content", c) for c in body])
        self.assertEqual(list(dialog.response_parts(dialog.REASONING + "乙")), [("reasoning_content", "乙")])
        self.assertEqual(list(dialog.response_parts(dialog.FINAL + "答" + dialog.USER + "下一轮")),
                         [("content", "答")])
        old = "用户：甲\n助手："
        self.assertEqual(dialog.build_prompt([{"role": "user", "content": "甲"}],
                                             set(old + dialog.TURN_END), 32, True), (old, 1))
        self.assertEqual("".join(dialog._legacy_response("助手说明\n用户：多余")), "助手说明")
        self.assertEqual("".join(dialog._legacy_response("正文\n用户")), "正文\n用户")

    def test_local_worker_and_bridge_share_prompt_and_decoder(self):
        chars = list("甲乙丙用户说明\n思考") + list(dialog.SPECIAL.values())
        history = [{"role": "user", "content": "甲"}, {"role": "assistant", "content": "乙"}]
        prompt = dialog.question("甲") + dialog.answer("乙") + dialog.question("丙")
        props = {"chat_repeat_penalty": "1.05", "chat_top_k": "10"}
        output = dialog.answer("用户\n说明", "思考")
        tokens = [chars.index(c) for c in output + "甲"]
        torch, model = Mock(), Mock()
        torch.tensor.side_effect = lambda ids, **kw: ids
        model.block_size = 128
        model.sample.side_effect = lambda *args: iter(tokens)
        with patch.dict(sys.modules, {"local_model.model": Mock(), "torch": torch}):
            from chat import chat
            from bridge import http_server
            session = object.__new__(chat.ChatSession)
            session.model, session.chars, session.device, session.config_name = model, chars, "cpu", "fixture"
            session.stoi = {c: i for i, c in enumerate(chars)}
            session.params = {"temperature": .6, "max_new": 100, **dialog.sampling_settings({}, props)}
            reasons = []
            self.assertEqual(session.reply("丙😀", history=history, on_reasoning=reasons.append), "用户\n说明")
            self.assertEqual("".join(reasons), "思考")
            preview = llm_models.CharacterChatModel(model="preview", sample=session._sample_text)
            msg = llm_models.complete(preview, [{"role": "user", "content": prompt}], **session.params)
            self.assertEqual((msg.text, msg.additional_kwargs["reasoning_content"]), ("用户\n说明", "思考"))
            with (patch.object(http_server, "load_model", return_value=(model, chars, {"block_size": 128}, "cpu")),
                  patch.object(http_server, "read_model_props", return_value=props)):
                bridge = http_server.Engine("fixture")
            prefix, turns = bridge.build_prompt(history + [{"role": "user", "content": "丙😀"}])
            self.assertEqual((prefix, turns), (prompt, 3))
            reasons, usage = [], {}
            self.assertEqual(bridge.generate(prefix, 100, .6, 10, on_reasoning=reasons.append, usage=usage), "用户\n说明")
            self.assertEqual("".join(reasons), "思考")
            self.assertEqual(usage, {"completion_tokens": len(output), "finish_reason": "stop"})
            handler = object.__new__(http_server.Handler)
            handler._send = Mock()
            handler.send_response = handler.send_header = handler.end_headers = Mock()
            handler.wfile = BytesIO()
            args = Mock(no_stop_on_user=False, debug=False, max_chars_cap=100)
            req = {"model": "fixture", "temperature": .6, "top_k": 10, "max_tokens": 100,
                   "messages": history + [{"role": "user", "content": "丙"}]}
            with (patch.object(http_server, "POOL") as pool, patch.object(http_server, "ARGS", args),
                  patch.object(http_server, "emit_event") as events, patch("builtins.print")):
                pool.resolve.return_value = "fixture"
                pool.get.return_value = bridge
                handler.handle_chat(req)
                payload = handler._send.call_args.args[1]
                self.assertEqual(payload["choices"][0]["message"],
                                 {"role": "assistant", "reasoning_content": "思考", "content": "用户\n说明"})
                self.assertEqual(payload["usage"]["total_tokens"], len(prompt) + len(output))
                handler.handle_chat({**req, "stream": True})
                deltas = [json.loads(line[6:])["choices"][0]["delta"]
                          for line in handler.wfile.getvalue().decode().splitlines() if line.startswith("data: {")]
                self.assertEqual("".join(d.get("reasoning_content", "") for d in deltas), "思考")
                self.assertEqual("".join(d.get("content", "") for d in deltas), "用户\n说明")
                self.assertEqual(events.call_args.kwargs["reasoning"], "思考")
            for call in model.sample.call_args_list:
                self.assertEqual(call.args, ([[chars.index(c) for c in prompt]], 100, .6, 10, 1.05))
            session.reply("丙")
            self.assertEqual(model.sample.call_args.args[0], [[chars.index(c) for c in dialog.question("丙")]])
            model.sample.side_effect = lambda *args: iter(tokens[:3])
            self.assertEqual(bridge.generate(prefix, 3, usage=usage), "")
            self.assertEqual(usage, {"completion_tokens": 3, "finish_reason": "length"})

    def test_web_training_action_and_local_worker_use_output_path(self):
        handler = object.__new__(webui_server.Handler)
        handler._err = lambda code, message: code
        handler._json = Mock()
        child = Mock()
        child.alive.return_value = True
        output = os.path.normcase(str(ROOT / "model" / "sample"))
        body = {"config": "other-name.properties"}
        props = {"model": "sample", "resume": "true"}
        info = {"version": "3.14", "torch": True, "transformers": True, "numpy": True}
        with (patch.dict(webui_server.STATE, {"train": None}),
              patch.dict(webui_server.CHAT_WORKER, {"key": (output, "old", ())}),
              patch.object(ft_web, "running", return_value=False),
              patch.object(common, "config_model", return_value=(output, props)),
              patch.object(common, "load_properties", return_value=props),
              patch.object(common, "resolve_python", return_value=("fake", "")),
              patch.object(os.path, "isfile", return_value=True),
              patch.object(os.path, "islink", return_value=False),
              patch.object(webui_server, "verified_info", return_value={"info": info}),
              patch.object(webui_server, "_stop_worker") as release,
              patch.object(webui_server, "spawn", return_value=child) as spawn):
            self.assertEqual(handler._train_start({**body, "resume": "false"}), 400)
            spawn.assert_not_called()
            stale = {"model": "other", "data_path": "res/other"}
            self.assertEqual(handler._train_start({**body, "updates": stale}), 409)
            spawn.assert_not_called()
            handler._train_start(body)
            release.assert_called_once()
            self.assertEqual(spawn.call_args.args[0][1], train.__file__)
            self.assertEqual(spawn.call_args.args[0][-1], "resume=false")
            self.assertEqual(handler._chat({"config": "alias", "text": "问题"}), 409)
            self.assertEqual(webui_server._title_via_local("alias", "问题"), "")
            self.assertFalse(webui_server._training_output(ROOT / "model" / "different"))
            self.assertEqual(handler._train_start(body), 409)
            spawn.assert_called_once()
            child.alive.return_value = False
            handler._train_start({**body, "resume": True})
            self.assertEqual(spawn.call_args.args[0][-1], "resume=true")

    def test_chat_history_passes_text_only(self):
        handler = object.__new__(webui_server.Handler)
        handler._sse, handler._sse_start = Mock(), Mock()
        handler._err = lambda *args: self.fail(str(args))
        child, inbox = Mock(), Mock()
        events = iter(["meta", "reasoning", "token", "done"])
        inbox.get.side_effect = lambda **kw: {"id": child.send.call_args.args[0]["id"], "event": next(events)}
        with (patch.dict(webui_server.STATE, {"train": None}),
              patch.object(common, "config_model", return_value=("model/demo", {})),
              patch.object(common, "resolve_python", return_value=("fake", "")),
              patch.object(webui_server, "verified_info", return_value={"info": {"torch": True, "transformers": True}}),
              patch.object(webui_server, "ensure_worker", return_value={"child": child, "queue": inbox})):
            handler._chat({"config": "demo", "text": "丙", "history": [
                {"role": "system", "content": "忽略"}, {"role": "user", "content": "甲", "files": ["ignore"]},
                {"role": "assistant", "content": "乙", "steps": [{}]}]})
        self.assertEqual(child.send.call_args.args[0]["history"], [
            {"role": "user", "content": "甲"}, {"role": "assistant", "content": "乙"}])
        self.assertEqual([c.args[0] for c in handler._sse.call_args_list], ["meta", "reasoning", "token", "done"])


class TrainingPageChecks(unittest.TestCase):
    def setUp(self):
        self.values = {**training_web.defaults(), "model": "sample", "data_path": "res/mock"}
        self.handler = object.__new__(webui_server.Handler)
        self.handler._json = Mock()
        self.handler._err = lambda code, message: code
        self.handler._body = Mock(return_value={"updates": self.values})

    def test_form_covers_engine_and_cannot_import_a_base(self):
        html = (ROOT / "web/index.html").read_text(encoding="utf-8")
        form = html.split('<form id="trainForm"', 1)[1].split('</form>', 1)[0]
        names = re.findall(r'\bname="(\w+)"', form)
        self.assertCountEqual(names, list(self.values))
        self.assertEqual(set(names), (train.CONFIG.keys() - {"out_path", "resume"}) | {"model"})
        typed = training_web.settings({k: str(v) for k, v in self.values.items()}, form=True)
        self.assertEqual(typed, {**train.CONFIG, "data_path": "res/mock", "out_path": os.path.join("model", "sample")})
        self.assertFalse(training_web.settings({**self.values, "resume": "true"})["resume"])
        for bad in ({"resume": "true"}, {"base_model": "model/other"}, {"model": "finetune"},
                    {"out_path": "model/other"}, {"model": "../other"}, {"data_path": ""},
                    {"n_embd": "127"}, {"batch_size": "1.5"}, {"lr": "inf"}, {"grad_checkpoint": "maybe"},
                    {"q_field": "prompt"}, {"val_frac": "1"}, {"prompt": "a\nb"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                training_web.settings({**self.values, **bad}, form=True)

    def test_picker_only_selects_a_corpus_folder_and_allows_cancel(self):
        self.handler._body.return_value = {"purpose": "gguf"}
        with patch.object(webui_server, "pick_workspace_folder", return_value=None) as picker:
            self.handler._dispatch_post("/api/train/pick", {})
            picker.assert_called_once_with(purpose="corpus")
            self.handler._json.assert_called_once_with({"ok": True, "path": ""})

    def test_preflight_checks_lists_and_checkpoint_metadata_only(self):
        with patch.object(os, "walk", return_value=[("res", [], ["z.TXT", "a.ndjson", ".hide.jsonl", "other.jpg"])]):
            self.assertEqual(records.list_corpus_files("res"),
                             [os.path.join("res", "a.ndjson"), os.path.join("res", "z.TXT")])
        info = {"version": "3.14", "torch": True, "transformers": True, "numpy": True}
        cfg = training_web.settings(self.values, form=True)
        meta = {"origin": checkpoint.ORIGIN, "run_id": "a" * 32, "global_step": 10, "data_tag": "data",
                "best_metric": 1.0, "config": cfg}
        state = {**meta, "exported_best": 1.0, "positions": {"qa": cfg["batch_size"] * 10}}
        with (patch.object(training_web, "list_corpus_files", return_value=["sample.txt"]) as files,
              patch.object(os.path, "isdir", return_value=True), patch.object(os.path, "getsize", return_value=17),
              patch.object(Path, "exists", return_value=False), patch.object(checkpoint, "check_output"),
              patch.object(training_web.cache_layout, "safe_child", return_value=True),
              patch.object(common, "resolve_python", return_value=("fake", "")),
              patch.object(webui_server, "verified_info", return_value={"info": info}),
              patch.object(checkpoint, "resume_candidate", side_effect=ValueError("没有断点")) as candidate,
              patch.object(checkpoint, "_json", return_value=meta) as metadata,
              patch.object(checkpoint, "weight_digest") as digest, patch.object(webui_server, "spawn") as spawn):
            self.handler._dispatch_post("/api/train/check", {})
            plan = self.handler._json.call_args.args[0]
            self.assertEqual((plan["files"], plan["bytes"], plan["resume_step"]), (1, 17, None))
            self.assertEqual(plan["resume_error"], "没有断点")
            self.assertNotIn("environment_error", plan)
            with patch.dict(info, torch=False):
                self.handler._dispatch_post("/api/train/check", {})
                self.assertIn("torch", self.handler._json.call_args.args[0]["environment_error"])
            candidate.side_effect = None
            candidate.return_value = (Path("checkpoint-10"), state)
            self.assertEqual(training_web.check(self.values)["resume_step"], 10)
            metadata.assert_called_once_with(Path("checkpoint-10/meta.json"))
            self.assertIn("max_iters", training_web.check({**self.values, "max_iters": "10"})["resume_error"])
            self.assertIn("n_layer", training_web.check({**self.values, "n_layer": "3"})["resume_error"])
            files.return_value = []
            with self.assertRaisesRegex(ValueError, "语料"):
                training_web.check(self.values)
            digest.assert_not_called()
            spawn.assert_not_called()

    def test_create_does_not_overwrite_and_stale_save_is_rejected(self):
        name = "mock.properties"
        body = {"kind": "train", "name": name, "updates": self.values}
        with (patch.object(os, "makedirs"), patch.object(os.path, "islink", return_value=False),
              patch.object(os.path, "isfile", return_value=True), patch("builtins.open", mock_open()) as opened,
              patch.object(common, "load_properties", return_value={"model": "changed"}),
              patch.object(common, "save_properties") as save):
            self.handler._config_save({**body, "create": True})
            opened.assert_called_once_with(common.config_path(ROOT, name), "x", encoding="utf-8")
            self.assertIn("model=sample\n", [c.args[0] for c in opened().write.call_args_list])
            opened.side_effect = FileExistsError
            self.assertEqual(self.handler._config_save({**body, "create": True}), 409)
            self.assertEqual(self.handler._config_save({**body, "expected": {"model": "old"}}), 409)
            save.assert_not_called()

    def test_training_log_and_stop_keep_the_run_identity(self):
        name = "train/mock.log"
        child = Mock()
        child.proc.poll.return_value = None
        child.alive.return_value = True
        push = Mock()
        emit = webui_runtime.raw_publisher(push, "train-raw", name)
        emit("语料\r")
        emit("ok\n")
        push.assert_called_with("train-raw", {"log": name, "start": 7, "offset": 10, "data": "ok\n"})
        with (patch.dict(training_web.STATE, train=child, train_log=name, train_stopped=False, train_max_iters=42),
              patch("builtins.open", return_value=BytesIO("语料\rok\n".encode("utf-8")))):
            self.assertEqual(webui_runtime.train_log(name), {
                "log": name, "raw": "语料\rok\n", "lines": ["语料", "ok"], "offset": 10})
            self.assertTrue(training_web.status()["running"])
            with self.assertRaises(RuntimeError):
                training_web.stop()
            child.alive.side_effect = [True, False]
            child.proc.poll.return_value = 1
            stopped = training_web.stop()
            self.assertTrue(stopped["stopped"])
            self.assertEqual((stopped["running"], stopped["log"], stopped["max_iters"]), (False, name, 42))


@unittest.skipUnless(find_spec("numpy"), "NumPy is installed with the optional training environment")
class ScratchDataChecks(unittest.TestCase):
    @staticmethod
    def fixture(reasoning=""):
        import numpy as np
        from training import training_data as data
        cfg = {**train.CONFIG, "batch_size": 3, "block_size": 32, "eval_iters": 4, "max_iters": 101}
        def stream(item, stats):
            for i in range(120):
                yield "focus" if i % 2 else "other", records.parse_row(
                    {"input": f"问题{i}", "target": "答案\n" + "甲" * (i % 40),
                     "reasoning_content": reasoning})
                yield "", records.parse_row({"text": f"正文{i}" * 5})

        cutoffs = dict.fromkeys(("qa", "text"), records.SCALE // 4)
        buffer = BytesIO()
        with patch.object(records, "_records", stream), patch("builtins.print"):
            counts = data._char_counts([{}], ["focus"], cutoffs)
            chars = data.build_vocab(counts, 64)
            meta = data._write_cache(buffer, [{}], chars, ["focus"], cutoffs)
            raw = buffer.getvalue()
            def mapped(path, dtype, mode, shape, offset=0):
                assert mode == "r"
                return np.ndarray(shape, dtype, buffer=raw, offset=offset)
            with patch.object(data, "prepare_data", return_value=(meta, "memory", "fixture")), \
                    patch.object(data.np, "memmap", side_effect=mapped):
                source = data.TrainingData(cfg)
        return source, meta, raw

    def test_shift_masks_and_long_answer_coverage(self):
        import numpy as np
        from training.training_data import IGNORE, WindowPool
        for block in (16, 17, 32):
            for prompt in (8, block, block * 2):
                for length in (2, block // 2, block, block * 3 + 1):
                    row = np.array([[1, prompt, length]], dtype="<u8")
                    tokens = np.arange(prompt + length + 2, dtype="<u2")
                    pool = WindowPool(tokens, row, block, 1, "qa")
                    x, y = pool.batch(range(pool.size))
                    self.assertLessEqual(x.shape[1], block)
                    valid = y != IGNORE
                    self.assertEqual(y[valid].tolist(), list(range(1 + prompt, 1 + prompt + length)))
                    self.assertTrue(np.all(x[valid] + 1 == y[valid]))
                    self.assertFalse(np.any(x == tokens[-1]))
                    self.assertEqual(pool.window(0)[0][0], 1)
        pool = WindowPool(np.arange(31), np.array([[0, 0, 31]]), 16, 1, "text")
        _, y = pool.batch(range(pool.size))
        self.assertEqual(y[y != IGNORE].tolist(), list(range(1, 31)))
        self.assertEqual(y[-1, -1], IGNORE)

    def test_length_bucketing_preserves_epoch_and_resume(self):
        import numpy as np
        from training.training_data import WindowPool
        rng = np.random.default_rng(6)
        batch, block = 8, 129
        spans = np.zeros((409, 3), dtype="<u8")
        spans[:, 1] = rng.integers(8, 45, size=len(spans))
        spans[:, 2] = rng.integers(2, 85, size=len(spans))
        spans[0, 2] = block * 4
        tokens = np.arange(1000)
        def make(n):
            return WindowPool(tokens, spans, block, 42, "qa", n)
        pool = make(batch)
        size = pool.size
        self.assertTrue(size % batch)
        widths = np.array([len(pool.window(i)[0]) - 1 for i in range(size)])
        self.assertTrue(np.array_equal(pool.widths, widths))
        numbers = list(pool.draw(3 * size))
        for i in range(3):
            self.assertEqual(sorted(numbers[i * size:(i + 1) * size]), list(range(size)))
        def padding(order):
            rows = widths[order[:len(order) // batch * batch]].reshape(-1, batch)
            return (rows.max(axis=1) * batch - rows.sum(axis=1)).sum()
        self.assertLess(padding(numbers), .65 * padding(list(make(1).draw(3 * size))))
        restored = make(batch)
        restored.position = size + batch + 1
        self.assertEqual(list(restored.draw(2 * size - batch - 1)), numbers[size + batch + 1:])

    def test_cache_only_uses_training_chars_and_uint64_offsets(self):
        import numpy as np
        from training import training_data as data
        groups = [(("train", "qa"), [dialog.question("甲"), dialog.answer("答")]),
                  (("val", "qa"), [dialog.question("甲乙"), dialog.answer("答")])]
        def batches(spec, focus, cutoffs, stats):
            stats["ranges"] = {}
            yield from groups
        with patch.object(data, "batches", batches), patch("builtins.print"):
            chars = data.build_vocab(data._char_counts([], [], {}), 64)
        self.assertNotIn("乙", chars)
        self.assertTrue(dialog.has_template(chars))
        meta = dialog.format_metadata(chars)
        self.assertEqual(meta["format"], "dlqq-chat-v1")
        self.assertEqual({tag: chars[i] for tag, i in meta["tokens"].items()}, dialog.SPECIAL)
        table = np.full(0x110000, -1, dtype=np.int32)
        table[list(map(ord, chars))] = np.arange(len(chars))
        _, index, _ = data._encode(groups[0][1] * 2, table, 2**32 + 1, True)
        self.assertGreater(index[1, 0], 2**32)
        prefix = dialog.question("甲") + dialog.answer("答")
        parts = [prefix + dialog.question("乙"), dialog.answer("答"),
                 dialog.question("甲"), dialog.answer("乙", "甲"),
                 dialog.question("甲"), dialog.answer("答", "乙")]
        ids, index, _ = data._encode(parts, table, 27, True)
        self.assertEqual(len(index), 1)
        start, prompt, size = map(int, index[0])
        self.assertEqual("".join(chars[i] for i in ids[start - 27 + prompt:]), dialog.answer("答"))
        source, meta, raw = self.fixture()
        self.assertEqual(set(source.pools["train"]), {"qa", "focus", "text"})
        self.assertEqual(set(source.pools["val"]), {"qa", "focus", "text"})
        self.assertTrue(data._cache_matches(meta, {}, len(raw)))
        self.assertFalse(data._cache_matches(meta, {}, len(raw) - 1))
        self.assertFalse(data._cache_matches(meta, {"layout": "other"}, len(raw)))
        self.assertFalse(data._cache_matches({**meta, "chars": meta["chars"][:-1]}, {}, len(raw)))
        self.assertEqual(meta["annotated"], {"train": 0, "val": 0})

    def test_vocab_filter_preserves_only_complete_fields(self):
        import numpy as np
        from training import training_data as data
        chars = list("甲乙丙 \n") + list(dialog.SPECIAL.values())
        table = np.full(0x110000, -1, dtype=np.int32)
        table[list(map(ord, chars))] = np.arange(len(chars))
        unknown = "丁 \n 丁"
        history = [{"role": "system", "content": unknown}, {"role": "user", "content": unknown},
                   {"role": "assistant", "content": "乙"}, {"role": "user", "content": "丙"}]
        prefix, _ = records.parse_row({"messages": history + [{"role": "assistant", "content": "甲"}]})[-1]
        parts = [dialog.question("甲"), dialog.answer(unknown, "丙"),
                 dialog.question(unknown), dialog.answer("乙"),
                 prefix, dialog.answer("甲 乙", unknown)]
        ids, index, _ = data._encode(parts, table, 0, True)
        self.assertEqual(len(index), 1)
        start, prompt, size = map(int, index[0])
        expected = dialog.build_prompt(history, set(chars), 32, True)[0]
        self.assertEqual("".join(chars[i] for i in ids[start:start + prompt]), expected)
        self.assertEqual("".join(chars[i] for i in ids[start + prompt:start + prompt + size]), dialog.answer("甲 乙"))

    def test_reasoning_counts_and_final_answer_diagnostic(self):
        source, meta, _ = self.fixture(reasoning="推导")
        self.assertEqual(sum(meta["annotated"].values()), 120)
        for split in ("train", "val"):
            n = sum(meta["groups"][f"{split}/{family}"]["rows"] for family in ("qa", "focus"))
            self.assertEqual(meta["annotated"][split], n)
        pairs = list(source.question_probe())
        self.assertTrue(pairs)
        for (x, labels), (_, swapped) in pairs:
            self.assertEqual(labels.tolist(), swapped.tolist())
            for row in labels:
                text = "".join(source.chars[i] for i in row if i != -100)
                self.assertTrue(text.startswith("答案"))
                self.assertFalse(set(text).intersection(dialog.SPECIAL.values()))
            self.assertNotIn(source.chars.index("推"), x.ravel())

    def test_template_aware_windows_and_loss(self):
        import numpy as np
        from training import training_data as data
        chars = list("甲乙丙丁戊己庚辛") + list(dialog.SPECIAL.values())
        vocab = {c: i for i, c in enumerate(chars)}
        for question in ("丁", "丁" * 24 + "戊"):
            history = [{"role": "system", "content": "甲"}, {"role": "user", "content": "乙"},
                       {"role": "assistant", "content": "丙"}, {"role": "user", "content": question}]
            record = {"role": "assistant", "reasoning_content": "己" * 22, "content": "庚辛"}
            prefix, target = records.parse_row({"messages": history + [record]})[-1]
            tokens = np.array([vocab[c] for c in prefix + target], dtype="<u2")
            spans = np.array([[0, len(prefix), len(target)]], dtype="<u8")
            pool = data.WindowPool(tokens, spans, 16, 1, "qa", user_id=vocab[dialog.USER])
            expected, _ = dialog.build_prompt(history, vocab, 9, True)
            first, hidden = pool.window(0)
            self.assertEqual("".join(chars[i] for i in first[:hidden + 1]), expected)
            _, labels = pool.batch(range(pool.size))
            self.assertEqual("".join(chars[i] for i in labels[labels != data.IGNORE]), target)
            self.assertEqual(target, dialog.REASONING + "己" * 22 + dialog.FINAL + "庚辛" + dialog.TURN_END)

    def test_curriculum_validation_probe_and_resume(self):
        import numpy as np
        from training.training_data import qa_fraction
        source, _, _ = self.fixture()
        self.assertEqual([round(qa_fraction(source.config, i), 2) for i in (0, 60, 70, 80, 100)],
                         [.2, .2, .5, .8, .8])
        for step in range(25):
            source.batch(step, 0)
        positions = source.positions()
        self.assertEqual(sum(positions.values()), 75)
        val = list(source.evaluation("val", "focus", 1))
        again = list(source.evaluation("val", "focus", 1))
        self.assertTrue(all(np.array_equal(a[1], b[1]) for a, b in zip(val, again)))
        pairs = list(source.question_probe())
        self.assertTrue(pairs)
        for (x, y), (wrong, targets) in pairs:
            self.assertTrue(np.array_equal(y, targets))
            self.assertTrue(np.all(np.any(x != wrong, axis=1)))
        self.assertEqual(positions, source.positions())
        restored, _, _ = self.fixture()
        restored.restore(positions)
        for step in range(25, 100):
            group, (x, y) = source.batch(step, 0)
            group2, (x2, y2) = restored.batch(step, 0)
            self.assertEqual(group, group2)
            self.assertTrue(np.array_equal(x, x2) and np.array_equal(y, y2))
        pool = source.pools["train"]["focus"]
        pool.position = 0
        self.assertEqual(sorted(pool.draw(pool.size)), list(range(pool.size)))
        with self.assertRaises(ValueError):
            source.restore({"qa": 1})

    def test_fresh_initializer_and_effective_target_counts(self):
        import numpy as np
        fake, model = Mock(), Mock()
        fake.no_grad.return_value = lambda fn: fn
        model.GPT.return_value.to.return_value.parameters.return_value = []
        with (patch.dict(sys.modules, {"torch": fake, "local_model.model": model}), patch("random.seed"),
              patch.object(Path, "mkdir"), patch("builtins.print") as log):
            import training.training_engine as engine
            job = engine.TrainingEngine({**train.CONFIG, "grad_accum": 2})
            job.data = Mock(chars=["甲", "乙", dialog.TURN_END])
            job.data.pools = {"train": {"text": object(), "focus": object()}}
            with (patch.object(engine.device_utils, "select_device", return_value="cpu"),
                  patch.object(engine.device_utils, "describe", return_value="cpu"),
                  patch.object(engine.device_utils, "supports_amp", return_value=False)):
                job.initialize()
            model.GPT.assert_called_once()
            self.assertEqual(model.GPT.call_args.kwargs["end_token_id"], 2)
            model.GPT.from_pretrained.assert_not_called()
            job.data.batch.side_effect = [("text", (None, np.array([1, 2, 3, -100]))),
                                          ("focus", (None, np.array([-100, 4, -100])))]
            weighted = []
            class Loss:
                def __mul__(self, factor):
                    weighted.append(factor)
                    return Mock()
            job._loss = Mock(return_value=Loss())
            with patch.object(engine.time, "monotonic", side_effect=[0, 6]):
                job.train_block(0, 1)
            progress = f"\r[训练进度] step=1/{job.config['max_iters']}"
            self.assertTrue(any(c.args and c.args[0] == progress for c in log.call_args_list))
            self.assertEqual(weighted, [.75, .25])
            self.assertEqual((job.answer_tokens, job.tokens_done), (1, 4))
            job.opt.param_groups = [{"lr": .001}]
            job.report(1, {"elapsed": 1, "train": 3, "val": 4}, False)
            self.assertIn("回答目标 1 (25.0%)", log.call_args.args[0])
            job.opt.step.assert_called_once()
            job.scheduler.step.assert_called_once()
            fake.load.assert_not_called()

    def test_fresh_character_model_and_target_projection(self):
        import numpy as np
        from types import ModuleType
        torch, nn = ModuleType("torch"), ModuleType("torch.nn")
        torch.nn, nn.Module, nn.functional = nn, object, Mock()
        torch.no_grad = lambda: lambda fn: fn
        transformers = Mock()
        with patch.dict(sys.modules, {"torch": torch, "torch.nn": nn, "torch.nn.functional": nn.functional,
                                      "transformers": transformers}):
            import local_model.model as model
            net = model.GPT(20, 32, 2, 2, 16, 0.1, end_token_id=19)
            transformers.GPT2LMHeadModel.assert_called_once_with(transformers.GPT2Config.return_value)
            transformers.GPT2LMHeadModel.from_pretrained.assert_not_called()
            args = transformers.GPT2Config.call_args.kwargs
            self.assertEqual((args["vocab_size"], args["eos_token_id"], args["pad_token_id"]), (20, 19, None))
            class Targets(np.ndarray):
                def ne(self, x):
                    return self != x
            targets = np.array([[-100, -100, 4, 19], [-100, 8, 19, -100]]).view(Targets)
            hidden = np.arange(16).reshape(2, 4, 2)
            net._hidden = Mock(return_value=hidden)
            net.forward(None, targets)
            self.assertTrue(np.array_equal(net.net.lm_head.call_args.args[0], hidden[targets != -100]))
            self.assertTrue(np.array_equal(nn.functional.cross_entropy.call_args.args[1], [4, 19, 8, 19]))

    def test_evaluation_weights_answers_without_blending_text(self):
        fake = Mock()
        fake.no_grad.return_value = lambda fn: fn
        with patch.dict(sys.modules, {"torch": fake, "local_model.model": Mock()}):
            import training.training_engine as engine
            job = engine.TrainingEngine(train.CONFIG.copy())
            job.data, job.model, job.started = Mock(), Mock(), 0
            job.data.pools = {"val": {"text": object()}}
            job.data.answer_weights.return_value = {"focus": .8, "qa": .2}
            job.data.question_probe.return_value = [(0, 1)]
            job._score = Mock(side_effect=[1, 3, 2, 5, .01, 4, 2])
            scores = job.evaluate()
            self.assertAlmostEqual(scores["train"], 1.4)
            self.assertAlmostEqual(scores["val"], 2.6)
            self.assertEqual(scores["val_text"], .01)
            self.assertEqual(scores["question_gap"], 2)
            job.model.train.assert_called_once()
            job.data.answer_weights.return_value = {}
            job.data.question_probe.return_value = []
            job._score = Mock(side_effect=[1, 2])
            scores = job.evaluate()
            self.assertEqual(scores["val"], scores["val_text"])
            self.assertNotIn("question_gap", scores)

    def test_score_counts_targets_and_fresh_engine_cannot_load(self):
        import numpy as np
        fake = Mock()
        fake.no_grad.return_value = lambda fn: fn
        with (patch.dict(sys.modules, {"torch": fake, "local_model.model": Mock()}), patch("builtins.print")):
            import training.training_engine as engine
            job = engine.TrainingEngine(train.CONFIG.copy())
            with (patch.object(engine, "TrainingData", return_value=Mock()),
                  patch.object(checkpoint, "check_output"),
                  patch.object(checkpoint, "resume_candidate") as candidate):
                job.prepare()
                job.data.answer_weights.return_value = {}
                job.model = Mock()
                self.assertEqual(job.resume(), (0, float("inf"), False))
                candidate.assert_not_called()
                job.model.load_weights.assert_not_called()
                fake.load.assert_not_called()
            job._loss = Mock(side_effect=[np.float64(2), np.float64(6)])
            y = np.array([1, 2, 3, -100])
            self.assertEqual(job._score([(None, y), (None, y[-2:])]), 3)



class FineTuneChecks(unittest.TestCase):
    def setUp(self):
        self.values = ft_web.defaults()

    def test_config_groups_and_parameter_guards(self):
        for kind in ("train", "finetune"):
            self.assertEqual(Path(common.config_path(ROOT, "demo.properties", kind)),
                             ROOT / "properties" / kind / "demo.properties")
        for name, kind in [("../demo", "train"), ("..\\demo", "finetune"),
                           ("a:b", "train"), ("demo", "../model")]:
            with self.assertRaises(ValueError):
                common.config_path(ROOT, name, kind)
        for bad in ({"output_name": "../base"}, {"output_name": "a/b"}, {"batch_size": 0},
                    {"learning_rate": "nan"}, {"lora_dropout": 1}, {"source": "url"},
                    {"base_model": "https://invalid.example"}, {"unknown": "1"},
                    {"device": "cpu", "precision": "fp16"}, {"method": "full", "export": "adapter"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ft_src.parse_settings({**self.values, **bad})
        cfg = ft_src.parse_settings(self.values)
        with patch.object(os.path, "lexists", return_value=True), self.assertRaises(ValueError):
            ft_src.output_dir(ROOT, cfg)
        with patch.object(common, "load_properties", return_value=self.values), patch("builtins.print"), \
                self.assertRaisesRegex(ValueError, "微调配置"):
            train.load_settings(["--config", "demo.properties", "--check-config"])

    def test_migrate_flat_and_grouped_properties(self):
        plan = object.__new__(migration.Plan)
        plan.src, plan.dst = ROOT / "old", ROOT / "new"
        plan.legacy, plan.options = True, {"properties": {}}
        plan.rows, plan._add = {"properties": {}}, Mock()
        paths = [plan.src / "properties" / f for f in
                 ("same.properties", "finetune/same.properties", "train/current.properties", "skip.txt")]
        with patch.object(migration, "files_under", return_value=paths), \
                patch.object(migration, "File", side_effect=lambda src, dst: dst):
            plan._ordinary()
            self.assertEqual([c.args[0].files[0] for c in plan._add.call_args_list],
                             [plan.dst / "properties" / p for p in
                              ("train/same.properties", "finetune/same.properties", "train/current.properties")])
            paths.append(plan.src / "properties/train/same.properties")
            with self.assertRaisesRegex(ValueError, "重名"):
                plan._ordinary()

    def test_hf_shards_and_local_loader(self):
        cfg = ft_src.parse_settings(self.values)
        folder = (ROOT / cfg.base_model).resolve()
        files = {"config.json", "tokenizer.json", "model.safetensors.index.json", "part.safetensors"}
        index = {"weight_map": {"layer": "part.safetensors"}}
        with patch.object(Path, "is_file", lambda p: p.name in files), \
                patch.object(ft_src, "_json", side_effect=lambda p: index if "index" in p.name else {}):
            self.assertEqual(ft_src.resolve_model(ROOT, cfg), folder)
            files.remove("part.safetensors")
            with self.assertRaisesRegex(ValueError, "分片"):
                ft_src.resolve_model(ROOT, cfg)
        transformers = Mock(__version__="5.25.1")
        with patch.dict(sys.modules, {"transformers": transformers}), \
                patch.object(Path, "is_file", return_value=False), patch("builtins.print"):
            for kind, path in (("hf", folder), ("ollama", folder / "sha256-abc")):
                ft_engine.load_base(path, kind, "fp32")
                for factory in (transformers.AutoTokenizer, transformers.AutoModelForCausalLM):
                    args, kw = factory.from_pretrained.call_args
                    self.assertEqual(args, (str(folder),))
                    self.assertTrue(kw["local_files_only"])
                    self.assertFalse(kw["trust_remote_code"])
                    self.assertEqual(kw.get("gguf_file"), None if kind == "hf" else path.name)
                self.assertTrue(transformers.AutoModelForCausalLM.from_pretrained.call_args.kwargs["weights_only"])
            transformers.GgufConfig.assert_called_once_with(dequantize=True)

    def test_ollama_manifest_and_gguf(self):
        store = ROOT / "mock-ollama"
        cfg = ft_src.parse_settings({**self.values, "source": "ollama", "base_model": "foo:1b"})
        layer = {"mediaType": ft_src.MODEL_LAYER, "digest": "sha256:" + "a" * 64}
        manifest = {"layers": [layer]}
        with patch.object(ft_src, "ollama_store", return_value=store), \
                patch.object(ft_src, "_json", return_value=manifest) as metadata, \
                patch.object(Path, "is_file", return_value=True), \
                patch.object(Path, "open", return_value=BytesIO(b"GGUF")):
            path = ft_src.resolve_model(ROOT, cfg)
            self.assertEqual(path, store / "blobs" / ("sha256-" + "a" * 64))
            metadata.assert_called_once_with(store / "manifests/registry.ollama.ai/library/foo/1b")
            self.assertEqual(ft_src._tag(Path("registry.ollama.ai/library/foo/1b")), "foo:1b")
            manifest["layers"].append(layer)
            with self.assertRaisesRegex(ValueError, "GGUF"):
                ft_src.resolve_model(ROOT, cfg)
            manifest["layers"].pop()
            layer["digest"] = "sha256:../escape"
            with self.assertRaisesRegex(ValueError, "digest"):
                ft_src.resolve_model(ROOT, cfg)
            with self.assertRaises(ValueError):
                ft_src._ollama_blob("../bad:latest")
        direct = cfg.model_copy(update={"base_model": "local.gguf"})
        with patch.object(Path, "is_file", return_value=True), \
                patch.object(Path, "open", return_value=BytesIO(b"xxxx")), self.assertRaisesRegex(ValueError, "GGUF"):
            ft_src.resolve_model(ROOT, direct)

    def test_character_annotation_fields_and_native_template(self):
        data = {"system": "甲", "input": "乙", "target": "丙", "reasoning_content": "丁"}
        messages = ft_data._messages(data)
        self.assertEqual(messages[-1], {"role": "assistant", "content": "丙", "reasoning_content": "丁"})
        tok = Mock(chat_template="native", eos_token_id=None)
        tok.apply_chat_template.side_effect = ["prefix", "prefixnative"]
        tok.encode.side_effect = lambda text, **kw: list(text)
        prompt, target = ft_data._exchange(tok, messages[:-1], messages[-1])
        self.assertEqual(tok.apply_chat_template.call_args.args[0], messages)
        self.assertEqual((prompt, target), (list("prefix"), list("native")))

    def test_project_character_eos_matches_training(self):
        messages = [{"role": "user", "content": "甲"}, {"role": "assistant", "content": "乙", "think": "己"},
                    {"role": "user", "content": "丙"},
                    {"role": "assistant", "content": "丁\n戊", "reasoning_content": "庚"}]
        prefix, target = records.parse_row({"messages": messages})[1]
        chars = list("甲乙丙丁戊己庚\n") + list(dialog.SPECIAL.values())
        with patch.object(Path, "read_text", return_value=json.dumps(chars)):
            tokenizer = ft_data.CharTokenizer(ROOT)
        prepared = ft_data._messages({"messages": messages})
        prompt, answer = ft_data._exchange(tokenizer, prepared[:-1], prepared[-1])
        self.assertEqual(prompt, tokenizer.encode(prefix))
        self.assertEqual(answer, tokenizer.encode(target))
        self.assertEqual(answer.count(tokenizer.eos_token_id), 1)
        windows = list(ft_data._windows(prompt, answer, 8, tokenizer.vocab[dialog.USER]))
        self.assertEqual([i for _, row in windows for i in row if i != -100], answer)
        old_chars = list("甲乙丙丁戊用户助手：\n" + dialog.TURN_END)
        with patch.object(Path, "read_text", return_value=json.dumps(old_chars)):
            old = ft_data.CharTokenizer(ROOT)
        with self.assertRaisesRegex(ValueError, "缺少结构化对话标记"):
            ft_data._exchange(old, messages[:-1], messages[-1])
        self.assertTrue(list(ft_data._plain(old, ["甲乙"], 8)))

    def test_assistant_only_loss_and_padding(self):
        tok = Mock(chat_template=None, eos_token_id=2)
        tok.encode.side_effect = lambda text, **kw: list(map(ord, text))
        data = {"messages": [{"role": "user", "content": "问题"},
                             {"role": "assistant", "content": "很长的回答"},
                             {"role": "user", "content": "继续"},
                             {"role": "assistant", "content": "好"}]}
        with patch.object(Path, "open", return_value=StringIO(json.dumps(data))):
            rows = list(ft_data.samples([Path("demo.jsonl")], tok, 4))
        self.assertTrue(all(2 <= len(ids) <= 4 and labels[0] == -100 for ids, labels in rows))
        actual = [v for _, labels in rows for v in labels if v != -100]
        self.assertEqual(actual, list(map(ord, "很长的回答\n")) + [2] + list(map(ord, "好\n")) + [2])
        self.assertEqual(rows[0][1][:2], [-100, -100])
        self.assertEqual(rows[1][0][:2], rows[0][0][-2:])
        payload = ft_data.collate([([1, 2], [-100, 2]), ([4, 5, 6], [-100, 5, 6])], 0)
        self.assertEqual(payload["attention_mask"][0], [1, 1, 0])
        self.assertEqual(payload["labels"][0], [-100, 2, -100])
        tok.chat_template = "local"
        tok.apply_chat_template.side_effect = ["prompt:", "prompt:answer"]
        prompt, answer = ft_data._exchange(tok, data["messages"][:1], {"content": "answer"})
        self.assertEqual(prompt, list(map(ord, "prompt:")))
        self.assertEqual(answer, list(map(ord, "answer")) + [2])
        tok.eos_token_id = None
        with patch.object(Path, "open", return_value=StringIO("abcdefgh")):
            rows = list(ft_data.samples([Path("demo.txt")], tok, 3))
        self.assertEqual([v for _, labels in rows for v in labels[1:]], list(map(ord, "bcdefgh")))

    def test_gradient_accumulation_partial_group(self):
        class Loss(float):
            def detach(self):
                return self

            def item(self):
                return float(self)

        cfg = ft_src.parse_settings({**self.values, "grad_accum": 2})
        engine = object.__new__(ft_engine.FineTuneEngine)
        engine.cfg, engine.files, engine.limit = cfg, [], 8
        engine.device, engine.dtype = "cpu", "fp32"
        engine.tokenizer = Mock(pad_token_id=0)
        engine.params = [Mock()]
        engine.scaler, engine.optim = Mock(), Mock()
        engine.scaler.is_enabled.return_value = False
        engine.model = Mock(return_value=Mock(loss=Loss(0.5)))
        torch = Mock(float32="fp32")
        rows = [([1, 2, 3], [-100, 2, 3]), ([1, 3], [-100, 3]), ([3, 2], [-100, 2])]
        with patch.dict(sys.modules, {"torch": torch}), patch.object(ft_engine, "samples", return_value=rows), \
                patch("builtins.print"):
            self.assertEqual(engine.epoch(1, 0), 2)
        self.assertEqual(engine.model.call_count, 3)
        self.assertEqual(engine.scaler.step.call_count, 2)
        self.assertEqual([call.args[0] for call in engine.params[0].grad.mul_.call_args_list],
                         [16 / 3, 16])
        engine.scaler.is_enabled.return_value = True
        engine.scaler.get_scale.side_effect = [256, 128, 128, 128]
        with patch.dict(sys.modules, {"torch": torch}), patch.object(ft_engine, "samples", return_value=rows), \
                patch("builtins.print"):
            self.assertEqual(engine.epoch(1, 0), 1)

    def test_lora_target_selection_and_defaults(self):
        peft, model = Mock(), Mock()
        with patch.dict(sys.modules, {"peft": peft}):
            for target, expected in (("all-linear", "all-linear"), ("q_proj, v_proj", ["q_proj", "v_proj"])):
                cfg = ft_src.parse_settings({**self.values, "lora_targets": target})
                self.assertIs(ft_engine.attach_lora(model, cfg), peft.get_peft_model.return_value)
                self.assertEqual(peft.LoraConfig.call_args.kwargs["target_modules"], expected)
                self.assertEqual(peft.LoraConfig.call_args.kwargs["task_type"], peft.TaskType.CAUSAL_LM)
                peft.get_peft_model.assert_called_with(model, peft.LoraConfig.return_value)

    def test_finetune_graph_epoch_step_limits_and_error(self):
        for epochs, cap, steps in [(3, 0, 3), (4, 2, 2)]:
            engine = Mock(cfg=ft_src.parse_settings({**self.values, "epochs": epochs, "max_steps": cap}))
            engine.epoch.side_effect = lambda epoch, step: step + 1
            engine.save.return_value = "model/finetune/mock"
            state = finetune.run_finetune(engine)
            self.assertEqual(state["step"], steps)
            engine.initialize.assert_called_once()
            engine.save.assert_called_once_with(steps)
        engine = Mock(cfg=ft_src.parse_settings(self.values))
        engine.epoch.side_effect = ValueError("bad data")
        with self.assertRaisesRegex(ValueError, "bad data"):
            finetune.run_finetune(engine)
        engine.save.assert_not_called()

    def test_isolated_exports(self):
        for method, export in (("lora", "adapter"), ("lora", "merged"), ("full", "merged")):
            with self.subTest(method=method, export=export):
                engine = object.__new__(ft_engine.FineTuneEngine)
                engine.cfg = ft_src.parse_settings({**self.values, "method": method, "export": export})
                engine.root, engine.limit = ROOT, 16
                engine.model, engine.tokenizer = Mock(), Mock()
                target = ROOT / "model/finetune/output"
                staging = target.parent / ".export-mock"
                with patch.object(ft_engine, "output_dir", return_value=target), patch("builtins.print"), \
                        patch.object(ft_engine.tempfile, "TemporaryDirectory") as tmp, \
                        patch.object(Path, "mkdir"), patch.object(Path, "rename") as rename, \
                        patch.object(Path, "write_text", autospec=True) as write:
                    tmp.return_value.__enter__.return_value = str(staging)
                    self.assertEqual(engine.save(42), target)
                    rename.assert_called_once_with(target)
                    engine.tokenizer.save_pretrained.assert_called_once_with(str(staging))
                    saved = engine.model
                    if method == "lora" and export == "merged":
                        engine.model.merge_and_unload.assert_called_once_with(safe_merge=True)
                        saved = engine.model.merge_and_unload.return_value
                    else:
                        engine.model.merge_and_unload.assert_not_called()
                    saved.save_pretrained.assert_called_once_with(str(staging), safe_serialization=True)
                    files = {c.args[0].name: c.args[1] for c in write.call_args_list}
                    self.assertEqual("Modelfile" in files, export == "merged")
                    info = json.loads(files["finetune.json"])
                    self.assertEqual(info["steps"], 42)
                    self.assertNotIn("data_path", info)
                    self.assertNotIn("base_model", info)

    def test_log_snapshot_uses_utf8_byte_offsets(self):
        raw = "step=1\r好".encode("utf-8")
        with patch("builtins.open", return_value=BytesIO(raw)):
            self.assertEqual(webui_runtime.log_tail("logs", "demo.log", max_bytes=3), ("好", len(raw)))

    def test_web_process_guard_and_events(self):
        state = {}
        body = {"config": "demo.properties", "updates": self.values}
        child = Mock()
        child.proc.poll.return_value = None
        child.alive.return_value = True
        plan = {"output": "model/finetune/mock", "missing": ["peft"]}
        with patch.object(ft_web, "STATE", state), patch.object(ft_web, "spawn", return_value=child) as spawn, \
                patch.object(ft_web, "HUB") as hub, patch.object(common, "load_properties", return_value=self.values), \
                patch.object(common, "resolve_python", return_value=("python", "project")), \
                patch.object(ft_web, "preflight", return_value=plan), patch.object(os.path, "isfile", return_value=True):
            with self.assertRaisesRegex(ValueError, "peft"):
                ft_web.start(body)
            plan["missing"].clear()
            state["train"] = child
            with self.assertRaises(RuntimeError):
                ft_web.start(body)
            state.clear()
            with self.assertRaises(ValueError):
                ft_web.start({**body, "updates": {**self.values, "epochs": 5}})
            spawn.assert_not_called()
            self.assertTrue(ft_web.start(body)["running"])
            args, kw = spawn.call_args
            self.assertEqual(args[0][1], finetune.__file__)
            self.assertEqual(Path(args[0][3]), Path("properties/finetune/demo.properties"))
            self.assertTrue(args[1].startswith("finetune/"))
            kw["on_raw"]("step=1\r")
            hub.push.assert_called_once_with("finetune-raw", {"log": args[1], "data": "step=1\r",
                                                            "start": 0, "offset": 7})
            kw["on_raw"]("好")
            hub.push.assert_called_with("finetune-raw", {"log": args[1], "data": "好",
                                                        "start": 7, "offset": 10})
            with self.assertRaises(RuntimeError):
                ft_web.start(body)
            child.stop.side_effect = lambda: setattr(child.alive, "return_value", False)
            child.proc.poll.return_value = 1
            self.assertTrue(ft_web.stop()["stopped"])
            child.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()

