#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Kamusolar SEO Ajanı: tarar -> sorunları bulur -> öneri üretir -> İZİN İSTEYEREK IdeaSoft'a yazar.

Komutlar: scan | propose [--limit N] | review [--live] | run [--live] | discover | rollback DOSYA | learn "kural"
"""
import ideasoft_docs
import ideasoft_mcp
import ideasoft_seo as ISEO
import gsc as GSCM
import research as RSM
import ollama_agent as OA
import argparse, csv, datetime as dt, difflib, hashlib, json, os, re, sys, time
from collections import Counter
from urllib import robotparser
from urllib.parse import urldefrag, urljoin, urlparse
import requests
from bs4 import BeautifulSoup

import keywords as KW
import serp as SERP

HERE = os.path.dirname(os.path.abspath(__file__))
KW.load_dotenv(os.path.join(HERE, ".env"))
HOME = os.environ.get("SEO_AGENT_HOME", HERE)
CFG_PATH = os.environ.get("SEO_AGENT_CONFIG", os.path.join(HERE, "config.json"))
KB_PATH = os.path.join(HERE, "knowledge.md")
UA = "SEOAgent/1.0 (site-owner audit)"
RES = {"product": "/admin-api/products", "category": "/admin-api/categories"}
ACR = {"TOPCON", "LIFEPO4", "MPPT", "PWM", "AGM", "DC", "AC", "UPS", "LED", "BMS", "MC4", "PV", "WIFI"}
BANNED = ["en ucuz", "bir numara", "%100", "garanti eder", "kalıcı olarak sıfırla", "kesin çözüm"]
SKIP = ("/sepet", "/uye", "/hesabim", "/arama", "/siparis", "/login", "/odeme")
TITLE_IDS = {"title_missing", "title_long", "title_short", "title_dup", "title_no_brand"}
DESC_IDS = {"desc_missing", "desc_short", "desc_long", "desc_dup", "desc_eq_title"}

# id: (önem, başlık, ne yapılmalı, otomatik düzeltilebilir mi)
RULES = {
    "http_error": ("Critical", "Sayfa 200 dönmüyor", "Yönlendirme/silinme durumunu kontrol edin.", False),
    "noindex": ("Critical", "Ürün/kategori sayfası noindex", "Bilinçli değilse noindex'i kaldırın.", False),
    "title_missing": ("Critical", "Title yok", "Benzersiz 30-60 karakter title yazın.", True),
    "desc_missing": ("High", "Meta description yok", "110-155 karakter description yazın.", True),
    "desc_eq_title": ("High", "Description, title ile aynı", "Sayfaya özgü açıklama yazın.", True),
    "h1_missing": ("High", "H1 yok", "Sayfaya tek bir H1 ekleyin (tema düzenlemesi).", False),
    "canonical_missing": ("High", "Canonical yok", "Kendini işaret eden canonical ekleyin.", False),
    "price_zero": ("High", "Ürün fiyatı 0 TL görünüyor", "Ürünü pasife alın veya gerçek fiyatı girin.", False),
    "title_long": ("Medium", "Title 60 karakterden uzun", "Kısaltın; marka sonda kalsın.", True),
    "title_short": ("Medium", "Title çok kısa", "Anahtar kelime + marka ile genişletin.", True),
    "title_dup": ("Medium", "Aynı title birden fazla sayfada", "Her sayfaya özgü yapın.", True),
    "desc_short": ("Medium", "Description çok kısa", "110+ karaktere tamamlayın.", True),
    "desc_long": ("Medium", "Description 155 karakterden uzun", "Kısaltın.", True),
    "desc_dup": ("Medium", "Aynı description birden fazla sayfada", "Her sayfaya özgü yapın.", True),
    "h1_multiple": ("Medium", "Birden fazla H1", "Tek H1 bırakın.", False),
    "canonical_other": ("Medium", "Canonical başka URL'ye işaret ediyor", "Doğruluğunu kontrol edin.", False),
    "viewport_zoom": ("Medium", "Viewport yakınlaştırmayı engelliyor (user-scalable=no)", "Temadan kaldırın (erişilebilirlik).", False),
    "stuffing": ("Medium", "Anahtar kelime doldurma şüphesi", "Metni doğal dille yeniden yazın.", False),
    "product_thin": ("Medium", "Ürün açıklaması çok kısa", "Kullanım alanı/uyumluluk içeren açıklama ekleyin.", False),
    "blog_short": ("Medium", "Blog çok kısa (300 kelimeden az)", "Konuyu derinleştirin: tanım, kullanım, seçim kriterleri.", False),
    "blog_structure": ("Medium", "Blogda H2/H3 alt başlığı yok", "Konuyu H2 başlıklara bölün (okunabilirlik + AI aramaları).", False),
    "blog_no_qa": ("Low", "Blogda soru formatlı başlık yok", "'... nedir?', '... nasıl seçilir?' gibi H2 soruları ekleyin ve altında kısa net cevap verin.", False),
    "blog_no_def": ("Low", "Blogda terim tanımı yok", "Ana terimi 1-2 cümleyle tanımlayın ('X, ... anlamına gelir').", False),
    "blog_no_links": ("Low", "Blogdan ürün/kategoriye iç link yok", "İlgili ürün ve kategorilere bağlantı verin.", False),
    "title_no_brand": ("Low", "Title'da marka adı yok", "Marka adını ekleyin (SEO görünürlüğü için Kamusolar eklentisi önerilir).", True),
    "og_missing": ("Low", "Open Graph etiketleri eksik", "og:title/description/image ekleyin.", False),
    "img_alt": ("Low", "Alt metni olmayan görsel", "Görsellere alt metin ekleyin.", False),
    "keyword_opt": ("Medium", "Arama trendi / anahtar kelime fırsatı", "Hedef anahtar kelimeler ve canlı arama trendleriyle zenginleştirin.", True),
}
SEV = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}


# ---------------------------------------------------------------- yardımcılar
def deep_update(a, b):
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            deep_update(a[k], v)
        else:
            a[k] = v
    return a


def load_cfg():
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    if CFG_PATH != os.path.join(HERE, "config.json") and os.path.exists(CFG_PATH):
        with open(CFG_PATH, encoding="utf-8") as f:
            deep_update(cfg, json.load(f))
    return cfg


def P(*a):
    p = os.path.join(HOME, *a)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    return p


def jload(name, default=None):
    p = P("data", name)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def jsave(name, obj):
    with open(P("data", name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def tl(s):
    return re.sub(r"\s+", " ", (s or "")).replace("İ", "i").replace("I", "ı").lower().strip()


TR_WORDS = {"AKILLI": "Akıllı", "ISI": "Isı", "KABLO": "Kablo", "SIRALI": "Sıralı", "KISA": "Kısa", "TEK": "Tek",
            "VE": "ve", "İLE": "ile", "İÇİN": "için", "ÇİFT": "Çift"}
TR_CH = "İŞĞÜÖÇ"


def cap(w):
    """Büyük harfli kelimeyi düzgün yazıma çevirir. Türkçe harf (İ,Ş,Ğ,Ü,Ö,Ç) içeriyorsa I->ı (CİHAZI->Cihazı),
    içermiyorsa teknik/İngilizce kabul edip I->i (BIFACIAL->Bifacial)."""
    def one(x):
        if x.upper() in TR_WORDS:
            return TR_WORDS[x.upper()]
        low = (x.replace("İ", "i").replace("I", "ı") if any(c in x for c in TR_CH) else x.replace("İ", "i")).lower()
        f = low[:1]
        return {"i": "İ", "ı": "I"}.get(f, f.upper()) + low[1:]
    return "-".join(one(x) for x in w.split("-"))


def nice(name):
    name = (name or "").strip()
    letters = [c for c in name if c.isalpha()]
    if not letters or not all(c == c.upper() for c in letters):
        return name
    out = []
    for w in name.split():
        core = re.sub(r"[^\wÇĞİÖŞÜ]", "", w)
        keep = (re.search(r"\d", w) or core.upper() in ACR or
                (len(core) <= 3 and core.isalpha() and core.upper() not in TR_WORDS and not any(c in core for c in TR_CH)))
        out.append(w if keep else cap(w))
    return " ".join(out)


def polish_tr_text(txt):
    """Model çıktısındaki yaygın Türkçe yazım hatalarını (örn. 'Inceleyin') düzeltir."""
    s = re.sub(r"\s+", " ", (txt or "")).strip()
    s = re.sub(r"\bInceleyin\b", "İnceleyin", s)
    s = re.sub(r"\binceleyin\b", "inceleyin", s)
    return s


def trunc(s, n):
    if len(s) <= n:
        return s
    return s[:n].rsplit(" ", 1)[0].rstrip(" ,.-|")


def fit_title(title, brand, max_len, protect=()):
    """Başlık max_len'i aşıyorsa | Brand ekini koruyarak akıllı kısaltma yapar.
    protect: hedef anahtar kelime / trend ifadeleri; içlerinde geçen sözcükler silinmez (ör. 'şarj kontrol cihazı')."""
    t = polish_tr_text(title)
    if len(t) <= max_len:
        return t
    suf = f" | {brand}"
    has_suf = t.endswith(suf)
    core = t[:-len(suf)].strip() if has_suf else t
    replacements = [                      # önce ticari dolgu, sonra birim kısaltması, EN SON ürün tipi sözcüğü
        (r"\bFiyatı ve Özellikleri\b", "Fiyatı"),
        (r"\b(\d+(?:/\d+)*)\s*Volt\b", r"\1V"),
        (r"\b(\d+(?:/\d+)*)\s*Watt\b", r"\1W"),
        (r"\bÇeşitleri ve Fiyatları\b", "Fiyatları"),
        (r"\bGüneş Enerjisi\b", "Solar"),
        (r"\s+Fiyatı\b", ""),
        (r"\bŞarj Kontrol Cihazı\b", "Şarj Kontrol"),
    ]
    prot = [tl(x) for x in protect if x]
    for rx, rep in replacements:
        m = re.search(rx, core, flags=re.I)
        if m and any(tl(m.group(0)) in pr for pr in prot):
            continue
        core_new = re.sub(rx, rep, core, flags=re.I)
        cand = f"{core_new}{suf}" if has_suf else core_new
        if len(cand) <= max_len:
            return cand
        core = core_new
    if has_suf:
        return trunc(core, max_len - len(suf)) + suf
    return trunc(core, max_len)


def clean_product_desc(raw_text):
    """IdeaSoft sekme başlıkları ve pazaryeri (Trendyol/Hepsiburada) gürültülerini temizler."""
    txt = re.sub(r"\s+", " ", raw_text or "").strip()
    if "Ürün Bilgisi" in txt:
        txt = txt.split("Ürün Bilgisi", 1)[1].strip()
    noise_patterns = [
        r"Trendyol üzerinden almak için\s*TIKLAYINIZ\.?",
        r"Hepsiburada üzerinden almak için\s*TIKLAYINIZ\.?",
        r"N11 üzerinden almak için\s*TIKLAYINIZ\.?",
        r"Ürünün ücretsiz kargo ile gönderimi sağlanacaktır\.?",
        r"Yorumlar\s+Taksit Seçenekleri\s+Önerileriniz",
    ]
    for pat in noise_patterns:
        txt = re.sub(pat, " ", txt, flags=re.I)
    return re.sub(r"\s+", " ", txt).strip()


def parse_price_num(val):
    if not val:
        return None
    s = re.sub(r"[^\d.,]", "", str(val)).strip()
    if not s:
        return None
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        return float(s)
    except ValueError:
        return None


def detect_price_zero(soup, text, kind, facts):
    """Sadece ana ürün fiyat alanına bakarak 0 TL fiyat tespiti yapar; taksit/kargo/indirim tablolarındaki
    0,00 TL ifadelerinden dolayı yanlış alarm üretmez."""
    if kind != "product":
        return False

    num = parse_price_num((facts or {}).get("price", ""))
    if num is not None:
        return num <= 0.0

    price_nodes = soup.select(
        "[class*='price'], [id*='price'], [class*='fiyat'], [id*='fiyat'], "
        "[itemprop='price'], [data-price]"
    )
    for node in price_nodes:
        cls_id = tl((node.get("id") or "") + " " + " ".join(node.get("class") or []))
        if any(skip in cls_id for skip in ("installment", "taksit", "old-price", "strike", "discount", "indirim", "cargo", "kargo", "shipping")):
            continue
        raw_val = node.get("content") or node.get("data-price") or node.get_text(" ", strip=True)
        m = re.search(r"(\d[\d.,]*)\s*(?:₺|TL)?", raw_val, re.I)
        if m:
            p_num = parse_price_num(m.group(1))
            if p_num is not None and p_num > 0:
                return False

    if re.search(r"(?:satış\s+fiyatı|ürün\s+fiyatı|^fiyat)\s*:?\s*0(?:[.,]00?)?\s*(?:₺|TL)\b", text, re.I | re.M):
        return True
    return False


FILLER = ["genel bilgiler", "satın alabilirsiniz", "detaylı özellikler ve fiyatları", "özellikler ve fiyat bilgileri",
          "fiyat bilgileri", "daha fazla bilgi için", "hemen satın al", "<", ">"]


def quality_issues(ds, facts):
    """Metin kurallara uysa bile jenerik/dolgu ise reddet: ürüne özgü somut bilgi içermeli."""
    why, low = [], tl(ds)
    hit = [f for f in FILLER if f in low]
    if hit:
        why.append(f"description dolgu/jenerik ifade veya yer tutucu içeriyor: {hit}")
    pool = " ".join(facts.get("ozellikler", [])) + " " + facts.get("aciklama", "")
    ft = {w for w in KW.words(pool) if len(w) > 3 or w.isdigit()} - set(KW.words(facts.get("name", ""))) - KW.STOP - KW.UNITS
    if len(ft) >= 4 and len({w for w in KW.words(ds) if w in ft}) < 2:
        why.append("description ürüne özgü somut bilgi (özellik/uyumluluk/kullanım) içermiyor; kullanabileceğin bilgiler: "
                   + ", ".join(sorted(ft)[:12]))
    return why


def relevant_trend(tr, product_text):
    """Canlı arama önerisi bu ürüne uyuyor mu? Sayılar (ör. '50 amper') üründe de bulunmalı, kelimelerin %85'i eşleşmeli."""
    cov, hit = KW.coverage(tr, product_text)
    nums = [w for w in KW.words(tr) if w.isdigit() and w not in KW.STOP]
    return cov >= 0.85 and all(n in hit for n in nums)


def has_any_brand(cfg, title):
    t_low = tl(title)
    if not t_low:
        return False
    brands = [cfg.get("brand", "")] + list(cfg.get("brands") or [])
    for b in brands:
        b_low = tl(b)
        if b_low and re.search(rf"(?<![a-zçğıöşü0-9]){re.escape(b_low)}(?![a-zçğıöşü0-9])", t_low):
            return True
    return False


def has_store_brand(cfg, title):
    b_low = tl(cfg.get("brand", ""))
    t_low = tl(title)
    if not b_low or not t_low:
        return False
    return bool(re.search(rf"(?<![a-zçğıöşü0-9]){re.escape(b_low)}(?![a-zçğıöşü0-9])", t_low))


# ---------------------------------------------------------------- tarama
S = requests.Session()
S.headers["User-Agent"] = UA
_cache, _delay = {}, 0.0


def fetch(url):
    if url not in _cache:
        time.sleep(_delay)
        _cache[url] = S.get(url, timeout=25)
    return _cache[url]


def host(u):
    return urlparse(u).netloc.lower().removeprefix("www.")


