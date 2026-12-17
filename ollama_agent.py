# -*- coding: utf-8 -*-
"""Yerel model (Ollama) + IdeaSoft MCP: model MCP araçlarını kendisi çağırarak SEO alanlarını düzenler.

Akış (her kayıt için ayrı, kısa bir konuşma; 7B modeller odaklı görevlerde çok daha başarılıdır):
  1. Ajan MCP ile ürün/marka/kategori/etiketleri okur, IdeaSoft "SEO Sonuçları" puanına göre en zayıfları seçer.
  2. Her kayıt için modele: kaydın özeti + eksik kriterler + önerilen hedef kelime verilir.
  3. Model araçları çağırır: readApi, getEndpointSchema, searchEndpoints (MCP'den aynen), seoPuani, ideasoftBelge (yerel)
     ve writeApi. writeApi doğrudan sunucuya GİTMEZ, önce GÜVENLİK KAPISI'ndan geçer:
       - yalnız izin verilen yollar/alanlar (SEO alanları; ürün adı, fiyat, stok, slug, kategori ASLA),
       - IdeaSoft kriterleri + rakam uydurma + yasak ifade kontrolü (ret nedeni modele geri döner, model düzeltir),
       - ürün açıklamasında mevcut metin silinemez (yalnız sona ekleme),
       - insan onayı (--auto yoksa), yedek, yazdıktan sonra geri okuyup doğrulama.
     --live olmadan hiçbir şey yazılmaz: geçerli öneriler data/agent-oneriler.json'a kaydedilir.
"""
import copy
import datetime as dt
import json
import os
import re
import time

import requests

import ideasoft_seo as ISEO

AGENT_FILE = "agent-oneriler.json"
WRITE_FIELDS = {
    "products": {"targetKeyword", "pageTitle", "metaDescription", "metaKeywords"},
    "brands": {"targetKeyword", "pageTitle", "metaDescription", "metaKeywords", "showcaseContent", "showcaseFooterContent",
               "displayShowcaseContent", "displayShowcaseFooterContent"},
    "categories": {"targetKeyword", "pageTitle", "metaDescription", "metaKeywords", "showcaseContent", "showcaseFooterContent",
                   "displayShowcaseContent", "displayShowcaseFooterContent"},
    "tags": {"pageTitle", "metaDescription", "metaKeywords"},
    "product_details": {"details"},
}
KIND_OF = {"products": "product", "brands": "brand", "categories": "category", "tags": "tag", "product_details": "product"}
HTML_FIELDS = {"showcaseContent", "showcaseFooterContent", "details"}
KEEP_KEYS = {"id", "name", "fullName", "sku", "slug", "targetKeyword", "pageTitle", "metaDescription", "metaKeywords",
             "showcaseContent", "showcaseFooterContent", "displayShowcaseFooterContent", "shortDetails", "warranty",
             "brand", "categories", "tags", "detail", "details", "product", "tag", "count", "status"}


# ---------------------------------------------------------------- yardımcılar
def compact(obj, depth=0):
    """Modelin bağlamına sığsın diye API yanıtını SEO ile ilgili alanlara indirir, uzun HTML'i düz metne çevirir."""
    if isinstance(obj, list):
        return [compact(x, depth + 1) for x in obj[:25]]
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k not in KEEP_KEYS:
                continue
            if depth >= 1 and k in ("brand", "tag", "product") and isinstance(v, dict):
                out[k] = {kk: v.get(kk) for kk in ("id", "name") if kk in v}
            elif k in ("categories", "tags") and isinstance(v, list):
                out[k] = [{"id": x.get("id"), "name": x.get("name")} for x in v[:10] if isinstance(x, dict)]
            elif isinstance(v, str) and ("<" in v or len(v) > 600):
                t = ISEO.plain(v)
                out[k] = t[:1200] + (f" ...[toplam {ISEO.word_count(v)} kelime]" if len(t) > 1200 else "")
            else:
                out[k] = compact(v, depth + 1) if isinstance(v, (dict, list)) else v
        return out
    return obj


def dumps(x, limit=6000):
    s = json.dumps(x, ensure_ascii=False)
    return s if len(s) <= limit else s[:limit] + ' ..."[kısaltıldı]"'


def parse_path(path):
    m = re.match(r"^/admin-api/([a-z_]+)(?:/(\d+))?/?$", (path or "").split("?")[0])
    return (m.group(1), int(m.group(2)) if m.group(2) else None) if m else (None, None)


