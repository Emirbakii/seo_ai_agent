# -*- coding: utf-8 -*-
"""SİMÜLASYON: IdeaSoft'u taklit eden yerel mağaza (herkese açık site + admin API + basit panel).
Gerçek IdeaSoft DEĞİLDİR; ajanın tarama -> öneri -> onay -> yazma -> doğrulama akışını göstermek içindir."""
import html, http.server, json, re, threading

H = html.escape
# id, stok kodu, ürün adı, garanti (ay), fiyat
PRODUCTS = [
    (1, "SLRPNL0700TPCHC", "700W BIFACIAL TOPCON GÜNEŞ PANELİ", "24", "8.793,05"),
    (2, "ATL550HC", "ATL 550W HALF-CUT TEK YÖNLÜ GÜNEŞ PANELİ", "24", "0,00"),
    (3, "VCTMPPT10030", "VICTRON SMARTSOLAR MPPT 100/30 ŞARJ KONTROL CİHAZI", "60", "7.250,00"),
    (4, "PYLUS5000", "PYLONTECH US5000 LİTYUM AKÜ", "120", "38.900,00"),
    (5, "DEYE5KW", "DEYE 5KW HİBRİT İNVERTER", "60", "42.500,00"),
    (6, "AGM12V100", "100AH 12V AGM JEL AKÜ", "12", "9.800,00"),
]
CATS = {"gunes-paneli": (5, "Güneş Paneli", [1, 2]), "aku": (6, "Akü", [4, 6])}
BRANDS = {11: "Victron", 12: "Pylontech", 13: "Deye", 14: "ATL"}
P_BRAND = {2: 14, 3: 11, 4: 12, 5: 13}
P_CAT = {i: [c[0] for c in CATS.values() if i in c[2]] for i, *_ in PRODUCTS}
DB = {"products": {i: {"id": i, "sku": sku, "name": n, "fullName": n, "pageTitle": "", "metaDescription": "", "targetKeyword": n,
                       "warranty": int(w), "shortDetails": "", "status": 1, "parent": None,
                       "_w": w, "_p": pr} for i, sku, n, w, pr in PRODUCTS},
      "categories": {c[0]: {"id": c[0], "name": c[1], "pageTitle": "", "metaDescription": "", "targetKeyword": "",
                            "showcaseContent": "", "showcaseFooterContent": "", "displayShowcaseFooterContent": 0} for c in CATS.values()},
      "brands": {i: {"id": i, "name": n, "pageTitle": "", "metaDescription": "", "targetKeyword": "", "showcaseContent": "",
                     "showcaseFooterContent": "", "displayShowcaseFooterContent": 0} for i, n in BRANDS.items()},
      "product_details": {100 + i: {"id": 100 + i, "details": f"<p>{n.title()} için teknik değerler ürün sayfasındadır.</p>",
                                    "product": {"id": i}} for i, _, n, _, _ in PRODUCTS},
      "tags": {1: {"id": 1, "name": "güneş paneli", "slug": "gunes-paneli", "pageTitle": "", "metaDescription": "", "count": 0}},
      "product_to_tags": {}}
for _i, _r in DB["products"].items():
    _r["slug"] = re.sub(r"[^a-z0-9]+", "-", _r["name"].lower().translate(str.maketrans("çğıöşüİ", "cgiosui"))).strip("-")
for _r in DB["brands"].values():
    _r["slug"] = _r["name"].lower()
for _k, _c in CATS.items():
    DB["categories"][_c[0]]["slug"] = _k
_SEC = lambda t="", d="": {"pageTitle": t, "metaKeywords": "", "metaDescription": d, "useAdvancedSeoOption": 0,
                          "changeFreq": "weekly", "priority": "0.5"}
# Genel SEO ayarları (GET/PUT /admin-api/seo_pref): tek kayıt, gerçek paneldeki varsayılanlara benzer
SEO_PREF = {"homepage": _SEC("Anasayfa", ""), "productPage": _SEC("{urun_adi}", "{urun_adi}"),
            "brandPage": _SEC("{marka_adi}", "{marka_adi}"), "categoryPage": _SEC("{kategori_adi}", ""),
            "contactPage": _SEC("", ""), "cartPage": _SEC("Sepetim", ""), "seoTagPage": _SEC("", ""),
            "newProductsPage": _SEC("Yeni Ürünler", "Yeni ürünlerimizi inceleyin ve karşılaştırın, size uygun ürünü seçin hemen."),
            "memberLoginPage": _SEC("Üye Girişi", "")}


