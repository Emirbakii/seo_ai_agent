# -*- coding: utf-8 -*-
"""Araştırma katmanı: bir kayıt (ürün/marka/kategori/etiket/genel sayfa) için yazmadan önce toplanan kanıtlar.

Kaynaklar
  1. Google Search Console (data/gsc.json; 'gsc-sync' ile güncellenir): sayfanın Google'da GERÇEKTEN göründüğü sorgular,
     gösterim, tıklama, ortalama sıra. Hedef kelime seçiminde arama hacminden ÖNCE gelir (bu sayfanın kendi verisi).
  2. Anahtar kelime CSV / Google Ads (keywords.py): aylık arama hacmi.
  3. IdeaSoft yardım + Admin API + MCP belgeleri (data/ideasoft-docs): o alanın kuralı, model isteminde kaynak olarak.
  4. knowledge.md: mağazanın kendi SEO kuralları.

Sorgular bilgi DEĞİL, talep sinyalidir: içindeki rakam/özellik ürüne ait olmayabilir ('400w panel' sorgusu 550 W ürün
sayfasında görünebilir). Bu yüzden istemlere 'dogrulanmis_bilgiler' dışında, ayrı anahtarla verilir.
"""
import os

import gsc as GSC
import ideasoft_docs
import ideasoft_seo as ISEO

DOC_TOPICS = {
    "product": ("ürün sayfası seo başlık açıklama hedef kelime değişken", "seo-yardim"),
    "brand": ("marka sayfası seo başlık açıklama alt içerik hedef kelime", "seo-yardim"),
    "category": ("kategori sayfası seo başlık açıklama alt içerik", "seo-yardim"),
    "tag": ("seo+ etiket sayfası başlık açıklama etiket", "seo-yardim"),
    "pref": ("seo ayarları ana sayfa diğer seo ayarları başlık açıklama kesme işareti", "seo-yardim"),
    "content": ("seo analizi içerik kelime sayısı hedef kelime oranı okuyucu", "seo-yardim"),
}


class Research:
    def __init__(self, cfg, data_dir):
        self.cfg, self.data_dir = cfg, data_dir
        g = cfg.get("gsc") or {}
        self.min_impr = int(g.get("min_impressions") or 10)
        self.g = GSC.GscData(os.path.join(data_dir, "gsc.json"))
        self._docs = {}

    # ---------- durum
    def summary(self):
        if not self.g:
            return "Search Console verisi yok (gsc-login + gsc-sync ile eklenir; ajan onsuz da çalışır)"
        d = self.g.d
        old = self.g.age_days()
        return (f"Search Console: {len(self.g.rows)} sayfa-sorgu satırı, {d.get('start')} - {d.get('end')}"
                + (f"  (UYARI: {old} gün önce çekildi, 'gsc-sync' ile yenileyin)" if old > 14 else ""))

    # ---------- Search Console
    def queries(self, rec=None, url=None, n=8):
        if not self.g:
            return []
        if url:
            return self.g.queries(page=url, n=n, min_impr=1)
        return self.g.queries(slug=(rec or {}).get("slug"), n=n, min_impr=1)

    def kw_rows(self, rec=None, url=None):
        q = self.queries(rec, url, n=50)
        return [{"keyword": x["query"], "volume": x["impressions"], "source": "gsc", "position": x["position"],
                 "clicks": x["clicks"]} for x in q if x["impressions"] >= self.min_impr]

    def impressions(self, rec=None, url=None):
        if not self.g:
            return 0
        return self.g.page_totals(slug=(rec or {}).get("slug") if not url else None, page=url)["impressions"]

    def pick_keyword(self, name, current, kwdb, min_volume, rec=None, url=None):
        """Önce bu sayfanın GSC sorguları (adda geçen, en çok gösterim alan), sonra arama hacmi verisi, sonra ad kuralları."""
        for r in sorted(self.kw_rows(rec, url), key=lambda r: -r["volume"]):
            if ISEO.kw_count(name, r["keyword"]) > 0 and len(r["keyword"].split()) >= 2:
                return r["keyword"], (f"Search Console: bu sayfa '{r['keyword']}' aramasında {r['volume']} kez gösterildi "
                                      f"(ortalama sıra {r['position']}), sorgu adda geçiyor")
        return ISEO.pick_target_keyword(name, current, kwdb, min_volume)

    def prompt_block(self, rec=None, url=None, n=8):
        """İstemlere eklenecek 'google_arama_sorgulari' listesi (yalnız sorgu + gösterim + sıra)."""
        return [{"sorgu": q["query"], "gosterim": q["impressions"], "tiklama": q["clicks"], "sira": q["position"]}
                for q in self.queries(rec, url, n=n)]

    def opportunity(self, rec=None, url=None):
        """Çok gösterim + düşük tıklama oranı = başlık/açıklama iyileştirmesinin en çok getireceği sayfalar."""
        if not self.g:
            return 0.0
        t = self.g.page_totals(slug=(rec or {}).get("slug") if not url else None, page=url)
        exp_ctr = 0.30 if t["position"] <= 1.5 else 0.15 if t["position"] <= 3 else 0.06 if t["position"] <= 10 else 0.01
        return max(0.0, t["impressions"] * exp_ctr - t["clicks"])

    # ---------- IdeaSoft belgeleri
    def docs(self, topic, max_chars=2200):
        if topic not in self._docs:
            q, src = DOC_TOPICS.get(topic, (topic, None))
            self._docs[topic] = ideasoft_docs.search_ideasoft_docs(self.data_dir, q, source_filter=src, top_k=3, max_chars=max_chars)
        return self._docs[topic]

    def kb(self, base_kb, topic):
        d = self.docs(topic)
        return base_kb + ("\n\n## IdeaSoft yardım belgesinden ilgili kurallar (kaynak)\n" + d if d else "")

    def evidence(self, rec=None, url=None):
        """Rapora yazılan kısa kanıt satırı."""
        q = self.queries(rec, url, n=3)
        if not q:
            return ""
        return "GSC: " + ", ".join(f"'{x['query']}' {x['impressions']} gösterim/sıra {x['position']}" for x in q)
