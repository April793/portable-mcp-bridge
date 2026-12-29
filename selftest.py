# SPDX-License-Identifier: Apache-2.0
# Portable MCP Bridge 2.0.0 | Independent adaptation by 水豚 (Codex). See NOTICE.md.
"""Zero-dependency stdio exercise. Does not use your real config, chats or credentials."""
import json, os, sys, shutil, tempfile, subprocess, uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parent
FAKE = """
import json, sys, os
from pathlib import Path
for raw in sys.stdin:
    req=json.loads(raw)
    if 'id' not in req: continue
    method=req['method']
    if method=='initialize':
        value={}
    elif method=='thread/read':
        assert req['params']['includeTurns'] is False
        value={'thread':{'id':req['params']['threadId'],'cwd':str(Path(__file__).parent),'name':'fixture','status':{'type':'notLoaded'}}}
    elif method=='thread/queue/list':
        value={'data':[]}
    elif method=='thread/queue/add':
        args=req['params']
        with Path(__file__).with_name('sent').open('a') as f:
            print(args['clientUserMessageId'],file=f)
        if args['input'][0]['text']=='DISCONNECT':
            sys.exit(1)
        value={'queuedSubmission':{'id':'fixture-queue','clientUserMessageId':args['clientUserMessageId']}}
    elif method=='thread/turns/list':
        older=req['params']['cursor'] is not None
        if older: assert req['params']['cursor']=='{"sequence":2}'
        value={'data':[{'id':'turn-B' if older else 'turn-A','status':'completed','items':[
            {'id':'u','type':'userMessage','content':[{'type':'text','text':'EARLIER_MARKER' if older else 'SYNTHETIC_CANARY'}]}]}],
            'nextCursor':None if older else '{"sequence":2}'}
    else:
        raise AssertionError(method)
    print(json.dumps({'id':req['id'],'result':value}),flush=True)
"""


def exercise():
    with tempfile.TemporaryDirectory() as folder:
        base=Path(folder).resolve()
        for f in ROOT.glob("*.py"):
            shutil.copyfile(f,base/f.name)
        fake=base/"codex"
        (base/"fixture.py").write_text(FAKE)

        tid=str(uuid.uuid4())
        env=dict(os.environ,PORTABLE_BRIDGE_HOME=str(base/"private"))

        def configure(*args):
            subprocess.run([sys.executable,"-B","-S","configure.py",*args],cwd=base,env=env,
                           check=True,capture_output=True)
        # The CLI client filters environment variables, so use an absolute interpreter.
        import shlex
        fake.write_text("#!/bin/sh\nexec "+shlex.quote(sys.executable)+" -B -S "+
                        shlex.quote(str(base/"fixture.py"))+"\n")
        fake.chmod(0o700)
        configure("init",str(base),tid,"--codex",str(fake))
        configure("add",str(base),str(uuid.uuid4()),"--project","other")
        with subprocess.Popen([sys.executable,"-B","-S","bridge.py"],cwd=base,env=env,text=True,
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE) as proc:
            def rpc(method,**params):
                key=str(uuid.uuid4())
                print(json.dumps(dict(jsonrpc="2.0",id=key,method=method,params=params)),
                      file=proc.stdin,flush=True)
                received=json.loads(proc.stdout.readline())
                if received["id"]!=key:
                    raise ValueError("Mismatched response")
                return received["result"]
            def call(name,session="fictional",**args):
                data=rpc("tools/call",name=name,arguments=args,_meta={"openai/session":session})
                return json.loads(data["content"][0]["text"])
            try:
                def expect(test):
                    if not test:
                        raise RuntimeError("Self-test failed")
                rpc("initialize",protocolVersion="2025-11-25",clientInfo={"name":"test","version":"1"},capabilities={})
                print(json.dumps(dict(jsonrpc="2.0",method="notifications/initialized")),file=proc.stdin,flush=True)
                expect(len(rpc("tools/list")["tools"])==8)
                expect(call("bridge_projects")["status"]=="source_denied")
                probe=call("bridge_source_probe")
                configure("approve-read",probe["audit_call_id"],"--verified")
                expect(call("bridge_projects")["projects"]==["demo"])
                expect(call("bridge_tasks",project="demo")["tasks"][0]["id"]==tid)
                expect(call("bridge_projects","other")["status"]=="source_denied")
                expect(call("bridge_read",project="demo",thread_id=str(uuid.uuid4()))["status"]=="source_denied")
                args=dict(project="demo",thread_id=tid)
                current=call("bridge_read",**args)
                expect("SYNTHETIC_CANARY" in str(current))
                earlier=call("bridge_read",cursor=current["nextCursor"],**args)
                expect("EARLIER_MARKER" in str(earlier) and earlier["nextCursor"] is None)
                filtered=call("bridge_read",query="EARLIER_MARKER",**args)
                expect("EARLIER_MARKER" in str(filtered) and "SYNTHETIC_CANARY" not in str(filtered))
                expect(call("bridge_tasks",project="other")["status"]=="source_denied")
                expect(not call("bridge_status",**args)["queue_allowed"])
                expect(call("bridge_incremental",**args)["next_cursor"])
                key=str(uuid.uuid4())
                msg=dict(**args,request_id=key,text="OFFLINE_TEST")
                expect(call("bridge_continue",**msg)["status"]=="source_denied")
                probe=call("bridge_source_probe")
                configure("approve-send",probe["audit_call_id"],"--verified","--allow-codex-work")
                expect(call("bridge_status",**args)["queue_allowed"])
                expect(call("bridge_continue","other",**msg)["status"]=="source_denied")
                expect(call("bridge_continue",**msg)["status"]=="queued")
                expect(call("bridge_continue",**msg)["status"]=="queued")
                expect(call("bridge_receipt",request_id=key,**args)["status"]=="queued")
                expect(call("bridge_continue",**dict(msg,text="changed"))["status"]=="conflict")
                lost=str(uuid.uuid4())
                for attempt in range(2):
                    expect(call("bridge_continue",**dict(msg,text="DISCONNECT",request_id=lost))["status"]=="unknown")
                expect((base/"sent").read_text().splitlines()==[key,lost])
                expect(b"OFFLINE_TEST" not in (base/"private/calls.sqlite").read_bytes())
                configure("revoke")
                expect(call("bridge_projects")["status"]=="source_denied")
            finally:
                proc.stdin.close()
                proc.wait(timeout=6)
    print("PASS · 离线读写、翻页、选读、增量、隔离、撤销及断线去重均通过。未接触真实窗口。")

if __name__=="__main__":
    exercise()