class ApiAsMcp:
    """backend=api (token) veya demo mağaza için: aynı araç adlarını Admin API üzerinden sunar."""

    def __init__(self, api):
        self.api = api

    def tools(self):
        return [{"name": "readApi", "description": "GET ile mağaza verisini okur.",
                 "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "query": {"type": "object"}},
                                 "required": ["path"]}},
                {"name": "writeApi", "description": "POST/PUT/DELETE ile mağaza verisini değiştirir.",
                 "inputSchema": {"type": "object", "properties": {"method": {"type": "string", "enum": ["POST", "PUT", "DELETE"]},
                                                                  "path": {"type": "string"}, "body": {"type": "object"}},
                                 "required": ["method", "path"]}}]

    def call(self, name, args):
        if name == "readApi":
            return self.api.req("GET", args["path"], params=args.get("query"))
        if name == "writeApi":
            return self.api.req(args["method"], args["path"], params=args.get("query"), json=args.get("body"))
        raise RuntimeError(f"{name} bu bağlantıda yok")

    def req(self, *a, **k):
        return self.api.req(*a, **k)

    def list(self, res):
        return self.api.list(res)


# ---------------------------------------------------------------- Ollama
def ollama_chat(cfg, messages, tools):
    llm = cfg.get("llm", {})
    host = (os.environ.get("OLLAMA_HOST") or llm.get("host", "http://localhost:11434")).rstrip("/")
    if not host.startswith("http"):
        host = "http://" + host
    body = {"model": llm.get("agent_model") or llm.get("model", "qwen2.5:7b"), "messages": messages, "tools": tools,
            "stream": False, "options": {"temperature": llm.get("agent_temperature", 0.2), "num_ctx": max(llm.get("num_ctx", 8192), 12288)}}
    r = requests.post(host + "/api/chat", json=body, timeout=llm.get("timeout", 180) * 2)
    if r.status_code == 400 and "does not support tools" in r.text:
        raise RuntimeError(f"model '{body['model']}' araç çağırmayı desteklemiyor; config.json > llm.agent_model = 'qwen2.5:7b' yapın")
    r.raise_for_status()
    return r.json()["message"]


def extract_tool_calls(msg):
    """Ollama'nın tool_calls alanı; boşsa bazı modellerin metne yazdığı <tool_call>{...}</tool_call> / JSON biçimi."""
    calls = []
    for c in msg.get("tool_calls") or []:
        f = c.get("function") or {}
        a = f.get("arguments") or {}
        if isinstance(a, str):
            try:
                a = json.loads(a)
            except ValueError:
                a = {}
        calls.append((f.get("name"), a))
    if calls:
        return calls
    # küçük modeller çağrıyı bazen düz metin JSON olarak yazar: <tool_call>{...}</tool_call>, ```json {...}``` ya da çıplak {...}
    text, dec, i = msg.get("content") or "", json.JSONDecoder(), 0
    while True:
        i = text.find("{", i)
        if i < 0:
            break
        try:
            d, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(d, dict) and isinstance(d.get("name"), str) and isinstance(d.get("arguments", d.get("parameters")), (dict, str)):
            a = d.get("arguments", d.get("parameters"))
            if isinstance(a, str):
                try:
                    a = json.loads(a)
                except ValueError:
                    a = {}
            calls.append((d["name"], a))
        i = end
    return calls