def _expand(kind, rec):
    """Gerçek API gibi ürüne marka/kategori/açıklama/etiket nesnelerini gömer."""
    if kind != "products":
        return rec
    r = dict(rec)
    b = P_BRAND.get(r["id"])
    r["brand"] = {"id": b, "name": BRANDS[b]} if b else None
    r["categories"] = [{"id": c, "name": DB["categories"][c]["name"]} for c in P_CAT.get(r["id"], [])]
    r["detail"] = dict(DB["product_details"][100 + r["id"]])
    r["tags"] = [DB["tags"][l["tag"]["id"]] for l in DB["product_to_tags"].values() if l["product"]["id"] == r["id"]]
    return r
SPECS = {1: ["Maksimum Güç", "700 W", "Hücre Tipi", "N-Type TOPCon", "Verim", "%22,5"],
         2: ["Maksimum Güç", "550 W", "Hücre Tipi", "Half-Cut Monokristal"],
         3: ["Maksimum PV Gerilimi", "100 V", "Şarj Akımı", "30 A"],
         4: ["Nominal Gerilim", "48 V", "Kapasite", "4,8 kWh"],
         5: ["Nominal Güç", "5 kW", "Faz", "Tek Faz"],
         6: ["Kapasite", "100 Ah", "Gerilim", "12 V"]}
BASE = {"site": "http://127.0.0.1:8765"}
HEAD = '<meta name="viewport" content="width=device-width, initial-scale=1, user-scalable=no">'
BLOG = ("Çorum solar akü sistemleri ile enerjinizi depolayın. " +
        " ".join("Çorum solar akü çözümleri ile elektrik maliyetlerinizi kalıcı olarak sıfırlayabilirsiniz." for _ in range(6)))


def page(title, desc, body):
    return (f'<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>{H(title)}</title>'
            f'<meta name="description" content="{H(desc)}">{HEAD}</head><body>{body}</body></html>')


