from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from http.cookies import SimpleCookie
from getpass import getpass
import base64, hashlib, hmac, json, os, secrets, sqlite3, time, mimetypes, threading, ctypes, sys, re, zipfile, tempfile, subprocess, shutil, hashlib
from contextlib import contextmanager

BASE = Path(__file__).resolve().parent
STATIC = BASE / "static"
DATA_DIR = BASE / "data"
LOCAL_CONFIG_PATH = BASE / "local-config.json"
APP_VERSION = "0.3.3"
DEFAULT_LOCAL_CONFIG = {"bionic_base_url": "http://127.0.0.1:1235/v1", "embedding_model": "text-embedding-nomic-embed-text-v1.5"}
PREFERRED_MODEL_DEFAULT = "qwen3.5-9b-uncensored-hauhaucs-aggressive"

def load_local_config():
    try:
        value = json.loads(LOCAL_CONFIG_PATH.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}

LOCAL_CONFIG = load_local_config()
LOCAL_CONFIG.setdefault("bionic_base_url", os.environ.get("BIONIC_BASE_URL", DEFAULT_LOCAL_CONFIG["bionic_base_url"]))
LOCAL_CONFIG.setdefault("embedding_model", DEFAULT_LOCAL_CONFIG["embedding_model"])
try:
    LOCAL_CONFIG_PATH.write_text(json.dumps(LOCAL_CONFIG, indent=2), encoding="utf-8")
except OSError:
    pass
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = Path(os.environ.get("COMMAND_CENTRE_DB", str(DATA_DIR / "command-centre.sqlite3")))
HOST = os.environ.get("COMMAND_CENTRE_HOST", "127.0.0.1")
PORT = int(os.environ.get("COMMAND_CENTRE_PORT", "8765"))
BIONIC_BASE = os.environ.get("BIONIC_BASE_URL", LOCAL_CONFIG.get("bionic_base_url", DEFAULT_LOCAL_CONFIG["bionic_base_url"])).rstrip("/")
SESSION_HOURS = 12
SESSIONS = {}
LOCK = threading.RLock()
STARTED = time.time()
REQUESTS = {"count": 0, "tokens": 0, "last_request": None}
UPDATE_LOCK = threading.Lock()
AGENT_DEFAULTS = {
    "research": {"label":"Research assistant", "mode":"ask", "actions":["search_knowledge","summarize"]},
    "study": {"label":"Study assistant", "mode":"ask", "actions":["search_knowledge","summarize"]},
    "marketing": {"label":"Marketing assistant", "mode":"ask", "actions":["search_knowledge","summarize"]},
    "coding": {"label":"Coding assistant", "mode":"ask", "actions":["search_knowledge","summarize"]},
}
ALLOWED_ACTIONS = {"search_knowledge", "summarize", "draft_file", "read_system_metrics"}


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, model TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE, role TEXT NOT NULL CHECK(role IN ('user','assistant','system')), content TEXT NOT NULL, created_at REAL NOT NULL)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id,id)")
        c.execute("CREATE TABLE IF NOT EXISTS agent_policies (agent_id TEXT PRIMARY KEY, mode TEXT NOT NULL, actions TEXT NOT NULL)")
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('preferred_model',?)", (PREFERRED_MODEL_DEFAULT,))
        for aid, item in AGENT_DEFAULTS.items():
            c.execute("INSERT OR IGNORE INTO agent_policies(agent_id,mode,actions) VALUES(?,?,?)", (aid,item['mode'],json.dumps(item['actions'])))


def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
    return base64.b64encode(salt).decode()+"$"+base64.b64encode(digest).decode()


def verify_password(password, stored):
    try:
        salt_b64, digest_b64 = stored.split("$",1)
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(digest_b64)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310000)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def ensure_password():
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key='password_hash'").fetchone()
    if row:
        return
    env_password = os.environ.get("COMMAND_CENTRE_PASSWORD")
    while True:
        password = env_password or getpass("Create dashboard password (8+ characters): ")
        if len(password) >= 8:
            break
        print("Password must be at least 8 characters.")
        env_password = None
    with db() as c:
        c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('password_hash',?)", (password_hash(password),))
    print("Dashboard password saved securely in the local SQLite database.")


def send_json(handler, code, payload, headers=None):
    data = json.dumps(payload).encode("utf-8")
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    if headers:
        for k,v in headers.items(): handler.send_header(k,v)
    handler.end_headers(); handler.wfile.write(data)


