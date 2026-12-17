#!/usr/bin/env python3
"""Yerel sahte site + sahte IdeaSoft API ile ajanın tüm akışını uçtan uca test eder (gerçek siteye dokunmaz)."""
import http.server, json, os, re, subprocess, sys, tempfile, threading

SITE, API = "http://127.0.0.1:8765", "http://127.0.0.1:8766"
HEAD = '<meta name="viewport" content="width=device-width, user-scalable=no">'


def product(name, price, sku):
    return (f'<html><head><title>{name}</title><meta name="description" content="{name}">{HEAD}</head><body>'
            f'<ol><li><a href="/">Anasayfa</a></li><li><a href="/kategori/gp">Güneş Panelleri</a></li><li>Güneş Paneli</li></ol>'
            f'<h1>{name}</h1><div>Stok Kodu</div><div>{sku}</div><div>Garanti Süresi</div><div>24 Ay</div>'
            f'<div>Fiyat</div><div>{price} TL + KDV</div><div>Ürün Bilgisi</div><div>Yorumlar</div>'
            f'<div>Ürün Bilgisi</div><p>Güneş paneli teknik değerleri.</p><table><tr><td>Maksimum Güç</td><td>700 W</td></tr></table><div>Yorumlar</div></body></html>')


BLOG = ("<html><head><title>Çorum Solar Akü</title><meta name='description' content='x'></head><body><h1>Çorum Solar Akü</h1>"
        + " ".join("Çorum solar akü sistemleri ile enerjinizi depolayın ve çorum solar akü çözümleri sunuyoruz." for _ in range(8))
        + " Tüm Bloglar</body></html>")
PAGES = {
    "/": "<html><head><title>Ana</title></head><body><h1>Kamusolar</h1></body></html>",
    "/urun/p1": product("700W BIFACIAL TOPCON GÜNEŞ PANELİ", "8.793,05", "SLRPNL0700TPCHC"),
    "/urun/p2": product("ATL 550W A WB GÜNEŞ PANELİ", "0,00", "ATL550"),
    "/kategori/gp": ('<html><head><title>Güneş Paneli Çeşitleri ve Fiyatları</title><meta name="description" content="">' + HEAD +
                     '</head><body><ol><li><a href="/">Anasayfa</a></li><li>Güneş Paneli</li></ol><h1>Güneş Panelleri</h1>'
                     '<div>Toplam 60 ürün</div><a href="/kategori/gp?marka=1">ATL (3)</a></body></html>'),
    "/blog/icerik/corum": BLOG,
    "/doc/title-link": "<html><body><article><h1>Title links</h1><p>Use unique descriptive titles for each page.</p></article></body></html>",
}
DB = {"products": {1: {"id": 1, "sku": "SLRPNL0700TPCHC", "fullName": "700W BIFACIAL TOPCON GÜNEŞ PANELİ", "pageTitle": "", "metaDescription": "", "price": 5},
                   2: {"id": 2, "sku": "ATL550", "fullName": "ATL 550W A WB GÜNEŞ PANELİ", "pageTitle": "", "metaDescription": ""}},
      "categories": {5: {"id": 5, "name": "Güneş Paneli", "pageTitle": "", "metaDescription": ""}}}


