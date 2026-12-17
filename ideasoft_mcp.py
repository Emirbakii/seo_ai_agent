# -*- coding: utf-8 -*-
"""IdeaSoft resmi Admin MCP Server istemcisi (https://mcp.myideasoft.com/mcp).

Sunucu bilgileri (ideasoft.dev/tr/mcp/* ve sunucunun kendi OAuth metadata'sından doğrulandı, 2026-12-16):
- Taşıma: Streamable HTTP, durumsuz. JSON-RPC 2.0, tek POST /mcp.
- Kimlik: OAuth 2.1 + PKCE (S256), dinamik istemci kaydı (/oauth/register), kapsam: "mcp offline_access".
  Yetkilendirme sırasında IdeaSoft'un bağlan sayfasında mağaza adresi + panelden (Entegrasyonlar > API > Ekle)
  alınan Client ID / Client Secret girilir. Bu bilgiler ajana hiç gelmez; ajan yalnız MCP token'ını saklar.
- Araçlar: searchEndpoints(query, method), getEndpointSchema(operation, field),
  readApi(path, query)  -> yalnız GET, yanıt en çok 100.000 bayt,
  writeApi(method, path, query, body) -> POST/PUT/DELETE, mağaza verisini DEĞİŞTİRİR,
  getCurrentDateTime().
- Sınır: mağaza başına dakikada 40 istek (429 + Retry-After). 60 gün kullanılmayan bağlantı sona erer.

Bu modül, seo_agent.Ideasoft ile aynı arayüzü (req / list) sunar; böylece onay, yedek, çakışma kontrolü ve
geri okuma doğrulaması aynen çalışır. Yazmalar yalnızca seo_agent'in onay akışından geçer.
"""
import base64
import hashlib
import http.server
import json
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser

import requests

DEFAULT_URL = "https://mcp.myideasoft.com/mcp"
PROTOCOL_VERSION = "2025-06-18"
MIN_INTERVAL = 1.6  # 40 istek/dk sınırının altında kalmak için


class McpError(RuntimeError):
    pass


def _b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


