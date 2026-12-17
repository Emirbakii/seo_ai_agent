# -*- coding: utf-8 -*-
"""Google Search Console (Search Analytics API) istemcisi: sayfa x sorgu verisini çeker ve yerelde saklar.

Kimlik (ikisinden biri):
  A) OAuth masaüstü istemcisi (önerilen, tek kişi için en kolayı):
     Google Cloud Console > API'ler > "Google Search Console API"yi etkinleştir > Kimlik bilgileri >
     OAuth istemci kimliği > Uygulama türü "Masaüstü uygulaması". .env'e:
        GSC_CLIENT_ID=...   GSC_CLIENT_SECRET=...
     (yoksa GOOGLE_ADS_CLIENT_ID/SECRET denenir; aynı istemci masaüstü türündeyse çalışır)
     Sonra: python seo_agent.py gsc-login   -> tarayıcıda Google onayı, yenileme token'ı data/.gsc-token.json'a yazılır.
  B) Hizmet hesabı: GSC_SERVICE_ACCOUNT_FILE=/yol/anahtar.json  (+ pip install google-auth) ve hizmet hesabının
     e-postasını Search Console > Ayarlar > Kullanıcılar ve izinler'e "Kısıtlı" kullanıcı olarak ekleyin.
Yetki kapsamı yalnız okuma: https://www.googleapis.com/auth/webmasters.readonly

config.json > gsc.site_url: "sc-domain:kamusolar.com" (alan adı mülkü) ya da "https://www.kamusolar.com/" (URL öneki mülkü).
"""
import base64
import datetime as dt
import hashlib
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.parse
import webbrowser
import requests

SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://searchconsole.googleapis.com/webmasters/v3"


def _client(env=os.environ):
    cid = env.get("GSC_CLIENT_ID") or env.get("GOOGLE_ADS_CLIENT_ID")
    sec = env.get("GSC_CLIENT_SECRET") or env.get("GOOGLE_ADS_CLIENT_SECRET")
    return cid, sec


