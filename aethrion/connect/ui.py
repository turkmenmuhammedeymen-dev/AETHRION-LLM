"""AETHRION CONNECT management interface (stdlib only; framework-independent ``handle``).

Run:  python -m aethrion.connect.ui   (needs AETHRION_CONNECT_KEY, AETHRION_CONNECT_ADMIN_TOKEN,
AETHRION_CONNECT_USER and the OAuth variables). Bind it behind HTTPS; it listens on 127.0.0.1 by default.

All ``/api`` calls need ``Authorization: Bearer <admin token>`` (header, not cookie, so no CSRF).
The OAuth redirect (``/oauth/callback``) is protected by the single-use ``state`` bound to the user.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from aethrion.connect import build_manager
from aethrion.connect.core import ConnectError, Permission
from aethrion.connect.manager import ConnectManager

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>AETHRION CONNECT</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:15px system-ui,sans-serif;max-width:860px;margin:2rem auto;padding:0 1rem}
.card{border:1px solid #8884;border-radius:8px;padding:1rem;margin:.8rem 0}
button{margin:.2rem;padding:.35rem .7rem}code{background:#8882;padding:0 .3rem}.err{color:#b00}.ok{color:#080}
table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #8883;padding:.25rem;text-align:left;font-size:13px}</style></head>
<body><h1>AETHRION CONNECT</h1><p>Shared integration layer for AETHRION models. Not an AI model.</p>
<p>Admin token: <input id="tok" type="password" size="40"> <button onclick="load()">Load</button></p>
<div id="msg"></div><div id="list"></div><h2>Permissions</h2><div id="perms"></div>
<h2>Activity</h2><label><input type="checkbox" id="errs" onchange="load()"> errors only</label><div id="act"></div>
<script>
const $=id=>document.getElementById(id);
const H=()=>({'Authorization':'Bearer '+$('tok').value,'Content-Type':'application/json'});
async function api(m,p,b){const r=await fetch(p,{method:m,headers:H(),body:b?JSON.stringify(b):undefined});
 const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||r.status);return j}
function el(t,txt,c){const e=document.createElement(t);if(txt!==undefined)e.textContent=txt;if(c)e.className=c;return e}
function say(t,c){$('msg').replaceChildren(el('p',t,c))}
async function load(){try{
 const s=await api('GET','/api/connectors');const l=$('list');l.replaceChildren();
 for(const c of s.connectors){const d=el('div','','card');d.append(el('b',c.name+' '),
  el('span',c.connected?'connected':'not connected',c.connected?'ok':'err'),el('br'));
  d.append(el('small','Tools: '+c.tools.map(t=>t.name+' ['+t.permission+']').join(', ')),el('br'));
  const b=el('button',c.connected?'Disconnect':'Connect');
  b.onclick=()=>c.connected?act(()=>api('POST','/api/connectors/'+c.connector+'/disconnect')):connect(c);d.append(b);l.append(d)}
 const p=await api('GET','/api/permissions');const t=el('table');t.append(Object.assign(el('tr'),{innerHTML:'<th>Model</th><th>Connector</th><th>Permission</th><th></th>'}));
 for(const g of p.grants){const r=el('tr');for(const k of ['principal','connector','permission'])r.append(el('td',g[k]));
  const x=el('button','Revoke');x.onclick=()=>act(()=>api('DELETE','/api/permissions',g));const td=el('td');td.append(x);r.append(td);t.append(r)}
 $('perms').replaceChildren(t);
 const a=await api('GET','/api/activity'+($('errs').checked?'?errors=1':''));const at=el('table');
 for(const e of a.activity){const r=el('tr');r.append(el('td',new Date(e.ts*1000).toLocaleString()),el('td',e.principal),el('td',e.connector+'.'+e.action),el('td',e.outcome,e.outcome==='ok'?'ok':'err'),el('td',e.detail));at.append(r)}
 $('act').replaceChildren(at);say('Loaded','ok')}catch(e){say(e.message,'err')}}
async function act(f){try{await f();await load()}catch(e){say(e.message,'err')}}
async function connect(c){const perms=c.tools.map(t=>t.permission).filter((v,i,a)=>a.indexOf(v)===i);
 const pick=prompt('Permissions to allow for the provider (comma separated). Available: '+perms.join(', '),'read');
 if(!pick)return;const want=pick.split(',').map(s=>s.trim());
 try{if(c.connector==='imap_smtp'){const o={};for(const k of ['imap_host','smtp_host','username','password']){o[k]=prompt(k)||''}
   await api('POST','/api/connectors/imap_smtp/password',o);await load()}
  else{const r=await api('POST','/api/connectors/'+c.connector+'/connect',{permissions:want});location.href=r.url}}catch(e){say(e.message,'err')}}
</script></body></html>"""

