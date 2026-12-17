# -*- coding: utf-8 -*-
"""Kalite ve doğrulama raporu: üretilen önerilerin ve anahtar kelime kullanımının otomatik denetimi + insan kontrol listesi.
Çalıştır:  python kalite_raporu.py      (önce scan ve propose çalışmış olmalı)
Çıktı:     reports/kalite-raporu-*.html (tarayıcıda açıp PDF olarak yazdırabilirsiniz)  +  reports/manuel-kontrol.csv"""
import csv, datetime as dt, html, json, os
from collections import Counter

import seo_agent as A
import keywords as KW

H = html.escape


def pct(a, b):
    return f"%{100 * a / b:.0f} ({a}/{b})" if b else "ölçülemedi (veri yok)"


def tbl(head, rows):
    return ("<table><tr>" + "".join(f"<th>{H(h)}</th>" for h in head) + "</tr>" +
            "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>")


def allcaps(t):
    w = [x for x in t.split() if sum(c.isalpha() for c in x) >= 3]
    return bool(w) and sum(x == x.upper() for x in w) / len(w) > 0.5


def evaluate(cfg, pr, page, trends):
    """Tek öneriyi denetler. Dönen: (bayraklar, ölçümler)."""
    L, facts = cfg["limits"], page.get("facts", {})
    ot, od, nt, nd = pr["old"]["title"], pr["old"]["description"], pr["new"]["title"], pr["new"]["description"]
    ct, cd = nt != ot, nd != od
    flags, m = [], {"ct": ct, "cd": cd}
    if ct:
        r = A.check(nt, "title", facts, L)
        m["title_ok"] = r is None
        if r: flags.append("title: " + r)
        m["brand_ok"] = nt.endswith("| " + cfg["brand"])
        if allcaps(nt): flags.append("title büyük harfli")
    if cd:
        r = A.check(nd, "description", facts, L)
        m["desc_ok"] = r is None
        if r: flags.append("description: " + r)
        q = A.quality_issues(nd, facts)
        m["quality_ok"] = not q
        if q: flags.append(q[0][:110])
        old_good = od and L["desc_min"] <= len(od) <= L["desc_max"] + 10 and not ({"desc_dup", "desc_eq_title"} & set(pr["issues"]))
        m["old_good"] = bool(old_good)
        if old_good: flags.append("eski açıklama zaten uygundu: değiştirmek gerekli mi?")
    old_txt, new_txt = ot + " " + od, nt + " " + nd
    ptxt = " ".join([facts.get("name", ""), facts.get("category", ""), " ".join(facts.get("ozellikler", []))])
    seed = next((s for s in KW.build_seeds([page]) if trends.get(s)), "")
    tr = [t for t in trends.get(seed, []) if A.relevant_trend(t, ptxt)][:4] if seed else []
    m["trend_n"] = len(tr)
    m["trend_old"] = any(KW.coverage(t, old_txt)[0] >= 0.8 for t in tr)
    m["trend_new"] = any(KW.coverage(t, new_txt)[0] >= 0.8 for t in tr)
    kws = pr.get("keywords") or []
    m["kw_n"] = len(kws)
    m["kw_title"] = bool(kws) and KW.coverage(kws[0]["kelime"], nt)[0] >= 0.8
    return flags, m