def discover_urls(cfg, rp):
    site = cfg["site"].rstrip("/")
    ok = lambda u: (host(u) == host(site) and "?" not in u and not any(s in urlparse(u).path for s in SKIP)
                    and rp.can_fetch(UA, u))
    urls, sm = [site + "/"], []
    try:
        for line in fetch(site + "/robots.txt").text.splitlines():
            if line.lower().startswith("sitemap:"):
                sm.append(line.split(":", 1)[1].strip())
    except Exception:
        pass
    sm = sm or [site + "/sitemap.xml"]

    def walk(u, d=0):
        try:
            r = fetch(u)
        except Exception:
            return
        if r.status_code != 200:
            return
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text):
            if urlparse(loc).path.endswith(".xml") and d < 2:
                walk(loc, d + 1)
            else:
                urls.append(loc)
    for u in sm:
        walk(u)
    if len(urls) <= 1:
        seen, q = {urls[0]}, [urls[0]]
        while q and len(seen) < cfg["max_pages"]:
            u = q.pop(0)
            try:
                soup = BeautifulSoup(fetch(u).text, "html.parser")
            except Exception:
                continue
            for a in soup.find_all("a", href=True):
                v = urldefrag(urljoin(u, a["href"]))[0]
                if ok(v) and v not in seen:
                    seen.add(v)
                    q.append(v)
        urls = list(seen)
    out, seen = [], set()
    for u in urls:
        u = u.rstrip("/") if urlparse(u).path not in ("", "/") else u
        if u not in seen and ok(u):
            seen.add(u)
            out.append(u)
    return out[: cfg["max_pages"]]


def parse(cfg, url, r):
    p = {"url": url, "status": r.status_code, "kind": "other", "facts": {}}
    if r.status_code != 200 or "html" not in r.headers.get("content-type", ""):
        return p
    s = BeautifulSoup(r.text, "html.parser")

    def m(n, a="name"):
        t = s.find("meta", attrs={a: n})
        return (t.get("content") or "").strip() if t else ""

    path = urlparse(url).path.rstrip("/")
    p["kind"] = ("home" if path == "" else "product" if path.startswith("/urun/") else
                 "category" if path.startswith("/kategori/") else "blog" if path.startswith("/blog/icerik/") else "other")
    can = s.find("link", rel="canonical")
    h1s = [h.get_text(" ", strip=True) for h in s.find_all("h1")]
    imgs = s.find_all("img")
    text = s.get_text("\n", strip=True)
    p.update(title=(s.title.get_text(strip=True) if s.title else ""), desc=m("description"), h1s=h1s,
             canonical=(can.get("href") if can else ""), robots=m("robots").lower(), viewport=m("viewport").lower(),
             og={k: m("og:" + k, "property") for k in ("title", "description", "image")},
             imgs_noalt=len([i for i in imgs if not (i.get("alt") or "").strip()]))
    crumbs = []
    a = s.find("a", string=re.compile(r"^\s*Anasayfa\s*$"))
    if a and a.find_parent(["ol", "ul"]):
        crumbs = [li.get_text(" ", strip=True) for li in a.find_parent(["ol", "ul"]).find_all("li")]
    h1 = h1s[0] if h1s else ""
    if p["kind"] == "product":
        g = lambda rx: (re.search(rx, text) or [None, ""])[1]
        p["facts"] = {"name": h1, "sku": g(r"Stok Kodu\s+(\S+)"),
                      "warranty_months": g(r"Garanti Süresi\s+(\d+)\s*Ay"), "price": g(r"Fiyat\s+([\d.,]+)\s*(?:TL|₺)"),
                      "category": crumbs[-2] if len(crumbs) >= 3 else "",
                      "brand": next((b for b in cfg["brands"] if tl(b) in tl(h1)), "")}
        blocks = re.findall(r"Ürün Bilgisi\s+(.*?)\s+Yorumlar", text, re.S)
        cleaned_blocks = [clean_product_desc(b) for b in blocks]
        best_block = max(cleaned_blocks, key=len, default="")
        p["desc_words"] = len(best_block.split())
        p["facts"]["aciklama"] = best_block[:500]
        rows, h1t = [], s.find("h1")
        for tr in (h1t.find_all_next("tr") if h1t else []):
            c = [x.get_text(" ", strip=True) for x in tr.find_all(["th", "td"])]
            if len(c) == 2 and 0 < len(c[0]) <= 40 and 0 < len(c[1]) <= 60:
                rows.append(f"{c[0]}: {c[1]}")
            if len(rows) >= 12:
                break
        p["facts"]["ozellikler"] = rows
    elif p["kind"] == "category":
        brands = []
        for l in s.find_all("a", href=re.compile(r"[?&]marka=")):
            t = re.sub(r"\s*\(\d+\)$", "", l.get_text(" ", strip=True))
            if t and t not in brands:
                brands.append(t)
        p["facts"] = {"name": crumbs[-1] if crumbs else h1,
                      "count": (re.search(r"Toplam\s+(\d+)\s+ürün", text, re.I) or [None, ""])[1], "brands": brands[:5]}
    elif p["kind"] == "blog" and h1:
        i = text.find(h1)
        j = text.find("Tüm Blog", i)
        body = text[i + len(h1): j if j > 0 else None]
        words = re.findall(r"[a-zçğıöşü0-9]{3,}", tl(body))
        bi = Counter(zip(words, words[1:]))
        top = bi.most_common(1)
        p["stuff"] = {"words": len(words), "top": " ".join(top[0][0]) if top else "", "count": top[0][1] if top else 0}
        hs = [h.get_text(" ", strip=True) for h in s.find("h1").find_all_next(["h2", "h3"])]
        hs = [h for h in hs if h and h in body]
        lk = [a for a in s.find("h1").find_all_next("a", href=True)
              if re.match(r"(https?://[^/]+)?/(urun|kategori)/", a["href"]) and a.get_text(strip=True) in body]
        p["blog"] = {"words": len(words), "headings": hs, "qa": len([h for h in hs if h.endswith("?") or re.search(r"\bnedir\b|\bnasıl\b", tl(h))]),
                     "defs": len(re.findall(r"\bnedir\b|ne demek|olarak tanımlanır|ifade eder|anlamına gelir|demektir", tl(body))),
                     "links": len(lk)}
    p["price_zero"] = detect_price_zero(s, text, p["kind"], p.get("facts"))
    return p


def run_checks(cfg, pages):
    L, out = cfg["limits"], []

    def add(p, i, extra=""):
        sev, t, hint, fix = RULES[i]
        out.append({"id": i, "severity": sev, "url": p["url"], "msg": t + (f" ({extra})" if extra else ""), "fixable": fix})

    for p in pages:
        if p["status"] != 200:
            add(p, "http_error", f"HTTP {p['status']}")
            continue
        if "kind" not in p or "title" not in p:
            continue
        t, d, k = p["title"], p["desc"], p["kind"]
        if not t: add(p, "title_missing")
        elif len(t) > L["title_max"]: add(p, "title_long", f"{len(t)} krk")
        elif len(t) < L["title_min"] and k in ("product", "category"): add(p, "title_short", f"{len(t)} krk")
        if not d: add(p, "desc_missing")
        elif t and d == t: add(p, "desc_eq_title")
        elif len(d) < L["desc_min"] and k in ("product", "category"): add(p, "desc_short", f"{len(d)} krk")
        elif len(d) > L["desc_max"] + 10: add(p, "desc_long", f"{len(d)} krk")
        if k in ("product", "category") and t and not has_any_brand(cfg, t):
            add(p, "title_no_brand")
        if not p["h1s"]: add(p, "h1_missing")
        elif len(p["h1s"]) > 1: add(p, "h1_multiple", str(len(p["h1s"])))
        if not p["canonical"]: add(p, "canonical_missing")
        elif urlparse(p["canonical"]).path.rstrip("/") != urlparse(p["url"]).path.rstrip("/"): add(p, "canonical_other", p["canonical"])
        if "noindex" in p["robots"] and k in ("product", "category"): add(p, "noindex")
        if not all(p["og"].values()): add(p, "og_missing")
        if "user-scalable=no" in p["viewport"].replace(" ", ""): add(p, "viewport_zoom")
        if p["imgs_noalt"]: add(p, "img_alt", f"{p['imgs_noalt']} görsel")
        if k == "product" and p.get("price_zero"): add(p, "price_zero")
        st = p.get("stuff")
        if st and st["words"] >= 80 and st["count"] >= 6 and st["count"] * 2 / st["words"] > 0.03:
            add(p, "stuffing", f"'{st['top']}' {st['count']} kez / {st['words']} kelime")
        b = p.get("blog")
        if b:
            if b["words"] < 300: add(p, "blog_short", f"{b['words']} kelime")
            if not b["headings"]: add(p, "blog_structure")
            if not b["qa"]: add(p, "blog_no_qa")
            if not b["defs"]: add(p, "blog_no_def")
            if not b["links"]: add(p, "blog_no_links")
        if k == "product" and p.get("desc_words", 99) < 60: add(p, "product_thin", f"{p.get('desc_words', 0)} kelime")
    for field, rid in (("title", "title_dup"), ("desc", "desc_dup")):
        grp = {}
        for p in pages:
            if p.get("kind") in ("product", "category") and p.get(field):
                grp.setdefault(tl(p[field]), []).append(p)
        for ps in grp.values():
            if len(ps) > 1:
                for p in ps:
                    add(p, rid, f"{len(ps)} sayfada")
    return out


def llm_text(cfg, system, user, max_tokens=600, json_mode=False):
    """Yerel Ollama (varsayılan, API anahtarsız) | anthropic (opsiyonel) | none. Başarısızsa None -> şablona düşülür."""
    llm = cfg.get("llm", {})
    prov = llm.get("provider", "none")
    try:
        if prov == "ollama":
            hostu = os.environ.get("OLLAMA_HOST") or llm.get("host", "http://localhost:11434")
            if not hostu.startswith("http"):
                hostu = "http://" + hostu
            body = {"model": llm.get("model", "qwen2.5:7b"), "stream": False,
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                    "options": {"temperature": llm.get("temperature", 0.3), "num_predict": max_tokens, "num_ctx": llm.get("num_ctx", 8192)}}
            if json_mode:
                body["format"] = "json"
            r = requests.post(hostu.rstrip("/") + "/api/chat", json=body, timeout=llm.get("timeout", 180))
            r.raise_for_status()
            return r.json()["message"]["content"]
        if prov == "anthropic" and os.environ.get("ANTHROPIC_API_KEY"):
            import anthropic
            r = anthropic.Anthropic().messages.create(model=llm.get("model"), max_tokens=max_tokens, system=system,
                                                      messages=[{"role": "user", "content": user}])
            return "".join(b.text for b in r.content if b.type == "text")
    except Exception as e:
        print(f"  (yerel AI yanıt vermedi, şablona düşülüyor: {str(e)[:90]})")
    return None