_CONNECTOR = re.compile(r"^/api/connectors/([A-Za-z0-9_]{1,64})/(connect|disconnect|password)$")


class ConnectUI:
    def __init__(self, manager: ConnectManager, user_id: str, admin_token: str):
        if len(admin_token) < 24:
            raise ValueError("AETHRION_CONNECT_ADMIN_TOKEN must be at least 24 characters")
        self.manager, self.user_id, self._token = manager, user_id, admin_token

    def _authorized(self, headers: dict) -> bool:
        given = headers.get("authorization", "")
        return given.startswith("Bearer ") and hmac.compare_digest(given[7:].encode(), self._token.encode())

    def handle(self, method: str, target: str, headers: dict, body: bytes = b"") -> tuple[int, dict, bytes]:
        url = urllib.parse.urlsplit(target)
        query = dict(urllib.parse.parse_qsl(url.query))
        security = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store",
                    "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                                               "frame-ancestors 'none'"}
        headers = {k.lower(): v for k, v in headers.items()}
        try:
            if method == "GET" and url.path == "/":
                return 200, {**security, "Content-Type": "text/html; charset=utf-8"}, PAGE.encode()
            if method == "GET" and url.path == "/oauth/callback":
                if "error" in query or not query.get("state") or not query.get("code"):
                    return self._text(400, "Authorization was not completed.", security)
                self.manager.complete_oauth(query["state"], query["code"])
                return 302, {**security, "Location": "/"}, b""
            if not url.path.startswith("/api/"):
                return self._json(404, {"error": "not found"}, security)
            if not self._authorized(headers):
                return self._json(401, {"error": "unauthorized"}, security)
            return self._api(method, url.path, query, body, security)
        except ConnectError as exc:
            return self._json(400, {"error": str(exc)}, security)
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"error": "bad request"}, security)

    def _api(self, method, path, query, body, security):
        data = json.loads(body or b"{}") if body else {}
        u, m = self.user_id, self.manager
        if method == "GET" and path == "/api/connectors":
            return self._json(200, {"connectors": m.status(u)}, security)
        if method == "GET" and path == "/api/permissions":
            return self._json(200, {"grants": m.permissions.listing(u)}, security)
        if method == "GET" and path == "/api/activity":
            return self._json(200, {"activity": m.audit.recent(u, 100, errors_only=query.get("errors") == "1")}, security)
        if method == "POST" and path == "/api/permissions":
            m.permissions.grant(u, data["principal"], data["connector"], data["permissions"])
            m.audit.log(u, "user", data["connector"], "grant", "ok", {"principal": data["principal"], "permissions": data["permissions"]})
            return self._json(200, {"ok": True}, security)
        if method == "DELETE" and path == "/api/permissions":
            n = m.permissions.revoke(u, data["principal"], data["connector"])
            m.audit.log(u, "user", data["connector"], "revoke", "ok", {"principal": data["principal"], "permission": data.get("permission", "*")})
            return self._json(200, {"revoked": n}, security)
        match = _CONNECTOR.match(path)
        if method == "POST" and match:
            cid, action = match.groups()
            if action == "connect":
                url = m.begin_connect(u, cid, [Permission(p) for p in data["permissions"]])
                return self._json(200, {"url": url}, security)
            if action == "disconnect":
                return self._json(200, {"removed": m.disconnect(u, cid)}, security)
            m.connect_password(u, cid, {k: str(v) for k, v in data.items()})
            return self._json(200, {"ok": True}, security)
        return self._json(404, {"error": "not found"}, security)

    @staticmethod
    def _json(status, obj, security):
        return status, {**security, "Content-Type": "application/json"}, json.dumps(obj).encode()

    @staticmethod
    def _text(status, text, security):
        return status, {**security, "Content-Type": "text/plain; charset=utf-8"}, text.encode()


def serve(ui: ConnectUI, host: str = "127.0.0.1", port: int = 8765) -> None:
    class Handler(BaseHTTPRequestHandler):
        def _go(self):
            length = min(int(self.headers.get("Content-Length") or 0), 1_000_000)
            status, headers, body = ui.handle(self.command, self.path, dict(self.headers), self.rfile.read(length))
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = do_DELETE = _go

        def log_message(self, *args):      # request lines may contain OAuth codes: never log them
            pass
    ThreadingHTTPServer((host, port), Handler).serve_forever()


def main() -> int:
    user = os.environ.get("AETHRION_CONNECT_USER", "")
    token = os.environ.get("AETHRION_CONNECT_ADMIN_TOKEN", "")
    if not user or not token:
        print("AETHRION_CONNECT_USER and AETHRION_CONNECT_ADMIN_TOKEN are required")
        return 2
    serve(ConnectUI(build_manager(), user, token), os.environ.get("AETHRION_CONNECT_HOST", "127.0.0.1"),
          int(os.environ.get("AETHRION_CONNECT_PORT", "8765")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