def memory_info():
    if os.name == "nt":
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_=[("dwLength",ctypes.c_ulong),("dwMemoryLoad",ctypes.c_ulong),("ullTotalPhys",ctypes.c_ulonglong),("ullAvailPhys",ctypes.c_ulonglong),("ullTotalPageFile",ctypes.c_ulonglong),("ullAvailPageFile",ctypes.c_ulonglong),("ullTotalVirtual",ctypes.c_ulonglong),("ullAvailVirtual",ctypes.c_ulonglong),("ullAvailExtendedVirtual",ctypes.c_ulonglong)]
        m=MEMORYSTATUSEX(); m.dwLength=ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
            total=m.ullTotalPhys/(1024**3); used=(m.ullTotalPhys-m.ullAvailPhys)/(1024**3)
            return {"ram_used_gb":round(used,1),"ram_total_gb":round(total,1),"ram_percent":int(m.dwMemoryLoad)}
    try:
        pages=os.sysconf("SC_PAGE_SIZE"); total=os.sysconf("SC_PHYS_PAGES")*pages/(1024**3); avail=os.sysconf("SC_AVPHYS_PAGES")*pages/(1024**3); used=total-avail
        return {"ram_used_gb":round(used,1),"ram_total_gb":round(total,1),"ram_percent":round(used/total*100)}
    except Exception: return {"ram_used_gb":None,"ram_total_gb":None,"ram_percent":None}


def cpu_percent():
    try:
        import psutil
        return round(psutil.cpu_percent(interval=0.15),1)
    except Exception: return None


def title_from(text):
    text=re.sub(r"\s+"," ",str(text)).strip()
    return (text[:52]+"…") if len(text)>53 else (text or "New conversation")


GITHUB_API = "https://api.github.com"
MAX_UPDATE_BYTES = 100 * 1024 * 1024

def setting_get(key, default=""):
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default

def valid_repo_name(value):
    return bool(re.fullmatch(r"[A-Za-z0-9_.-]{1,100}/[A-Za-z0-9_.-]{1,100}", str(value or "")))

def version_tuple(value):
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:[-+][A-Za-z0-9.-]+)?", str(value or ""))
    if not match:
        raise ValueError("Release version must use semantic versioning, such as v0.3.1")
    return tuple(int(x) for x in match.groups())

def github_json(url):
    req = Request(url, headers={"Accept":"application/vnd.github+json", "User-Agent":"Personal-AI-Command-Centre-Updater"})
    with urlopen(req, timeout=20) as response:
        return json.loads(response.read(2_000_000).decode("utf-8"))

def latest_release(repo):
    if not valid_repo_name(repo):
        raise ValueError("Set a valid public GitHub repository as owner/repository first.")
    release = github_json(f"{GITHUB_API}/repos/{repo}/releases/latest")
    tag = release.get("tag_name", "")
    remote_version = version_tuple(tag)
    assets = release.get("assets") or []
    archives = [a for a in assets if re.fullmatch(r"personal-ai-command-centre-v[0-9]+\.[0-9]+\.[0-9]+\.zip", a.get("name", ""))]
    if not archives:
        raise ValueError("The latest GitHub release has no personal-ai-command-centre-vX.Y.Z.zip asset.")
    asset = archives[0]
    if int(asset.get("size", 0) or 0) > MAX_UPDATE_BYTES:
        raise ValueError("The latest update package exceeds the 100 MB safety limit.")
    expected_prefix = f"https://github.com/{repo}/releases/download/"
    digest = (asset.get("digest") or "").lower()
    if not digest.startswith("sha256:"):
        checksum_assets = [a for a in assets if a.get("name") == "SHA256SUMS.txt"]
        if not checksum_assets:
            raise ValueError("Release is missing SHA-256 verification metadata. Publish SHA256SUMS.txt with the ZIP.")
        checksum_url = checksum_assets[0].get("browser_download_url", "")
        if not checksum_url.startswith(expected_prefix):
            raise ValueError("Checksum asset URL is not from the configured GitHub repository.")
        checksum_req = Request(checksum_url, headers={"User-Agent":"Personal-AI-Command-Centre-Updater"})
        with urlopen(checksum_req, timeout=20) as response:
            sums = response.read(100_000).decode("utf-8", "replace")
        wanted = asset["name"]
        for line in sums.splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[1].lstrip("*") == wanted and re.fullmatch(r"[a-fA-F0-9]{64}", parts[0]):
                digest = "sha256:" + parts[0].lower()
                break
    if not digest.startswith("sha256:") or not re.fullmatch(r"sha256:[a-fA-F0-9]{64}", digest):
        raise ValueError("Could not verify the release ZIP SHA-256 digest.")
    download_url = asset.get("browser_download_url", "")
    if not download_url.startswith(expected_prefix):
        raise ValueError("Release asset URL is not from the configured GitHub repository.")
    return {"version":tag.lstrip("v"), "tag":tag, "notes":str(release.get("body") or "")[:5000], "published_at":release.get("published_at"), "asset_name":asset["name"], "download_url":download_url, "sha256":digest.split(":",1)[1], "is_update":remote_version > version_tuple(APP_VERSION)}

