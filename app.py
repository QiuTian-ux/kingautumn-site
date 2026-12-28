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
import secrets
import threading
import time
import urllib.request
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, unquote

MAIL_DOMAIN = os.environ.get("MAIL_DOMAIN", "winterautumn.cv")
INBOUND_TOKEN = os.environ.get("INBOUND_TOKEN", "")
GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "")
SUPER_LOCAL = os.environ.get("SUPER_LOCAL", "winter")
SESSION_TTL = 30 * 24 * 3600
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
            db = json.load(f)
    else:
        db = {"mailboxes": {}, "messages": []}
    db.setdefault("users", {})
    db.setdefault("sessions", {})
    super_addr = f"{SUPER_LOCAL}@{MAIL_DOMAIN}"
    if super_addr not in db["mailboxes"]:
        db["mailboxes"][super_addr] = {
            "created_at": int(time.time()), "expires_at": 4102444800,
            "permanent": True, "owner": "winter"}
    return db


def save(db):
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    os.replace(tmp, DATA_FILE)


def purge(db, now):
    expired = [a for a, m in db["mailboxes"].items()
               if not m.get("permanent") and m["expires_at"] <= now]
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
<title>WinterMail · 临时邮箱</title>
<script src="https://accounts.google.com/gsi/client" async defer></script>
<style>
:root{--bg:#f6f8fc;--panel:#fff;--line:#e1e6ef;--text:#202124;--muted:#5f6368;
--blue:#1a73e8;--blue-dark:#1557b0;--hover:#f0f4f9;--active:#d3e3fd;--chip:#e8f0fe}
*{box-sizing:border-box}body{margin:0;font-family:-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
background:var(--bg);color:var(--text);height:100vh;display:flex;flex-direction:column}
header{height:64px;display:flex;align-items:center;gap:16px;padding:0 20px;background:var(--bg)}
.logo{font-size:22px;font-weight:600;display:flex;align-items:center;gap:10px;white-space:nowrap}
.logo .mark{width:38px;height:38px;border-radius:10px;background:linear-gradient(135deg,#f9ab78,#e8710a);
display:flex;align-items:center;justify-content:center;font-size:20px}
.search{flex:1;max-width:640px;display:flex;align-items:center;gap:8px;background:#eaf1fb;
border-radius:24px;padding:10px 18px}
.search input{border:0;background:transparent;outline:0;font-size:15px;width:100%}
.domain{color:var(--muted);font-size:14px;white-space:nowrap}
main{flex:1;display:grid;grid-template-columns:280px 380px 1fr;gap:0;min-height:0;padding:0 12px 12px}
aside,.list,.reader{background:var(--panel);border:1px solid var(--line);min-height:0;overflow:auto}
aside{border-radius:16px 0 0 16px;padding:16px 12px}
.list{border-left:0}.reader{border-left:0;border-radius:0 16px 16px 0;padding:24px 28px}
.compose{width:100%;background:#c2e7ff;border:0;border-radius:16px;padding:14px;font-size:15px;
font-weight:600;cursor:pointer;margin-bottom:18px}
.compose:hover{box-shadow:0 1px 4px rgba(0,0,0,.25)}
.nav{padding:8px 12px;border-radius:0 20px 20px 0;font-size:14px;color:var(--muted)}
.nav b{color:var(--text)}
h3{font-size:12px;letter-spacing:.08em;color:var(--muted);margin:18px 12px 8px;text-transform:uppercase}
.box{padding:10px 12px;border-radius:12px;cursor:pointer;margin-bottom:4px}
.box:hover{background:var(--hover)}.box.sel{background:var(--active)}
.box .a{font-size:14px;font-weight:600;word-break:break-all}
.box .m{font-size:12px;color:var(--muted);margin-top:3px;display:flex;justify-content:space-between}
.badge{background:var(--chip);color:var(--blue-dark);border-radius:10px;padding:0 7px;font-weight:600}
.toolbar{display:flex;align-items:center;gap:8px;padding:12px 16px;border-bottom:1px solid var(--line);
position:sticky;top:0;background:var(--panel);z-index:2}
.toolbar .title{font-weight:600;flex:1;word-break:break-all}
button.ghost{background:transparent;border:1px solid var(--line);border-radius:18px;
padding:6px 14px;cursor:pointer;font-size:13px}
button.ghost:hover{background:var(--hover)}
button.primary{background:var(--blue);color:#fff;border:0;border-radius:18px;padding:7px 16px;cursor:pointer}
.msg{display:flex;gap:12px;padding:14px 16px;border-bottom:1px solid #eef1f6;cursor:pointer}
.msg:hover{background:var(--hover)}.msg.sel{background:#e8f0fe}
.avatar{width:38px;height:38px;border-radius:50%;background:#7b1fa2;color:#fff;flex:none;
display:flex;align-items:center;justify-content:center;font-weight:600}
.msg .from{font-size:14px;font-weight:600;display:flex;justify-content:space-between;gap:8px}
.msg .time{font-size:12px;color:var(--muted);font-weight:400;white-space:nowrap}
.msg .subj{font-size:14px;margin-top:2px}
.msg .prev{font-size:13px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:280px}
.empty{padding:48px 24px;text-align:center;color:var(--muted)}
.empty .big{font-size:44px;margin-bottom:12px}
.reader h2{margin:0 0 16px;font-size:22px;font-weight:500}
.rmeta{display:flex;gap:12px;align-items:center;border-bottom:1px solid var(--line);padding-bottom:16px}
.rmeta .who{flex:1}.rmeta .who b{display:block}.rmeta .who span{color:var(--muted);font-size:13px}
.rbody{white-space:pre-wrap;line-height:1.7;padding-top:20px;font-size:15px}
.chip{display:inline-block;background:var(--chip);color:var(--blue-dark);border-radius:12px;
padding:3px 10px;font-size:12px;margin-right:6px}
#toast{position:fixed;left:24px;bottom:24px;background:#202124;color:#fff;border-radius:8px;
padding:12px 18px;font-size:14px;opacity:0;transition:.25s;pointer-events:none}
#toast.show{opacity:1}
a.glink{color:var(--blue);text-decoration:none;font-size:13px}
a.gbtn{background:var(--blue);color:#fff;text-decoration:none;font-size:13px;font-weight:600;
border-radius:18px;padding:7px 14px;white-space:nowrap}
a.gbtn:hover{background:var(--blue-dark)}
@media(max-width:900px){
  body{height:100dvh}
  header{height:auto;flex-wrap:wrap;gap:8px 10px;padding:10px 12px 8px}
  .logo{font-size:19px}.logo .mark{width:32px;height:32px;font-size:17px}
  #account{margin-left:auto}
  .search{order:3;flex:1 1 100%;max-width:none;padding:9px 14px}
  .domain{display:none}
  main{display:flex;flex-direction:column;padding:0 10px 10px;gap:10px;overflow:hidden}
  aside{flex:none;border-radius:16px;padding:12px}
  aside .nav{display:none}
  .compose{margin-bottom:10px;padding:12px}
  aside h3{margin:4px 2px 8px}
  #boxes{display:flex;gap:8px;overflow-x:auto;padding-bottom:6px;scroll-snap-type:x mandatory;
    -webkit-overflow-scrolling:touch}
  .box{min-width:248px;max-width:248px;border:1px solid var(--line);margin:0;scroll-snap-align:start}
  .box.sel{border-color:var(--blue)}
  .list{flex:1;border-left:1px solid var(--line);border-radius:16px}
  .toolbar{flex-wrap:wrap;padding:10px 12px}
  .toolbar .title{flex:1 1 100%;font-size:14px}
  .msg{padding:12px}
  .msg .prev{max-width:none}
  .reader{position:fixed;inset:0;z-index:50;border:0;border-radius:0;padding:18px;
    transform:translateX(100%);transition:transform .25s ease}
  body.reading .reader{transform:none}
  #toast{left:16px;right:16px;bottom:16px;text-align:center}
}
.backbtn{display:none;background:transparent;border:1px solid var(--line);border-radius:18px;
  padding:7px 16px;cursor:pointer;font-size:14px}
@media(max-width:900px){.backbtn{display:inline-block}}
</style></head><body>
<header>
  <div class="logo"><span class="mark">🍂</span>WinterMail</div>
  <div class="search">🔍<input id="q" placeholder="搜索邮箱或邮件" oninput="render()"></div>
  <div class="domain" id="domain"></div><div id="account"></div>
</header>
<main>
  <aside>
    <button class="compose" onclick="createBox()">✏️ 生成新邮箱</button>
    <div class="nav">📥 <b>收件箱</b> · 临时邮箱</div>
    <div class="nav">⏳ 每个邮箱有效期 7 天</div>
    <div class="nav">🧹 到期自动销毁</div>
    <h3>我的邮箱 <span id="count"></span></h3>
    <div id="boxes"></div>
  </aside>
  <section class="list">
    <div class="toolbar"><span class="title" id="listTitle">收件箱</span>
      <button class="ghost" onclick="loadAll()">↻ 刷新</button></div>
    <div id="msgs"></div>
  </section>
  <section class="reader" id="reader">
    <div class="empty"><div class="big">📬</div>选择一封邮件查看<br>
    <span style="font-size:13px">生成的邮箱可用于注册 Google 等账号，验证码会显示在这里</span></div>
  </section>
</main>
<div id="toast"></div>
<script>
let boxes=[],msgs=[],selAddr=null,selMsg=-1,domain='';
const $=id=>document.getElementById(id);
const esc=s=>(s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function toast(t){const e=$('toast');e.textContent=t;e.classList.add('show');
  setTimeout(()=>e.classList.remove('show'),2200)}
async function api(p,o){const r=await fetch(p,o);return r.json()}
function remain(ts){const s=ts-Date.now()/1000;if(s<=0)return'已到期';
  const d=Math.floor(s/86400),h=Math.floor(s%86400/3600);
  return d>0?('剩 '+d+' 天 '+h+' 小时'):('剩 '+h+' 小时')}
function fmt(ts){const d=new Date(ts*1000),now=new Date();
  return d.toDateString()===now.toDateString()
    ?d.toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})
    :d.toLocaleDateString([],{month:'numeric',day:'numeric'})}
async function loadAll(){
  const d=await api('/api/mailboxes');boxes=d.mailboxes;domain=d.domain;
  $('domain').textContent='@'+domain+' · 最多 '+d.max_active+' 个';
  if(!selAddr&&boxes.length)selAddr=boxes[0].address;
  if(selAddr&&!boxes.find(b=>b.address===selAddr))selAddr=boxes[0]?.address||null;
  await loadMsgs();render();
}
async function loadMsgs(){
  if(!selAddr){msgs=[];return}
  const d=await api('/api/mailboxes/'+encodeURIComponent(selAddr)+'/messages');
  msgs=d.messages||[];
}
async function createBox(){
  const d=await api('/api/mailboxes',{method:'POST'});
  if(d.error){toast(d.error);return}
  selAddr=d.address;toast('已生成 '+d.address);await loadAll();
}
async function pick(addr){selAddr=addr;selMsg=-1;closeReader();await loadMsgs();render()}
function render(){
  const q=$('q').value.trim().toLowerCase();
  $('count').textContent='('+boxes.length+')';
  $('boxes').innerHTML=boxes.filter(b=>!q||b.address.includes(q)).map(b=>`
    <div class="box ${b.address===selAddr?'sel':''}" onclick="pick('${b.address}')">
      <div class="a">${esc(b.address)}</div>
      <div class="m"><span>${b.permanent?'⭐ 超级邮箱 · 永久':remain(b.expires_at)}</span>
      <span class="badge">${b.message_count}</span></div>
      <div style="margin-top:6px;display:flex;gap:6px">
        <button class="ghost" onclick="event.stopPropagation();navigator.clipboard.writeText('${b.address}');toast('已复制 ${b.address}')">复制</button>
        <a class="gbtn" href="https://accounts.google.com/signup" target="_blank"
           onclick="event.stopPropagation();navigator.clipboard.writeText('${b.address}');toast('地址已复制，粘贴到 Google 注册页')">注册 Google</a>
        <a class="gbtn" style="background:#0082fb" href="https://www.facebook.com/reg/" target="_blank"
           onclick="event.stopPropagation();navigator.clipboard.writeText('${b.address}');toast('地址已复制，粘贴到 Meta 注册页')">注册 Meta</a>
      </div></div>`).join('')
    ||'<div class="empty">还没有邮箱<br>点上方生成一个</div>';
  $('listTitle').textContent=selAddr||'收件箱';
  const list=msgs.filter(m=>!q||(m.subject+m.from+m.text).toLowerCase().includes(q));
  $('msgs').innerHTML=(selAddr?`<div class="toolbar" style="border-bottom:1px solid #eef1f6">
      <button class="ghost" onclick="copyAddr()">复制地址</button>
      <a class="gbtn" href="https://accounts.google.com/signup" target="_blank" onclick="copyAddr()">注册 Google</a>
      <a class="gbtn" style="background:#0082fb" href="https://www.facebook.com/reg/" target="_blank" onclick="copyAddr()">注册 Meta</a>
      ${(boxes.find(b=>b.address===selAddr)||{}).permanent?'':'<button class="ghost" onclick="delBox()">删除邮箱</button>'}</div>`:'')
    +(list.map((m,i)=>`
    <div class="msg ${i===selMsg?'sel':''}" onclick="openMsg(${i})">
      <div class="avatar">${esc((m.from||'?')[0].toUpperCase())}</div>
      <div style="min-width:0;flex:1">
        <div class="from"><span>${esc(m.from||'未知发件人')}</span>
        <span class="time">${fmt(m.received_at)}</span></div>
        <div class="subj">${esc(m.subject||'(无主题)')}</div>
        <div class="prev">${esc(m.text||'')}</div>
      </div></div>`).join('')
    ||'<div class="empty"><div class="big">📭</div>收件箱是空的<br><span style="font-size:13px">把地址填到注册页面，验证码会来到这里</span></div>');
}
function openMsg(i){
  selMsg=i;const m=msgs[i];render();document.body.classList.add('reading');
  $('reader').innerHTML=`<button class="backbtn" onclick="closeReader()">← 返回列表</button><h2>${esc(m.subject||'(无主题)')}</h2>
    <div class="rmeta"><div class="avatar">${esc((m.from||'?')[0].toUpperCase())}</div>
    <div class="who"><b>${esc(m.from||'未知发件人')}</b>
    <span>发送至 ${esc(selAddr)} · ${new Date(m.received_at*1000).toLocaleString()}</span></div>
    <span class="chip">临时邮箱</span></div>
    <div class="rbody">${esc(m.text||'')}</div>`;
}
function closeReader(){document.body.classList.remove('reading')}
function copyAddr(){navigator.clipboard.writeText(selAddr);toast('已复制 '+selAddr)}
async function delBox(){
  if(!confirm('删除 '+selAddr+'？邮件会一起销毁。'))return;
  await api('/api/mailboxes/'+encodeURIComponent(selAddr),{method:'DELETE'});
  selAddr=null;selMsg=-1;toast('已删除');await loadAll();
}

let me=null;
async function initAccount(){
  const cfg=await api('/api/config');
  const m=await api('/api/me');me=m.user;
  const el=$('account');
  if(me){
    el.innerHTML=`<span style="font-size:14px;margin-right:8px">${esc(me.name||me.email)}</span>
      <button class="ghost" onclick="logout()">退出</button>`;
  }else if(cfg.google_client_id){
    el.innerHTML='<button class="ghost" id="glogin">Google 登录</button><span id="gbtn" style="display:none"></span>';
    const startGoogle=()=>{
      if(!window.google||!google.accounts||!google.accounts.id)return false;
      google.accounts.id.initialize({client_id:cfg.google_client_id,
        callback:async r=>{
          const d=await api('/api/auth/google',{method:'POST',
            headers:{'Content-Type':'application/json'},
            body:JSON.stringify({credential:r.credential})});
          if(d.error){toast(d.error);return}
          toast('已登录 '+(d.user.name||d.user.email));selAddr=null;await initAccount();await loadAll();
        }});
      google.accounts.id.renderButton($('gbtn'),
        {theme:'outline',size:'medium',text:'signin_with',shape:'pill'});
      $('gbtn').style.display='block';
      const b=$('glogin');if(b)b.remove();
      return true;
    };
    if(!startGoogle()){
      let tries=0;const iv=setInterval(()=>{if(startGoogle()||++tries>50)clearInterval(iv)},200);
      const b=$('glogin');
      if(b)b.onclick=()=>toast('Google 登录组件加载中，稍后再点');
    }
  }else{
    el.innerHTML='<button class="ghost" id="loginPending">Google 登录</button>';
    document.getElementById('loginPending').onclick=()=>toast('Google 登录待配置 OAuth 客户端');
  }
}
async function logout(){await api('/api/auth/logout',{method:'POST'});selAddr=null;await initAccount();await loadAll()}
initAccount();
loadAll();setInterval(loadAll,30000);
</script></body></html>
"""




class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, obj, code=200, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def current_user(self, db):
        cookie = self.headers.get("Cookie") or ""
        token = ""
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("session="):
                token = part[len("session="):]
        sess = db.get("sessions", {}).get(token)
        if not sess or sess["expires_at"] <= int(time.time()):
            return None
        return db.get("users", {}).get(sess["sub"])

    def visible(self, box, user):
        if box.get("permanent"):
            return True
        owner = box.get("owner")
        if user:
            return owner == user["sub"] or owner is None
        return owner is None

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
            if path == "/api/config":
                self.send_json({"google_client_id": GOOGLE_CLIENT_ID,
                                "domain": MAIL_DOMAIN})
                return
            if path == "/api/me":
                self.send_json({"user": self.current_user(db)})
                return
            if path == "/api/mailboxes":
                user = self.current_user(db)
                boxes = []
                for addr, m in sorted(db["mailboxes"].items(),
                                      key=lambda kv: (not kv[1].get("permanent"), kv[0])):
                    if not self.visible(m, user):
                        continue
                    boxes.append({
                        "address": addr,
                        "created_at": m["created_at"],
                        "expires_at": m["expires_at"],
                        "permanent": bool(m.get("permanent")),
                        "message_count": sum(1 for x in db["messages"]
                                             if x["to"] == addr),
                    })
                self.send_json({"mailboxes": boxes, "max_active": MAX_ACTIVE,
                                "domain": MAIL_DOMAIN})
                return
            prefix = "/api/mailboxes/"
            if path.startswith(prefix) and path.endswith("/messages"):
                addr = unquote(path[len(prefix):-len("/messages")])
                if addr not in db["mailboxes"] or \
                        not self.visible(db["mailboxes"][addr],
                                         self.current_user(db)):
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
            if path == "/api/auth/google":
                if not GOOGLE_CLIENT_ID:
                    self.send_json({"error": "Google 登录尚未配置"}, 501)
                    return
                cred = (self.read_json().get("credential") or "")
                try:
                    url = ("https://oauth2.googleapis.com/tokeninfo?id_token="
                           + urllib.parse.quote(cred))
                    with urllib.request.urlopen(url, timeout=10) as r:
                        info = json.loads(r.read().decode())
                except Exception:
                    self.send_json({"error": "Google 登录验证失败"}, 401)
                    return
                if info.get("aud") != GOOGLE_CLIENT_ID or not info.get("sub"):
                    self.send_json({"error": "Google 登录验证失败"}, 401)
                    return
                user = {"sub": info["sub"], "email": info.get("email", ""),
                        "name": info.get("name", ""),
                        "picture": info.get("picture", "")}
                db["users"][user["sub"]] = user
                token = secrets.token_urlsafe(32)
                db["sessions"][token] = {"sub": user["sub"],
                                         "expires_at": now + SESSION_TTL}
                save(db)
                self.send_json({"user": user}, headers={
                    "Set-Cookie": f"session={token}; Path=/; HttpOnly; "
                                  f"Secure; SameSite=Lax; Max-Age={SESSION_TTL}"})
                return
            if path == "/api/auth/logout":
                cookie = self.headers.get("Cookie") or ""
                for part in cookie.split(";"):
                    part = part.strip()
                    if part.startswith("session="):
                        db["sessions"].pop(part[len("session="):], None)
                save(db)
                self.send_json({"ok": True}, headers={
                    "Set-Cookie": "session=; Path=/; HttpOnly; Secure; "
                                  "SameSite=Lax; Max-Age=0"})
                return
            if path == "/api/mailboxes":
                user = self.current_user(db)
                mine = [m for m in db["mailboxes"].values()
                        if not m.get("permanent")
                        and m.get("owner") == (user["sub"] if user else None)]
                if len(mine) >= MAX_ACTIVE:
                    save(db)
                    self.send_json(
                        {"error": f"已达到上限 {MAX_ACTIVE} 个，先等旧的到期"}, 409)
                    return
                addr = new_address(db)
                db["mailboxes"][addr] = {
                    "created_at": now, "expires_at": now + TTL_SECONDS,
                    "owner": user["sub"] if user else None}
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



    def do_DELETE(self):
        path = urlparse(self.path).path
        prefix = "/api/mailboxes/"
        if path.startswith(prefix):
            addr = unquote(path[len(prefix):])
            with LOCK:
                db = load()
                box = db["mailboxes"].get(addr)
                if box and not box.get("permanent") and \
                        self.visible(box, self.current_user(db)):
                    del db["mailboxes"][addr]
                    db["messages"] = [m for m in db["messages"] if m["to"] != addr]
                    save(db)
                    self.send_json({"ok": True})
                    return
            self.send_json({"error": "mailbox not found"}, 404)
            return
        self.send_json({"error": "not found"}, 404)

if __name__ == "__main__":
    print(f"temp-mail listening on :{PORT}, domain @{MAIL_DOMAIN}, "
          f"max {MAX_ACTIVE} boxes, TTL 7d")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