class GSC:
    def __init__(self, cfg, token_path, cache_path):
        g = cfg.get("gsc") or {}
        self.site = g.get("site_url") or ""
        self.days = int(g.get("days") or 90)
        self.token_path, self.cache_path = token_path, cache_path
        self.sa_file = os.environ.get("GSC_SERVICE_ACCOUNT_FILE") or g.get("service_account_file")
        self._access, self._exp = None, 0

    # ---------- durum
    def configured(self):
        if not self.site:
            return False
        if self.sa_file and os.path.exists(self.sa_file):
            return True
        return os.path.exists(self.token_path) and all(_client())

    def why_not(self):
        if not self.site:
            return "config.json > gsc.site_url boş (ör. 'sc-domain:kamusolar.com')"
        if self.sa_file:
            return f"hizmet hesabı dosyası yok: {self.sa_file}"
        if not all(_client()):
            return ".env içinde GSC_CLIENT_ID / GSC_CLIENT_SECRET yok"
        return "henüz giriş yapılmadı: python seo_agent.py gsc-login"

    # ---------- kimlik
    def login(self, port=8767, timeout=300):
        cid, sec = _client()
        if not (cid and sec):
            raise RuntimeError(".env içinde GSC_CLIENT_ID ve GSC_CLIENT_SECRET gerekli (Masaüstü türü OAuth istemcisi)")
        redirect = f"http://127.0.0.1:{port}/"
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        st = secrets.token_urlsafe(16)
        url = AUTH_URL + "?" + urllib.parse.urlencode({
            "client_id": cid, "redirect_uri": redirect, "response_type": "code", "scope": SCOPE, "state": st,
            "access_type": "offline", "prompt": "consent", "code_challenge": challenge, "code_challenge_method": "S256"})
        got = {}

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                got.update(dict(urllib.parse.parse_qsl(urllib.parse.urlparse(self.path).query)))
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("<h3>Search Console bağlantısı tamamlandı, bu sekmeyi kapatabilirsiniz.</h3>".encode())

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", port), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print("Tarayıcıda Google onay sayfası açılıyor (yalnız OKUMA izni). Açılmazsa:\n  " + url)
        webbrowser.open(url)
        t0 = time.time()
        while "code" not in got and "error" not in got and time.time() - t0 < timeout:
            time.sleep(0.3)
        srv.shutdown()
        if got.get("state") != st or "code" not in got:
            raise RuntimeError("Google onayı tamamlanmadı: " + got.get("error", "zaman aşımı"))
        r = requests.post(TOKEN_URL, data={"code": got["code"], "client_id": cid, "client_secret": sec, "redirect_uri": redirect,
                                           "grant_type": "authorization_code", "code_verifier": verifier}, timeout=30)
        r.raise_for_status()
        tok = r.json()
        if not tok.get("refresh_token"):
            raise RuntimeError("Google yenileme token'ı vermedi; myaccount.google.com/permissions'dan uygulama iznini kaldırıp tekrar deneyin")
        os.makedirs(os.path.dirname(self.token_path), exist_ok=True)
        with open(self.token_path, "w", encoding="utf-8") as f:
            json.dump({"refresh_token": tok["refresh_token"]}, f)
        os.chmod(self.token_path, 0o600)

    def _token(self):
        if self._access and time.time() < self._exp:
            return self._access
        if self.sa_file:
            try:
                from google.oauth2 import service_account
                from google.auth.transport.requests import Request
            except ImportError:
                raise RuntimeError("hizmet hesabı için: pip install google-auth")
            cr = service_account.Credentials.from_service_account_file(self.sa_file, scopes=[SCOPE])
            cr.refresh(Request())
            self._access, self._exp = cr.token, time.time() + 3000
            return self._access
        cid, sec = _client()
        rt = json.load(open(self.token_path, encoding="utf-8"))["refresh_token"]
        r = requests.post(TOKEN_URL, data={"client_id": cid, "client_secret": sec, "refresh_token": rt,
                                           "grant_type": "refresh_token"}, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"Search Console token yenilenemedi ({r.status_code}): gsc-login'i tekrar çalıştırın")
        d = r.json()
        self._access, self._exp = d["access_token"], time.time() + int(d.get("expires_in", 3600)) - 60
        return self._access

    def _post(self, path, body):
        for attempt in range(4):
            r = requests.post(API + path, json=body, timeout=60, headers={"Authorization": f"Bearer {self._token()}"})
            if r.status_code in (429, 500, 503):
                time.sleep(5 * (attempt + 1))
                continue
            break
        if r.status_code == 403:
            raise RuntimeError(f"Search Console erişimi yok (403): '{self.site}' mülküne bu hesabın yetkisi var mı? {r.text[:200]}")
        r.raise_for_status()
        return r.json()

    def sites(self):
        r = requests.get(API + "/sites", headers={"Authorization": f"Bearer {self._token()}"}, timeout=30)
        r.raise_for_status()
        return [s["siteUrl"] for s in r.json().get("siteEntry", [])]

    # ---------- veri
    def sync(self):
        """Son N günün (Google verisi ~3 gün gecikmeli) sayfa x sorgu satırlarını çeker ve kaydeder."""
        end = dt.date.today() - dt.timedelta(days=3)
        start = end - dt.timedelta(days=self.days)
        site = urllib.parse.quote(self.site, safe="")
        rows, start_row = [], 0
        while True:
            d = self._post(f"/sites/{site}/searchAnalytics/query", {
                "startDate": str(start), "endDate": str(end), "dimensions": ["page", "query"],
                "rowLimit": 25000, "startRow": start_row, "dataState": "final"})
            chunk = d.get("rows", [])
            for r in chunk:
                rows.append({"page": r["keys"][0], "query": r["keys"][1], "clicks": r.get("clicks", 0),
                             "impressions": r.get("impressions", 0), "ctr": round(r.get("ctr", 0), 4),
                             "position": round(r.get("position", 0), 1)})
            if len(chunk) < 25000 or start_row > 200000:
                break
            start_row += 25000
        out = {"site": self.site, "start": str(start), "end": str(end), "fetched": dt.datetime.now().isoformat(), "rows": rows}
        with open(self.cache_path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False)
        return out