def download_release(info):
    updates_dir = BASE / ".updates"
    updates_dir.mkdir(exist_ok=True)
    target = updates_dir / info["asset_name"]
    req = Request(info["download_url"], headers={"User-Agent":"Personal-AI-Command-Centre-Updater"})
    digest = hashlib.sha256(); total = 0
    with urlopen(req, timeout=60) as response, target.open("wb") as out:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk: break
            total += len(chunk)
            if total > MAX_UPDATE_BYTES:
                raise ValueError("Update package exceeds the 100 MB safety limit.")
            digest.update(chunk); out.write(chunk)
    if not hmac.compare_digest(digest.hexdigest(), info["sha256"]):
        target.unlink(missing_ok=True)
        raise ValueError("Update package SHA-256 verification failed. The package was rejected.")
    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        if not names or any(not (n.startswith("personal-ai-command-centre/") and ".." not in Path(n).parts and not n.startswith("/") and "\\" not in n) for n in names):
            raise ValueError("Update package contains an unexpected file layout.")
        if not any(n.endswith("/server.py") for n in names) or not any("/static/index.html" in n for n in names):
            raise ValueError("Update package is missing required application files.")
    return target


class Handler(BaseHTTPRequestHandler):
    server_version = f"PersonalAICommandCentre/{APP_VERSION}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args): print("[%s] %s"%(self.log_date_time_string(),fmt%args))

    def body(self):
        length=int(self.headers.get("Content-Length","0"))
        if length>2_000_000: raise ValueError("Request too large")
        raw=self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def session_token(self):
        cookie=SimpleCookie()
        try: cookie.load(self.headers.get("Cookie","")); return cookie["cc_session"].value
        except Exception: return None

    def session_ok(self):
        token=self.session_token()
        if not token: return False
        with LOCK:
            expiry=SESSIONS.get(token)
            if not expiry or expiry<time.time(): SESSIONS.pop(token,None); return False
            SESSIONS[token]=time.time()+SESSION_HOURS*3600
            return True

    def origin_ok(self):
        origin=self.headers.get("Origin")
        if not origin: return True
        # Same-origin check supports the laptop's Tailscale IP/name without allowing cross-site writes.
        from urllib.parse import urlsplit
        try:
            o=urlsplit(origin); host=self.headers.get("Host","").lower()
            allowed={f"{HOST}:{PORT}".lower()}
            if HOST in ("127.0.0.1","localhost"):
                allowed.update({f"127.0.0.1:{PORT}",f"localhost:{PORT}"})
            return o.scheme in ("http","https") and host in allowed and o.netloc.lower()==host
        except Exception: return False

    def static_file(self,path):
        if path=="/": path="/index.html"
        target=(STATIC/path.lstrip("/")).resolve()
        if STATIC.resolve() not in target.parents and target!=STATIC/"index.html": return send_json(self,403,{"error":"Forbidden"})
        if not target.is_file(): return send_json(self,404,{"error":"Not found"})
        content=target.read_bytes(); mime=mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(200); self.send_header("Content-Type",mime+("; charset=utf-8" if mime.startswith(("text/","application/javascript","application/json")) else "")); self.send_header("Content-Length",str(len(content)))
        self.send_header("Cache-Control","no-cache" if target.name in ("service-worker.js","manifest.webmanifest") else "no-store"); self.end_headers(); self.wfile.write(content)

    def do_GET(self):
        path=self.path.split("?",1)[0]
        if path=="/api/session": return send_json(self,200,{"authenticated":self.session_ok()})
        if path.startswith("/api/") and not self.session_ok(): return send_json(self,401,{"error":"Authentication required"})
        if path=="/api/health":
            payload={"status":"online","version":APP_VERSION,"uptime_seconds":int(time.time()-STARTED),"requests":REQUESTS["count"],"tokens":REQUESTS["tokens"],"last_request":REQUESTS["last_request"],"cpu_percent":cpu_percent(),**memory_info()}
            return send_json(self,200,payload)
        if path=="/api/settings":
            return send_json(self,200,{"preferred_model":setting_get("preferred_model","")})
        if path=="/api/update/status":
            return send_json(self,200,{"current_version":APP_VERSION,"repository":setting_get("update_repo","")})
        if path=="/api/models":
            try:
                req=Request(BIONIC_BASE+"/models",headers={"Accept":"application/json"})
                with urlopen(req,timeout=12) as res: data=json.loads(res.read().decode())
                return send_json(self,200,data)
            except Exception as e: return send_json(self,502,{"error":"Could not reach Bionic API","detail":str(e)})
        if path=="/api/conversations":
            with db() as c:
                rows=c.execute("SELECT id,title,model,created_at,updated_at,(SELECT COUNT(*) FROM messages m WHERE m.conversation_id=conversations.id) AS message_count FROM conversations ORDER BY updated_at DESC LIMIT 200").fetchall()
            return send_json(self,200,{"conversations":[dict(r) for r in rows]})
        if path.startswith("/api/conversations/"):
            cid=path.rsplit("/",1)[-1]
            with db() as c:
                row=c.execute("SELECT id,title,model,created_at,updated_at FROM conversations WHERE id=?",(cid,)).fetchone()
                if not row: return send_json(self,404,{"error":"Conversation not found"})
                msgs=c.execute("SELECT role,content,created_at FROM messages WHERE conversation_id=? ORDER BY id",(cid,)).fetchall()
            return send_json(self,200,{"conversation":dict(row),"messages":[dict(m) for m in msgs]})
        if path=="/api/agents":
            with db() as c: rows=c.execute("SELECT agent_id,mode,actions FROM agent_policies ORDER BY agent_id").fetchall()
            agents=[]
            for r in rows:
                base=AGENT_DEFAULTS.get(r['agent_id'],{})
                agents.append({"id":r['agent_id'],"label":base.get('label',r['agent_id']),"mode":r['mode'],"actions":json.loads(r['actions'])})
            return send_json(self,200,{"agents":agents,"available_actions":[{"id":x,"label":x.replace('_',' ').title()} for x in sorted(ALLOWED_ACTIONS)],"execution_enabled":False})
        return self.static_file(path)

    def do_POST(self):
        if not self.origin_ok(): return send_json(self,403,{"error":"Origin not allowed"})
        try: data=self.body()
        except Exception as e: return send_json(self,400,{"error":str(e)})
        path=self.path.split("?",1)[0]
        if path=="/api/login":
            with db() as c: row=c.execute("SELECT value FROM settings WHERE key='password_hash'").fetchone()
            if not row or not verify_password(str(data.get("password","")),row['value']): time.sleep(.35); return send_json(self,401,{"error":"Incorrect password"})
            token=secrets.token_urlsafe(32)
            with LOCK: SESSIONS[token]=time.time()+SESSION_HOURS*3600
            return send_json(self,200,{"ok":True},{"Set-Cookie":f"cc_session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_HOURS*3600}"})
        if path=="/api/logout":
            token=self.session_token()
            with LOCK: SESSIONS.pop(token,None) if token else None
            return send_json(self,200,{"ok":True},{"Set-Cookie":"cc_session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})
        if not self.session_ok(): return send_json(self,401,{"error":"Authentication required"})
        if path=="/api/settings":
            model=str(data.get("preferred_model", ""))[:200]
            with db() as c: c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('preferred_model',?)",(model,))
            return send_json(self,200,{"ok":True,"preferred_model":model})
        if path=="/api/update/config":
            repo=str(data.get("repository", "")).strip()
            if repo and not valid_repo_name(repo): return send_json(self,400,{"error":"Use GitHub owner/repository format."})
            with db() as c: c.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('update_repo',?)",(repo,))
            return send_json(self,200,{"ok":True,"repository":repo})
        if path=="/api/update/check":
            repo=setting_get("update_repo","")
            if not repo: return send_json(self,400,{"error":"Add your public GitHub repository in Update Manager first."})
            try:
                info=latest_release(repo)
                return send_json(self,200,{"current_version":APP_VERSION,"repository":repo,**{k:v for k,v in info.items() if k not in ("download_url","sha256")}})
            except Exception as e: return send_json(self,502,{"error":"Could not check GitHub releases","detail":str(e)})
        if path=="/api/update/install":
            if os.name!="nt": return send_json(self,501,{"error":"One-click installation is currently supported on Windows only."})
            if not UPDATE_LOCK.acquire(blocking=False): return send_json(self,409,{"error":"An update is already being prepared."})
            try:
                repo=setting_get("update_repo","")
                info=latest_release(repo)
                if not info["is_update"]: return send_json(self,200,{"ok":True,"up_to_date":True,"version":APP_VERSION})
                archive=download_release(info)
                db_path=DB_PATH.resolve()
                backup_dir=BASE/".updates"/"backups"; backup_dir.mkdir(parents=True,exist_ok=True)
                backup_path=backup_dir/f"command-centre-before-{APP_VERSION}-{int(time.time())}.sqlite3"
                worker_log=(BASE/".updates"/"update-worker.log").open("a",encoding="utf-8")
                args=[sys.executable,str(BASE/"updater_worker.py"),"--pid",str(os.getpid()),"--base",str(BASE),"--archive",str(archive),"--db",str(db_path),"--backup",str(backup_path)]
                flags=getattr(subprocess,"DETACHED_PROCESS",0x00000008)|getattr(subprocess,"CREATE_NEW_PROCESS_GROUP",0x00000200)
                subprocess.Popen(args,cwd=str(BASE),stdin=subprocess.DEVNULL,stdout=worker_log,stderr=subprocess.STDOUT,creationflags=flags,close_fds=True)
                threading.Thread(target=lambda: (time.sleep(2), self.server.shutdown()), daemon=True).start()
                return send_json(self,202,{"ok":True,"installing":True,"version":info["version"],"message":"Update verified. The dashboard will restart automatically; reopen it in about a minute."})
            except Exception as e:
                return send_json(self,502,{"error":"Update could not be prepared","detail":str(e)})
            finally:
                UPDATE_LOCK.release()
        if path=="/api/conversations":
            cid=secrets.token_urlsafe(12); now=time.time(); title=title_from(data.get("title","New conversation")); model=str(data.get("model",""))[:200]
            with db() as c: c.execute("INSERT INTO conversations(id,title,model,created_at,updated_at) VALUES(?,?,?,?,?)",(cid,title,model,now,now))
            return send_json(self,201,{"id":cid,"title":title})
        if path=="/api/agents/policy":
            aid=str(data.get("agent_id","")); mode=data.get("mode"); actions=data.get("actions",[])
            if aid not in AGENT_DEFAULTS or mode not in ("observe","ask","allowlist") or not isinstance(actions,list) or any(a not in ALLOWED_ACTIONS for a in actions): return send_json(self,400,{"error":"Invalid agent policy"})
            with db() as c: c.execute("INSERT OR REPLACE INTO agent_policies(agent_id,mode,actions) VALUES(?,?,?)",(aid,mode,json.dumps(sorted(set(actions)))))
            return send_json(self,200,{"ok":True,"agent_id":aid,"mode":mode,"actions":sorted(set(actions))})
        if path=="/api/chat/completions": return self.stream_chat(data)
        return send_json(self,404,{"error":"Unknown API route"})

    def do_DELETE(self):
        if not self.origin_ok(): return send_json(self,403,{"error":"Origin not allowed"})
        if not self.session_ok(): return send_json(self,401,{"error":"Authentication required"})
        path=self.path.split("?",1)[0]
        if path.startswith("/api/conversations/"):
            cid=path.rsplit("/",1)[-1]
            with db() as c: cur=c.execute("DELETE FROM conversations WHERE id=?",(cid,))
            if not cur.rowcount: return send_json(self,404,{"error":"Conversation not found"})
            return send_json(self,200,{"ok":True})
        return send_json(self,404,{"error":"Unknown API route"})

    def stream_chat(self,data):
        messages=data.get("messages"); model=data.get("model"); cid=str(data.get("conversation_id") or "")
        if not isinstance(messages,list) or not messages or not isinstance(model,str) or not model: return send_json(self,400,{"error":"A model and at least one message are required"})
        clean=[]
        for msg in messages[-60:]:
            if isinstance(msg,dict) and msg.get("role") in ("system","user","assistant") and isinstance(msg.get("content"),str): clean.append({"role":msg['role'],"content":msg['content'][:30000]})
        if not clean: return send_json(self,400,{"error":"No valid messages"})
        if cid:
            with db() as c:
                exists=c.execute("SELECT id FROM conversations WHERE id=?",(cid,)).fetchone()
                if not exists: return send_json(self,404,{"error":"Conversation not found"})
        else:
            cid=secrets.token_urlsafe(12); now=time.time()
            with db() as c: c.execute("INSERT INTO conversations(id,title,model,created_at,updated_at) VALUES(?,?,?,?,?)",(cid,title_from(next((m['content'] for m in clean if m['role']=='user'),'New conversation')),model,now,now))
        payload={"model":model,"messages":clean,"max_tokens":min(max(int(data.get("max_tokens",1024)),32),4096),"temperature":min(max(float(data.get("temperature",0.7)),0),2),"stream":True}
        req=Request(BIONIC_BASE+"/chat/completions",data=json.dumps(payload).encode(),headers={"Content-Type":"application/json","Accept":"text/event-stream"},method="POST")
        try: upstream=urlopen(req,timeout=300)
        except HTTPError as e: return send_json(self,502,{"error":"Bionic returned an error","detail":e.read().decode("utf-8","replace")[:1500]})
        except (URLError,TimeoutError) as e: return send_json(self,502,{"error":"Could not reach Bionic or generation timed out","detail":str(e)})
        self.send_response(200); self.send_header("Content-Type","text/event-stream; charset=utf-8"); self.send_header("Cache-Control","no-cache, no-transform"); self.send_header("Connection","close"); self.send_header("X-Accel-Buffering","no"); self.end_headers()
        full=[]; usage={}; finish=None; buffer=""
        try:
            while True:
                chunk=upstream.read1(4096)
                if not chunk: break
                buffer+=chunk.decode("utf-8","replace").replace("\r\n","\n").replace("\r","\n")
                while "\n" in buffer:
                    line,buffer=buffer.split("\n",1); line=line.strip()
                    if not line.startswith("data:"): continue
                    raw=line[5:].strip()
                    if raw=="[DONE]": self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush(); continue
                    try: event=json.loads(raw)
                    except Exception: continue
                    if event.get("usage"): usage=event["usage"]
                    choices=event.get("choices") or []
                    if choices:
                        choice=choices[0]; finish=choice.get("finish_reason") or finish; delta=choice.get("delta") or {}
                        content=delta.get("content")
                        if isinstance(content,str) and content:
                            full.append(content); out=json.dumps({"delta":content},ensure_ascii=False).encode(); self.wfile.write(b"data: "+out+b"\n\n"); self.wfile.flush()
            if buffer.strip().startswith("data:"):
                raw=buffer.strip()[5:].strip()
                try:
                    event=json.loads(raw); choices=event.get("choices") or []; delta=(choices[0].get("delta") or {}) if choices else {}; content=delta.get("content")
                    if isinstance(content,str): full.append(content); self.wfile.write(b"data: "+json.dumps({"delta":content},ensure_ascii=False).encode()+b"\n\n")
                except Exception: pass
            answer="".join(full)
            now=time.time()
            with db() as c:
                # Store this turn exactly once, after upstream completes.
                user_msg=next((m['content'] for m in reversed(clean) if m['role']=='user'),"")
                c.execute("INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",(cid,"user",user_msg,now))
                c.execute("INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",(cid,"assistant",answer,now))
                c.execute("UPDATE conversations SET model=?,updated_at=? WHERE id=?",(model,now,cid))
            with LOCK:
                REQUESTS["count"]+=1; REQUESTS["tokens"]+=int(usage.get("total_tokens",0) or 0); REQUESTS["last_request"]=time.strftime("%H:%M:%S")
            meta={"done":True,"conversation_id":cid,"content":answer,"usage":usage,"finish_reason":finish}
            self.wfile.write(b"data: "+json.dumps(meta).encode()+b"\n\n"); self.wfile.flush()
        except (BrokenPipeError,ConnectionResetError): pass
        except Exception as e:
            try: self.wfile.write(b"data: "+json.dumps({"error":"Stream interrupted","detail":str(e)}).encode()+b"\n\n")
            except Exception: pass
        finally:
            upstream.close(); self.close_connection=True


def main():
    init_db(); ensure_password()
    print(f"\nPersonal AI Command Centre {APP_VERSION}")
    print(f"Dashboard bind: http://{HOST}:{PORT}")
    print(f"Bionic API: {BIONIC_BASE}")
    print(f"Database: {DB_PATH}")
    print("Only bind to loopback or the laptop's Tailscale IP. Do not use router port forwarding.")
    try: ThreadingHTTPServer((HOST,PORT),Handler).serve_forever()
    except OSError as e: print(f"Could not start server: {e}"); input("Press Enter to close...")

if __name__=="__main__": main()