def build_report(cfg, pages, issues):
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M")
    cnt = Counter(i["severity"] for i in issues)
    by = {}
    for i in issues:
        by.setdefault(i["id"], []).append(i)
    lines = [f"# SEO Denetim Raporu - {cfg['site']}", f"Tarih: {ts} | Taranan sayfa: {len(pages)} | "
             + " | ".join(f"{s}: {cnt.get(s, 0)}" for s in SEV), ""]
    summ = llm_text(cfg, "Sen deneyimli bir SEO uzmanısın. Türkçe, 4-5 cümlelik yönetici özeti yaz. Sayı uydurma.",
                    json.dumps({"site": cfg["site"], "sayfa": len(pages), "sorunlar": {k: len(v) for k, v in by.items()}}, ensure_ascii=False))
    if summ:
        lines += ["## Yönetici özeti", summ.strip(), ""]
    lines.append("## Bulgular (önem sırasına göre)")
    for rid, items in sorted(by.items(), key=lambda kv: (SEV[RULES[kv[0]][0]], -len(kv[1]))):
        sev, t, hint, fix = RULES[rid]
        lines += [f"### [{sev}] {t} - {len(items)} sayfa", f"- Ne yapılmalı: {hint}",
                  f"- Ajan düzeltebilir mi: {'Evet (onayınızla IdeaSoft SEO alanları)' if fix else 'Hayır, manuel/tema işi'}"]
        lines += [f"  - {i['url']} {i['msg'][len(t):]}".rstrip() for i in items[:5]]
        if len(items) > 5:
            lines.append(f"  - ... +{len(items) - 5} sayfa daha")
        lines.append("")
    path = P("reports", f"rapor-{ts}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def cmd_scan(cfg):
    global _delay
    _delay = cfg["delay"]
    site = cfg["site"].rstrip("/")
    rp = robotparser.RobotFileParser()
    try:
        r = fetch(site + "/robots.txt")
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
    except Exception:
        rp.parse([])
    urls = discover_urls(cfg, rp)
    print(f"{len(urls)} sayfa taranacak (robots.txt'e uyularak)...")
    pages = []
    for n, u in enumerate(urls, 1):
        try:
            pages.append(parse(cfg, u, fetch(u)))
        except Exception as e:
            pages.append({"url": u, "status": 0, "kind": "other", "facts": {}})
            print("  hata:", u, e)
        if n % 25 == 0:
            print(f"  {n}/{len(urls)}")
    issues = run_checks(cfg, pages)
    jsave("audit.json", {"pages": pages, "issues": issues})
    rp_path = build_report(cfg, pages, issues)
    cnt = Counter(i["severity"] for i in issues)
    print("Tarama bitti:", dict(cnt), "\nRapor:", rp_path)
    cmd_dashboard(cfg)


# ---------------------------------------------------------------- öneri üretimi
def check(text, kind, facts, L):
    """None = geçerli; aksi halde TÜM reddedilme nedenleri (Türkçe), modele geri bildirim için."""
    lo, hi = (L["title_min"], L["title_max"]) if kind == "title" else (L["desc_min"], L["desc_max"])
    why = []
    if len(text) < lo:
        why.append(f"{kind} {len(text)} karakter, en az {lo} olmalı")
    if len(text) > hi:
        why.append(f"{kind} {len(text)} karakter, en fazla {hi} olmalı")
    for bw in BANNED:
        if bw in tl(text):
            why.append(f"yasak ifade: '{bw}'")
    allowed = set(re.findall(r"\d+", json.dumps(facts, ensure_ascii=False)))
    extra = [n for n in re.findall(r"\d+", text) if n not in allowed]
    if extra:
        why.append(f"{kind} içinde bilgilerde olmayan rakam var: {extra} (garanti/yıl/oran uydurma)")
    return "; ".join(why) or None


def template(cfg, p):
    L, B, f = cfg["limits"], cfg["brand"], p["facts"]
    name = nice(f.get("name", ""))
    suf = f" | {B}"
    if p["kind"] == "product":
        cands = [f"{name} Fiyatı ve Özellikleri{suf}", f"{name} Fiyatı{suf}", f"{name}{suf}"]
        first = f"{name} {B}'da."
        specs = "; ".join(f.get("ozellikler", [])[:2])
        opt = [f"{f['warranty_months']} ay garanti." if f.get("warranty_months") else "",
               f"{specs}." if specs else "",
               f"Stok kodu: {f['sku']}." if f.get("sku") else ""]
        last = "Fiyat ve teknik değerler için ürün sayfasını inceleyin."
    else:
        cands = [f"{name} Çeşitleri ve Fiyatları{suf}", f"{name} Fiyatları{suf}", f"{name}{suf}"]
        first = f"{name} modelleri ve fiyatları {B}'da."
        opt = [f"{f['count']} ürün arasından seçim yapın." if f.get("count") else ""]
        last = "Marka ve özelliğe göre filtreleyip karşılaştırın."
    title = next((c for c in cands if L["title_min"] <= len(c) <= L["title_max"]), None)
    if not title:
        title = fit_title(f"{name}{suf}", B, L["title_max"])
    tk = f.get("ideasoft_hedef_kelime")
    if tk and ISEO.kw_count(title, tk) == 0:   # IdeaSoft: hedef kelime sayfa başlığında geçmeli
        tn = nice(tk)
        title = next((c for c in (f"{tn} Fiyatı ve Özellikleri{suf}", f"{tn} Fiyatı{suf}", f"{tn}{suf}")
                      if L["title_min"] <= len(c) <= L["title_max"]), fit_title(f"{tn}{suf}", B, L["title_max"], [tk]))
    opt = [o for o in opt if o]
    for k in range(len(opt), -1, -1):
        desc = " ".join([first] + opt[:k] + [last])
        if len(desc) <= L["desc_max"]:
            break
    if len(desc) < L["desc_min"]:
        desc += f" Güneş enerjisi ürünleri {B}'da."
    return polish_tr_text(title), polish_tr_text(desc if len(desc) <= L["desc_max"] else trunc(desc, L["desc_max"]))


EXAMPLE = {"title": "<Marka Model Ürün Tipi> <Önemli Değer> Fiyatı | Kamusolar",
           "description": "<Ürün adı>: <gerçek özellik 1>, <gerçek özellik 2>, <uyumluluk veya kullanım alanı>. <Garanti varsa süresi>. Kamusolar'da inceleyin."}


def google_rules(topic="all", max_chars=14000):
    """data/google-kurallari.md ve google_rules.md içindeki kuralları konuya göre seçip döndürür."""
    sections = []
    for pth in (os.path.join(HERE, "google_rules.md"), P("data", "google-kurallari.md")):
        if os.path.exists(pth):
            sections.append(open(pth, encoding="utf-8").read())
    full = "\n\n".join(sections).strip()
    if not full:
        return ""

    if topic == "meta":
        # Başlık, snippet, meta açıklama ve e-ticaret/ürün/kategori ile ilgili başlık ve maddeleri önceliklendir
        blocks = re.split(r"(?m)^(?=#{2,3}\s+)", full)
        prioritized = [
            b for b in blocks
            if re.search(r"title|başlık|snippet|meta|açıklama|ürün|kategori|e-ticaret|özet|kurallar", b, re.I)
        ]
        selected = "\n\n".join(prioritized).strip() if prioritized else full
        return selected[:max_chars]

    return full[:max_chars]

def kw_issues(title, desc, kws):
    if not kws:
        return []
    why, top = [], kws[0]["kelime"]
    if KW.coverage(top, title)[0] < 0.8:
        why.append(f"title en çok aranan kelimeyi içermiyor: '{top}' (ekleri değişebilir, ama kelimeler title'da olmalı)")
    used = [k for k in kws if KW.coverage(k["kelime"], title + " " + desc)[0] >= 0.8]
    need = min(2, len(kws))
    if len(used) < need:
        why.append(f"title+description hedef kelimelerden en az {need} tanesini doğal biçimde içermeli: {[k['kelime'] for k in kws]}")
    for k in kws:
        if tl(desc).count(tl(k["kelime"])) > 1:
            why.append(f"'{k['kelime']}' description'da birden fazla geçiyor (anahtar kelime doldurma)")
    return why


def similar(a, b, ign_a, ign_b):
    cut = lambda t, ig: " ".join(w for w in KW.words(t) if w not in ig)
    return difflib.SequenceMatcher(None, cut(a, ign_a), cut(b, ign_b)).ratio()


def gen(cfg, p, log=None, others=None):
    """(title, description, kaynak, not). Reddedilirse nedenini modele söyleyip 4 kez dener, olmazsa şablon.
    others: önceden üretilen açıklamalar [(metin, ad_sözcükleri)] -> benzer olanı reddeder."""
    L = cfg["limits"]
    kws = p["facts"].get("hedef_anahtar_kelimeler", [])
    trends = p["facts"].get("canli_arama_trendleri", [])
    sysmsg = open(KB_PATH, encoding="utf-8").read() + "\n\n## Google resmi kuralları (özet)" + google_rules(topic="meta")
    if p.get("ideasoft_docs"):
        sysmsg += "\n\n## IdeaSoft yardım belgesinden ilgili kurallar (kaynak)\n" + p["ideasoft_docs"]
    fx = {k: v for k, v in p["facts"].items() if k not in ("hedef_anahtar_kelimeler", "canli_arama_trendleri")}
    fx["kw"] = [k["kelime"] for k in kws]
    # NOT: trend/anahtar kelimelerdeki rakamlar doğrulama listesine EKLENMEZ (başka ürünün '50 amper'i bu ürüne yazılmasın)
    protect = [k["kelime"] for k in kws] + list(trends)
    rules = [
        f"title KESİNLİKLE {L['title_min']}-{L['title_max']} karakter arasında olsun (boşluklar ve ' | {cfg['brand']}' dahil en fazla {L['title_max']} karakter!)",
        f"title uzun gelirse önce 'Fiyatı ve Özellikleri'ni 'Fiyatı' yap, '12/24/36/48 Volt' yerine '12/24/36/48V' yaz; hedef anahtar kelimeleri/canlı arama ifadelerini (ör. 'şarj kontrol cihazı') ve voltaj/amper/watt değerlerini ASLA silme",
        "description jenerik olmasın: 'genel bilgiler', 'fiyat bilgileri', 'satın alabilirsiniz' gibi dolgu yazma; özellik tablosu/açıklamadan en az 2 somut bilgi (uyumluluk, kullanım alanı, güç, kapasite, koruma vb.) cümle içinde ver",
        "ornek_cikti_bicimi yalnızca biçim örneğidir: <...> yer tutucularını ve örnekteki sözcükleri kopyalama",
        "TAMAMI BÜYÜK HARF (ALL CAPS) yazma; marka/model adını okunaklı yaz (ör. '12Ah 12V AGM Akü', teknik kısaltmalar hariç: MPPT, AGM, TOPCon, LiFePO4, DC, AC)",
        f"description {L['desc_min']}-{L['desc_max']} karakter arasında olsun",
        "dogrulanmis_bilgiler dışında HİÇBİR rakam yazma (yıl, garanti süresi, yüzde, arama hacmi dahil)",
        "abartılı iddia yok",
        "markayı title sonunda yaz: | " + cfg["brand"],
        "description o ürüne özgü olsun: özellikler/açıklamadaki gerçek bilgileri kullan, başka ürünlere benzemesin",
    ]
    tk = p["facts"].get("ideasoft_hedef_kelime")
    if tk:
        rules.append(f"IdeaSoft hedef kelimesi '{tk}' hem title'da hem description'da AYNEN (harf sırası bozulmadan) geçsin")
        protect.append(tk)
    if kws:
        rules.append(
            "hedef_anahtar_kelimeler: 1. kelimeyi title'a doğal biçimde yerleştir; diğerlerini description'da kullan; "
            "kelime listesi gibi yazma, aynı kelimeyi tekrarlama"
        )
    if trends:
        rules.append(
            "canli_trendler: kullanıcıların güncel arama kalıplarını dikkate al; doğal soru veya kullanım niyetiyle uyumlu ifade kullan"
        )
    gq = p.get("gsc") or []
    if gq:
        rules.append(
            "google_arama_sorgulari: bu sayfanın Google'da GERÇEKTEN göründüğü aramalar (Search Console; gösterim ve sıra ile). "
            "Çok gösterim alan ve ürünle uyumlu sorgunun ifadesini title/description'da doğal biçimde kullan; sorgulardaki rakamlar "
            "bilgi DEĞİLDİR, dogrulanmis_bilgiler'de yoksa yazma"
        )
    base = json.dumps({"sayfa_tipi": p["kind"], "dogrulanmis_bilgiler": p["facts"], "google_arama_sorgulari": gq,
                       "mevcut_title": p["title"],
                       "mevcut_description": p["desc"], "kurallar": rules, "ornek_cikti_bicimi": EXAMPLE,
                       "istek": 'Yalnızca JSON döndür: {"title": "...", "description": "..."}'}, ensure_ascii=False)
    feedback, note = "", ""
    last_good_ai = None
    nt = set(KW.words(p["facts"].get("name", "")))
    for n in range(1, 5):
        raw = llm_text(cfg, sysmsg, base + feedback, json_mode=True)
        if not raw:
            note = "model yanıt vermedi (Ollama çalışıyor mu? model adı doğru mu?)"
            break
        try:
            d = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
            t = polish_tr_text(str(d.get("title") or d.get("başlık") or d.get("baslik") or ""))
            ds = polish_tr_text(str(d.get("description") or d.get("açıklama") or d.get("aciklama") or ""))
        except Exception:
            note = "yanıt geçerli JSON değil"
            if log: log(f"  deneme {n}: {note}: {raw[:120]!r}")
            feedback = "\n\nGERİ BİLDİRİM: Önceki yanıtın reddedildi, geçerli JSON değildi. Yalnızca JSON döndür."
            continue
        reasons = [r for r in (check(t, "title", fx, L), check(ds, "description", fx, L)) if r] + kw_issues(t, ds, kws) + quality_issues(ds, p["facts"])
        if tk:
            reasons += [f"IdeaSoft hedef kelimesi '{tk}' {k}'da geçmiyor" for k, x in (("title", t), ("description", ds)) if ISEO.kw_count(x, tk) == 0]
        if others:
            best = max(((similar(ds, o[0], nt, o[1]), o[0]) for o in others), default=(0, ""))
            if best[0] > L.get("max_similarity", 0.8):
                reasons.append(f"description başka bir ürünün açıklamasına %{int(best[0] * 100)} benziyor; her sayfa benzersiz olmalı: '{best[1][:90]}'")
        if not reasons:
            return t, ds, "ai", ""
        if len(reasons) == 1 and "title" in reasons[0] and "fazla" in reasons[0]:
            t_fit = fit_title(t, cfg["brand"], L["title_max"], protect)
            if not check(t_fit, "title", fx, L) and not kw_issues(t_fit, ds, kws):
                last_good_ai = (t_fit, ds)
        note = "; ".join(reasons)
        if log:
            log(f"  deneme {n}: reddedildi -> {note}\n    title={t!r}\n    description={ds!r}")
        feedback = ("\n\nGERİ BİLDİRİM: Önceki yanıtın reddedildi: " + note + ". Önceki yanıt: "
                    + json.dumps({"title": t, "description": ds}, ensure_ascii=False) + ". Kurallara uyan yeni bir JSON döndür.")
    if last_good_ai:
        return last_good_ai[0], last_good_ai[1], "ai", ""
    t, ds = template(cfg, p)
    return t, ds, "şablon", note


def items_of(j):
    if isinstance(j, list):
        return j
    return j.get("items") or j.get("data") or j.get("hydra:member") or [] if isinstance(j, dict) else []


class Ideasoft:
    def __init__(self, cfg):
        self.cfg, self.base = cfg, cfg["ideasoft"]["base_url"].rstrip("/")
        self.token = os.environ.get("IDEASOFT_ACCESS_TOKEN", "")

    def refresh(self):
        e = os.environ
        if not all(e.get(k) for k in ("IDEASOFT_CLIENT_ID", "IDEASOFT_CLIENT_SECRET", "IDEASOFT_REFRESH_TOKEN")):
            return False
        r = requests.post(self.base + "/oauth/v2/token", data={
            "grant_type": "refresh_token", "client_id": e["IDEASOFT_CLIENT_ID"],
            "client_secret": e["IDEASOFT_CLIENT_SECRET"], "refresh_token": e["IDEASOFT_REFRESH_TOKEN"]}, timeout=30)
        if r.status_code != 200:
            return False
        self.token = r.json()["access_token"]
        return True

    def req(self, method, path, **kw):
        for attempt in (0, 1):
            r = requests.request(method, self.base + path, timeout=30,
                                 headers={"Authorization": f"Bearer {self.token}", "Accept": "application/json"}, **kw)
            if r.status_code == 401 and attempt == 0 and self.refresh():
                continue
            break
        if r.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:200]}")
        return r.json() if r.content else {}

    def list(self, res):
        out, page = [], 1
        while True:
            chunk = items_of(self.req("GET", res, params={"limit": 100, "page": page}))
            if not chunk:
                return out
            out += chunk
            page += 1
            if page > 200:
                return out


def use_mcp(cfg):
    return (cfg.get("ideasoft") or {}).get("backend") == "mcp"


def mcp_client(cfg):
    return ideasoft_mcp.IdeasoftMCP(cfg, P("data", ".ideasoft-mcp-token.json"))


def get_api(cfg):
    """config.json > ideasoft.backend: 'api' (doğrudan Admin API + token) | 'mcp' (resmi IdeaSoft Admin MCP Server)."""
    return mcp_client(cfg) if use_mcp(cfg) else Ideasoft(cfg)


def api_ready(cfg):
    if use_mcp(cfg):
        return mcp_client(cfg).logged_in()
    return bool(os.environ.get("IDEASOFT_ACCESS_TOKEN")) and "MAGAZA" not in cfg["ideasoft"]["base_url"]


def ideasoft_target_kw(cfg, cache, p, sp_kw):
    """Sayfanın IdeaSoft hedef kelimesi: önce seoplus önerisi, sonra kayıttaki targetKeyword."""
    it = match(cache.get(p["kind"], []), p) if cache else None
    if not it:
        return ""
    return sp_kw.get((p["kind"], it["id"])) or (it.get("targetKeyword") or "").strip()


def match(items, p):
    sku, nm = tl(p["facts"].get("sku")), tl(p["facts"].get("name"))
    for it in items:
        if sku and tl(it.get("sku")) == sku:
            return it
    for it in items:
        if nm and tl(it.get("fullName") or it.get("name")) == nm:
            return it


