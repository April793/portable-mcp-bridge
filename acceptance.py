# SPDX-License-Identifier: Apache-2.0
"""Opt-in local acceptance. Isolated Codex home and a loopback mock, no account."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from owner import Owner

SRC = Path(__file__).resolve().parent


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.server.count += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for ev in [
            dict(type="response.created", response=dict(id="resp_1", status="in_progress")),
            dict(
                type="response.output_item.done",
                output_index=0,
                item=dict(
                    type="message",
                    id="msg_" + uuid.uuid4().hex,
                    role="assistant",
                    phase="final_answer",
                    status="completed",
                    content=[dict(type="output_text", text="PONG " + str(self.server.count))],
                ),
            ),
            dict(
                type="response.completed", response=dict(id="resp_1", status="completed", output=[])
            ),
        ]:
            self.wfile.write(("event: " + ev["type"] + "\ndata: " + json.dumps(ev) + "\n\n").encode())
            self.wfile.flush()


class Local(Owner):
    async def open(self):
        self.p = await self._start_process()
        await self._initialize(self.p)

    async def call(self, m, **kwargs):
        self.i = getattr(self, "i", 0) + 1
        return await self._exchange(self.p, m, kwargs, self.i)


async def main():
    if not __debug__:
        raise SystemExit("Tests require assertions")
    cli = shutil.which("codex")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.count = 0
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:
        root = Path(tmp).resolve()
        os.chdir(root)
        os.environ.clear()
        os.environ.update(
            HOME=str(root),
            CODEX_HOME=str(root / ".codex"),
            PATH=os.defpath,
            PORTABLE_BRIDGE_HOME=str(root / "state"),
        )
        home = root / ".codex"
        home.mkdir()
        folder = root / "demo"
        folder.mkdir()
        sock = root / "app.sock"
        (home / "config.toml").write_text(f"""model = "gpt-5"
model_provider = "fixture"
[model_providers.fixture]
name = "Local mock"
base_url = "http://127.0.0.1:{srv.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
""")

        def start():
            return subprocess.Popen(
                [cli, "app-server", "--listen", "unix://" + str(sock)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=None,
            )

        server = start()
        c = Local(cli, sock)

        async def connect():
            for i in range(120):
                if sock.exists() or server.poll() is not None:
                    break
                await asyncio.sleep(0.04)
            assert sock.exists()
            await c.open()

        try:
            await connect()
            t = (
                await c.call(
                    "thread/start", cwd=str(folder), sandbox="read-only", approvalPolicy="on-request"
                )
            )["thread"]
            tid = t["id"]
            await c.call(
                "turn/start", threadId=tid, input=[dict(type="text", text="SEED", text_elements=[])]
            )
            for _ in range(100):
                history = (await c.call("thread/turns/list", threadId=tid, limit=1))["data"]
                if history and history[0]["status"] == "completed":
                    break
                await asyncio.sleep(0.1)
            assert history[0]["status"] == "completed"
            await c._stop_process(c.p)
            server.terminate()
            server.wait(10)
            server = start()
            await asyncio.sleep(0.5)
            await connect()

            def configure(*args):
                subprocess.run([sys.executable, "-B", str(SRC / "configure.py"), *args], check=True)

            configure("init", str(folder), tid, "--codex", cli, "--owner-socket", str(sock))
            key = str(uuid.uuid4())
            target = dict(thread_id=tid, project="demo")
            for attempt in range(2):
                with subprocess.Popen(
                    [sys.executable, "-B", str(SRC / "bridge.py")],
                    text=True,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                ) as proc:

                    def rpc(method, **params):
                        k = str(uuid.uuid4())
                        print(
                            json.dumps(dict(id=k, jsonrpc="2.0", method=method, params=params)),
                            file=proc.stdin,
                            flush=True,
                        )
                        response = json.loads(proc.stdout.readline())
                        assert response["id"] == k
                        return response["result"]

                    def call(name, **args):
                        result = rpc(
                            "tools/call",
                            name=name,
                            arguments=args,
                            _meta={"openai/session": "isolated-test"},
                        )
                        return json.loads(result["content"][0]["text"])

                    try:
                        rpc(
                            "initialize",
                            protocolVersion="2025-11-25",
                            capabilities={},
                            clientInfo=dict(name="test", version="1"),
                        )
                        print(
                            json.dumps(dict(jsonrpc="2.0", method="notifications/initialized")),
                            file=proc.stdin,
                            flush=True,
                        )
                        if not attempt:
                            for mode in ("read", "send"):
                                probe = call("bridge_source_probe")
                                configure(
                                    "approve-" + mode,
                                    probe["audit_call_id"],
                                    "--verified",
                                    *(["--allow-codex-work"] if mode == "send" else []),
                                )
                            assert call("bridge_status", **target)["app_server"] == "notLoaded"
                            assert call("bridge_incremental", start="now", **target)["data"] == []
                        result = call("bridge_continue", request_id=key, text="PING", **target)
                        print("send", result)
                        assert result["status"] == "replied" and result["reply"] == "PONG 2"
                        if not attempt:
                            assert result["resumed"]
                            turn = result["turn_id"]
                            batch = call("bridge_incremental", **target)
                            assert [t["id"] for t in batch["data"]] == [turn]
                            ack = batch["next_cursor"]
                        else:
                            assert call("bridge_incremental", cursor=ack, **target)["data"] == []
                        assert call("bridge_receipt", request_id=key, **target)["turn_id"] == turn
                        assert (
                            call("bridge_read", **target)["data"][0]["messages"][-1]["text"]
                            == "PONG 2"
                        )
                    finally:
                        proc.stdin.close()
                        proc.wait(timeout=6)
            # Discard a real acknowledgement on the test client, after Codex accepts
            # the turn. A fresh read-only connection must match its unique client ID.
            from unittest.mock import patch

            from bridge import Bridge

            saved = Owner._rpc

            async def lose_ack(self, proc, method, params, request_id):
                reply = await saved(self, proc, method, params, request_id)
                if method == "turn/start":
                    await proc.close()
                    raise ConnectionError("test: acknowledgement lost")
                return reply

            b = Bridge()

            async def invoke(name, **kwargs):
                return await b.call(
                    dict(
                        name=name,
                        arguments={**target, **kwargs},
                        _meta={"openai/session": "isolated-test"},
                    )
                )

            other = str(uuid.uuid4())
            try:
                with patch.object(Owner, "_rpc", lose_ack):
                    recovered = await invoke("bridge_continue", request_id=other, text="SECOND")
                for _ in range(15):
                    if recovered["status"] == "replied":
                        break
                    await asyncio.sleep(0.2)
                    recovered = await invoke("bridge_receipt", request_id=other)
                assert recovered["reply"] == "PONG 3" and recovered["turn_id"] != turn
                print(
                    "PASS: lost acknowledgement reconciled with exact client message and final response"
                )
            finally:
                b.db.close()
            history = (await c.call("thread/turns/list", threadId=tid, limit=10))["data"]
            assert [t["id"] for t in history] == [
                recovered["turn_id"],
                turn,
                history[-1]["id"],
            ] and srv.count == 3
            await c._stop_process(c.p)
            print(
                "PASS: same thread resumed, one turn per intent, exact reply read back, restart and progress verified."
            )
        finally:
            server.terminate()
            server.wait(10)
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    asyncio.run(main())
