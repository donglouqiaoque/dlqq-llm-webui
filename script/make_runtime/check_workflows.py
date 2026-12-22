"""Offline integration checks for the Python interpreter supplied by make."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from io import BytesIO
import json
import os
from pathlib import Path
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch


def offline(event, args):
    # A check must never open a port, contact a provider, start a tool or write user data.
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
        raise AssertionError(f"Unexpected write: {args[0]}")
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "subprocess.Popen",
                 "os.system", "os.mkdir", "os.remove", "os.rmdir", "os.rename"}:
        raise AssertionError(f"Unexpected operation: {event}")


ROOT = Path(sys.argv.pop(1)).resolve()
sys.path[:0] = [str(ROOT / "code"), str(ROOT / "code/web")]
sys.addaudithook(offline)

from packaging.tags import Tag
from PIL import Image

import agent_catalog as catalog
import agent_history
import agent_model
import agent_service
import agent_tools
from agent_workflow import TurnMiddleware, character_stream, run_turn
from llm_messages import ModelReply, TurnStopped, as_messages, wire_messages
import llm_models
from turn_checkpoint import TurnSaver
import bridge_chain
import chat_service
import cli_client
import context_workflow as compression
import openai_responses
import qq_client
import qq_service as qq
import ragflow_client
import train
import webui_agent as agent
import webui_openai_tools as search
import webui_permissions as permissions
import webui_runtime
import webui_server
import webui_sessions as sessions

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
                for doc in data["files"]:
                    self.assertEqual(doc["path"].startswith(".runtime/"), component == "mcp")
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
        calls = [function(arguments="{"), function(uid="b"), function("other", "c")]
        tools = [{"type": "function", "function": {"name": "lookup"}}]
        context = Mock(items=[], prefix=[], tools=tools)
        context.execute.return_value = ("result", False)
        with (patch.object(chat_service, "build_context", return_value=context),
              patch.object(agent_model.ollama, "is_chat_model", return_value=True)):
            turn = chat_service.ChatService("ollama/mock", {"messages": [{"role": "user", "content": "question"}]},
                                            True, self.emit)
        turn.chat_model = OfflineModel(model="demo", outputs=[{"content": "checking", "tool_calls": calls},
                                                              {"content": "done"}])
        turn.run()
        context.execute.assert_called_once_with("lookup", {}, 1)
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
                                                (4, 5, 3, 0), (7, 5, 4, 1)):
            with self.subTest(start=start, limit=maximum, interval=interval, every=every):
                engine, actual, expected = Mock(), [], []
                engine.resume.return_value = start, 100, bool(start)
                engine.evaluate.side_effect = lambda: {"val": 1}
                engine.report.side_effect = lambda step, metrics, improved: actual.append(("report", step, improved))
                engine.train_block.side_effect = lambda a, b: actual.extend(("update", i) for i in range(a, b))
                engine.save.side_effect = lambda step, best, kind: actual.append((kind, step, best))
                best = 100
                for i in range(start, maximum + 1):
                    if i % interval == 0:
                        improved = best > 1
                        if improved:
                            best = 1
                            expected.append(("best", i, best))
                        expected.append(("report", i, improved))
                    expected.append(("update", i))
                    if every and i and i % every == 0:
                        expected.append(("forced", i + 1, best))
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


if __name__ == "__main__":
    unittest.main()