def product_page(p):
    title, desc = p["pageTitle"] or p["fullName"], p["metaDescription"] or p["fullName"]
    cat = "Güneş Paneli" if p["id"] in (1, 2) else "Akü" if p["id"] in (4, 6) else "Diğer"
    body = (f'<ol><li><a href="/">Anasayfa</a></li><li>Katalog</li><li>{cat}</li></ol><h1>{H(p["fullName"])}</h1>'
            f'<div>Stok Kodu</div><div>{p["sku"]}</div><div>Garanti Süresi</div><div>{p["_w"]} Ay</div>'
            f'<div>Fiyat</div><div>{p["_p"]} TL + KDV</div><div>Ürün Bilgisi</div><div>Yorumlar</div>'
            f'<div>Ürün Bilgisi</div><p>{H(p["fullName"].title())} için teknik değerler aşağıdadır.</p><table>' +
            "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in zip(SPECS[p["id"]][::2], SPECS[p["id"]][1::2])) + '</table><div>Yorumlar</div>')
    return page(title, desc, body)


def category_page(cid):
    slug = next(k for k, v in CATS.items() if v[0] == cid)
    c, ids = DB["categories"][cid], CATS[slug][2]
    body = (f'<ol><li><a href="/">Anasayfa</a></li><li>{H(c["name"])}</li></ol><h1>{H(c["name"])} Modelleri</h1>'
            f'<div>Toplam {len(ids)} ürün</div>' + "".join(f'<a href="/urun/{i}">{H(DB["products"][i]["fullName"])}</a>' for i in ids))
    return page(c["pageTitle"] or f'{c["name"]}', c["metaDescription"], body)


def render(path):
    if path == "/":
        links = "".join(f'<a href="/urun/{i}">x</a>' for i in DB["products"])
        return page("Kamusolar", "", f"<h1>Kamusolar</h1>{links}")
    m = re.match(r"/urun/(\d+)$", path)
    if m and int(m.group(1)) in DB["products"]:
        return product_page(DB["products"][int(m.group(1))])
    m = re.match(r"/kategori/([\w-]+)$", path)
    if m and m.group(1) in CATS:
        return category_page(CATS[m.group(1)][0])
    if path == "/blog/icerik/corum-solar-aku":
        return page("Çorum Solar Akü", "Çorum solar akü", f"<h1>Çorum Solar Akü</h1><p>{BLOG}</p> Tüm Bloglar")
    if path == "/admin":
        def rows(kind, name):
            return "".join(f'<tr><td>{r["id"]}</td><td>{H(r.get(name, ""))}</td><td class="{"f" if r["pageTitle"] else ""}">{H(r["pageTitle"]) or "<i>(boş)</i>"}</td>'
                           f'<td class="{"f" if r["metaDescription"] else ""}">{H(r["metaDescription"]) or "<i>(boş)</i>"}</td></tr>' for r in DB[kind].values())
        return ('<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>Mağaza Paneli (SİMÜLASYON)</title><style>'
                'body{font:14px system-ui;margin:24px}table{border-collapse:collapse;width:100%;margin-bottom:24px}td,th{border:1px solid #ccc;padding:6px;text-align:left}'
                '.f{background:#d8f5e1}.b{background:#fff3cd;padding:8px;border-radius:6px}</style></head><body>'
                '<div class="b"><b>SİMÜLASYON</b> - gerçek IdeaSoft değil. SEO ajanının yazdığı alanlar yeşil görünür. Sayfayı yenileyerek izleyin.</div>'
                f'<h2>Ürünler</h2><table><tr><th>ID</th><th>Ürün adı</th><th>pageTitle (SEO başlığı)</th><th>metaDescription</th></tr>{rows("products", "fullName")}</table>'
                f'<h2>Kategoriler</h2><table><tr><th>ID</th><th>Ad</th><th>pageTitle</th><th>metaDescription</th></tr>{rows("categories", "name")}</table></body></html>')
    return None


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        path = self.path.split("?")[0].rstrip("/") or "/"
        if path == "/robots.txt":
            body, ct = "User-agent: *\nAllow: /\n", "text/plain"
        elif path == "/sitemap.xml":
            urls = ["/"] + [f"/urun/{i}" for i in DB["products"]] + [f"/kategori/{s}" for s in CATS] + ["/blog/icerik/corum-solar-aku"]
            body, ct = "<urlset>" + "".join(f"<url><loc>{BASE['site']}{u}</loc></url>" for u in urls) + "</urlset>", "text/xml"
        else:
            body, ct = render(path), "text/html; charset=utf-8"
        if body is None:
            self.send_response(404); self.end_headers(); return
        b = body.encode("utf-8")
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


class Api(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, obj):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def route(self):
        path, _, q = self.path.partition("?")
        return re.match(r"/admin-api/(products|categories|brands|product_details|tags|product_to_tags)(?:/(\d+))?$", path), q

    def do_GET(self):
        if not (self.headers.get("Authorization") or "").startswith("Bearer "): return self.send(401, {})
        if self.path.partition("?")[0] == "/admin-api/seo_pref": return self.send(200, SEO_PREF)
        m, q = self.route()
        if not m: return self.send(404, {})
        tbl = DB[m.group(1)]
        if m.group(2):
            if int(m.group(2)) not in tbl: return self.send(404, {})
            return self.send(200, _expand(m.group(1), tbl[int(m.group(2))]))
        self.send(200, [_expand(m.group(1), r) for r in tbl.values()] if re.search(r"(^|&)page=1(&|$)", q) else [])

    def do_PUT(self):
        if not (self.headers.get("Authorization") or "").startswith("Bearer "): return self.send(401, {})
        if self.path.partition("?")[0] == "/admin-api/seo_pref":
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            for k, v in body.items():
                if k in SEO_PREF and isinstance(v, dict):
                    SEO_PREF[k].update(v)
            return self.send(200, SEO_PREF)
        m, _ = self.route()
        if not m or not m.group(2): return self.send(404, {})
        DB[m.group(1)][int(m.group(2))].update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send(200, _expand(m.group(1), DB[m.group(1)][int(m.group(2))]))

    def do_POST(self):
        if not (self.headers.get("Authorization") or "").startswith("Bearer "): return self.send(401, {})
        m, _ = self.route()
        if not m or m.group(2) or m.group(1) not in ("tags", "product_to_tags"): return self.send(404, {})
        body, tbl = json.loads(self.rfile.read(int(self.headers["Content-Length"]))), DB[m.group(1)]
        nid = max(tbl, default=0) + 1
        tbl[nid] = {"id": nid, **body}
        self.send(201, tbl[nid])

    def do_DELETE(self):
        if not (self.headers.get("Authorization") or "").startswith("Bearer "): return self.send(401, {})
        m, _ = self.route()
        if not m or not m.group(2) or int(m.group(2)) not in DB[m.group(1)]: return self.send(404, {})
        del DB[m.group(1)][int(m.group(2))]
        self.send(204, {})


def start(site_port=8765, api_port=8766):
    BASE["site"] = f"http://127.0.0.1:{site_port}"
    for handler, port in ((Site, site_port), (Api, api_port)):
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    return BASE["site"], f"http://127.0.0.1:{api_port}"