# ---------------------------------------------------------------- ajan
class SeoAgent:
    def __init__(self, cfg, client, kb, docs_search, ask, P, jload, jsave, live=False, auto=False, max_writes=None, log=print,
                 research=None):
        self.cfg, self.c, self.kb, self.docs_search = cfg, client, kb, docs_search
        self.research = research          # research.Research: Search Console sorguları (yoksa araç boş döner)
        self.ask, self.P, self.jload, self.jsave = ask, P, jload, jsave
        self.live, self.auto, self.max_writes, self.log = live, auto, max_writes, log
        self.writes, self.store = 0, cfg.get("brand", "Kamusolar")
        self.props = jload(AGENT_FILE, []) or []
        self.backup = None
        self.stop = False
        self.products, self.type_terms = [], []
        self.target = None

    # ---- araç tanımları (modelin göreceği)
    def tool_defs(self):
        mcp = {t["name"]: t for t in self.c.tools()}
        defs = []
        desc = {
            "readApi": "IdeaSoft Admin API'den GET ile okur. Örn path='/admin-api/products/123', '/admin-api/brands/5', "
                       "'/admin-api/product_details?product=123'. Liste için query={'limit':20,'page':1}.",
            "searchEndpoints": "Admin API işlemlerini kelimeyle arar (örn 'etiket', 'marka seo').",
            "getEndpointSchema": "Bir işlemin gövde alanlarını gösterir, örn operation='PUT /admin-api/brands/{id}'.",
            "writeApi": "IdeaSoft'a yazar. YALNIZ SEO alanları: products: targetKeyword, pageTitle, metaDescription; "
                        "brands/categories: + showcaseFooterContent (HTML alt içerik); tags: pageTitle, metaDescription; "
                        "product_details/{id}: details (mevcut metin korunup SONUNA eklenmeli). POST /admin-api/product_to_tags "
                        "{'product':{'id':..},'tag':{'id':..}} etiket bağlar. Kurala uymayan istek nedeniyle reddedilir; nedeni okuyup düzelt.",
        }
        for name in ("readApi", "searchEndpoints", "getEndpointSchema", "writeApi"):
            if name in mcp:
                defs.append({"type": "function", "function": {"name": name, "description": desc[name],
                                                               "parameters": mcp[name].get("inputSchema") or {"type": "object"}}})
        defs.append({"type": "function", "function": {
            "name": "seoPuani", "description": "Bir kaydın IdeaSoft SEO Sonuçları kriterlerini (geçen/kalan) verir. "
                                              "tur: product|brand|category, id: kayıt kimliği.",
            "parameters": {"type": "object", "properties": {"tur": {"type": "string", "enum": ["product", "brand", "category"]},
                                                            "id": {"type": "integer"}}, "required": ["tur", "id"]}}})
        defs.append({"type": "function", "function": {
            "name": "ideasoftBelge", "description": "Ajana öğretilmiş IdeaSoft yardım/API/MCP belgelerinde arar.",
            "parameters": {"type": "object", "properties": {"soru": {"type": "string"}}, "required": ["soru"]}}})
        defs.append({"type": "function", "function": {
            "name": "aramaVerisi", "description": "Google Search Console: kaydın sayfasının Google'da GERÇEKTEN göründüğü aramalar "
                                                 "(gösterim, tıklama, ortalama sıra). Hedef kelime ve başlık seçmeden önce bak. "
                                                 "Sorgulardaki rakamlar bilgi değildir.",
            "parameters": {"type": "object", "properties": {"tur": {"type": "string", "enum": ["product", "brand", "category", "tag"]},
                                                            "id": {"type": "integer"}}, "required": ["tur", "id"]}}})
        defs.append({"type": "function", "function": {
            "name": "bitir", "description": "Bu kayıtla işin bittiğinde çağır; ne yaptığını kısaca yaz.",
            "parameters": {"type": "object", "properties": {"ozet": {"type": "string"}}, "required": ["ozet"]}}})
        return defs

    # ---- mağaza bağlamı (ürün tipi sözlüğü ve marka/kategori ürünleri)
    def load_context(self):
        try:
            self.products = self.c.list("/admin-api/products")
            cats = self.c.list("/admin-api/categories")
        except Exception:
            self.products, cats = [], []
        terms = {ISEO.tl(c.get("name") or "") for c in cats}
        self.type_terms = sorted(t for t in terms if len(t) >= 3)

    def related_products(self, res, owner):
        if res not in ("brands", "categories") or not getattr(self, "products", None):
            return []
        out = []
        for p in self.products:
            if res == "brands" and isinstance(p.get("brand"), dict) and p["brand"].get("id") == owner.get("id"):
                out.append(p)
            if res == "categories" and any(isinstance(c, dict) and c.get("id") == owner.get("id") for c in p.get("categories") or []):
                out.append(p)
        return [{"ad": p.get("name"), "kategoriler": [c.get("name") for c in p.get("categories") or [] if isinstance(c, dict)]}
                for p in out[:15]]

    # ---- araç yürütme
    def run_tool(self, name, args):
        try:
            if name == "readApi":
                return dumps(compact(ISEO_unwrap(self.c.call("readApi", {k: v for k, v in args.items() if k in ("path", "query")}))))
            if name in ("searchEndpoints", "getEndpointSchema"):
                return dumps(self.c.call(name, args), 5000)
            if name == "seoPuani":
                return self.score_text(args.get("tur"), int(args.get("id")))
            if name == "ideasoftBelge":
                return self.docs_search(args.get("soru", "")) or "ilgili belge bulunamadı"
            if name == "aramaVerisi":
                if not self.research or not self.research.g:
                    return "Search Console verisi yok (gsc-sync çalıştırılmamış); anahtar kelime için ad ve kurallarla devam et"
                res = {"product": "products", "brand": "brands", "category": "categories", "tag": "tags"}.get(args.get("tur"), "products")
                rec = self._get(f"/admin-api/{res}/{int(args.get('id'))}")
                q = self.research.prompt_block(rec, n=10)
                return dumps(q) if q else f"bu sayfa ('{rec.get('slug')}') için Search Console'da sorgu yok"
            if name == "writeApi":
                return self.gate(args)
            if name == "bitir":
                return "tamam"
            return f"bilinmeyen araç: {name}"
        except Exception as e:
            return f"HATA: {str(e)[:300]}"

    def _get(self, path):
        return ISEO_unwrap(self.c.call("readApi", {"path": path}))

    def record(self, kind, rid):
        res = {"product": "products", "brand": "brands", "category": "categories"}[kind]
        rec = self._get(f"/admin-api/{res}/{rid}")
        if kind == "product" and not (isinstance(rec.get("detail"), dict) and "details" in rec["detail"]):
            ds = ISEO_items(self.c.call("readApi", {"path": "/admin-api/product_details", "query": {"product": rid, "limit": 1}}))
            if ds:
                rec["detail"] = ds[0]
        return rec

    def score_text(self, kind, rid):
        rec = self.record(kind, rid)
        sc = ISEO.score(kind, rec)
        skip = ("Üst içerik",) if kind != "product" else ()
        lines = [f"{kind} #{rid} '{rec.get('name')}' hedef kelime: '{rec.get('targetKeyword') or ''}'"]
        for sec, cs in sc.items():
            if sec in skip:
                continue
            for c in cs:
                lines.append(f"[{'OK' if c[1] else 'EKSİK'}] {sec}: {c[0]}" + (f" ({c[2]})" if c[2] else ""))
        return "\n".join(lines)

    # ---- güvenlik kapısı
    def gate(self, a):
        method, path, body = (a.get("method") or "").upper(), a.get("path") or "", a.get("body") or {}
        res, rid = parse_path(path)
        if not method:  # küçük modeller method'u unutabiliyor: tek kayıt yolu = güncelleme, bağ yolu = oluşturma
            method = "PUT" if rid else ("POST" if res == "product_to_tags" else "")
        if not isinstance(body, dict):
            return "REDDEDİLDİ: body bir JSON nesnesi olmalı"
        if method == "POST" and res == "product_to_tags" and rid is None:
            pid, tid = (body.get("product") or {}).get("id"), (body.get("tag") or {}).get("id")
            if not (isinstance(pid, int) and isinstance(tid, int)):
                return "REDDEDİLDİ: body {'product':{'id':<sayı>},'tag':{'id':<sayı>}} olmalı"
            prod, tag = self._get(f"/admin-api/products/{pid}"), self._get(f"/admin-api/tags/{tid}")
            from keywords import coverage
            if not ISEO.tag_matches(tag.get("name") or "", (prod.get("name") or "") + " " + ((prod.get("brand") or {}).get("name") or ""), coverage):
                return f"REDDEDİLDİ: '{tag.get('name')}' etiketinin sözcükleri ürün adında geçmiyor; ilgisiz etiket bağlanmaz"
            if tid in {t.get("id") for t in prod.get("tags") or []}:
                return "zaten bağlı, gerek yok"
            if len(prod.get("tags") or []) >= ISEO.MAX_TAGS_PER_PRODUCT:
                return "REDDEDİLDİ: ürünün zaten 10 etiketi var"
            return self.commit("POST", path, body, {}, f"etiket bağla: {prod.get('name')} -> #{tag.get('name')}", "create")
        if method != "PUT" or res not in WRITE_FIELDS or rid is None:
            return ("REDDEDİLDİ: yalnız PUT /admin-api/{products|brands|categories|tags|product_details}/{id} ve "
                    "POST /admin-api/product_to_tags izinli")
        bad = set(body) - WRITE_FIELDS[res]
        if bad:
            return f"REDDEDİLDİ: bu alanlar değiştirilemez: {sorted(bad)}. İzinli: {sorted(WRITE_FIELDS[res])}"
        if not body:
            return "REDDEDİLDİ: değiştirilecek alan yok"
        cur = self._get(path)
        kind = KIND_OF[res]
        owner = cur
        if res == "product_details":
            pid = (cur.get("product") or {}).get("id")
            owner = self._get(f"/admin-api/products/{pid}") if pid else {}
        name = owner.get("name") or owner.get("fullName") or ""
        kw = (body.get("targetKeyword") or owner.get("targetKeyword") or name).strip()   # IdeaSoft varsayılanı: ad
        why = self.validate(res, body, cur, owner, kw)
        if why:
            return "REDDEDİLDİ: " + "; ".join(why) + ". Düzeltip writeApi'yi yeniden çağır."
        old = {f: cur.get(f) for f in body}
        return self.commit("PUT", path, body, old, f"{kind} '{name}'", "update", kw=kw)

    def validate(self, res, body, cur, owner, kw):
        why = []
        name = owner.get("name") or owner.get("fullName") or ""
        facts = json.loads(json.dumps(compact(owner), ensure_ascii=False))
        facts["urunler"] = self.related_products(res, owner)
        facts_text = json.dumps(facts, ensure_ascii=False)
        if res == "product_details":
            facts["mevcut"] = ISEO.plain(cur.get("details") or "")
        if "targetKeyword" in body:
            if not kw or ISEO.kw_count(name, kw) == 0:
                why.append(f"targetKeyword ad içinde AYNEN geçmeli (ad: '{name}')")
        if res == "tags":
            kw = owner.get("name") or ""
        for f, v in body.items():
            if f.startswith("display"):
                if v not in (0, 1, 2):
                    why.append(f"{f} 0, 1 veya 2 olmalı")
                continue
            if not isinstance(v, str):
                why.append(f"{f} metin olmalı"); continue
            if f == "pageTitle":
                if not ISEO.TITLE_MIN <= len(v) <= ISEO.TITLE_MAX:
                    why.append(f"pageTitle {len(v)} karakter, {ISEO.TITLE_MIN}-{ISEO.TITLE_MAX} olmalı")
                if kw and ISEO.kw_count(v, kw) == 0:
                    why.append(f"pageTitle hedef kelime '{kw}' içermeli")
            if f == "metaDescription":
                if not ISEO.META_MIN <= len(v) <= ISEO.META_MAX:
                    why.append(f"metaDescription {len(v)} karakter, {ISEO.META_MIN}-{ISEO.META_MAX} olmalı")
                if kw and ISEO.kw_count(v, kw) == 0:
                    why.append(f"metaDescription hedef kelime '{kw}' içermeli")
            if f in HTML_FIELDS:
                old = cur.get(f) or ""
                if f == "details" and ISEO.plain(old) and not ISEO.plain(v).startswith(ISEO.plain(old)[:200]):
                    why.append("mevcut ürün açıklaması silinemez/değiştirilemez; eski metni AYNEN koruyup yenisini SONUNA ekle")
                if ISEO.plain(old) and f != "details" and ISEO.word_count(old) >= ISEO.MIN_WORDS:
                    why.append(f"{f} zaten {ISEO.word_count(old)} kelime; dolu içerik değiştirilmez")
                n, c = ISEO.word_count(v), ISEO.kw_count(v, kw) if kw else 0
                lo, hi = ISEO.occ_range(n)
                if n < ISEO.MIN_WORDS:
                    why.append(f"{f} {n} kelime, en az {ISEO.MIN_WORDS} olmalı (80-130 önerilir)")
                if kw and lo > hi:
                    why.append(f"{n} kelimede %2-3 oran tam sayıyla tutturulamıyor; metni 80-130 kelimeye uzat, '{kw}' 2-3 kez geçsin")
                elif kw and not lo <= c <= hi:
                    why.append(f"'{kw}' {f} içinde {c} kez geçiyor; {n} kelimede {lo}-{hi} kez geçmeli")
                if re.search(r"<(script|iframe|style|img|a\s)", v, re.I):
                    why.append("yalnız <h2>, <p>, <ul>, <li>, <strong> kullan")
            text = ISEO.plain(v)
            for b in ISEO.BANNED:
                if b in ISEO.tl(text):
                    why.append(f"yasak/abartılı ifade: '{b}'")
            allowed = set(re.findall(r"\d+", json.dumps(facts, ensure_ascii=False)))
            extra = sorted({x for x in re.findall(r"\d+", text) if x not in allowed})
            if extra:
                why.append(f"{f} içinde kayıtta olmayan rakam var: {extra} (uydurma)")
            if f in HTML_FIELDS or f == "metaDescription":
                sents = [ISEO.fold(x).strip(" .") for x in re.split(r"[.!?]\s+", text) if len(x.split()) >= 4]
                dup = {x for x in sents if sents.count(x) > 1}
                if dup:
                    why.append(f"aynı cümle tekrar ediyor: '{next(iter(dup))[:80]}'")
                ws = re.findall(r"\w+", ISEO.fold(text))
                if len(ws) >= 40 and len(set(ws)) / len(ws) < 0.5:
                    why.append("metin çok tekrarlı; her cümle yeni bir bilgi versin")
                sup = re.findall(r"\ben (?:güvenli|verimli|kaliteli|iyi|uygun|sağlam|dayanıklı|yüksek|gelişmiş|ekonomik|popüler|güçlü)\w*",
                                 ISEO.tl(text))
                if sup:
                    why.append(f"doğrulanamayan üstünlük iddiası: '{sup[0]}'")
                foreign = [t for t in self.type_terms if ISEO.kw_count(text, t) and not ISEO.kw_count(facts_text, t)]
                if foreign:
                    why.append(f"bu kayıtta/ürünlerinde olmayan ürün tipi yazılmış: {foreign[:3]} (yalnız gerçekten satılan ürünleri yaz)")
            letters = [ch for ch in text if ch.isalpha()]
            if f not in ("targetKeyword", "metaKeywords") and len(letters) > 20 and sum(ch.isupper() for ch in letters) / len(letters) > 0.6:
                why.append(f"{f} BÜYÜK HARFLE yazılmış; normal yazım kullan")
        return why

    def commit(self, method, path, body, old, label, op, kw=""):
        print(f"\n  >>> MODEL YAZMA İSTİYOR: {method} {path}  ({label})")
        for f, v in body.items():
            if op == "update":
                o = old.get(f)
                print(f"      {f}\n        eski: {_short(o, 200)}\n        yeni: {_short(v, 700)}")
                if kw and f in HTML_FIELDS:
                    print(f"        ölçüm: {ISEO.word_count(v)} kelime, '{kw}' {ISEO.kw_count(v, kw)} kez (%{ISEO.density(v, kw):.2f})")
        rec = {"ts": dt.datetime.now().isoformat(), "method": method, "path": path, "body": body, "old": old, "label": label}
        if not self.live:
            rec["status"] = "öneri (dry-run)"
            self.props.append(rec); self.jsave(AGENT_FILE, self.props)
            print("      (dry-run) geçerli, yazılmadı -> data/" + AGENT_FILE)
            return "DRY-RUN: istek kurallara uygun, kaydedildi ama yazılmadı. Bu kayıtta başka eksik yoksa bitir'i çağır."
        if self.max_writes is not None and self.writes >= self.max_writes:
            self.stop = True
            return "LİMİT: bu turda yazma limiti doldu, bitir'i çağır."
        if not self.auto:
            a = self.ask("      Onaylıyor musunuz? [e]vet / [h]ayır / [t]üm kalanlar / [q]çıkış > ")
            if a == "q":
                self.stop = True
                return "KULLANICI DURDURDU: bitir'i çağır."
            if a == "t":
                self.auto = True
            elif a != "e":
                rec["status"] = "reddedildi"; self.props.append(rec); self.jsave(AGENT_FILE, self.props)
                return "KULLANICI REDDETTİ: bu değişikliği yapma; başka bir eksik varsa onu dene, yoksa bitir'i çağır."
        if self.backup is None:
            os.makedirs(self.P("backups"), exist_ok=True)
            self.bfile = self.P("backups", f"agent-{dt.datetime.now():%Y%m%d-%H%M%S}.jsonl")
            self.backup = open(self.bfile, "a", encoding="utf-8")
        res, rid = parse_path(path)
        if op == "update":
            for f, v in body.items():
                self.backup.write(json.dumps({"ts": rec["ts"], "op": "update", "resource": f"/admin-api/{res}", "id": rid, "field": f,
                                              "old": old.get(f), "new": v, "url": label}, ensure_ascii=False) + "\n")
            self.backup.flush()
        out = ISEO_unwrap(self.c.call("writeApi", {"method": method, "path": path, "body": body}))
        self.writes += 1
        if op == "create":
            nid = out.get("id") if isinstance(out, dict) else None
            self.backup.write(json.dumps({"ts": rec["ts"], "op": "create", "resource": f"/admin-api/{res}", "id": nid, "url": label},
                                         ensure_ascii=False) + "\n")
            self.backup.flush()
            ok = bool(nid)
        else:
            chk = self._get(path)
            bad = [f for f, v in body.items() if _norm(chk.get(f)) != _norm(v)]
            ok = not bad
        rec["status"] = "uygulandı" if ok else "doğrulanamadı"
        self.props.append(rec); self.jsave(AGENT_FILE, self.props)
        print(f"      -> {'yazıldı ve doğrulandı' if ok else 'yazıldı ama geri okumada farklı çıktı'}")
        return "YAZILDI ve doğrulandı." if ok else "YAZILDI ama geri okumada farklı; seoPuani ile kontrol et."

    # ---- konuşma döngüsü
    def system_prompt(self):
        return (self.kb + "\n\n## Ajan çalışma kuralları\n"
                "- Sen IdeaSoft mağazasının SEO düzenleyicisisin. Yalnız araçlarla çalış; tahmin etme, önce oku.\n"
                "- Sadece SEO alanlarını değiştir. Ürün adı, fiyat, stok, slug, kategori, görsel ASLA.\n"
                "- Her yazmadan önce kaydı readApi ile oku. writeApi reddedilirse nedeni oku, düzeltip tekrar dene (en çok 3 kez).\n"
                "- Metinleri Türkçe, doğal cümlelerle yaz; yalnız kayıttaki bilgileri kullan, rakam uydurma.\n"
                "- HTML içerik: <h2>başlık</h2><p>...</p><p>...</p>; hedef kelime yaklaşık her 50 kelimede bir.\n"
                "- İş bitince bitir aracını çağır.")

    def remaining(self):
        kind, rid = self.target
        txt = self.score_text(kind, rid)
        return [l.replace("[EKSİK] ", "") for l in txt.splitlines() if l.startswith("[EKSİK]")]

    def converse(self, task, max_steps=12, target=None):
        self.target = target
        msgs = [{"role": "system", "content": self.system_prompt()}, {"role": "user", "content": task}]
        tools = self.tool_defs()
        idle, refusals = 0, 0
        for step in range(max_steps):
            if self.stop:
                return "durduruldu"
            try:
                msg = ollama_chat(self.cfg, msgs, tools)
            except Exception as e:
                self.log(f"  model hatası: {str(e)[:200]}")
                return "model hatası"
            calls = extract_tool_calls(msg)
            msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": msg.get("tool_calls") or []})
            if not calls:
                idle += 1
                if idle >= 3:
                    return "model araç çağırmadan durdu: " + (msg.get("content") or "")[:200]
                msgs.append({"role": "user", "content": "Araç çağırmadın. Eksik kriterler için writeApi'yi gerçek araç çağrısı olarak kullan; "
                                                        "iş bittiyse bitir aracını çağır."})
                continue
            idle = 0
            for name, args in calls:
                self.log(f"  [{step + 1}] model -> {name}({_short(json.dumps(args, ensure_ascii=False), 160)})")
                if name == "bitir":
                    left = self.remaining() if self.target else []
                    if left and refusals < 2 and step < max_steps - 2:
                        refusals += 1
                        out = ("BİTİREMEZSİN, hâlâ eksik kriterler var (kayıttan ölçüldü):\n- " + "\n- ".join(left) +
                               "\nwriteApi ile method='PUT' ve path vererek düzelt.")
                        self.log(f"       <- {_short(out, 200)}")
                        msgs.append({"role": "tool", "content": out, "tool_name": name})
                        continue
                    return (args.get("ozet") or "bitti") + (f"  [kalan eksik: {len(left)}]" if left else "")
                out = self.run_tool(name, args)
                self.log(f"       <- {_short(out, 200)}")
                msgs.append({"role": "tool", "content": out, "tool_name": name})
        return "adım sınırı doldu"