def cmd_propose(cfg, limit=None):
    audit = jload("audit.json")
    if not audit:
        sys.exit("Önce 'scan' çalıştırın.")
    api, cache = None, {}
    if api_ready(cfg):
        api = get_api(cfg)
        print("IdeaSoft bağlantısı:", "MCP (mcp.myideasoft.com)" if use_mcp(cfg) else "Admin API (token)")
        try:
            for k, res in RES.items():
                cache[k] = api.list(res)
            print("IdeaSoft kayıtları okundu:", {k: len(v) for k, v in cache.items()})
        except Exception as e:
            print("IdeaSoft API okunamadı, öneriler yalnız CSV'ye yazılacak:", e)
            api = None
    else:
        print("IdeaSoft bağlantısı yok (backend=mcp ise 'mcp-login', api ise IDEASOFT_ACCESS_TOKEN/base_url): öneriler yalnız CSV'ye yazılacak (IdeaSoft Excel içe aktarımı için).")
    kwdb = load_keywords(cfg)
    live_trends = SERP.clean_trends(jload("canli-trendler.json", {}))
    kc = cfg.get("keywords", {})
    print(f"Anahtar kelime veritabanı: {len(kwdb)} kelime" if kwdb else
          "Anahtar kelime verisi yok (öneriler hacme göre optimize edilmeyecek). 'keywords' komutuna bakın.")
    props, others = [], []
    RS = RSM.Research(cfg, P("data"))
    print(RS.summary())
    sp_kw = {(r["kind"], r["rid"]): r["changes"]["targetKeyword"]["new"] for r in (jload(SP_FILE, []) or [])
             if r["step"] == "targetKeyword" and r["status"] != "reddedildi"}
    # Search Console verisi varsa: en çok gösterim alıp az tıklanan sayfalar önce (--limit bunları seçsin)
    for p in sorted(audit["pages"], key=lambda x: -RS.opportunity(url=x["url"])):
        if limit and len(props) >= limit:
            break
        if p["kind"] not in ("product", "category") or p["status"] != 200:
            continue
        ids = {i["id"] for i in audit["issues"] if i["url"] == p["url"] and i["fixable"]}
        tk = ideasoft_target_kw(cfg, cache, p, sp_kw)
        if tk:
            p["facts"]["ideasoft_hedef_kelime"] = tk
        p["gsc"] = RS.prompt_block(url=p["url"])
        p["ideasoft_docs"] = RS.docs(p["kind"])
        kws = KW.pick(kwdb, p["facts"].get("name", "") + " " + p["facts"].get("category", ""), kc.get("top_n", 3), kc.get("min_volume", 10)) if kwdb else []
        seed_key = next((s for s in KW.build_seeds([p]) if s in live_trends and live_trends[s]), "")
        trends = live_trends.get(seed_key, []) if seed_key else []
        ptxt = " ".join([p["facts"].get("name", ""), p["facts"].get("category", ""), " ".join(p["facts"].get("ozellikler", []))])
        trends = [t for t in trends if relevant_trend(t, ptxt)][:4]

        kw_opp = bool(kws and kw_issues(p["title"], p["desc"], kws)) or bool(
            tk and (ISEO.kw_count(p["title"], tk) == 0 or ISEO.kw_count(p["desc"], tk) == 0))
        trend_opp = bool(trends and not any(KW.coverage(tr, p["title"] + " " + p["desc"])[0] >= 0.8 for tr in trends))
        store_brand_opp = bool(p["title"] and not has_store_brand(cfg, p["title"]))
        if not ids and not kw_opp and not trend_opp and not store_brand_opp:
            continue
        if kw_opp or trend_opp:                  # yalnızca marka eksikliği açıklamayı yeniden yazdırmaz (title_no_brand ayrı kural)
            ids.add("keyword_opt")
        if store_brand_opp:
            ids.add("title_no_brand")

        if kws:
            p["facts"]["hedef_anahtar_kelimeler"] = kws
        if trends:
            p["facts"]["canli_arama_trendleri"] = trends

        print(f"  öneri hazırlanıyor ({len(props) + 1}): {p['url']}" + (f"  [kelimeler: {', '.join(k['kelime'] for k in kws)}]" if kws else ""))
        t, d, src, note = gen(cfg, p, others=others)
        if ids & DESC_IDS or "keyword_opt" in ids:
            others.append((d, set(KW.words(p["facts"].get("name", "")))))
        new_t = t if (ids & TITLE_IDS or "keyword_opt" in ids) else p["title"]
        new_d = d if (ids & DESC_IDS or "keyword_opt" in ids) else p["desc"]
        pr = {"id": hashlib.sha1(p["url"].encode()).hexdigest()[:10], "url": p["url"], "kind": p["kind"],
              "issues": sorted(ids), "old": {"title": p["title"], "description": p["desc"]},
              "new": {"title": new_t, "description": new_d}, "source": src, "ai_note": note, "keywords": kws, "status": "pending", "api": None,
              "gsc": RS.evidence(url=p["url"])}
        if api:
            it = match(cache.get(p["kind"], []), p)
            fm = cfg["ideasoft"]["field_map"][p["kind"]]
            if it:
                pr["api"] = {"resource": RES[p["kind"]], "id": it["id"], "fields_ok": fm["title"] in it and fm["description"] in it,
                             "old_title": it.get(fm["title"]), "old_description": it.get(fm["description"])}
        props.append(pr)
    jsave("proposals.json", props)
    with open(P("data", "oneriler.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["url", "tip", "sorunlar", "eski_title", "yeni_title", "eski_description", "yeni_description", "kaynak", "ideasoft_id"])
        for x in props:
            w.writerow([x["url"], x["kind"], ",".join(x["issues"]), x["old"]["title"], x["new"]["title"],
                        x["old"]["description"], x["new"]["description"], x["source"], (x["api"] or {}).get("id", "")])
    fb = [x for x in props if x["source"] == "şablon" and x.get("ai_note")]
    if fb:
        print(f"Uyarı: {len(fb)} öneride yerel AI kurallara uygun metin üretemedi, şablon kullanıldı. Örnek neden: {fb[0]['ai_note']}")
    print(f"{len(props)} öneri üretildi ->", P("data", "oneriler.csv"))
    cmd_dashboard(cfg)


# ---------------------------------------------------------------- onay + uygulama
def ask(prompt):
    try:
        return input(prompt).strip().lower()
    except EOFError:
        return "q"


def apply_one(cfg, api, pr, backup):
    a, fm = pr["api"], cfg["ideasoft"]["field_map"][pr["kind"]]
    path = f"{a['resource']}/{a['id']}".replace("//", "/")
    cur = api.req("GET", path)
    cur = cur.get("data", cur) if isinstance(cur, dict) and isinstance(cur.get("data"), dict) else cur
    change = {}
    for key in ("title", "description"):
        if pr["new"][key] != pr["old"][key]:
            change[fm[key]] = pr["new"][key]
    if not change:
        return "değişiklik yok"
    for field in change:
        if field not in cur:
            return f"alan '{field}' kayıtta yok -> 'discover' ile doğru alan adını bulup config.json'a yazın"
        was = a["old_title"] if field == fm["title"] else a["old_description"]
        if (cur[field] or "") != (was or ""):
            return f"'{field}' alanı ajan okuduktan sonra değişmiş (başkası düzenlemiş olabilir); atlandı"
    for field, new in change.items():
        backup.write(json.dumps({"ts": dt.datetime.now().isoformat(), "url": pr["url"], "resource": a["resource"],
                                 "id": a["id"], "field": field, "old": cur.get(field), "new": new}, ensure_ascii=False) + "\n")
    backup.flush()
    body = {**cur, **change} if cfg["ideasoft"].get("put_mode") == "full" else change
    api.req("PUT", path, json=body)
    chk = api.req("GET", path)
    chk = chk.get("data", chk) if isinstance(chk, dict) and isinstance(chk.get("data"), dict) else chk
    bad = [f for f, v in change.items() if chk.get(f) != v]
    return "ok" if not bad else f"yazıldı ama doğrulanamadı: {bad}"


def cmd_review(cfg, live, limit=None, auto=False):
    props = jload("proposals.json")
    if not props:
        sys.exit("Öneri yok. Önce 'propose' çalıştırın.")
    api = get_api(cfg) if live else None
    if auto and live and not limit:
        sys.exit("--auto --live için --limit gerekli (örn. --limit 10): onaysız toplu yazma yalnızca küçük partilerle yapılır.")
    pend = [p for p in props if p["status"] == "pending"][: limit or None]
    if auto and live and ask(f"{len(pend)} değişiklik tek tek sorulmadan IdeaSoft'a YAZILACAK (yedek alınır). Devam için 'evet' yazın > ") != "evet":
        return
    mod = "CANLI (onayladıklarınız IdeaSoft'a yazılır)" if live else "DRY-RUN (hiçbir şey yazılmaz)"
    print(f"\n{len(pend)} öneri onayınızı bekliyor. Mod: {mod}")
    bpath = P("backups", dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".jsonl")
    backup, yes_all, stats = open(bpath, "w", encoding="utf-8"), auto, Counter()
    for n, pr in enumerate(pend, 1):
        print(f"\n[{n}/{len(pend)}] {pr['kind'].upper()}  {pr['url']}")
        print("  Sorunlar:", ", ".join(RULES[i][1] for i in pr["issues"]), f"| kaynak: {pr['source']}")
        for key, lab in (("title", "Title      "), ("description", "Description")):
            if pr["new"][key] != pr["old"][key]:
                print(f"  {lab} ESKİ: {pr['old'][key] or '(boş)'}\n  {' ' * 11} YENİ: {pr['new'][key]}  [{len(pr['new'][key])} krk]")
        if live and not (pr["api"] and pr["api"]["fields_ok"]):
            print("  ! IdeaSoft'ta eşleşen kayıt/alan doğrulanamadı: uygulanamaz (CSV'de duruyor).")
            stats["uygulanamaz"] += 1
            continue
        if auto and pr["source"] != "ai":
            print("  --auto: şablon önerisi (AI üretemedi), otomatik yazılmaz; elle onaylayın.")
            stats["atlandı(auto)"] += 1
            continue
        ans = "e" if yes_all else ask("  Uygulansın mı? [e]vet / [h]ayır / [d]üzenle / [t]üm kalanlar / [q]çıkış > ")
        if ans == "q":
            break
        if ans == "t":
            if ask(f"  Kalan {len(pend) - n + 1} değişikliğin HEPSİ onaylansın mı? [e/h] > ") == "e":
                yes_all, ans = True, "e"
            else:
                ans = "h"
        if ans == "d":
            for key in ("title", "description"):
                v = ask(f"  Yeni {key} (boş=olduğu gibi): ")
                if v:
                    pr["new"][key] = v
            ans = "e"
        if ans != "e":
            pr["status"] = "reddedildi"
            stats["reddedildi"] += 1
            continue
        if not live:
            pr["status"] = "onaylandı-dryrun"
            stats["onaylandı(dry-run)"] += 1
            print("  (dry-run) --live ile çalıştırırsanız bu değişiklik IdeaSoft'a yazılır.")
            continue
        try:
            res = apply_one(cfg, api, pr, backup)
        except Exception as e:
            res = f"HATA: {e}"
        pr["status"] = "uygulandı" if res == "ok" else "başarısız: " + res
        stats["uygulandı" if res == "ok" else "başarısız"] += 1
        print("  ->", "UYGULANDI ve doğrulandı" if res == "ok" else res)
    backup.close()
    jsave("proposals.json", props)
    print("\nÖzet:", dict(stats), "\nYedek (geri alma için):", bpath)
    cmd_dashboard(cfg)


def cmd_rollback(cfg, file):
    api = get_api(cfg)
    rows = [json.loads(l) for l in open(file, encoding="utf-8") if l.strip()]
    print(f"{len(rows)} alan eski değerine döndürülecek.")
    if ask("Onaylıyor musunuz? [e/h] > ") != "e":
        return
    for r in reversed(rows):
        if r.get("op") == "create":
            if r.get("id"):
                api.req("DELETE", f"{r['resource']}/{r['id']}")
            continue
        if r["resource"] == PREF_RES:
            body = unwrap(api.req("GET", PREF_RES))
            setp(body, r["field"], r["old"])
            api.req("PUT", PREF_RES, json=body)
        else:
            api.req("PUT", f"{r['resource']}/{r['id']}", json={r["field"]: r["old"]})
        print("geri alındı:", r["url"], r["field"])


def cmd_discover(cfg):
    if use_mcp(cfg):
        return cmd_mcp_schema(cfg)
    api = Ideasoft(cfg)
    for kind, res in RES.items():
        its = items_of(api.req("GET", res, params={"limit": 1}))
        if not its:
            print(kind, ": kayıt yok"); continue
        keys = {k: str(v)[:60] for k, v in its[0].items() if re.search(r"meta|seo|title|desc|keyword|page|slug|url|sku|name", k, re.I)}
        print(f"\n[{kind}] SEO ile ilgili olabilecek alanlar (config.json > field_map'e yazın):")
        for k, v in keys.items():
            print(f"  {k}: {v}")


def cmd_llm_test(cfg):
    llm = cfg.get("llm", {})
    if llm.get("provider") != "ollama":
        print("llm.provider 'ollama' değil:", llm.get("provider")); return
    hostu = os.environ.get("OLLAMA_HOST") or llm.get("host", "http://localhost:11434")
    hostu = hostu if hostu.startswith("http") else "http://" + hostu
    try:
        tags = requests.get(hostu.rstrip("/") + "/api/tags", timeout=10).json()
    except Exception as e:
        print(f"Ollama'ya ulaşılamadı ({hostu}): {e}\n -> 'ollama serve' çalışıyor mu?"); return
    names = [m["name"] for m in tags.get("models", [])]
    print("Kurulu modeller:", ", ".join(names) or "(yok)")
    if llm["model"] not in names and llm["model"] + ":latest" not in names:
        print(f"Model '{llm['model']}' kurulu değil -> ollama pull {llm['model']}"); return
    print("Model deneniyor (ilk istek modeli belleğe yüklediği için 1-2 dk sürebilir)...")
    t, d, src, note = gen(cfg, {"kind": "product", "title": "", "desc": "", "facts": {
        "name": "700W BIFACIAL TOPCON GÜNEŞ PANELİ", "sku": "SLRPNL0700TPCHC", "warranty_months": "24", "brand": "",
        "ozellikler": ["Maksimum Güç: 700 W", "Hücre Tipi: N-Type TOPCon"]}}, log=print)
    print(f"Kaynak: {src}\nTitle: {t}\nDescription: {d}")
    if src != "ai":
        print(f"\nModel 4 denemede kurallara uygun metin üretemedi. Son neden: {note}\n"
              "Çıktıdaki 'deneme' satırlarını inceleyin. Genelde sorun: uydurma rakam veya karakter sınırı. "
              "Çözüm: daha büyük model (config.json > llm.model) ya da şablonla devam (güvenli).")


def cmd_content(cfg):
    """Blog/içerik yapı önerileri (yerel AI). Hiçbir şey otomatik yayınlanmaz; insan düzenler."""
    audit = jload("audit.json")
    if not audit:
        sys.exit("Önce 'scan' çalıştırın.")
    ids = {k for k in RULES if k.startswith("blog_")}
    sysmsg = open(KB_PATH, encoding="utf-8").read()
    out = ["# İçerik / Blog Yapı Önerileri", "Bunlar TASLAKTIR: kontrol edip kendiniz yayınlayın. Ajan blog metnini otomatik değiştirmez.", ""]
    for p in audit["pages"]:
        found = sorted({i["id"] for i in audit["issues"] if i["url"] == p["url"] and i["id"] in ids})
        if not found:
            continue
        h1 = (p.get("h1s") or [""])[0]
        user = (f"Blog başlığı: {h1}\nEksikler: {', '.join(RULES[i][1] for i in found)}\n"
                "Görev: Türkçe, kısa bir yapı taslağı yaz: (1) 1-2 cümlelik terim tanımı, (2) 4-5 soru formatında H2 başlığı, "
                "(3) hangi ürün/kategoriye link verilmeli. Rakam, fiyat, garanti veya doğrulanmamış iddia YAZMA.")
        txt = llm_text(cfg, sysmsg, user, max_tokens=500)
        if not txt:
            txt = ("- Terim tanımı: ana terimi 1-2 cümleyle tanımlayın.\n- H2 başlıkları: '... nedir?', '... nasıl seçilir?', "
                   "'... kimler için uygundur?' gibi soru başlıkları ekleyin.\n- İlgili ürün/kategorilere iç link verin.")
        out += [f"## {h1 or p['url']}", p["url"], "Eksikler: " + ", ".join(RULES[i][1] for i in found), "", txt.strip(), ""]
    path = P("reports", "icerik-onerileri.md")
    open(path, "w", encoding="utf-8").write("\n".join(out))
    print("İçerik önerileri yazıldı:", path)


DASH = r"""<!doctype html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>SEO Ajanı Paneli</title><style>
:root{--bg:#f6f7f9;--card:#fff;--tx:#1b1f24;--mut:#6b7380;--bd:#e3e6eb;--ac:#1d6fdc;--ok:#1a8a4a;--warn:#b86e00;--bad:#c62f2f}
@media(prefers-color-scheme:dark){:root{--bg:#14171b;--card:#1d2127;--tx:#e8ebef;--mut:#8f98a5;--bd:#2b3139;--ac:#5aa0ff;--ok:#4cc27f;--warn:#e0a53a;--bad:#ef6b6b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:15px/1.5 system-ui,sans-serif}
.w{max-width:1100px;margin:0 auto;padding:20px}h1{font-size:22px;margin:0}.mut{color:var(--mut)}
.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:14px;margin:12px 0}
.steps{display:flex;gap:8px;flex-wrap:wrap}.step{flex:1;min-width:160px;border:1px solid var(--bd);border-radius:10px;padding:10px;background:var(--card)}
.step b{display:block}.step.done{border-color:var(--ok)}.step.active{border-color:var(--ac);box-shadow:0 0 0 2px var(--ac) inset}
.dot{display:inline-block;width:22px;height:22px;border-radius:50%;background:var(--bd);text-align:center;font-size:12px;line-height:22px;margin-right:6px}
.done .dot{background:var(--ok);color:#fff}.active .dot{background:var(--ac);color:#fff}
.kpi{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:8px}.kpi div{text-align:center}.kpi b{font-size:26px;display:block}
nav{display:flex;gap:6px;flex-wrap:wrap;margin:14px 0}button{font:inherit;border:1px solid var(--bd);background:var(--card);color:var(--tx);border-radius:8px;padding:6px 12px;cursor:pointer}
button.on{background:var(--ac);color:#fff;border-color:var(--ac)}
.b{display:inline-block;border-radius:6px;padding:1px 8px;font-size:12px;color:#fff}.Critical{background:var(--bad)}.High{background:#d9531e}.Medium{background:var(--warn)}.Low{background:var(--mut)}
.ok{background:var(--ok)}.old{background:#c62f2f22;padding:2px 4px;border-radius:4px}.new{background:#1a8a4a22;padding:2px 4px;border-radius:4px}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{border-bottom:1px solid var(--bd);padding:6px;text-align:left;vertical-align:top;word-break:break-word}
details summary{cursor:pointer}a{color:var(--ac)}
</style></head><body><div class="w"><h1>SEO Ajanı Paneli</h1><div class="mut" id="meta"></div>
<div class="steps" id="steps"></div><div class="kpi card" id="kpi"></div>
<nav id="tabs"></nav><div id="view"></div></div><script>
const D=__DATA__;const $=i=>document.getElementById(i);
const E=s=>String(s==null?"":s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
$("meta").textContent=D.meta.site+" · oluşturulma: "+D.meta.generated+" · mod: "+D.meta.mode;
$("steps").innerHTML=D.steps.map(s=>`<div class="step ${s.s}"><b><span class="dot">${s.n}</span>${E(s.t)}</b><span class="mut">${E(s.d)}</span></div>`).join("");
const sc={};D.issues.forEach(i=>sc[i.severity]=(sc[i.severity]||0)+1);
$("kpi").innerHTML=[["Sayfa",D.meta.pages],["Kritik",sc.Critical||0],["Yüksek",sc.High||0],["Orta",sc.Medium||0],["Düşük",sc.Low||0],["Öneri",D.props.length],["Uygulanan",D.props.filter(p=>p.status=="uygulandı").length]].map(x=>`<div><b>${x[1]}</b><span class="mut">${x[0]}</span></div>`).join("");
let sev="all",tab="Bulgular";
const V={Bulgular(){const g={};D.issues.filter(i=>sev=="all"||i.severity==sev).forEach(i=>(g[i.id]=g[i.id]||[]).push(i));
 const keys=Object.keys(g).sort((a,b)=>["Critical","High","Medium","Low"].indexOf(D.rules[a][0])-["Critical","High","Medium","Low"].indexOf(D.rules[b][0])||g[b].length-g[a].length);
 return `<div>${["all","Critical","High","Medium","Low"].map(s=>`<button class="${s==sev?"on":""}" onclick="sev='${s}';R()">${s=="all"?"Hepsi":s}</button>`).join(" ")}</div>`+keys.map(k=>{const r=D.rules[k];return `<div class="card"><span class="b ${r[0]}">${r[0]}</span> <b>${E(r[1])}</b> <span class="mut">· ${g[k].length} sayfa · ${r[3]?"ajan önerir (onayınızla)":"manuel iş"}</span><div class="mut">${E(r[2])}</div><details><summary>Sayfalar</summary>${g[k].map(i=>`<div><a href="${E(i.url)}" target="_blank" rel="noopener">${E(i.url)}</a> <span class="mut">${E(i.msg.slice(r[1].length))}</span></div>`).join("")}</details></div>`}).join("")||'<div class="card mut">Bulgu yok.</div>'},
 Öneriler(){return D.props.map(p=>{const row=(l,k)=>p.new[k]!=p.old[k]?`<tr><th>${l}</th><td><span class="old">${E(p.old[k]||"(boş)")}</span></td><td><span class="new">${E(p.new[k])}</span> <span class="mut">${p.new[k].length} krk</span></td></tr>`:"";
 return `<div class="card"><span class="b ${p.status=="uygulandı"?"ok":"Low"}">${E(p.status)}</span> <b>${E(p.kind)}</b> <span class="mut">kaynak: ${E(p.source)}</span><div><a href="${E(p.url)}" target="_blank" rel="noopener">${E(p.url)}</a></div><div class="mut">${p.issues.map(i=>E(D.rules[i][1])).join(" · ")}</div>${(p.keywords||[]).length?`<div class="mut">Hedef kelimeler: ${p.keywords.map(k=>E(k.kelime)+" ("+k.aylik_arama+")").join(" · ")}</div>`:""}<table><tr><th></th><th>Eski</th><th>Yeni</th></tr>${row("Title","title")}${row("Description","description")}</table></div>`}).join("")||'<div class="card mut">Henüz öneri yok (propose çalıştırın).</div>'},
 Geçmiş(){return `<div class="card"><table><tr><th>Zaman</th><th>Sayfa</th><th>Alan</th><th>Eski</th><th>Yeni</th></tr>${D.changes.map(c=>`<tr><td>${E(c.ts.slice(0,19).replace("T"," "))}</td><td>${E(c.url)}</td><td>${E(c.field)}</td><td>${E(c.old||"(boş)")}</td><td>${E(c.new)}</td></tr>`).join("")||'<tr><td colspan=5 class="mut">Henüz canlı değişiklik yok.</td></tr>'}</table><p class="mut">Geri almak için: python seo_agent.py rollback backups/DOSYA.jsonl</p></div>`}};
function R(){$("tabs").innerHTML=Object.keys(V).map(t=>`<button class="${t==tab?"on":""}" onclick="tab='${t}';R()">${t}</button>`).join("");$("view").innerHTML=V[tab]()}
R();</script></body></html>"""


def cmd_dashboard(cfg, live=False):
    audit = jload("audit.json", {"pages": [], "issues": []})
    props = jload("proposals.json", [])
    changes = []
    bdir = os.path.join(HOME, "backups")
    for fn in sorted(os.listdir(bdir)) if os.path.isdir(bdir) else []:
        changes += [json.loads(l) for l in open(os.path.join(bdir, fn), encoding="utf-8") if l.strip()]
    cnt = Counter(p["status"] for p in props)
    pend = cnt.get("pending", 0)
    ai = sum(1 for p in props if p["source"] == "ai")
    steps = [("Tarama", f"{len(audit['pages'])} sayfa tarandı" if audit["pages"] else "henüz yapılmadı", bool(audit["pages"])),
             ("Bulgular", f"{len(audit['issues'])} bulgu", bool(audit["pages"])),
             ("Öneriler", f"{len(props)} öneri ({ai} yerel AI, {len(props) - ai} şablon)" if props else "henüz üretilmedi", bool(props)),
             ("Onay ve uygulama", f"{cnt.get('uygulandı', 0)} uygulandı · {cnt.get('reddedildi', 0)} reddedildi · {pend} bekliyor", bool(props) and pend == 0),
             ("Yedek ve geri alma", f"{len(changes)} alan yedekte", bool(changes))]
    st = []
    for n, (t, d, done) in enumerate(steps, 1):
        st.append({"n": n, "t": t, "d": d, "s": "done" if done else ("active" if all(x["s"] == "done" for x in st) else "wait")})
    data = {"meta": {"site": cfg["site"], "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "pages": len(audit["pages"]),
                     "mode": "canlı yazma onaylı" if changes else "dry-run / henüz yazılmadı"},
            "steps": st, "issues": audit["issues"], "props": props, "changes": changes,
            "rules": {k: list(v) for k, v in RULES.items()}}
    html = DASH.replace("__DATA__", json.dumps(data, ensure_ascii=False).replace("</", "<\\/"))
    path = P("reports", "dashboard.html")
    open(path, "w", encoding="utf-8").write(html)
    print("Panel:", path)


def cmd_demo(cfg, limit=None):
    """Yerel SİMÜLASYON mağazasına karşı tüm akışı gösterir (gerçek IdeaSoft'a dokunmaz)."""
    global HOME
    import copy, demo_store
    os.environ.setdefault("NO_PROXY", "127.0.0.1,localhost")
    os.environ["IDEASOFT_ACCESS_TOKEN"] = "DEMO"
    HOME = os.path.join(HOME, "demo-veri")
    try:
        site, api = demo_store.start(8765, 8766)
    except OSError as e:
        sys.exit(f"8765/8766 portları dolu ({e}). Açık başka bir demo varsa kapatın.")
    cfg = copy.deepcopy(cfg)
    cfg.update(site=site, delay=0)
    cfg["ideasoft"]["base_url"] = api
    fix = lambda a: sum(1 for i in a["issues"] if i["fixable"])
    print("=" * 66, "\nSİMÜLASYON MAĞAZASI (gerçek IdeaSoft değil) hazır.\n"
          f"  Mağaza paneli (SEO alanları): {site}/admin\n  Örnek ürün sayfası:           {site}/urun/1\n"
          "Bu iki sayfayı tarayıcıda açın; onay verdikçe yenileyip değişimi izleyin.\n" + "=" * 66)
    sample = [("güneş paneli", 9000), ("700 watt güneş paneli", 1200), ("bifacial güneş paneli", 800), ("güneş paneli fiyatları", 7000),
              ("550 watt güneş paneli", 1000), ("half cut güneş paneli", 400), ("victron mppt şarj kontrol", 1500), ("mppt şarj kontrol cihazı", 2500),
              ("lityum akü", 6000), ("lityum akü 48v", 900), ("pylontech lityum akü", 700), ("hibrit inverter", 8000), ("5 kw hibrit inverter", 1100),
              ("agm jel akü", 2200), ("12v 100ah akü", 1800), ("akü", 30000)]
    KW.save_csv([{"keyword": k, "volume": v} for k, v in sample], P("data", "anahtar-kelimeler.csv"))
    print("NOT: demo anahtar kelime hacimleri ÖRNEK/UYDURMA verilerdir (gerçek arama verisi değil).")
    print("\n[1/4] Mağaza taranıyor...")
    cmd_scan(cfg)
    before = jload("audit.json")
    print("\n[2/4] Yerel AI ile öneriler hazırlanıyor (model yavaşsa birkaç dakika sürebilir)...")
    cmd_propose(cfg)
    print("\n[3/4] Şimdi sizden onay isteniyor. Onayladığınız değişiklik SİMÜLASYON mağazasına YAZILIR.")
    cmd_review(cfg, True, limit)
    print("\n[4/4] Yazılanlar doğrulanıyor: mağaza yeniden taranıyor...")
    _cache.clear()
    cmd_scan(cfg)
    after = jload("audit.json")
    print(f"\nSONUÇ: ajanın düzeltebileceği sorun sayısı {fix(before)} -> {fix(after)}  |  toplam bulgu {len(before['issues'])} -> {len(after['issues'])}")
    print("Panel:", P("reports", "dashboard.html"), "(tarayıcıda açın)")
    if sys.stdin.isatty():
        input("Sunucu açık: tarayıcıda /admin ve ürün sayfalarını inceleyebilirsiniz. Kapatmak için Enter'a basın... ")


def kw_path(cfg):
    p = cfg.get("keywords", {}).get("csv", "anahtar-kelimeler.csv")
    for c in (p, os.path.join(HOME, p), os.path.join(HOME, "data", os.path.basename(p)), os.path.join(HERE, p)):
        if os.path.isfile(c):
            return c


def load_keywords(cfg):
    path = kw_path(cfg)
    try:
        return KW.load_csv(path) if path else []
    except Exception as e:
        print("Anahtar kelime dosyası okunamadı:", e)
        return []


def cmd_keywords(cfg):
    audit = jload("audit.json")
    if not audit:
        sys.exit("Önce 'scan' çalıştırın (tohum kelimeler ürün ve kategori adlarından alınır).")
    seeds = KW.build_seeds(audit["pages"])
    if not seeds:
        sys.exit("Taranan sayfalardan tohum kelime üretilemedi.")

    # 1. Canlı arama trendlerini çek (API anahtarı gerektirmez)
    print(f"Canlı Google arama trendleri çekiliyor ({len(seeds)} temiz tohum)...")
    trends = SERP.clean_trends(SERP.fetch_live_trends(seeds))
    jsave("canli-trendler.json", trends)
    print("Canlı trendler kaydedildi ->", P("data", "canli-trendler.json"))

    # 2. Google Ads Keyword Planner verisini çek
    prov = cfg.get("keywords", {}).get("provider", "csv")
    if prov == "google_ads":
        miss = KW.missing_google_ads_env()
        if miss:
            print("Google Ads API henüz yapılandırılmamış. Eksik değişkenler:", ", ".join(miss))
            print("Şirketten bilgileri aldığınızda .env dosyasına ekleyip 'keywords' komutunu tekrar çalıştırın.")
            return
        print(f"Google Ads Keyword Planner'dan {len(seeds)} tohum kelime için hacim isteniyor...")
        rows = KW.fetch_google_ads(seeds)
        KW.save_csv(rows, P("data", "anahtar-kelimeler.csv"))
        print(f"{len(rows)} kelime kaydedildi ->", P("data", "anahtar-kelimeler.csv"))
        return

    path = kw_path(cfg)
    if not path:
        print("Anahtar kelime CSV'si bulunamadı. Şimdilik sadece canlı arama trendleri kullanılacak.")
        return
    rows = KW.load_csv(path)
    print(f"{path}: {len(rows)} kelime okundu. En çok aranan 10:")
    for r in sorted(rows, key=lambda x: -x["volume"])[:10]:
        print(f"  {r['volume']:>8}  {r['keyword']}")

def chunk_text(text, size=7500, overlap=500):
    """Uzun dokümanları bağlam kaybını azaltmak için örtüşen parçalara böler."""
    txt = re.sub(r"\s+", " ", (text or "")).strip()
    if not txt:
        return []
    if len(txt) <= size:
        return [txt]
    chunks, start = [], 0
    step = max(1, size - overlap)
    while start < len(txt):
        chunks.append(txt[start : start + size])
        if start + size >= len(txt):
            break
        start += step
    return chunks


def cmd_rules_update(cfg):
    """Resmi Google dokümanlarını tam metin indirir, parçalara bölüp detaylı kurallar ve e-ticaret/GEO notları çıkarır."""
    docs = list(cfg.get("google_docs") or [])
    default_docs = [
        "https://developers.google.com/search/docs/appearance/title-link",
        "https://developers.google.com/search/docs/appearance/snippet",
        "https://developers.google.com/search/docs/fundamentals/creating-helpful-content",
        "https://developers.google.com/search/docs/appearance/structured-data/product",
    ]
    for u in default_docs:
        if u not in docs:
            docs.append(u)

    out = [
        "# Google resmi belgelerinden çıkarılan detaylı SEO kuralları (YEREL MODEL ÖZETİ)",
        f"Güncelleme: {dt.date.today()} | Kaynak sayısı: {len(docs)}",
        "",
    ]

    for url in docs:
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=35)
            r.raise_for_status()
        except Exception as e:
            print("  alınamadı:", url, e)
            continue
        soup = BeautifulSoup(r.text, "html.parser")
        for t in soup(["script", "style", "nav", "footer", "header", "aside"]):
            t.decompose()
        node = soup.find("article") or soup.find("main") or soup.body
        raw_text = re.sub(r"\n\s*\n+", "\n", node.get_text("\n", strip=True)) if node else ""
        slug = re.sub(r"\W+", "-", urlparse(url).path.strip("/"))[-60:] or "belge"
        src_path = P("data", "google-kaynaklar", slug + ".txt")
        with open(src_path, "w", encoding="utf-8") as f:
            f.write(f"{url}\n{dt.date.today()}\n\n{raw_text}")

        chunks = chunk_text(raw_text, size=7500, overlap=500)
        print(f"  indirildi: {url} ({len(raw_text)} krk, {len(chunks)} parça)")

        chunk_notes = []
        for idx, ch in enumerate(chunks[:6], 1):
            prompt = (
                f"Kaynak: {url} (Parça {idx}/{min(len(chunks), 6)})\n\n"
                f"{ch}\n\n"
                "Görev: Yalnızca bu belgede geçen kuralları çıkar ve şu 3 başlık altında kısa, net maddeler yaz:\n"
                "1) Title ve Meta/Snippet Kuralları\n"
                "2) Ürün, Kategori ve E-Ticaret İçerik Kuralları\n"
                "3) Teknik SEO ve AI Arama / Görünürlük Sinyalleri\n"
                "Belgede olmayan bilgi ekleme; kendi yorumunu katma."
            )
            part_summ = llm_text(
                cfg,
                "Sen kıdemli bir teknik ve e-ticaret SEO uzmanısın. Yalnızca verilen kaynak metindeki gerçek kuralları aktar.",
                prompt,
                max_tokens=850,
            )
            if part_summ:
                chunk_notes.append(f"### Parça {idx}\n{part_summ.strip()}")

        if chunk_notes:
            merged_prompt = (
                f"Kaynak URL: {url}\n\n"
                + "\n\n".join(chunk_notes)
                + "\n\nGörev: Yukarıdaki parça özetlerindeki tekrarları birleştirerek bu kaynak için en kapsamlı, "
                "çelişkisiz ve uygulanabilir kural listesini (en fazla 12 madde) Türkçe olarak birleştir."
            )
            final_doc_summ = llm_text(
                cfg,
                "Sen kıdemli bir SEO uzmanısın. Tekrarlayan maddeleri birleştirip net, uygulanabilir kurallar üret.",
                merged_prompt,
                max_tokens=950,
            )
            doc_body = (final_doc_summ or "\n\n".join(chunk_notes)).strip()
        else:
            doc_body = "(özet üretilemedi; tam metin data/google-kaynaklar/ altında)"

        out += [f"## Kaynak: {url}", doc_body, ""]

    out_path = P("data", "google-kurallari.md")
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    print("Detaylı Google kuralları yazıldı:", out_path)

def cmd_learn(rule):
    with open(KB_PATH, "a", encoding="utf-8") as f:
        f.write(f"- {rule.strip()}  ({dt.date.today()})\n")
    print("Öğrenildi ve bilgi tabanına eklendi.")

def cmd_ideasoft_docs(cfg, only=None):
    idx, total = ideasoft_docs.sync_ideasoft_docs(
        P("data"),
        sources=cfg.get("ideasoft_docs"),
        delay=float(cfg.get("delay", 0.5)),
        only=only,
    )
    print(f"IdeaSoft bilgi tabanı güncellendi ({total} parça): {idx}")

# ---------------- IdeaSoft SEO+ : panel "SEO Sonuçları" kriterlerini doldurma ----------------
SP_FILE = "seoplus.json"
SP_ORDER = {"tag_create": 0, "tag_seo": 1, "tag_link": 2, "targetKeyword": 3, "content": 4, "seo_meta": 5, "pref": 6, "pref_var": 7}
PREF_RES = "/admin-api/seo_pref"


def unwrap(j):
    return j.get("data", j) if isinstance(j, dict) and isinstance(j.get("data"), dict) else j


def getp(d, dotted):
    for k in dotted.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def setp(d, dotted, v):
    ks = dotted.split(".")
    for k in ks[:-1]:
        d = d.setdefault(k, {})
    d[ks[-1]] = v


def plan_seo_pref(cfg, api, RS, store, ps, brands, cats, tags, recs, add, projected):
    """Genel SEO ayarları (Ayarlar > Genel Ayarlar > SEO Ayarları): ana sayfa, standart sayfalar, ürün/marka/kategori/etiket şablonu."""
    try:
        pref = unwrap(api.req("GET", PREF_RES))
    except Exception as e:
        return [f"Genel SEO ayarları okunamadı ({str(e)[:120]}); bu bölüm atlandı."]
    if not isinstance(pref, dict) or not pref:
        return ["Genel SEO ayarları boş döndü; bu bölüm atlandı."]
    notes = []

    def cur(sec, f):
        return (getp(pref, f"{sec}.{f}") or "").strip()

    def propose(sec, title, desc, why, src, step="pref"):
        ch = {}
        if title is not None and title != cur(sec, "pageTitle"):
            ch[f"{sec}.pageTitle"] = {"old": cur(sec, "pageTitle"), "new": title}
        if desc is not None and desc != cur(sec, "metaDescription"):
            ch[f"{sec}.metaDescription"] = {"old": cur(sec, "metaDescription"), "new": desc}
        if ch:
            add(f"pref:{sec}", "pref", step, ISEO.PREF_LABELS.get(sec, sec), "update", PREF_RES, None, ch, why=why, source=src)

    # ana sayfa: mağazanın gerçek ürün grupları (ürün sayısına göre) + Search Console'da ana sayfanın sorguları
    if "homepage" in pref:
        t0, d0 = cur("homepage", "pageTitle"), cur("homepage", "metaDescription")
        if ISEO.pref_issues(t0, d0) or not d0:
            top = [c for c, _ in Counter(c.get("name") for p in ps for c in (p.get("categories") or [])
                                         if isinstance(c, dict) and c.get("name")).most_common(6)]
            hq = RS.g.homepage_queries() if RS.g else []
            t, d, src = ISEO.homepage_text(cfg, llm_text, store, [nice(c) for c in top], hq)
            ev = ("; GSC ana sayfa sorguları: " + ", ".join(q["query"] for q in hq[:5])) if hq else ""
            propose("homepage", t, d, "Ana sayfa: " + ("; ".join(ISEO.pref_issues(t0, d0) or ["açıklama boş"])) +
                    f". IdeaSoft: başlık 20-60, açıklama en çok 160 karakter, tırnak/kesme yok{ev}", src)

    # tek adresli standart sayfalar: yalnız BOŞ veya kurala aykırı olanlar
    cats_phrase = ", ".join(tl(nice(c)) for c, _ in Counter(c.get("name") for p in ps for c in (p.get("categories") or [])
                                                             if isinstance(c, dict) and c.get("name")).most_common(2))
    for sec, (t, d) in ISEO.static_pref_texts(store, cats_phrase).items():
        if sec not in pref or (sec == "seoTagPage" and not tags):
            continue
        t0, d0 = cur(sec, "pageTitle"), cur(sec, "metaDescription")
        allow = "{" in t0
        nt = t if (not t0 or ISEO.pref_issues(t0, "", allow_vars=allow)) else None
        nd = d if (d and (not d0 or ISEO.pref_issues("x" * 30, d0))) else None
        if nt or nd:
            propose(sec, nt, nd, f"{ISEO.PREF_LABELS.get(sec, sec)}: başlık/açıklama boş veya IdeaSoft uzunluk kuralına aykırı "
                                 "(diğer SEO ayarları yardım belgesi)", "şablon")

    # ürün/marka/kategori şablonu: değişkene ancak TÜM kayıtların kendi SEO alanı doluyken geçilir
    for sec, (tv, dv, kind) in ISEO.PREF_VARS.items():
        if sec not in pref:
            continue
        items = {"product": ps, "brand": brands, "category": cats}[kind]
        if not items:
            continue
        px = [projected(kind, it) for it in items]
        n_t = sum(1 for x in px if (x.get("pageTitle") or "").strip())
        n_d = sum(1 for x in px if (x.get("metaDescription") or "").strip())
        label = ISEO.PREF_LABELS[sec]
        t0, d0 = cur(sec, "pageTitle"), cur(sec, "metaDescription")
        if tv in t0 and dv in d0:
            if n_t < len(px) or n_d < len(px):
                notes.append(f"{label} değişken kullanıyor ama {len(px) - n_t} kaydın başlığı, {len(px) - n_d} kaydın açıklaması boş: "
                             "bu sayfalar Google'da boş başlıkla görünür. Önce bu kayıtları doldurun (propose/seoplus).")
            continue
        if n_t == len(px) and n_d == len(px):
            propose(sec, tv, dv, f"{label}: tüm {len(px)} kaydın kendi SEO başlığı/açıklaması dolu; IdeaSoft önerisi {tv} / {dv} "
                                 "ile her sayfa kendi özel başlığını kullanır. Mevcut ortak şablon: " + (t0 or "(boş)"), "kural", step="pref_var")
        else:
            notes.append(f"{label}: şu an '{t0 or '(boş)'}'. {n_t}/{len(px)} kaydın başlığı, {n_d}/{len(px)} kaydın açıklaması dolu "
                         f"(öneriler dahil). Hepsi dolunca {tv} / {dv} değişkenine geçiş önerilecek.")
    return notes


def _norm_val(v):
    if isinstance(v, str) and "<" in v:
        return re.sub(r"\s+", " ", ISEO.plain(v)).strip()
    return "" if v is None else str(v).strip()


def sp_cfg(cfg):
    d = {"content_field": "showcaseFooterContent", "product_details": True, "tags": True,
         "tag_min_products": 3, "tag_max_new": 25, "product_min_facts": 2}
    d.update(cfg.get("seoplus") or {})
    return d


def load_store(cfg, api):
    print("IdeaSoft'tan okunuyor (ürünler, açıklamalar, markalar, kategoriler, SEO+ etiketleri)...")
    ps = [p for p in api.list("/admin-api/products") if not p.get("parent") and p.get("status", 1) != 0]
    if ps and not any(isinstance(p.get("detail"), dict) and "details" in p["detail"] for p in ps):
        by = {}
        for d in api.list("/admin-api/product_details"):
            pr = d.get("product")
            pid = pr.get("id") if isinstance(pr, dict) else pr
            if pid:
                by[pid] = d
        for p in ps:
            if p["id"] in by:
                p["detail"] = by[p["id"]]
    brands, cats = api.list("/admin-api/brands"), api.list("/admin-api/categories")
    tags, tag_note = [], ""
    try:
        tags = api.list("/admin-api/tags")
    except Exception as e:
        tag_note = f"SEO+ etiketleri okunamadı (paketinizde/ayarlarda kapalı olabilir: Ayarlar > Genel Ayarlar > Ek Ayarlar): {str(e)[:120]}"
    if not any("tags" in p for p in ps) and tags:
        links = {}
        for l in api.list("/admin-api/product_to_tags"):
            pid = (l.get("product") or {}).get("id")
            if pid:
                links.setdefault(pid, []).append(l.get("tag") or {})
        for p in ps:
            p["tags"] = links.get(p["id"], [])
    print(f"  {len(ps)} ürün, {len(brands)} marka, {len(cats)} kategori, {len(tags)} SEO+ etiketi")
    return ps, brands, cats, tags, tag_note


def _ptext(p):
    br = (p.get("brand") or {}).get("name", "") if isinstance(p.get("brand"), dict) else ""
    return " ".join([p.get("name") or p.get("fullName") or "", br, p.get("searchKeywords") or ""])


def cmd_seoplus(cfg, limit=None):
    """Mağazayı IdeaSoft SEO kriterlerine göre puanlar ve eksikleri dolduran öneriler üretir (hiçbir şey yazmaz)."""
    if not api_ready(cfg):
        sys.exit("IdeaSoft bağlantısı yok: backend=mcp ise 'mcp-login', api ise IDEASOFT_ACCESS_TOKEN + base_url.")
    sc, api, store = sp_cfg(cfg), get_api(cfg), cfg.get("brand", "Kamusolar")
    ps, brands, cats, tags, tag_note = load_store(cfg, api)
    kwdb, kc = load_keywords(cfg), cfg.get("keywords", {})
    kb = open(KB_PATH, encoding="utf-8").read()
    RS = RSM.Research(cfg, P("data"))
    print(RS.summary())
    ps.sort(key=lambda p: -RS.opportunity(p))            # GSC: en çok fırsatı olan ürünler önce (--limit için)
    old = {r["key"]: r for r in (jload(SP_FILE, []) or [])}
    recs = []

    def add(key, kind, step, name, op, resource, rid=None, changes=None, body=None, why="", source="kural", **kw):
        if key in old and old[key]["status"] in ("uygulandı", "reddedildi"):
            return
        recs.append({"key": key, "kind": kind, "step": step, "name": name, "op": op, "resource": resource, "rid": rid,
                     "changes": changes or {}, "body": body, "why": why, "source": source, "status": "pending", **kw})
    items_by = {}

    for p in ps:
        p["_text"] = _ptext(p)
    by_brand, by_cat = {}, {}
    for p in ps:
        if isinstance(p.get("brand"), dict) and p["brand"].get("id"):
            by_brand.setdefault(p["brand"]["id"], []).append(p)
        for c in p.get("categories") or []:
            if isinstance(c, dict) and c.get("id"):
                by_cat.setdefault(c["id"], []).append(p)

    # ---- hedef kelime (ürün / marka / kategori)
    planned_kw = {}
    for kind, items, res in (("product", ps, RES["product"]), ("brand", brands, "/admin-api/brands"), ("category", cats, RES["category"])):
        for it in items:
            name = it.get("name") or it.get("fullName") or ""
            cur = (it.get("targetKeyword") or "").strip()
            kw, why = RS.pick_keyword(name, cur, kwdb, kc.get("min_volume", 10), rec=it)
            planned_kw[(kind, it["id"])] = kw
            items_by[(kind, it["id"])] = it
            if kw != cur and "targetKeyword" in it:
                add(f"{kind}:{it['id']}:targetKeyword", kind, "targetKeyword", name, "update", res, it["id"],
                    {"targetKeyword": {"old": cur, "new": kw}}, why=why)

    # ---- marka / kategori içerik + marka SEO başlık/açıklama
    fld = sc["content_field"]
    disp = "displayShowcaseFooterContent" if fld == "showcaseFooterContent" else "displayShowcaseContent"
    for kind, items, res, group in (("brand", brands, "/admin-api/brands", by_brand), ("category", cats, RES["category"], by_cat)):
        for it in items:
            if limit and len([r for r in recs if r["step"] == "content"]) >= limit:
                break
            kw, name = planned_kw[(kind, it["id"])], it.get("name") or ""
            prods = group.get(it["id"], [])
            if kind == "brand":
                facts = {"ad": nice(name), "urun_sayisi": len(prods) or None,
                         "kategoriler": [c for c, _ in Counter(c.get("name") for p in prods for c in (p.get("categories") or [])
                                                                  if isinstance(c, dict) and c.get("name")).most_common(3)],
                         "ornek_urunler": [nice(p.get("name") or "") for p in prods[:3]]}
                t_old, m_old = it.get("pageTitle") or "", it.get("metaDescription") or ""
                if [c for c in ISEO.seo_checks(t_old, m_old, kw) if not c[1]] and "pageTitle" in it:
                    t, m = ISEO.meta_template("brand", nice(kw), len(prods) or None, store)
                    ch = {}
                    if not ISEO.seo_checks(t_old, m_old, kw)[1][1] or not ISEO.seo_checks(t_old, m_old, kw)[2][1] or not t_old:
                        ch["pageTitle"] = {"old": t_old, "new": t}
                    if not all(c[1] for c in ISEO.seo_checks(t_old, m_old, kw)[3:]):
                        ch["metaDescription"] = {"old": m_old, "new": m}
                    if ch:
                        add(f"brand:{it['id']}:seo_meta", kind, "seo_meta", name, "update", res, it["id"], ch,
                            why="IdeaSoft SEO bölümü: başlık 20-60, meta 50-155 karakter, hedef kelime ikisinde de", source="şablon")
            else:
                facts = {"ad": nice(name), "urun_sayisi": len(prods) or None,
                         "markalar": [b for b, _ in Counter((p.get("brand") or {}).get("name") for p in prods
                                                            if isinstance(p.get("brand"), dict) and p["brand"].get("name")).most_common(4)],
                         "ornek_urunler": [nice(p.get("name") or "") for p in prods[:3]]}
            facts = {k: v for k, v in facts.items() if v}
            cur = it.get(fld) or ""
            if fld not in it or ISEO.word_count(cur) >= ISEO.MIN_WORDS:
                continue
            print(f"  içerik hazırlanıyor: {kind} {name}")
            h, src, note = ISEO.ai_content(cfg, llm_text, RS.kb(kb, "content"), kind, nice(kw), facts, cur, store,
                                           queries=RS.prompt_block(it))
            ch = {fld: {"old": cur, "new": (cur + h) if cur else h}}
            if disp in it and not it.get(disp):
                ch[disp] = {"old": it.get(disp), "new": 2 if kind == "category" else 1}
            add(f"{kind}:{it['id']}:content", kind, "content", name, "update", res, it["id"], ch,
                why=f"IdeaSoft {('alt' if fld == 'showcaseFooterContent' else 'üst')} içerik kriterleri: boş olmamalı, en az 50 kelime, "
                    f"hedef kelime '{kw}' %2-3 oranında" + (f" (AI notu: {note})" if note else ""), source=src, kw=kw)

    # ---- ürün açıklaması: yalnız boş / 50 kelimeden kısa olanlar, mevcut metnin SONUNA eklenir
    if sc["product_details"]:
        n_done = 0
        for p in ps:
            d = p.get("detail") if isinstance(p.get("detail"), dict) else None
            cur = (d or {}).get("details") or ""
            if ISEO.word_count(cur) >= ISEO.MIN_WORDS:
                continue
            if limit and n_done >= limit:
                break
            name, kw = p.get("name") or "", planned_kw[("product", p["id"])]
            if not d or not d.get("id"):
                continue
            facts = {"ad": nice(name), "marka": (p.get("brand") or {}).get("name") if isinstance(p.get("brand"), dict) else None,
                     "stok_kodu": p.get("sku"), "garanti_ay": p.get("warranty") or None,
                     "kisa_aciklama": ISEO.plain(p.get("shortDetails") or "")[:400] or None,
                     "mevcut_aciklama": ISEO.plain(cur)[:600] or None,
                     "kategoriler": [c.get("name") for c in (p.get("categories") or []) if isinstance(c, dict)][:2] or None}
            facts = {k: v for k, v in facts.items() if v}
            rich = sum(1 for k in ("marka", "garanti_ay", "kisa_aciklama", "mevcut_aciklama") if k in facts)
            if rich < sc["product_min_facts"]:
                print(f"  atlandı (açıklama için yeterli doğrulanmış bilgi yok, elle yazılmalı): {name}")
                continue
            print(f"  ürün açıklaması hazırlanıyor: {name}")
            h, src, note = ISEO.ai_content(cfg, llm_text, RS.kb(kb, "content"), "product", kw, facts, cur, store,
                                           queries=RS.prompt_block(p))
            if src != "ai":   # yüzlerce üründe aynı kalıp metin = kopya içerik; ürünlerde şablon kullanılmaz
                print(f"    yerel AI kurallara uygun metin üretemedi, öneri yok ({note[:100]})")
                continue
            n_done += 1
            add(f"product:{p['id']}:content", "product", "content", name, "update", "/admin-api/product_details", d["id"],
                {"details": {"old": cur, "new": cur + h}}, why=f"ürün açıklaması {ISEO.word_count(cur)} kelime; IdeaSoft en az 50 kelime ve "
                f"hedef kelime '{kw}' için %2-3 oran istiyor. Mevcut metin korunur, sona eklenir.", source=src, kw=kw, product_id=p["id"])

    # ---- SEO+ etiketleri
    if sc["tags"] and not tag_note:
        tnorm = {tl(t.get("name") or ""): t for t in tags}
        cnt = {t["id"]: 0 for t in tags}
        has = {p["id"]: {(t or {}).get("id") for t in (p.get("tags") or [])} for p in ps}
        for t in tags:
            ids = [p["id"] for p in ps if ISEO.tag_matches(t.get("name") or "", p["_text"], KW.coverage)]
            cnt[t["id"]] = len(ids)
            for pid in ids:
                if t["id"] not in has[pid] and len(has[pid]) < ISEO.MAX_TAGS_PER_PRODUCT:
                    has[pid].add(t["id"])
                    pn = next(p.get("name") for p in ps if p["id"] == pid)
                    add(f"link:{pid}:{t['id']}", "tag", "tag_link", f"{pn}  ->  #{t.get('name')}", "create", "/admin-api/product_to_tags",
                        body={"product": {"id": pid}, "tag": {"id": t["id"]}}, why="etiketin tüm sözcükleri ürün adında geçiyor")
            if not (t.get("pageTitle") and t.get("metaDescription")):
                ti, me = ISEO.meta_template("tag", nice(t.get("name") or ""), max(len(ids), t.get("count") or 0) or None, store)
                ch = {}
                if not t.get("pageTitle"):
                    ch["pageTitle"] = {"old": t.get("pageTitle") or "", "new": ti}
                if not t.get("metaDescription"):
                    ch["metaDescription"] = {"old": t.get("metaDescription") or "", "new": me}
                add(f"tag:{t['id']}:seo", "tag", "tag_seo", t.get("name"), "update", "/admin-api/tags", t["id"], ch,
                    why="SEO+ etiket sayfası başlık/açıklaması boş", source="şablon")
        for c in ISEO.mine_tag_phrases(ps, kwdb, KW.coverage, set(tnorm), sc["tag_min_products"], sc["tag_max_new"], kc.get("min_volume", 10)):
            slug = ISEO.slugify(c["name"])
            ti, me = ISEO.meta_template("tag", nice(c["name"]), len(c["products"]), store)
            add(f"tagnew:{slug}", "tag", "tag_create", c["name"], "create", "/admin-api/tags",
                body={"name": c["name"], "slug": slug, "pageTitle": ti, "metaDescription": me}, why=c["why"], ref=slug)
            for pid in c["products"]:
                if len(has[pid]) < ISEO.MAX_TAGS_PER_PRODUCT:
                    has[pid].add("new:" + slug)
                    pn = next(p.get("name") for p in ps if p["id"] == pid)
                    add(f"link:{pid}:new:{slug}", "tag", "tag_link", f"{pn}  ->  #{c['name']} (yeni)", "create", "/admin-api/product_to_tags",
                        body={"product": {"id": pid}, "tag": {"id": None}}, why="yeni etiketin sözcükleri ürün adında geçiyor", tag_ref=slug)

    # ---- puan raporu (şimdi / tüm öneriler uygulanınca)
    pref_notes = []

    def projected(kind, it):
        x = dict(it)
        for r in recs:
            if r["op"] == "update" and r.get("product_id", r["rid"]) == it["id"] and r["kind"] == kind:
                for f, v in r["changes"].items():
                    if r["resource"] == "/admin-api/product_details":
                        x["detail"] = {**(x.get("detail") or {}), "details": v["new"]}
                    else:
                        x[f] = v["new"]
        return x
    for r in recs:                                # araştırma kanıtı (Search Console) öneri gerekçesine
        it = items_by.get((r["kind"], r.get("product_id", r["rid"])))
        ev = RS.evidence(it) if it else ""
        if ev and ev not in r["why"]:
            r["why"] += f"  [{ev}]"
    if sc.get("seo_pref", True):
        pref_notes = plan_seo_pref(cfg, api, RS, store, ps, brands, cats, tags, recs, add, projected)
    lines = [f"# IdeaSoft SEO Sonuçları raporu ({dt.date.today()})", "",
             "Kriterler IdeaSoft yardım belgelerinden: ürün 7+6, marka/kategori 3+4+4+6. "
             "Ürün sayfa başlığı/meta açıklaması bu komutta değil `propose` + `review` ile yazılır (hedef kelimeyi kullanır).", ""]
    if tag_note:
        lines += [f"> {tag_note}", ""]
    fails = Counter()
    for kind, items, label in (("product", ps, "Ürün"), ("brand", brands, "Marka"), ("category", cats, "Kategori")):
        skip = ("Üst içerik",) if fld == "showcaseFooterContent" else ("Alt içerik",)
        now = [ISEO.score_total(ISEO.score(kind, it), skip) for it in items]
        aft = [ISEO.score_total(ISEO.score(kind, projected(kind, it), planned_kw[(kind, it["id"])]), skip) for it in items]
        for it in items:
            for sec, cs in ISEO.score(kind, projected(kind, it), planned_kw[(kind, it["id"])]).items():
                if sec in skip:
                    continue
                for c in cs:
                    if not c[1]:
                        fails[f"{label} / {sec}: {c[0]}"] += 1
        pct = lambda xs: (100 * sum(a for a, _ in xs) / max(1, sum(b for _, b in xs)))
        lines.append(f"- **{label}** ({len(items)}): şimdi %{pct(now):.0f} -> öneriler uygulanınca %{pct(aft):.0f}")
    lines += ["", f"Araştırma: {RS.summary()}", ""]
    if pref_notes or any(r["kind"] == "pref" for r in recs):
        lines += ["## Genel SEO ayarları", ""] + [f"- öneri: {r['name']}" for r in recs if r["kind"] == "pref"] + [f"- {n}" for n in pref_notes]
    lines += ["", "## Öneriler uygulandıktan sonra da kalan eksikler", ""]
    lines += [f"- {k}: {v}" for k, v in fails.most_common(15)]
    lines += ["", "Not: uzun ürün açıklamalarında %2-3 oranı tutturmak için hedef kelimeyi tekrar tekrar yazmak gerekir; IdeaSoft da "
              "'metni kriter için değil okuyucu için yazın' diyor. Ajan bu yüzden mevcut açıklamaları değiştirmez, kısa ve ürüne özgü "
              "hedef kelime (ör. marka+model) seçerek oranı doğal yoldan yükseltir.", ""]
    rp = P("reports", "ideasoft-seo-puan.md")
    open(rp, "w", encoding="utf-8").write("\n".join(lines))
    keep = [r for r in old.values() if r["status"] in ("uygulandı", "reddedildi")]
    jsave(SP_FILE, keep + sorted(recs, key=lambda r: SP_ORDER[r["step"]]))
    print("\n".join(lines[4:4 + 4]))
    print(f"\n{len(recs)} öneri hazır -> data/{SP_FILE}  |  rapor: {rp}")
    print(Counter(r["step"] for r in recs))
    print("İnceleyip uygulamak için: python seo_agent.py seoplus-review   (yazmak için --live)")


def sp_apply(cfg, api, r, backup, recs):
    if r["op"] == "update" and r["resource"] == PREF_RES:
        if r["step"] == "pref_var":    # değişkene geçmeden önce kayıtların GERÇEKTEN dolu olduğunu canlı veriden doğrula
            kind = next(v[2] for k, v in ISEO.PREF_VARS.items() if k == r["key"].split(":")[1])
            res = {"product": "/admin-api/products", "brand": "/admin-api/brands", "category": RES["category"]}[kind]
            items = [x for x in api.list(res) if not (kind == "product" and (x.get("parent") or x.get("status", 1) == 0))]
            empty = [x.get("name") for x in items if not (x.get("pageTitle") or "").strip() or not (x.get("metaDescription") or "").strip()]
            if empty:
                return (f"{len(empty)} kaydın kendi başlığı/açıklaması hâlâ boş (ör. {empty[0]}); değişkene geçilirse bu sayfalar "
                        "Google'da boş başlıkla görünür. Önce onları doldurun; atlandı")
        cur = unwrap(api.req("GET", PREF_RES))
        for f, v in r["changes"].items():
            if _norm_val(getp(cur, f)) != _norm_val(v["old"]):
                return f"'{f}' öneri hazırlandıktan sonra değişmiş; atlandı"
        for f, v in r["changes"].items():
            backup.write(json.dumps({"ts": dt.datetime.now().isoformat(), "op": "update", "resource": PREF_RES, "id": None,
                                     "field": f, "old": getp(cur, f), "new": v["new"], "url": r["name"]}, ensure_ascii=False) + "\n")
        backup.flush()
        body = json.loads(json.dumps(cur))
        for f, v in r["changes"].items():
            setp(body, f, v["new"])
        api.req("PUT", PREF_RES, json=body)        # SeoPref tek kayıt: tüm nesne gönderilir, yalnız seçilen alanlar değişmiş olur
        chk = unwrap(api.req("GET", PREF_RES))
        bad = [f for f, v in r["changes"].items() if _norm_val(getp(chk, f)) != _norm_val(v["new"])]
        return "ok" if not bad else f"yazıldı ama doğrulanamadı: {bad}"
    if r["op"] == "update":
        path = f"{r['resource']}/{r['rid']}"
        cur = unwrap(api.req("GET", path))
        for f, v in r["changes"].items():
            if f not in cur and v["old"] not in (None, ""):
                return f"alan '{f}' kayıtta yok"
            if _norm_val(cur.get(f)) != _norm_val(v["old"]):
                return f"'{f}' alanı öneri hazırlandıktan sonra değişmiş (başkası düzenlemiş olabilir); atlandı"
        for f, v in r["changes"].items():
            backup.write(json.dumps({"ts": dt.datetime.now().isoformat(), "op": "update", "resource": r["resource"], "id": r["rid"],
                                     "field": f, "old": cur.get(f), "new": v["new"], "url": r["name"]}, ensure_ascii=False) + "\n")
        backup.flush()
        change = {f: v["new"] for f, v in r["changes"].items()}
        api.req("PUT", path, json={**cur, **change} if cfg["ideasoft"].get("put_mode") == "full" else change)
        chk = unwrap(api.req("GET", path))
        bad = [f for f, v in change.items() if _norm_val(chk.get(f)) != _norm_val(v)]
        return "ok" if not bad else f"yazıldı ama doğrulanamadı: {bad}"
    body = json.loads(json.dumps(r["body"]))
    if r.get("tag_ref"):
        src = next((x for x in recs if x.get("ref") == r["tag_ref"] and x.get("created_id")), None)
        if not src:
            return "bağlı olduğu yeni etiket henüz oluşturulmadı (önce etiketi onaylayın)"
        body["tag"]["id"] = src["created_id"]
    res = unwrap(api.req("POST", r["resource"], json=body))
    nid = res.get("id") if isinstance(res, dict) else None
    backup.write(json.dumps({"ts": dt.datetime.now().isoformat(), "op": "create", "resource": r["resource"], "id": nid,
                             "url": r["name"]}, ensure_ascii=False) + "\n")
    backup.flush()
    if not nid:
        return f"oluşturuldu ama kimlik dönmedi: {str(res)[:120]}"
    r["created_id"] = nid
    return "ok"


def _show(v, n=500):
    t = ISEO.plain(v) if isinstance(v, str) and "<" in v else ("" if v is None else str(v))
    return (t[:n] + ("..." if len(t) > n else "")) or "(boş)"


def cmd_seoplus_review(cfg, live, limit=None, auto=False):
    recs = jload(SP_FILE, [])
    if not recs:
        sys.exit("Öneri yok. Önce 'python seo_agent.py seoplus' çalıştırın.")
    if auto and live and not limit:
        sys.exit("--auto --live için --limit gerekli (örn. --limit 10).")
    api = get_api(cfg) if live else None
    pend = sorted([r for r in recs if r["status"] == "pending"], key=lambda r: SP_ORDER[r["step"]])[: limit or None]
    if auto and live and ask(f"{len(pend)} değişiklik tek tek sorulmadan IdeaSoft'a YAZILACAK (yedek alınır). Devam için 'evet' yazın > ") != "evet":
        return
    print(f"\n{len(pend)} öneri | mod: {'CANLI (onayladıklarınız IdeaSoft' + chr(39) + 'a yazılır)' if live else 'DRY-RUN (hiçbir şey yazılmaz)'}")
    os.makedirs(P("backups"), exist_ok=True)
    bfile = P("backups", f"seoplus-{dt.datetime.now():%Y%m%d-%H%M%S}.jsonl")
    all_yes = auto
    with open(bfile, "w", encoding="utf-8") as backup:
        for i, r in enumerate(pend, 1):
            label = {"product": "ÜRÜN", "brand": "MARKA", "category": "KATEGORİ", "tag": "SEO+ ETİKET", "pref": "GENEL SEO AYARI"}[r["kind"]]
            print(f"\n[{i}/{len(pend)}] {label}: {r['name']}  ({r['step']}, kaynak: {r['source']})")
            print(f"  neden: {r['why']}")
            if r["op"] == "update":
                for f, v in r["changes"].items():
                    print(f"  {f}\n    eski: {_show(v['old'], 200)}\n    yeni: {_show(v['new'])}")
                    if r.get("kw") and isinstance(v["new"], str) and "<" in v["new"]:
                        print(f"    ölçüm: {ISEO.word_count(v['new'])} kelime, '{r['kw']}' {ISEO.kw_count(v['new'], r['kw'])} kez "
                              f"(%{ISEO.density(v['new'], r['kw']):.2f})")
            else:
                print(f"  oluşturulacak ({r['resource']}): {json.dumps(r['body'], ensure_ascii=False)[:300]}")
            if r["source"] == "şablon" and r["step"] == "content":
                print("  ! şablon metin (yerel AI kullanılamadı): yayınlamadan önce [d]üzenle ile kişiselleştirmeniz önerilir")
            if not all_yes:
                a = ask("  [e]vet / [h]ayır / [d]üzenle / [t]üm kalanlar / [q]çıkış > ")
                if a == "q":
                    break
                if a == "h":
                    r["status"] = "reddedildi"; jsave(SP_FILE, recs); continue
                if a == "t":
                    all_yes = True
                if a == "d" and r["op"] == "update" and len(r["changes"]) >= 1:
                    f = next(iter(r["changes"]))
                    txt = input(f"  yeni '{f}' değeri (HTML alanlarında düz metin yazabilirsiniz) > ").strip()
                    if txt:
                        isHtml = isinstance(r["changes"][f]["new"], str) and "<" in r["changes"][f]["new"]
                        r["changes"][f]["new"] = (r["changes"][f]["old"] or "") + f"<p>{txt}</p>" if isHtml else txt
                        r["source"] = "elle"
                elif a not in ("e", "t", "d"):
                    print("  geçildi"); continue
            if not live:
                print("  (dry-run) --live ile çalıştırırsanız bu değişiklik IdeaSoft'a yazılır.")
                continue
            try:
                res = sp_apply(cfg, api, r, backup, recs)
            except Exception as e:
                res = f"hata: {str(e)[:200]}"
            print("  ->", res)
            if res == "ok":
                r["status"] = "uygulandı"
            jsave(SP_FILE, recs)
    if live:
        print(f"\nYedek: {bfile}\nGeri almak için: python seo_agent.py rollback {bfile}")


# ---------------- Yerel model (Ollama) + IdeaSoft MCP ajanı ----------------
def ollama_ready(cfg):
    llm = cfg.get("llm", {})
    host = (os.environ.get("OLLAMA_HOST") or llm.get("host", "http://localhost:11434")).rstrip("/")
    model = llm.get("agent_model") or llm.get("model", "qwen2.5:7b")
    try:
        tags = [m["name"] for m in requests.get(host + "/api/tags", timeout=5).json().get("models", [])]
    except Exception:
        sys.exit("Ollama çalışmıyor. Ayrı bir terminalde 'ollama serve' çalıştırın, sonra tekrar deneyin.")
    if model not in tags and model + ":latest" not in tags:
        sys.exit(f"'{model}' modeli yok. Yükleyin: ollama pull {model}   (yüklü olanlar: {', '.join(tags)})")
    return model


def cmd_agent(cfg, arg=None, live=False, auto=False, limit=None, client=None):
    """Yerel model MCP araçlarını kendisi çağırarak IdeaSoft SEO alanlarını düzenler (yazmalar güvenlik kapısından geçer)."""
    if auto and live and not limit:
        sys.exit("--auto --live için --limit gerekli (örn. --limit 5).")
    model = ollama_ready(cfg)
    if client is None:
        if use_mcp(cfg):
            client = mcp_client(cfg)
            if not client.logged_in():
                sys.exit("IdeaSoft MCP'ye bağlı değilsiniz: python seo_agent.py mcp-login")
        elif api_ready(cfg):
            client = OA.ApiAsMcp(Ideasoft(cfg))
        else:
            sys.exit("IdeaSoft bağlantısı yok: config.json > ideasoft.backend = 'mcp' yapıp 'mcp-login' çalıştırın.")
    kb = open(KB_PATH, encoding="utf-8").read()
    docs = lambda q: ideasoft_docs.search_ideasoft_docs(P("data"), q, top_k=3, max_chars=2500)
    RS = RSM.Research(cfg, P("data"))
    print(RS.summary())
    ag = OA.SeoAgent(cfg, client, kb, docs, ask, P, jload, jsave, live=live, auto=auto,
                     max_writes=(limit * 6 if (auto and limit) else None), research=RS)
    ag.load_context()
    print(f"Model: {model} | bağlantı: {'IdeaSoft MCP' if use_mcp(cfg) else 'Admin API'} | mod: "
          f"{'CANLI (onayla yazar)' if live and not auto else 'CANLI OTOMATİK' if live else 'DRY-RUN (yazmaz)'}")
    scopes = {"urun": ["product"], "ürün": ["product"], "marka": ["brand"], "kategori": ["category"]}
    if arg and arg.lower() not in scopes:          # serbest talimat
        print(f"\nTalimat: {arg}\n")
        print("\nSONUÇ:", ag.converse(arg + "\n(Gerekirse seoPuani ve readApi ile kaydı bul; yazma öncesi oku.)", max_steps=16))
    else:
        kinds = scopes.get((arg or "").lower(), ["brand", "category", "product"])
        targets = OA.pick_targets(client, kinds, limit or 10, load_keywords(cfg), cfg.get("keywords", {}).get("min_volume", 10), RS)
        print(f"{len(targets)} kayıt işlenecek (en düşük IdeaSoft SEO puanından başlayarak).")
        for i, (pct, kind, rec, kw, why, missing) in enumerate(targets, 1):
            if ag.stop:
                break
            print(f"\n=== [{i}/{len(targets)}] {kind} #{rec['id']} {rec.get('name')}  (puan %{pct * 100:.0f})")
            res_name = {"product": "products", "brand": "brands", "category": "categories"}[kind]
            out = ag.converse(OA.build_task(kind, rec, kw, why, missing, ag.related_products(res_name, rec),
                                            gsc=RS.prompt_block(rec), docs=RS.docs(kind)), max_steps=14,
                              target=(kind, rec["id"]))
            print("  özet:", out)
            try:
                print("  " + ag.score_text(kind, rec["id"]).replace("\n", "\n  "))
            except Exception:
                pass
    if ag.backup:
        ag.backup.close()
        print(f"\nYedek: {ag.bfile}\nGeri almak için: python seo_agent.py rollback {ag.bfile}")
    print(f"Kayıt: data/{OA.AGENT_FILE}")


def cmd_agent_demo(cfg, arg=None, limit=None):
    """Yerel SİMÜLASYON mağazasında ajanı gerçek yerel modelle çalıştırır (gerçek IdeaSoft'a dokunmaz)."""
    import copy, demo_store
    cfg = copy.deepcopy(cfg)
    site, api = demo_store.start()
    os.environ.setdefault("IDEASOFT_ACCESS_TOKEN", "DEMO")
    cfg["ideasoft"]["base_url"], cfg["ideasoft"]["backend"] = api, "api"
    print(f"SİMÜLASYON mağazası: {site}/admin (yazılan alanlar yeşil görünür)")
    cmd_agent(cfg, arg, live=True, auto=False, limit=limit or 3, client=OA.ApiAsMcp(Ideasoft(cfg)))


# ---------------- Google Search Console ----------------
def gsc_client(cfg):
    return GSCM.GSC(cfg, P("data", ".gsc-token.json"), P("data", "gsc.json"))


def cmd_gsc_login(cfg):
    g = gsc_client(cfg)
    g.login()
    print("Search Console bağlandı (yalnız okuma). Erişilebilen mülkler:")
    for s in g.sites():
        print("  ", s, "<- config" if s == g.site else "")
    if g.site and g.site not in g.sites():
        print(f"UYARI: config.json > gsc.site_url '{g.site}' bu hesapta yok; yukarıdakilerden birini yazın.")


def cmd_gsc_sync(cfg):
    g = gsc_client(cfg)
    if not g.configured():
        sys.exit("Search Console hazır değil: " + g.why_not())
    print(f"Search Console verisi çekiliyor: {g.site}, son {g.days} gün...")
    d = g.sync()
    R = RSM.Research(cfg, P("data"))
    print(f"{len(d['rows'])} sayfa-sorgu satırı kaydedildi -> data/gsc.json")
    print("Sitenin en çok gösterim alan sorguları:")
    for q in R.g.site_queries(10):
        print(f"  {q['impressions']:>7} gösterim  {q['clicks']:>5} tık  {q['query']}")


def cmd_oto(cfg, live=False, auto=False, limit=None, use_agent=False):
    """Tek komut: bağlantı -> Search Console -> belgeler -> mağaza okuma -> öneriler -> onay/yazma."""
    print("== 1/5 IdeaSoft bağlantısı")
    if not api_ready(cfg):
        sys.exit("IdeaSoft bağlı değil. config.json > ideasoft.backend='mcp' yapıp: python seo_agent.py mcp-login")
    print("  ", "MCP (mcp.myideasoft.com)" if use_mcp(cfg) else "Admin API")
    print("== 2/5 Google Search Console")
    g = gsc_client(cfg)
    R = RSM.Research(cfg, P("data"))
    if g.configured() and (not R.g or R.g.age_days() > int((cfg.get("gsc") or {}).get("refresh_days", 7))):
        try:
            cmd_gsc_sync(cfg)
        except Exception as e:
            print("  Search Console verisi çekilemedi, eldeki veriyle devam:", str(e)[:200])
    elif not g.configured():
        print("   atlandı:", g.why_not(), "(ajan arama hacmi CSV'si ve IdeaSoft kurallarıyla devam eder)")
    print("  ", RSM.Research(cfg, P("data")).summary())
    print("== 3/5 IdeaSoft yardım/API/MCP belgeleri")
    idx = P("data", "ideasoft-docs", "index.json")
    if not os.path.exists(idx):
        cmd_ideasoft_docs(cfg)
    else:
        n = len(json.load(open(idx, encoding="utf-8")))
        print(f"   {n} belge parçası hazır (yenilemek için: python seo_agent.py ideasoft-docs)")
    if use_agent:
        print("== 4-5/5 Yerel model ajanı (Ollama + MCP araçları)")
        return cmd_agent(cfg, None, live, auto, limit)
    print("== 4/5 Öneriler: hedef kelime, içerik, SEO+ etiketleri, genel SEO ayarları, ürün/kategori başlık-açıklama")
    cmd_seoplus(cfg, limit)
    if (cfg.get("oto") or {}).get("titles", True):
        try:
            cmd_scan(cfg)
            cmd_keywords(cfg)
            cmd_propose(cfg, limit)
        except SystemExit as e:
            print("   başlık/açıklama adımı atlandı:", e)
    print("== 5/5 İnceleme ve uygulama" + ("" if live else " (DRY-RUN: hiçbir şey yazılmaz, yazmak için --live)"))
    cmd_seoplus_review(cfg, live, limit, auto)
    if jload("proposals.json"):
        cmd_review(cfg, live, limit, auto)


# ---------------- IdeaSoft Admin MCP Server ----------------
def cmd_mcp_login(cfg):
    c = mcp_client(cfg)
    c.login()
    print("IdeaSoft MCP bağlantısı kuruldu; token data/.ideasoft-mcp-token.json içinde (yalnız sizin okuyabileceğiniz izinle).")
    if not use_mcp(cfg):
        print("Not: ajanın MCP'yi kullanması için config.json > ideasoft.backend = \"mcp\" yapın.")
    cmd_mcp_test(cfg)


def cmd_mcp_test(cfg):
    c = mcp_client(cfg)
    names = [t.get("name") for t in c.tools()]
    print("MCP araçları:", ", ".join(names))
    missing = {"readApi", "writeApi", "getEndpointSchema"} - set(names)
    if missing:
        print("  ! beklenen araçlar yok:", missing)
    try:
        print("Mağaza saati:", c.call("getCurrentDateTime"))
    except Exception as e:
        print("  getCurrentDateTime:", e)
    for kind, res in RES.items():
        its = items_of(c.req("GET", res, params={"limit": 1}))
        print(f"  {kind}: okuma {'OK' if its else 'kayıt yok'}")


def _schema_props(sch):
    """getEndpointSchema çıktısından istek gövdesindeki alan adlarını çıkarır (biçim değişirse metin taraması yapar)."""
    found = set()
    def walk(x):
        if isinstance(x, dict):
            pr = x.get("properties")
            if isinstance(pr, dict):
                found.update(pr.keys())
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(sch)
    if not found:
        found = set(re.findall(r"\b[a-z][A-Za-z0-9]{2,}\b", json.dumps(sch, ensure_ascii=False)))
    return found


def cmd_mcp_schema(cfg):
    """MCP getEndpointSchema ile ürün/kategori PUT gövdesini okuyup field_map'i doğrular."""
    c = mcp_client(cfg)
    out = {}
    for kind, res in RES.items():
        op = f"PUT {res}/{{id}}"
        try:
            sch = c.schema(op)
        except Exception as e:
            print(f"[{kind}] {op} şeması okunamadı: {e}"); continue
        props = _schema_props(sch)
        seo = sorted(k for k in props if re.search(r"meta|seo|title|slug|canonical|keyword", k, re.I))
        out[kind] = {"operation": op, "seo_fields": seo, "schema": sch}
        print(f"\n[{kind}] {op} -> SEO alanları: {', '.join(seo) or '(bulunamadı)'}")
        for key, field in cfg["ideasoft"]["field_map"][kind].items():
            print(f"  field_map.{key} = {field}: {'OK, şemada var' if field in props else '!! şemada YOK, config.json düzeltin'}")
    jsave("ideasoft-mcp-schema.json", out)
    print("\nŞema kaydedildi: data/ideasoft-mcp-schema.json")


def cmd_mcp_search(cfg, query):
    print(json.dumps(mcp_client(cfg).search(query or ""), ensure_ascii=False, indent=2)[:4000])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("cmd", choices=["scan", "propose", "review", "run", "discover", "rollback", "learn", "llm-test", "content", "dashboard", "demo", "keywords", "rules-update", "ideasoft-docs",
                                    "mcp-login", "mcp-logout", "mcp-test", "mcp-schema", "mcp-search",
                                    "seoplus", "seoplus-review", "agent", "agent-demo", "gsc-login", "gsc-sync", "oto"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--live", action="store_true", help="onaylanan değişiklikleri gerçekten IdeaSoft'a yaz")
    ap.add_argument("--auto", action="store_true", help="onay sormadan tüm önerileri otomatik uygula")
    ap.add_argument("--limit", type=int, help="bu turda en fazla N öneri göster")
    ap.add_argument("--ajan", action="store_true", help="oto: önerileri kural akışı yerine yerel model ajanı üretsin")
    a = ap.parse_args()
    cfg = load_cfg()
    if a.cmd == "scan": cmd_scan(cfg)
    elif a.cmd == "propose": cmd_propose(cfg, a.limit)
    elif a.cmd == "review": cmd_review(cfg, a.live, a.limit, a.auto)
    elif a.cmd == "run": cmd_scan(cfg); cmd_keywords(cfg); cmd_propose(cfg, a.limit); cmd_review(cfg, a.live, a.limit, a.auto)
    elif a.cmd == "discover": cmd_discover(cfg)
    elif a.cmd == "rollback": cmd_rollback(cfg, a.arg)
    elif a.cmd == "llm-test": cmd_llm_test(cfg)
    elif a.cmd == "content": cmd_content(cfg)
    elif a.cmd == "demo": cmd_demo(cfg, a.limit)
    elif a.cmd == "keywords": cmd_keywords(cfg)
    elif a.cmd == "rules-update": cmd_rules_update(cfg)
    elif a.cmd == "dashboard": cmd_dashboard(cfg)
    elif a.cmd == "learn": cmd_learn(a.arg or sys.exit("kural metni verin"))
    elif a.cmd == "ideasoft-docs": cmd_ideasoft_docs(cfg, a.arg)
    elif a.cmd == "mcp-login": cmd_mcp_login(cfg)
    elif a.cmd == "mcp-logout": mcp_client(cfg).logout(); print("MCP token silindi.")
    elif a.cmd == "mcp-test": cmd_mcp_test(cfg)
    elif a.cmd == "mcp-schema": cmd_mcp_schema(cfg)
    elif a.cmd == "mcp-search": cmd_mcp_search(cfg, a.arg)
    elif a.cmd == "seoplus": cmd_seoplus(cfg, a.limit)
    elif a.cmd == "seoplus-review": cmd_seoplus_review(cfg, a.live, a.limit, a.auto)
    elif a.cmd == "agent": cmd_agent(cfg, a.arg, a.live, a.auto, a.limit)
    elif a.cmd == "agent-demo": cmd_agent_demo(cfg, a.arg, a.limit)
    elif a.cmd == "gsc-login": cmd_gsc_login(cfg)
    elif a.cmd == "gsc-sync": cmd_gsc_sync(cfg)
    elif a.cmd == "oto": cmd_oto(cfg, a.live, a.auto, a.limit, a.ajan)


if __name__ == "__main__":
    main()