class IdeasoftMCP:
    def __init__(self, cfg, token_path):
        mc = (cfg.get("ideasoft") or {}).get("mcp") or {}
        self.url = mc.get("url") or DEFAULT_URL
        self.page_size = int(mc.get("page_size") or 20)
        self.origin = "{0.scheme}://{0.netloc}".format(urllib.parse.urlparse(self.url))
        self.token_path = token_path
        self.state = self._load()
        self._last = 0.0
        self._rid = 0
        self._inited = False

    # ---------- token deposu ----------
    def _load(self):
        try:
            return json.load(open(self.token_path, encoding="utf-8"))
        except Exception:
            return {}

    def _save(self):
        os.makedirs(os.path.dirname(self.token_path), exist_ok=True)
        tmp = self.token_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.state, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.token_path)

    def logged_in(self):
        return bool(self.state.get("access_token"))

    # ---------- OAuth 2.1 ----------
    def _meta(self):
        r = requests.get(self.origin + "/.well-known/oauth-authorization-server", timeout=20)
        r.raise_for_status()
        return r.json()

    def login(self, port=8766, timeout=300):
        """Tarayıcıda IdeaSoft bağlan/onay sayfasını açar, localhost'a dönen kodu token'a çevirir."""
        meta = self._meta()
        redirect = f"http://127.0.0.1:{port}/callback"
        client = self.state.get("client") or {}
        if client.get("redirect_uri") != redirect:
            r = requests.post(meta["registration_endpoint"], json={
                "client_name": "Kamusolar SEO Ajani", "redirect_uris": [redirect],
                "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
                "token_endpoint_auth_method": "none", "scope": "mcp offline_access"}, timeout=30)
            if r.status_code >= 400:
                raise McpError(f"istemci kaydı başarısız: HTTP {r.status_code} {r.text[:200]}")
            client = {**r.json(), "redirect_uri": redirect}
            self.state["client"] = client
            self._save()

        verifier = _b64url(secrets.token_bytes(32))
        challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
        st = secrets.token_urlsafe(16)
        auth_url = meta["authorization_endpoint"] + "?" + urllib.parse.urlencode({
            "response_type": "code", "client_id": client["client_id"], "redirect_uri": redirect,
            "scope": "mcp offline_access", "state": st, "code_challenge": challenge,
            "code_challenge_method": "S256", "resource": self.url})

        got = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query))
                if urllib.parse.urlparse(self.path).path != "/callback":
                    self.send_response(404); self.end_headers(); return
                got.update(q)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                ok = "code" in q and q.get("state") == st
                self.wfile.write(("<h3>IdeaSoft MCP bağlantısı " + ("tamamlandı. Bu sekmeyi kapatabilirsiniz." if ok
                                  else "başarısız: " + q.get("error", "bilinmeyen hata")) + "</h3>").encode())

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", port), H)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        print("Tarayıcıda IdeaSoft bağlantı sayfası açılıyor. Açılmazsa bu adresi kopyalayın:\n  " + auth_url)
        print("Orada mağaza adresinizi (magaza.myideasoft.com) ve panelden aldığınız API Client ID/Secret'ı girip onaylayın.")
        webbrowser.open(auth_url)
        t0 = time.time()
        while "code" not in got and "error" not in got and time.time() - t0 < timeout:
            time.sleep(0.3)
        srv.shutdown()
        if got.get("state") != st or "code" not in got:
            raise McpError("yetkilendirme tamamlanmadı: " + (got.get("error_description") or got.get("error") or "zaman aşımı"))

        r = requests.post(meta["token_endpoint"], data={
            "grant_type": "authorization_code", "code": got["code"], "redirect_uri": redirect,
            "client_id": client["client_id"], "code_verifier": verifier, "resource": self.url}, timeout=30)
        if r.status_code >= 400:
            raise McpError(f"token alınamadı: HTTP {r.status_code} {r.text[:200]}")
        self._store_token(r.json())
        return True

    def _store_token(self, tok):
        self.state["access_token"] = tok["access_token"]
        if tok.get("refresh_token"):
            self.state["refresh_token"] = tok["refresh_token"]
        self.state["expires_at"] = time.time() + int(tok.get("expires_in") or 3600) - 60
        self._save()

    def refresh(self):
        rt, client = self.state.get("refresh_token"), self.state.get("client") or {}
        if not rt or not client.get("client_id"):
            return False
        try:
            r = requests.post(self._meta()["token_endpoint"], data={
                "grant_type": "refresh_token", "refresh_token": rt, "client_id": client["client_id"],
                "resource": self.url}, timeout=30)
        except Exception:
            return False
        if r.status_code != 200:
            return False
        self._store_token(r.json())
        return True

    def logout(self):
        self.state = {}
        if os.path.exists(self.token_path):
            os.remove(self.token_path)

    # ---------- JSON-RPC ----------
    def _post(self, payload):
        if not self.logged_in():
            raise McpError("IdeaSoft MCP'ye bağlı değilsiniz: önce 'python seo_agent.py mcp-login'")
        if time.time() > self.state.get("expires_at", 0):
            self.refresh()
        for attempt in range(4):
            wait = MIN_INTERVAL - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
            r = requests.post(self.url, json=payload, timeout=60, headers={
                "Authorization": f"Bearer {self.state['access_token']}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json", "MCP-Protocol-Version": PROTOCOL_VERSION})
            if r.status_code == 401 and attempt == 0 and self.refresh():
                continue
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After") or 15))
                continue
            break
        if r.status_code == 401:
            raise McpError("MCP oturumu geçersiz/süresi dolmuş: 'python seo_agent.py mcp-login' ile yeniden bağlanın")
        if r.status_code == 403:
            raise McpError("token 'mcp' kapsamını taşımıyor (403): yeniden bağlanın")
        if r.status_code == 202 or not r.content:
            return None
        if r.status_code >= 400:
            raise McpError(f"MCP HTTP {r.status_code}: {r.text[:300]}")
        return self._parse(r)

    @staticmethod
    def _parse(r):
        if "text/event-stream" in (r.headers.get("Content-Type") or ""):
            msg = None
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    try:
                        d = json.loads(line[5:].strip())
                    except ValueError:
                        continue
                    if "result" in d or "error" in d:
                        msg = d
            return msg
        return r.json()

    def rpc(self, method, params=None):
        if not self._inited and method != "initialize":
            self._inited = True
            try:  # durumsuz sunucularda zorunlu değil; destekleniyorsa el sıkışması yapılır
                self.rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                        "clientInfo": {"name": "kamusolar-seo-agent", "version": "1.0"}})
                self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
            except McpError:
                pass
        self._rid += 1
        d = self._post({"jsonrpc": "2.0", "id": self._rid, "method": method, "params": params or {}})
        if d is None:
            return None
        if d.get("error"):
            raise McpError(f"{method}: {d['error'].get('message')} {d['error'].get('data') or ''}".strip())
        return d.get("result")

    def tools(self):
        return (self.rpc("tools/list") or {}).get("tools", [])

    def call(self, name, args=None):
        res = self.rpc("tools/call", {"name": name, "arguments": args or {}}) or {}
        if res.get("structuredContent") is not None:
            out = res["structuredContent"]
        else:
            txt = "\n".join(c.get("text", "") for c in res.get("content", []) if c.get("type") == "text")
            try:
                out = json.loads(txt) if txt.strip() else {}
            except ValueError:
                out = txt
        if res.get("isError"):
            raise McpError(f"{name} hata döndü: {str(out)[:400]}")
        return out

    # ---------- seo_agent.Ideasoft ile aynı arayüz ----------
    def req(self, method, path, params=None, json=None, **_):
        method = method.upper()
        if method == "GET":
            args = {"path": path}
            if params:
                args["query"] = params
            return self.call("readApi", args)
        args = {"method": method, "path": path}
        if params:
            args["query"] = params
        if json is not None:
            args["body"] = json
        return self.call("writeApi", args)

    def list(self, res, page_size=None):
        """Tüm sayfaları okur. readApi yanıtı en çok 100 KB olduğundan sayfa küçük tutulur (açıklamalı ürünler büyüktür)."""
        from seo_agent import items_of  # döngüsel içe aktarmayı önlemek için geç yüklenir
        size = page_size or self.page_size
        out, page = [], 1
        while True:
            raw = self.req("GET", res, params={"limit": size, "page": page})
            if isinstance(raw, str):  # JSON değil = kesilmiş/bozuk yanıt; sessizce eksik liste dönmesin
                if size > 5:
                    size = max(5, size // 2)
                    out, page = [], 1
                    continue
                raise McpError(f"{res} okunamadı (yanıt JSON değil, 100 KB sınırı olabilir): {raw[:150]}")
            chunk = items_of(raw)
            if not chunk:
                return out
            out += chunk
            if len(chunk) < size or page >= 500:
                return out
            page += 1

    # ---------- keşif ----------
    def search(self, query, method=None):
        args = {"query": query}
        if method:
            args["method"] = method
        return self.call("searchEndpoints", args)

    def schema(self, operation, field=None):
        args = {"operation": operation}
        if field:
            args["field"] = field
        return self.call("getEndpointSchema", args)