class Site(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        if self.path == "/robots.txt": body, ct = "User-agent: *\nAllow: /\n", "text/plain"
        elif self.path == "/sitemap.xml": body, ct = "<urlset>" + "".join(f"<url><loc>{SITE}{p}</loc></url>" for p in PAGES) + "</urlset>", "text/xml"
        elif self.path in PAGES: body, ct = PAGES[self.path], "text/html; charset=utf-8"
        else: self.send_response(404); self.end_headers(); return
        b = body.encode(); self.send_response(200); self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


class Api(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, code, obj):
        b = json.dumps(obj).encode(); self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def route(self):
        path, _, q = self.path.partition("?")
        m = re.match(r"/admin-api/(products|categories)(?:/(\d+))?$", path)
        return m, q

    def do_GET(self):
        if self.headers.get("Authorization") != "Bearer TESTTOKEN": return self.send(401, {})
        m, q = self.route()
        if not m: return self.send(404, {})
        tbl = DB[m.group(1)]
        if m.group(2): return self.send(200, tbl[int(m.group(2))])
        self.send(200, list(tbl.values()) if "page=1" in q else [])

    def do_PUT(self):
        if self.headers.get("Authorization") != "Bearer TESTTOKEN": return self.send(401, {})
        m, _ = self.route()
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        DB[m.group(1)][int(m.group(2))].update(body)
        self.send(200, DB[m.group(1)][int(m.group(2))])


OLLAMA_CALLS = {"json": 0, "sim_rejected": 0, "saw_rules": False, "names": [], "last": None, "dup_done": False}
CLOSINGS = ["Teknik değerler, garanti ve stok bilgileri ürün sayfasında yer alır; hemen karşılaştırın.",
            "Güç, verim ve montaj detaylarını inceleyip ihtiyacınıza uygun modeli seçebilirsiniz.",
            "Projenize uygun çözümü belirlemek için bize ulaşın; uzman ekibimiz yardımcı olur.",
            "Sistem tasarımınıza göre uyumluluğu kontrol edin ve siparişinizi oluşturun."]


class Ollama(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def send(self, obj):
        b = json.dumps(obj).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        self.send({"models": [{"name": "qwen2.5:7b"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if req.get("format") != "json":
            return self.send({"message": {"content": "- Başlık benzersiz ve açıklayıcı olmalı."}})
        OLLAMA_CALLS["json"] += 1
        if "Google resmi kuralları" in req["messages"][0]["content"] and "title-link" in req["messages"][0]["content"]:
            OLLAMA_CALLS["saw_rules"] = True
        content = req["messages"][1]["content"]
        facts = json.loads(content.split("\n\nGERİ BİLDİRİM")[0])["dogrulanmis_bilgiler"]
        name = facts.get("name", "")
        if name not in OLLAMA_CALLS["names"]:
            OLLAMA_CALLS["names"].append(name)
        if "GERİ BİLDİRİM" not in content:   # ilk yanıt kusurlu: çok uzun title + uydurma rakam + kısa açıklama
            return self.send({"message": {"content": json.dumps({"title": f"{name} Fiyatı ve Özellikleri 25 Yıl Garantili | Kamusolar", "description": "Kısa"})}})
        if "benziyor" in content:
            OLLAMA_CALLS["sim_rejected"] += 1
            closing = CLOSINGS[(CLOSINGS.index(OLLAMA_CALLS["last"]) + 1) % 4]
        elif len(OLLAMA_CALLS["names"]) == 2 and not OLLAMA_CALLS["dup_done"] and OLLAMA_CALLS["last"]:
            OLLAMA_CALLS["dup_done"] = True      # 2. ürün için 1. ürünün cümlesini aynen tekrarla -> ajan reddetmeli
            closing = OLLAMA_CALLS["last"]
        else:
            closing = CLOSINGS[OLLAMA_CALLS["json"] % 4]
        OLLAMA_CALLS["last"] = closing
        title = f"{name} Fiyatı | Kamusolar"
        desc = f"{name} Kamusolar'da. {closing}"
        if len(desc) < 115:
            desc += " Detaylar için sayfayı ziyaret edin."
        keys = ("başlık", "açıklama") if OLLAMA_CALLS["json"] % 2 else ("title", "description")
        self.send({"message": {"content": json.dumps({keys[0]: title, keys[1]: desc})}})


def serve(handler, port):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def main():
    serve(Site, 8765); serve(Api, 8766); serve(Ollama, 8767)
    tmp = tempfile.mkdtemp()
    cfgp = os.path.join(tmp, "cfg.json")
    json.dump({"site": SITE, "delay": 0, "ideasoft": {"base_url": API},
               "llm": {"provider": "ollama", "host": "http://127.0.0.1:8767", "model": "qwen2.5:7b"},
               "google_docs": [SITE + "/doc/title-link"]}, open(cfgp, "w"))
    # Keyword Planner biçiminde (UTF-16, TSV, üstte 2 açıklama satırı) örnek dışa aktarım
    os.makedirs(os.path.join(tmp, "data"), exist_ok=True)
    kwrows = [("güneş paneli", "10K – 100K"), ("700 watt güneş paneli", "1K – 10K"), ("bifacial güneş paneli", "100 – 1K"),
              ("güneş paneli fiyatları", "1K – 10K"), ("akü", "10K – 100K"), ("güneş paneli", "5K – 10K")]
    with open(os.path.join(tmp, "data", "anahtar-kelimeler.csv"), "w", encoding="utf-16") as kf:
        kf.write("Anahtar Kelime Planlayıcı\n1 Ara 2025 - 30 Kas 2026\nAnahtar kelime\tOrtalama aylık arama sayısı\n" +
                 "\n".join(f"{a}\t{b}" for a, b in kwrows) + "\n")
    env = {**os.environ, "SEO_AGENT_HOME": tmp, "SEO_AGENT_CONFIG": cfgp, "IDEASOFT_ACCESS_TOKEN": "TESTTOKEN",
           "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost"}
    env.pop("ANTHROPIC_API_KEY", None)
    here = os.path.dirname(os.path.abspath(__file__))

    def run(args, stdin=""):
        r = subprocess.run([sys.executable, os.path.join(here, "seo_agent.py")] + args, input=stdin, text=True,
                           capture_output=True, env=env)
        print(f"$ seo_agent.py {' '.join(args)}\n{r.stdout}{r.stderr}")
        assert r.returncode == 0, "komut başarısız"
        return r.stdout

    out = run(["scan"])
    rep = open(sorted(f for f in (os.path.join(tmp, "reports", x) for x in os.listdir(os.path.join(tmp, "reports"))))[-1], encoding="utf-8").read()
    for must in ("Blogda H2/H3", "soru formatlı", "terim tanımı", "0 TL fiyat", "Anahtar kelime doldurma", "Description, title ile aynı", "yakınlaştırmayı"):
        assert must in rep, f"raporda yok: {must}"
    out = run(["keywords"])
    assert "güneş paneli" in out and "10000" in out, "Keyword Planner CSV okunamadı"
    run(["rules-update"])
    gk = open(os.path.join(tmp, "data", "google-kurallari.md"), encoding="utf-8").read()
    assert SITE + "/doc/title-link" in gk and "benzersiz" in gk, "rules-update çalışmadı"
    out = run(["llm-test"])
    assert "Kaynak: ai" in out, "llm-test ai üretemedi"
    assert "reddedildi" in out and "rakam" in out, "reddedilme nedeni gösterilmiyor"
    run(["propose"])
    props = json.load(open(os.path.join(tmp, "data", "proposals.json"), encoding="utf-8"))
    assert all(p["source"] == "ai" for p in props), [(p["url"], p["source"], p.get("ai_note")) for p in props]
    assert not any("999" in p["new"]["title"] for p in props), "uydurma rakam engellenmedi"
    assert OLLAMA_CALLS["saw_rules"], "Google kuralları modele gönderilmedi"
    assert OLLAMA_CALLS["sim_rejected"] >= 1, "benzer açıklama reddedilmedi"
    prod = [p for p in props if p["kind"] == "product"]
    assert prod[0]["keywords"] and prod[0]["keywords"][0]["kelime"] == "güneş paneli", prod[0]["keywords"]
    assert prod[0]["keywords"][0]["aylik_arama"] == 10000, "hacim alt sınırı yanlış"
    audit = json.load(open(os.path.join(tmp, "data", "audit.json"), encoding="utf-8"))
    assert any("Maksimum Güç: 700 W" in x["facts"].get("ozellikler", []) for x in audit["pages"]), "özellik tablosu okunamadı"
    sys.path.insert(0, here)
    import seo_agent as A
    ds = [p["new"]["description"] for p in props if p["new"]["description"] != p["old"]["description"]]
    for i in range(len(ds)):
        for j in range(i + 1, len(ds)):
            assert A.similar(ds[i], ds[j], set(), set()) < 0.95, "açıklamalar neredeyse aynı"
    out = run(["review"], "e\ne\ne\n")                      # dry-run: hiçbir şey yazılmamalı
    assert DB["products"][1]["pageTitle"] == "", "dry-run yazdı!"
    env2 = {**env, "OLLAMA_HOST": "127.0.0.1:1"}          # Ollama kapalıyken şablona düşmeli
    r = subprocess.run([sys.executable, os.path.join(here, "seo_agent.py"), "propose"], text=True, capture_output=True, env=env2)
    print(r.stdout); assert "şablona düşülüyor" in r.stdout
    props = json.load(open(os.path.join(tmp, "data", "proposals.json"), encoding="utf-8"))
    assert all(p["source"] == "şablon" for p in props), "fallback çalışmadı"
    run(["propose"])
    out = run(["review", "--live"], "e\nh\ne\n")            # 1. onay, 2. ret, 3. onay
    assert "UYGULANDI" in out
    done = [p for p in DB["products"].values() if p["pageTitle"]] + [c for c in DB["categories"].values() if c["pageTitle"]]
    assert len(done) == 2, f"2 kayıt yazılmalıydı, {len(done)}"
    p1 = DB["products"][1]
    assert 30 <= len(p1["pageTitle"]) <= 60 and "Kamusolar" in p1["pageTitle"] and p1["metaDescription"], p1
    print("Yazılan örnek:", p1["pageTitle"], "|", p1["metaDescription"])
    bk = os.path.join(tmp, "backups")
    last = sorted(os.listdir(bk))[-1]
    run(["rollback", os.path.join(bk, last)], "e\n")
    assert all(not p["pageTitle"] for p in DB["products"].values()), "rollback çalışmadı"
    run(["content"])
    assert "Blog" in open(os.path.join(tmp, "reports", "icerik-onerileri.md"), encoding="utf-8").read()
    run(["dashboard"])
    dash = open(os.path.join(tmp, "reports", "dashboard.html"), encoding="utf-8").read()
    assert "__DATA__" not in dash and "Onay ve uygulama" in dash and "uygulandı" in dash
    print("DASHBOARD_PATH=" + os.path.join(tmp, "reports", "dashboard.html"))
    print("\nTÜM TESTLER GEÇTİ: tarama, ürün özellik tablosu, Keyword Planner CSV (UTF-16), anahtar kelime seçimi, Google kuralları (rules-update), yerel AI, uydurma rakam engeli, benzer açıklama engeli, şablona düşme, dry-run, onaylı yazma, ret, doğrulama, geri alma")


if __name__ == "__main__":
    main()