def main():
    cfg = A.load_cfg()
    audit, props = A.jload("audit.json"), A.jload("proposals.json")
    if not audit or not props:
        raise SystemExit("Önce 'scan' ve 'propose' çalıştırın (data/audit.json ve data/proposals.json gerekli).")
    pages = {p["url"]: p for p in audit["pages"]}
    raw_trends = A.jload("canli-trendler.json", {}) or {}
    import serp as SERP
    trends = SERP.clean_trends(raw_trends)
    kwdb = A.load_keywords(cfg)
    rules_file = A.P("data", "google-kurallari.md")
    rules_date = dt.date.fromtimestamp(os.path.getmtime(rules_file)).isoformat() if os.path.exists(rules_file) else None

    ev = [(pr, *evaluate(cfg, pr, pages.get(pr["url"], {}), trends)) for pr in props]
    n = len(ev)
    descs = [(pr["new"]["description"], set(KW.words(pr.get("name") or pages.get(pr["url"], {}).get("facts", {}).get("name", ""))))
             for pr, _, m in ev if m["cd"]]
    sim_hi = 0
    for i in range(len(descs)):
        if any(A.similar(descs[i][0], descs[j][0], descs[i][1], descs[j][1]) > cfg["limits"].get("max_similarity", 0.8)
               for j in range(len(descs)) if j != i):
            sim_hi += 1

    kinds = Counter(p.get("kind", "other") for p in audit["pages"] if p.get("status") == 200)
    sev = Counter(i["severity"] for i in audit["issues"])
    top = Counter(i["id"] for i in audit["issues"]).most_common(8)
    src = Counter(pr["source"] for pr in props)
    ct = [m for _, _, m in ev if m["ct"]]
    cd = [m for _, _, m in ev if m["cd"]]
    tr_el = [m for _, _, m in ev if m["trend_n"]]
    kw_el = [m for _, _, m in ev if m["kw_n"]]
    ok_all = sum(1 for _, f, _ in ev if not f)
    seeds_n, seeds_hit = len(raw_trends), sum(1 for v in raw_trends.values() if v)

    h = ["<!doctype html><html lang='tr'><head><meta charset='utf-8'><title>SEO Ajanı Kalite Raporu</title><style>"
         "body{font:15px/1.5 system-ui,sans-serif;max-width:1000px;margin:24px auto;padding:0 16px;color:#1b1f24}"
         "table{border-collapse:collapse;width:100%;margin:10px 0;font-size:13px}td,th{border:1px solid #ccd;padding:6px;text-align:left;vertical-align:top}"
         "th{background:#eef}.w{background:#fff3cd;padding:10px;border-radius:6px}.ok{color:#1a8a4a}.bad{color:#c62f2f}h2{margin-top:28px}"
         "@media print{body{max-width:none}}</style></head><body>",
         "<h1>SEO Ajanı: Kalite ve Doğrulama Raporu</h1>",
         f"<p>Site: <b>{H(cfg['site'])}</b> · Tarih: {dt.date.today()} · Yerel model: <b>{H(str(cfg.get('llm', {}).get('model')))}</b></p>",
         "<h2>1. Özet</h2>", tbl(["Ölçü", "Değer"], [
             ["Taranan sayfa (HTTP 200)", f"{sum(kinds.values())} (ürün {kinds['product']}, kategori {kinds['category']}, blog {kinds['blog']}, diğer {kinds['other'] + kinds['home']})"],
             ["Tespit edilen sorun", " · ".join(f"{k}: {sev.get(k, 0)}" for k in ("Critical", "High", "Medium", "Low"))],
             ["Üretilen öneri", f"{n} (yerel AI: {src.get('ai', 0)}, şablon: {src.get('şablon', 0)})"],
             ["Otomatik denetimde hiç bayrağı olmayan öneri", pct(ok_all, n)]]),
         "<p>En sık sorunlar: " + ", ".join(f"{H(A.RULES[k][1])} ({v})" for k, v in top if k in A.RULES) + "</p>",
         "<h2>2. Veri kaynakları ve sınırları</h2>", tbl(["Kaynak", "Durum", "Sınır"], [
             ["Google Autocomplete (canlı arama önerileri)", f"{seeds_n} tohum kelimeden {seeds_hit} tanesi sonuç döndü",
              "Gerçek ve güncel aramaları yansıtır; <b>aylık arama hacmi içermez</b>; resmi API değildir."],
             ["Google Ads Anahtar Kelime Planlayıcı (hacim)", (f"{len(kwdb)} kelime yüklü" if kwdb else "<b>kullanılmadı</b> (veri yok)"),
              "Hacme göre sıralı anahtar kelime seçimi yalnızca bu veri varsa çalışır." if not kwdb else "Aralık verirse alt sınır kullanılır."],
             ["Google resmi SEO belgeleri", f"özet güncelleme: {rules_date or 'yalnızca pakete dahil sürüm'}",
              "Özeti yerel model çıkarır; kaynak bağlantılar kontrol edilmeli."],
             ["Ürün bilgisi (açıklama, özellik tablosu)", "Sitenin kendi sayfalarından okunur", "Sayfa yapısı değişirse okuma eksik kalabilir."]]),
         "<h2>3. Otomatik denetim sonuçları (üretilen önerilerde)</h2>", tbl(["Denetim", "Sonuç"], [
             ["Title uzunluk ve kural uyumu (30-60 krk, yasak ifade yok)", pct(sum(m.get("title_ok", False) for m in ct), len(ct))],
             ["Description uzunluk ve kural uyumu", pct(sum(m.get("desc_ok", False) for m in cd), len(cd))],
             ["Metindeki tüm rakamlar sayfadan okunan bilgilerde var (uydurma rakam yok)",
              pct(sum(1 for pr, f, m in ev if not any("rakam" in x for x in f)), n)],
             ["Description dolgu/jenerik değil, somut bilgi içeriyor", pct(sum(m.get("quality_ok", False) for m in cd), len(cd))],
             ["Title sonunda marka", pct(sum(m.get("brand_ok", False) for m in ct), len(ct))],
             ["Başka bir öneriyle aşırı benzer açıklama (%80+)", f"{sim_hi} öneri"],
             ["Canlı arama ifadesi kapsaması (ürüne uygun trendi olan önerilerde): ÖNCE → SONRA",
              f"{sum(m['trend_old'] for m in tr_el)}/{len(tr_el)} → {sum(m['trend_new'] for m in tr_el)}/{len(tr_el)}" if tr_el else "ölçülemedi (ürüne uygun trend yok)"],
             ["Hacimli anahtar kelime 1. sırada title'da", pct(sum(m["kw_title"] for m in kw_el), len(kw_el)) if kw_el else "ölçülemedi (Planlayıcı verisi yok)"],
             ["Zaten uygun olan açıklamanın gereksiz değiştirilmesi", f"{sum(1 for m in cd if m.get('old_good'))} öneri (incelenmeli)"]]),
         "<div class='w'><b>Önemli:</b> Bu denetimler biçimi, rakam tutarlılığını ve jenerik ifadeyi otomatik ölçer. Değerlerin <b>sitedeki gerçek bilgiyle</b> "
         "aynı olduğu, açıklamanın <b>doğal</b> okunduğu ve sıralamaya etkisi ölçülmemiştir. Bunun için <code>manuel-kontrol.csv</code> dosyasındaki örneklem elle doldurulmalıdır.</div>",
         "<h2>4. Önce / sonra örnekleri</h2>"]
    rows = []
    for pr, f, m in sorted(ev, key=lambda x: (not x[1], x[0]["url"]))[:12]:
        rows.append([f"<a href='{H(pr['url'])}'>{H(pr['url'].split('/')[-1][:40])}</a>",
                     H(pr["old"]["title"]) + "<br><i>" + H(pr["old"]["description"][:140]) + "</i>",
                     H(pr["new"]["title"]) + "<br><i>" + H(pr["new"]["description"]) + "</i>",
                     ("<span class='bad'>" + H("; ".join(f)) + "</span>") if f else "<span class='ok'>bayrak yok</span>"])
    h.append(tbl(["Sayfa", "Eski", "Yeni", "Otomatik denetim"], rows))
    h += ["<h2>5. Yapılmayan / doğrulanamayan</h2><ul><li>IdeaSoft'a yazma bu aşamada test edilmedi (bilerek).</li>"
          "<li>Yeni başlık/açıklamaların arama sıralamasına veya tıklamaya etkisi ölçülmedi (Search Console ile yayın öncesi/sonrası izlenmeli).</li>"
          "<li>Arama hacmi verisi yoksa 'en çok aranan' iddiası yalnızca Autocomplete önerilerine dayanır.</li></ul>",
          "<h2>6. Sonraki adımlar</h2><ol><li><code>manuel-kontrol.csv</code> örneklemini 2 kişi doldursun, kabul oranı hesaplansın.</li>"
          "<li>Google Ads hesabı/developer token ile gerçek arama hacmi bağlansın (veya Planlayıcı CSV'si eklensin).</li>"
          "<li>Kabul oranı yeterliyse IdeaSoft API ile küçük partilerle (ör. 10 ürün) yazma testi yapılsın.</li></ol></body></html>"]

    out = A.P("reports", f"kalite-raporu-{dt.datetime.now():%Y%m%d-%H%M}.html")
    open(out, "w", encoding="utf-8").write("\n".join(h))
    with open(A.P("reports", "manuel-kontrol.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "eski_title", "yeni_title", "eski_description", "yeni_description", "otomatik_denetim",
                    "rakamlar_sitedekiyle_ayni_mi(E/H)", "aciklama_urune_ozgu_mu(E/H)", "baslik_dogal_mi(E/H)",
                    "anahtar_kelime_dogal_mi(E/H)", "karar(Uygula/Duzelt/Reddet)", "not"])
        for pr, fl, _ in ev:
            w.writerow([pr["url"], pr["old"]["title"], pr["new"]["title"], pr["old"]["description"], pr["new"]["description"],
                        "; ".join(fl) or "bayrak yok", "", "", "", "", "", ""])
    print(f"Rapor: {out}\nManuel kontrol listesi: {A.P('reports', 'manuel-kontrol.csv')}\n"
          f"Özet: {n} öneri, otomatik denetimde bayraksız: {ok_all}/{n}")


if __name__ == "__main__":
    main()
