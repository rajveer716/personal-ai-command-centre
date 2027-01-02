import importlib.util
import json
import tempfile
import zipfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen, build_opener, HTTPCookieProcessor
from urllib.error import HTTPError
from http.cookiejar import CookieJar

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("pacc_server", ROOT / "server.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

class FakeBionic(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        body=json.dumps({"data":[{"id":"test-model"}]}).encode()
        self.send_response(200); self.send_header("Content-Type","application/json"); self.send_header("Content-Length",str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length","0")))
        self.send_response(200); self.send_header("Content-Type","text/event-stream"); self.end_headers()
        for item in ['data: '+json.dumps({"choices":[{"delta":{"content":"Hello "}}]}), 'data: '+json.dumps({"choices":[{"delta":{"content":"from Bionic."}}]}), 'data: '+json.dumps({"choices":[{"finish_reason":"stop","delta":{}}],"usage":{"total_tokens":7}}), 'data: [DONE]']:
            self.wfile.write((item+'\n\n').encode()); self.wfile.flush()

class CommandCentreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(); app.DB_PATH=Path(cls.temp.name)/"test.sqlite3"; app.init_db()
        with app.db() as c: c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('password_hash',?)",(app.password_hash("test-password-123"),))
        cls.bionic=ThreadingHTTPServer(("127.0.0.1",0),FakeBionic); cls.bionic_thread=threading.Thread(target=cls.bionic.serve_forever,daemon=True); cls.bionic_thread.start()
        app.BIONIC_BASE=f"http://127.0.0.1:{cls.bionic.server_port}/v1"
        cls.dashboard=ThreadingHTTPServer(("127.0.0.1",0),app.Handler); cls.dashboard_thread=threading.Thread(target=cls.dashboard.serve_forever,daemon=True); cls.dashboard_thread.start()
        cls.base=f"http://127.0.0.1:{cls.dashboard.server_port}"
        cls.opener=build_opener(HTTPCookieProcessor(CookieJar()))
        req=Request(cls.base+"/api/login",data=json.dumps({"password":"test-password-123"}).encode(),headers={"Content-Type":"application/json"},method="POST")
        cls.opener.open(req).read()
    @classmethod
    def tearDownClass(cls):
        cls.dashboard.shutdown(); cls.bionic.shutdown(); cls.temp.cleanup()
    def request(self,path,method="GET",payload=None):
        data=None if payload is None else json.dumps(payload).encode()
        req=Request(self.base+path,data=data,headers={"Content-Type":"application/json"} if data else {},method=method)
        return self.opener.open(req).read()
    def test_password_hash_round_trip(self):
        stored=app.password_hash("a-strong-password")
        self.assertTrue(app.verify_password("a-strong-password",stored)); self.assertFalse(app.verify_password("wrong",stored))
    def test_model_discovery_preserves_bionic_proxy(self):
        data=json.loads(self.request("/api/models")); self.assertEqual(data["data"][0]["id"],"test-model")
    def test_streaming_chat_is_persisted(self):
        req=Request(self.base+"/api/chat/completions",data=json.dumps({"model":"test-model","conversation_id":None,"messages":[{"role":"user","content":"Say hello"}]}).encode(),headers={"Content-Type":"application/json"},method="POST")
        response=self.opener.open(req).read().decode()
        self.assertIn('"delta": "Hello "',response); self.assertIn('"done": true',response)
        convs=json.loads(self.request("/api/conversations"))["conversations"]
        self.assertEqual(len(convs),1)
        conv=json.loads(self.request("/api/conversations/"+convs[0]["id"]))
        self.assertEqual([m["role"] for m in conv["messages"]],["user","assistant"])
        self.assertEqual(conv["messages"][1]["content"],"Hello from Bionic.")
    def test_agent_policy_validation_and_storage(self):
        self.request("/api/agents/policy","POST",{"agent_id":"research","mode":"allowlist","actions":["summarize"]})
        agents=json.loads(self.request("/api/agents"))["agents"]
        research=next(a for a in agents if a["id"]=="research")
        self.assertEqual(research["mode"],"allowlist"); self.assertEqual(research["actions"],["summarize"])
        with self.assertRaises(HTTPError): self.request("/api/agents/policy","POST",{"agent_id":"research","mode":"allowlist","actions":["run_shell"]})
    def test_unauthenticated_api_is_blocked(self):
        req=Request(self.base+"/api/health")
        with self.assertRaises(HTTPError) as ctx: urlopen(req)
        self.assertEqual(ctx.exception.code,401)
    def test_update_repository_and_preferred_model_persist(self):
        self.request("/api/update/config","POST",{"repository":"rajveer/example-command-centre"})
        status=json.loads(self.request("/api/update/status"))
        self.assertEqual(status["repository"],"rajveer/example-command-centre")
        self.request("/api/settings","POST",{"preferred_model":"qwen-local"})
        prefs=json.loads(self.request("/api/settings"))
        self.assertEqual(prefs["preferred_model"],"qwen-local")
        with self.assertRaises(HTTPError): self.request("/api/update/config","POST",{"repository":"not a repo"})
    def test_update_version_and_archive_path_validation(self):
        self.assertEqual(app.version_tuple("v1.2.3"),(1,2,3))
        with self.assertRaises(ValueError): app.version_tuple("latest")
        from updater_worker import safe_extract
        temp=Path(self.temp.name)/"updater-test"; temp.mkdir(exist_ok=True)
        good=temp/"good.zip"
        with zipfile.ZipFile(good,"w") as z:
            z.writestr("personal-ai-command-centre/server.py","# app")
            z.writestr("personal-ai-command-centre/static/index.html","<html></html>")
        self.assertTrue((safe_extract(good,temp/"stage")/"server.py").is_file())
        bad=temp/"bad.zip"
        with zipfile.ZipFile(bad,"w") as z: z.writestr("../../evil.txt","bad")
        with self.assertRaises(RuntimeError): safe_extract(bad,temp/"bad-stage")

if __name__=="__main__": unittest.main(verbosity=2)