# ---------------------------------------------------------------- görev hazırlama
def ISEO_unwrap(j):
    return j.get("data", j) if isinstance(j, dict) and isinstance(j.get("data"), dict) else j


def ISEO_items(j):
    if isinstance(j, list):
        return j
    if isinstance(j, dict):
        return j.get("items") or j.get("data") or j.get("hydra:member") or []
    return []


def _norm(v):
    if isinstance(v, str) and "<" in v:
        return re.sub(r"\s+", " ", ISEO.plain(v)).strip()
    return "" if v is None else str(v).strip()


def _short(v, n):
    t = ISEO.plain(v) if isinstance(v, str) and "<" in v else ("(boş)" if v in (None, "") else str(v))
    return t[:n] + ("..." if len(t) > n else "")


def build_task(kind, rec, kw_hint, kw_why, missing, related=None, gsc=None, docs=""):
    ozet = compact(rec)
    lines = [f"Görev: aşağıdaki {dict(product='ürün', brand='marka', category='kategori')[kind]} kaydının IdeaSoft SEO eksiklerini gider.",
             f"Kayıt (özet): {dumps(ozet, 2500)}",
             "Eksik kriterler:", *[f"- {m}" for m in missing]]
    if related:
        lines.append("Bu kayda bağlı mağaza ürünleri (metinde YALNIZ bunlardan söz et, başka ürün tipi yazma): "
                     + "; ".join(f"{r['ad']} [{', '.join(r['kategoriler'])}]" for r in related[:10]))
    if gsc:
        lines.append("Google Search Console (bu sayfanın gerçek aramaları; ifadeleri doğal kullan, içindeki rakamlar bilgi değildir): "
                     + "; ".join(f"'{q['sorgu']}' {q['gosterim']} gösterim, sıra {q['sira']}" for q in gsc[:8]))
    if docs:
        lines.append("IdeaSoft yardım belgesinden ilgili kural:\n" + docs[:1500])
    if kw_hint:
        lines.append(f"Önerilen hedef kelime: '{kw_hint}' ({kw_why}). Mevcut hedef kelime uygun değilse önce targetKeyword'ü bununla güncelle.")
    res = {"product": "products", "brand": "brands", "category": "categories"}[kind]
    if kind == "product":
        lines.append(f"Ürün yolu: /admin-api/products/{rec['id']}. Açıklama /admin-api/product_details/{{detail.id}} 'details' alanındadır; "
                     "50 kelimeden kısaysa mevcut metni koruyup SONUNA 80-120 kelimelik ürüne özgü paragraf ekle.")
    else:
        lines.append(f"Kayıt yolu: /admin-api/{res}/{rec['id']}. Alt içerik 'showcaseFooterContent' alanıdır (HTML, 80-130 kelime); "
                     "boşsa yaz ve displayShowcaseFooterContent=" + ("2" if kind == "category" else "1") + " yap.")
    lines.append("Sayfa başlığı 20-60, meta açıklama 50-155 karakter; hedef kelime ikisinde de geçmeli. "
                 "Sırayla: targetKeyword -> içerik -> pageTitle/metaDescription. Bitince bitir'i çağır.")
    return "\n".join(lines)