# ---------------------------------------------------------------- önbellek sorguları (API'siz çalışır)
class GscData:
    """data/gsc.json üzerinde sorgular. Dosya yoksa her şey boş döner (ajan GSC'siz de çalışır)."""

    def __init__(self, cache_path):
        try:
            self.d = json.load(open(cache_path, encoding="utf-8"))
        except Exception:
            self.d = {"rows": []}
        self.rows = self.d.get("rows", [])
        self.by_page = {}
        for r in self.rows:
            self.by_page.setdefault(_path(r["page"]), []).append(r)

    def __bool__(self):
        return bool(self.rows)

    def age_days(self):
        try:
            return (dt.datetime.now() - dt.datetime.fromisoformat(self.d["fetched"])).days
        except Exception:
            return 9999

    def pages_for_slug(self, slug):
        """IdeaSoft kaydının adresini slug ile bulur (ör. /urun/<slug>, /kategori/<slug>, /<slug>)."""
        if not slug:
            return []
        s = slug.strip("/").lower()
        return [p for p in self.by_page if p.rstrip("/").split("/")[-1] == s or p.rstrip("/").endswith("/" + s)]

    def queries(self, slug=None, page=None, n=10, min_impr=1):
        """Sayfanın Google'da göründüğü sorgular: [{query, clicks, impressions, ctr, position}] (gösterime göre)."""
        pages = [_path(page)] if page else self.pages_for_slug(slug)
        agg = {}
        for p in pages:
            for r in self.by_page.get(p, []):
                a = agg.setdefault(r["query"], {"query": r["query"], "clicks": 0, "impressions": 0, "_pos": 0.0})
                a["clicks"] += r["clicks"]
                a["impressions"] += r["impressions"]
                a["_pos"] += r["position"] * r["impressions"]
        out = []
        for a in agg.values():
            if a["impressions"] >= min_impr:
                a["position"] = round(a.pop("_pos") / max(1, a["impressions"]), 1)
                a["ctr"] = round(a["clicks"] / max(1, a["impressions"]), 4)
                out.append(a)
        out.sort(key=lambda x: (-x["impressions"], x["position"]))
        return out[:n]

    def page_totals(self, slug=None, page=None):
        q = self.queries(slug=slug, page=page, n=100000)
        imp, clk = sum(x["impressions"] for x in q), sum(x["clicks"] for x in q)
        pos = sum(x["position"] * x["impressions"] for x in q) / max(1, imp)
        return {"impressions": imp, "clicks": clk, "ctr": round(clk / max(1, imp), 4), "position": round(pos, 1)}

    def site_queries(self, n=20, exclude=()):
        agg = {}
        for r in self.rows:
            a = agg.setdefault(r["query"], [0, 0])
            a[0] += r["impressions"]
            a[1] += r["clicks"]
        ex = [e.lower() for e in exclude if e]
        out = [{"query": q, "impressions": v[0], "clicks": v[1]} for q, v in agg.items()
               if not any(e in q.lower() for e in ex)]
        out.sort(key=lambda x: -x["impressions"])
        return out[:n]

    def homepage_queries(self, n=10):
        return self.queries(page="/", n=n)

    def as_keyword_rows(self, slug, min_impr=10):
        """pick_target_keyword / KW.pick ile uyumlu satırlar: hacim yerine sayfanın gösterim sayısı."""
        return [{"keyword": q["query"], "volume": q["impressions"], "source": "gsc", "position": q["position"],
                 "clicks": q["clicks"]} for q in self.queries(slug=slug, n=50, min_impr=min_impr)]


def _path(u):
    p = urllib.parse.urlparse(u)
    path = urllib.parse.unquote(p.path or "/").lower()
    return re.sub(r"/+$", "", path) or "/"
