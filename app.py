#!/usr/bin/env python3
"""Temporary email generator prototype.

- Up to 50 active mailboxes, each valid for 7 days.
- Mail domain is configurable (MAIL_DOMAIN env, default winterautumn.cv).
- Inbound mail arrives via POST /api/inbound (e.g. from a Cloudflare
  Email Worker) guarded by INBOUND_TOKEN env if set.
- Storage: local JSON file next to this script. No external deps.
"""
import json
import os
import random
import string
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote

MAIL_DOMAIN = os.environ.get("MAIL_DOMAIN", "winterautumn.cv")
INBOUND_TOKEN = os.environ.get("INBOUND_TOKEN", "")
PORT = int(os.environ.get("PORT", "8787"))
MAX_ACTIVE = 50
TTL_SECONDS = 7 * 24 * 3600
DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
LOCK = threading.Lock()

WORDS = ["autumn", "winter", "leaf", "snow", "maple", "frost", "ember",
         "willow", "harbor", "meadow", "comet", "orbit", "pixel", "quartz"]


def load():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {"mailboxes": {}, "messages": []}


def save(db):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA_FILE)


def purge(db, now):
    expired = [a for a, m in db["mailboxes"].items() if m["expires_at"] <= now]
    for addr in expired:
        del db["mailboxes"][addr]
    if expired:
        db["messages"] = [m for m in db["messages"] if m["to"] not in expired]
    return expired


def new_address(db):
    for _ in range(200):
        local = (random.choice(WORDS) + "-" + random.choice(WORDS) + "-" +
                 "".join(random.choices(string.digits, k=4)))
        addr = f"{local}@{MAIL_DOMAIN}"
        if addr not in db["mailboxes"]:
            return addr
    raise RuntimeError("could not allocate address")


PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>临时邮箱生成器</title>
<style>
body{font-family:-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background:#171310;color:#f5e9dc;margin:0;padding:24px}
.wrap{max-width:720px;margin:0 auto}
h1{font-size:28px} .sub{color:#c9ab84}
button{background:#e08a3c;color:#1a120b;border:0;border-radius:10px;
padding:10px 18px;font-size:15px;cursor:pointer;font-weight:600}
.card{background:#241c15;border:1px solid #3d2f21;border-radius:14px;
padding:16px;margin:12px 0}
.addr{font-size:17px;font-weight:600;color:#ffc98a;word-break:break-all}
.meta{color:#b99b78;font-size:13px;margin-top:4px}
.msg{border-top:1px solid #3d2f21;padding:10px 0}
.msg b{color:#f0ddc4} .msg pre{white-space:pre-wrap;color:#d8c3a5}
</style></head><body><div class="wrap">
<h1>📮 临时邮箱生成器</h1>
<p class="sub">最多 50 个邮箱 · 每个有效期 7 天 · 到期自动销毁</p>
<button onclick="createBox()">生成新邮箱</button>
<span id="tip" class="meta"></span>
<div id="list"></div>
</div><script>
async function api(path, opts){const r=await fetch(path,opts);return r.json()}
async function createBox(){
  const d=await api('/api/mailboxes',{method:'POST'});
  document.getElementById('tip').textContent=d.error||('已生成 '+d.address);
  load();
}
async function load(){
  const d=await api('/api/mailboxes');
  const el=document.getElementById('list');
  el.innerHTML=d.mailboxes.map(m=>`
    <div class="card"><div class="addr">${m.address}</div>
    <div class="meta">到期：${new Date(m.expires_at*1000).toLocaleString()}
    · ${m.message_count} 封邮件
    <button onclick="showMsgs('${m.address}')">查看收件箱</button>
    <button onclick="navigator.clipboard.writeText('${m.address}')">复制地址</button>
    <a href="https://accounts.google.com/signup" target="_blank"
       style="color:#ffc98a">用此邮箱注册 Google 账号</a></div>
    <div id="msgs-${CSS.escape(m.address)}"></div></div>`).join('')
    || '<p class="sub">还没有邮箱，点上面生成一个。</p>';
}
async function showMsgs(addr){
  const d=await api('/api/mailboxes/'+encodeURIComponent(addr)+'/messages');
  document.getElementById('msgs-'+CSS.escape(addr)).innerHTML=
    d.messages.map(m=>`<div class="msg"><b>${m.subject||'(无主题)'}</b>
    <div class="meta">${m.from} · ${new Date(m.received_at*1000).toLocaleString()}</div>
    <pre>${(m.text||'').replace(/</g,'&lt;')}</pre></div>`).join('')
    || '<p class="meta">收件箱是空的。</p>';
}
load();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self):
        path = urlparse(self.path).path
        now = int(time.time())
        if path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        with LOCK:
            db = load()
            if purge(db, now):
                save(db)
            if path == "/api/mailboxes":
                boxes = []
                for addr, m in sorted(db["mailboxes"].items()):
                    boxes.append({
                        "address": addr,
                        "created_at": m["created_at"],
                        "expires_at": m["expires_at"],
                        "message_count": sum(1 for x in db["messages"]
                                             if x["to"] == addr),
                    })
                self.send_json({"mailboxes": boxes, "max_active": MAX_ACTIVE,
                                "domain": MAIL_DOMAIN})
                return
            prefix = "/api/mailboxes/"
            if path.startswith(prefix) and path.endswith("/messages"):
                addr = unquote(path[len(prefix):-len("/messages")])
                if addr not in db["mailboxes"]:
                    self.send_json({"error": "mailbox not found or expired"}, 404)
                    return
                msgs = [m for m in db["messages"] if m["to"] == addr]
                msgs.sort(key=lambda m: m["received_at"], reverse=True)
                self.send_json({"address": addr, "messages": msgs})
                return
        self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        path = urlparse(self.path).path
        now = int(time.time())
        with LOCK:
            db = load()
            purge(db, now)
            if path == "/api/mailboxes":
                if len(db["mailboxes"]) >= MAX_ACTIVE:
                    save(db)
                    self.send_json(
                        {"error": f"已达到上限 {MAX_ACTIVE} 个，先等旧的到期"}, 409)
                    return
                addr = new_address(db)
                db["mailboxes"][addr] = {"created_at": now,
                                         "expires_at": now + TTL_SECONDS}
                save(db)
                self.send_json({"address": addr, "created_at": now,
                                "expires_at": now + TTL_SECONDS}, 201)
                return
            if path == "/api/inbound":
                if INBOUND_TOKEN and \
                        self.headers.get("X-Inbound-Token") != INBOUND_TOKEN:
                    self.send_json({"error": "bad token"}, 401)
                    return
                data = self.read_json()
                to = (data.get("to") or "").strip().lower()
                if to not in db["mailboxes"]:
                    save(db)
                    self.send_json({"error": "unknown or expired mailbox"}, 404)
                    return
                db["messages"].append({
                    "to": to,
                    "from": data.get("from", ""),
                    "subject": data.get("subject", ""),
                    "text": data.get("text", ""),
                    "received_at": now,
                })
                save(db)
                self.send_json({"ok": True}, 201)
                return
        self.send_json({"error": "not found"}, 404)


if __name__ == "__main__":
    print(f"temp-mail listening on :{PORT}, domain @{MAIL_DOMAIN}, "
          f"max {MAX_ACTIVE} boxes, TTL 7d")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