def pick_targets(client, kinds, limit, kwdb=None, min_volume=10, research=None):
    """En düşük IdeaSoft puanlı kayıtlar (önce marka/kategori: az sayıda ve sayfa başına etkisi büyük)."""
    out = []
    for kind in kinds:
        res = {"product": "products", "brand": "brands", "category": "categories"}[kind]
        items = client.list(f"/admin-api/{res}")
        for it in items:
            if kind == "product" and (it.get("parent") or it.get("status", 1) == 0):
                continue
            nm = it.get("name") or it.get("fullName") or ""
            if research:
                kw, why = research.pick_keyword(nm, it.get("targetKeyword") or "", kwdb, min_volume, rec=it)
            else:
                kw, why = ISEO.pick_target_keyword(nm, it.get("targetKeyword") or "", kwdb, min_volume)
            sc = ISEO.score(kind, it)
            skip = ("Üst içerik",) if kind != "product" else ()
            # ürün açıklaması listede gelmeyebilir; o durumda Detay bölümünü görevde model kontrol eder
            missing = [f"{sec}: {c[0]}" + (f" ({c[2]})" if c[2] else "") for sec, cs in sc.items() if sec not in skip for c in cs if not c[1]]
            ok, tot = ISEO.score_total(sc, skip)
            if missing:
                opp = research.opportunity(it) if research else 0
                out.append((ok / tot, kind, it, kw if kw != (it.get("targetKeyword") or "") else "", why, missing, opp))
    # önce Search Console'da en çok fırsatı olan (çok gösterim, az tıklama), sonra en düşük puanlı
    out.sort(key=lambda x: (-x[6], x[0]))
    out = [x[:6] for x in out]
    return out[:limit] if limit else out
