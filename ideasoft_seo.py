# -*- coding: utf-8 -*-
"""IdeaSoft panelindeki "SEO Sonuçları" kriterlerini yerelde hesaplar ve bunları geçmek için öneri üretir.

Kriterler IdeaSoft yardım belgelerinden alınmıştır (data/ideasoft-docs, kaynak 'seo-yardim'):
- Ürün / Detay (7): hedef kelime tanımlı, ürün adı dolu, hedef kelime adda geçiyor, açıklama dolu,
  hedef kelime açıklamada geçiyor, açıklama >= 50 kelime, hedef kelime oranı %2-3 (≈ her 50 kelimede bir).
- Ürün / SEO (6): sayfa başlığı dolu, 20-60 karakter, hedef kelime başlıkta; meta açıklama dolu, 50-155 karakter,
  hedef kelime meta açıklamada.
- Marka ve kategori: Ad (3) + Üst içerik (4) + Alt içerik (4) + SEO (6). Kategoride alt içerik "mutlaka
  doldurulmalı", üst içerik boş bırakılabilir (ürünleri aşağı iter).
IdeaSoft'un kendi uyarısı: "Metni kriter için değil, okuyucu için yazın." Bu modül mevcut metni asla silmez;
yalnız boş/kısa alanları doldurur ya da sonuna ekler, hedef kelimeyi zorla tekrar etmez.

API alanları (ideasoft.dev Admin API 3.2.0 şeması):
  products: name, targetKeyword, pageTitle, metaDescription, detail{id, details}, brand, categories, tags
  product_details/{id}: details (ürün açıklaması, HTML)
  brands / categories: name, targetKeyword, pageTitle, metaDescription, showcaseContent (üst),
                       showcaseFooterContent (alt), displayShowcaseFooterContent (0 gizli, 1 masaüstü, 2 hepsi)
  tags (SEO+ etiketleri): name, slug, pageTitle, metaDescription;  product_to_tags: {product:{id}, tag:{id}}
  Bir ürüne en fazla 10 SEO+ etiketi eklenebilir.
"""
import html as _html
import json
import math
import re

TITLE_MIN, TITLE_MAX = 20, 60
META_MIN, META_MAX = 50, 155
MIN_WORDS = 50
DENS_MIN, DENS_MAX = 2.0, 3.0
MAX_TAGS_PER_PRODUCT = 10
WCH = "a-z0-9çğıöşüâîû"
UNIT_RE = re.compile(r"^\d+([.,]\d+)?(w|kw|kwh|wh|v|a|ah|mah|mm|cm|m|kg|gr|amper|volt|watt|lt|hz|va|kva|db)?$", re.I)
ACRONYMS = {a.upper(): a for a in ("MPPT", "PWM", "AGM", "LiFePO4", "DC", "AC", "UPS", "LED", "BMS", "MC4", "PV",
                                   "WiFi", "TOPCon", "IP65", "IP54", "IP66", "N-Type", "GEL")}
TR_MAP = str.maketrans("çğıöşüâîûÇĞİÖŞÜ", "cgiosuaiuCGIOSU")


# ---------------------------------------------------------------- metin ölçümleri
def tl(s):
    return re.sub(r"\s+", " ", (s or "")).replace("İ", "i").replace("I", "ı").lower().strip()


def plain(h):
    """HTML -> düz metin (IdeaSoft kelime sayımına yakın)."""
    t = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", h or "", flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>|</(p|div|li|h\d|tr)>", " ", t, flags=re.I)
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", _html.unescape(t)).strip()


def word_count(h):
    return len(re.findall(r"\S+", plain(h)))


def kw_count(text, kw):
    """Hedef kelimenin metinde kaç kez geçtiği (Türkçe büyük/küçük harf duyarsız, kelime sınırlı)."""
    k = fold(kw)
    if not k:
        return 0
    pat = r"(?<![" + WCH + r"])" + re.escape(k).replace(r"\ ", r"\s+").replace(" ", r"\s+") + r"(?![" + WCH + r"])"
    return len(re.findall(pat, fold(plain(text))))


def fold(s):
    """Karşılaştırma için: Türkçe küçük harf + i/ı farkı yok sayılır ('VICTRON' büyük yazımında I = i olabilir)."""
    return tl(s).replace("i̇", "i").replace("ı", "i")


def density(text, kw):
    n = word_count(text)
    return (kw_count(text, kw) / n * 100) if n else 0.0


def occ_range(words):
    """N kelimelik metinde %2-3 orana denk gelen geçiş sayısı aralığı."""
    lo = math.ceil(words * DENS_MIN / 100 - 1e-9)
    hi = math.floor(words * DENS_MAX / 100 + 1e-9)
    return max(1, lo), max(1, hi)


def slugify(s):
    s = tl(s).translate(TR_MAP)
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:120]


# ---------------------------------------------------------------- IdeaSoft kriterleri
def _name_checks(kw, name, label):
    return [("Hedef kelime tanımlanmış", bool(kw), ""),
            (f"{label} adı boş değil", bool((name or "").strip()), ""),
            (f"Hedef kelime {label.lower()} adında geçiyor", bool(kw) and kw_count(name, kw) > 0, "")]


def content_checks(text, kw, label="Açıklama"):
    n, c = word_count(text), (kw_count(text, kw) if kw else 0)
    d = (c / n * 100) if n else 0.0
    return [(f"{label} boş değil", n > 0, ""),
            (f"Hedef kelime {label.lower()} içinde geçiyor", c > 0, ""),
            (f"{label} en az {MIN_WORDS} kelime", n >= MIN_WORDS, f"{n} kelime"),
            (f"Hedef kelime oranı %{DENS_MIN:g}-{DENS_MAX:g}", n > 0 and DENS_MIN <= round(d, 2) <= DENS_MAX,
             f"oran %{d:.2f} ({c} geçiş / {n} kelime)")]


def seo_checks(title, meta, kw):
    t, m = (title or "").strip(), (meta or "").strip()
    return [("Sayfa başlığı boş değil", bool(t), ""),
            (f"Sayfa başlığı {TITLE_MIN}-{TITLE_MAX} karakter", TITLE_MIN <= len(t) <= TITLE_MAX, f"{len(t)} karakter"),
            ("Hedef kelime sayfa başlığında geçiyor", bool(kw) and kw_count(t, kw) > 0, ""),
            ("Meta açıklama boş değil", bool(m), ""),
            (f"Meta açıklama {META_MIN}-{META_MAX} karakter", META_MIN <= len(m) <= META_MAX, f"{len(m)} karakter"),
            ("Hedef kelime meta açıklamada geçiyor", bool(kw) and kw_count(m, kw) > 0, "")]


def detail_html(rec):
    d = rec.get("detail")
    if isinstance(d, dict):
        return d.get("details") or ""
    return rec.get("_details") or ""


def score(kind, rec, kw=None):
    """{bölüm: [(kriter, geçti_mi, bilgi)]}. kw verilirse kayıttaki targetKeyword yerine o kullanılır."""
    kw = (rec.get("targetKeyword") or "").strip() if kw is None else kw
    name = rec.get("name") or rec.get("fullName") or ""
    if kind == "product":
        return {"Detay": _name_checks(kw, name, "Ürün") + content_checks(detail_html(rec), kw, "Ürün açıklaması"),
                "SEO": seo_checks(rec.get("pageTitle"), rec.get("metaDescription"), kw)}
    label = "Marka" if kind == "brand" else "Kategori"
    return {"Ad": _name_checks(kw, name, label),
            "Üst içerik": content_checks(rec.get("showcaseContent") or "", kw, "Üst içerik"),
            "Alt içerik": content_checks(rec.get("showcaseFooterContent") or "", kw, "Alt içerik"),
            "SEO": seo_checks(rec.get("pageTitle"), rec.get("metaDescription"), kw)}


def score_total(sc, skip=()):
    items = [c for sec, cs in sc.items() if sec not in skip for c in cs]
    return sum(1 for c in items if c[1]), len(items)


# ---------------------------------------------------------------- hedef kelime
def _is_spec(tok):
    return bool(UNIT_RE.match(tok.replace("/", ""))) or bool(re.fullmatch(r"[\d.,/+x×-]+", tok))


def _is_model(tok):
    t = tok.strip(".,")
    return bool(re.search(r"\d", t)) and not _is_spec(t) and len(t) >= 3


def pick_target_keyword(name, current="", kw_rows=None, min_volume=10):
    """(hedef_kelime, neden). Kural: hedef kelime ürün/marka/kategori ADININ İÇİNDE geçmeli (IdeaSoft kriteri)."""
    name = re.sub(r"\s+", " ", (name or "")).strip()
    toks = name.split()
    cur = (current or "").strip()
    # 1) gerçek arama hacmi olan ve adda aynen geçen kelime
    best = None
    for r in kw_rows or []:
        if r.get("volume", 0) >= min_volume and kw_count(name, r["keyword"]) > 0 and len(r["keyword"].split()) >= 2:
            if not best or r["volume"] > best["volume"]:
                best = r
    if best:
        return best["keyword"], f"anahtar kelime verisinde aylık {best['volume']} arama, adda geçiyor"
    # 2) mevcut hedef kelime geçerli ve kısa ise dokunma
    if cur and kw_count(name, cur) > 0 and len(cur.split()) <= 5:
        return cur, "mevcut hedef kelime uygun"
    # 3) kısa adlar: adın kendisi (IdeaSoft varsayılanı)
    if len(toks) <= 5:
        return name, "ad kısa, hedef kelime ad ile aynı"
    # 4) marka + model/ilk teknik değer (ör. 'HEGEL TC6248', 'VICTRON SMARTSOLAR MPPT 100/30'):
    #    ürüne özgüdür; tam ad açıklamada doğal oranda geçemez, genel tip ifadesi ise kategoriyle çakışır
    for i, t in enumerate(toks[:4]):
        if re.search(r"\d", t):
            if i >= 1:
                return " ".join(toks[: i + 1]), "uzun addan marka+model seçildi (tam ad açıklamada doğal oranda geçemez)"
            break
    # 5) rakamsız en uzun ardışık ifade (en çok 4 sözcük; eşitlikte sondaki = ürün tipi)
    run, best_run = [], []
    for t in toks:
        run = run + [t] if not re.search(r"\d", t) else []
        if len(run) >= len(best_run) and len(run) <= 4:
            best_run = list(run)
    if len(best_run) >= 2:
        return " ".join(best_run), "uzun addan ürün tipi ifadesi seçildi"
    return " ".join(toks[:4]), "uzun adın ilk 4 sözcüğü seçildi"


# ---------------------------------------------------------------- içerik üretimi
BANNED = ["en ucuz", "bir numara", "%100", "garanti eder", "kalıcı olarak sıfırla", "kesin çözüm", "lider", "en iyi"]


def content_issues(h, kw, facts, min_words=60):
    why = []
    n, c = word_count(h), kw_count(h, kw)
    lo, hi = occ_range(n)
    if n < min_words:
        why.append(f"metin {n} kelime, en az {min_words} olmalı")
    if lo > hi:
        why.append(f"{n} kelimede %2-3 oran tam sayıyla tutturulamıyor; metni 80-130 kelimeye uzat")
    elif not lo <= c <= hi:
        why.append(f"'{kw}' {c} kez geçiyor; {n} kelimelik metinde {lo}-{hi} kez geçmeli (her ~50 kelimede bir)")
    low = tl(plain(h))
    for b in BANNED:
        if b in low:
            why.append(f"yasak/abartılı ifade: '{b}'")
    allowed = set(re.findall(r"\d+", json.dumps(facts, ensure_ascii=False)))
    extra = sorted({x for x in re.findall(r"\d+", plain(h)) if x not in allowed})
    if extra:
        why.append(f"bilgilerde olmayan rakam: {extra}")
    if re.search(r"<(script|iframe|style|img)", h or "", re.I):
        why.append("yalnız <h2>, <p>, <ul>, <li>, <strong> kullan")
    return why


def tr_title(s):
    """'güneş paneli' -> 'Güneş Paneli' (Türkçe i/ı doğru; MPPT gibi büyük harfli ve rakamlı sözcüklere dokunmaz)."""
    out = []
    for w in (s or "").split():
        up = w.replace("i", "İ").replace("ı", "I").upper()
        if up in ACRONYMS or w.upper() in ACRONYMS:
            out.append(ACRONYMS.get(up) or ACRONYMS[w.upper()])
        elif re.fullmatch(r"\d+([.,]\d+)?[a-zA-Z]{1,3}", w):
            out.append(re.sub(r"(?i)kwh$", "kWh", re.sub(r"(?i)kw$", "kW", w.upper())))
        elif w.lower() in ("ve", "ile", "için") or re.search(r"\d", w) or (w.isupper() and len(w) > 1):
            out.append(w)
        else:
            f = {"i": "İ", "ı": "I"}.get(w[0], w[0].upper())
            out.append(f + w[1:])
    return " ".join(out)


def tune_density(h, kw, existing=""):
    """AI metninde oran bir-iki geçiş kaçıyorsa yalnız <h2> başlığını değiştirerek düzeltir (gövdeye dokunmaz)."""
    m = re.search(r"<h2[^>]*>(.*?)</h2>", h, re.S | re.I)
    if not m:
        return h
    full = lambda x: (existing or "") + x
    c, n = kw_count(full(h), kw), word_count(full(h))
    lo, hi = occ_range(n)
    if c > hi and kw_count(m.group(1), kw) > 0:
        h2 = h.replace(m.group(0), "<h2>Ürün Hakkında</h2>" if not existing else "<h2>Detaylı Bilgi</h2>", 1)
        return h2 if kw_count(full(h2), kw) >= occ_range(word_count(full(h2)))[0] else h
    if c < lo and kw_count(m.group(1), kw) == 0:
        return h.replace(m.group(0), f"<h2>{_html.escape(kw)}</h2>", 1)
    return h


def _join_tr(items):
    items = [i for i in items if i]
    return items[0] if len(items) == 1 else (", ".join(items[:-1]) + " ve " + items[-1]) if items else ""


def template_content(kind, kw, facts, store):
    """Yerel AI yoksa/başarısızsa: yalnız doğrulanmış bilgilerden, oranı tutturan sade metin."""
    name = facts.get("ad") or kw
    cats, brands, samples = facts.get("kategoriler", []), facts.get("markalar", []), facts.get("ornek_urunler", [])
    n = facts.get("urun_sayisi")
    s = []
    if kind == "brand":
        s.append(f"{kw} ürünleri {store} mağazasında" + (f" {_join_tr(cats[:3])} kategorilerinde listelenir." if cats else " listelenir."))
        if n:
            s.append(f"Mağazamızda bu markaya ait {n} ürün bulunuyor.")
    elif kind == "category":
        s.append(f"{kw} kategorisinde" + (f" {_join_tr(brands[:4])} markalarına ait" if brands else "") + " ürünler yer alıyor.")
        if n:
            s.append(f"Bu sayfada toplam {n} ürünü karşılaştırabilirsiniz.")
    else:
        s.append(f"{kw}, {store} mağazasında satışa sunulan bir üründür.")
        if facts.get("marka"):
            s.append(f"Ürün {facts['marka']} markası tarafından üretilmektedir.")
        for k, v in list((facts.get("ozellikler") or {}).items())[:6]:
            s.append(f"{k} değeri {v} olarak belirtilmiştir.")
        if facts.get("garanti_ay"):
            s.append(f"Ürün {facts['garanti_ay']} ay garantilidir.")
    if samples:
        s.append(f"Örnek olarak {_join_tr(samples[:3])} modellerini inceleyebilirsiniz.")
    filler = [
        "Ürün sayfalarında teknik özellikleri, stok kodunu ve güncel fiyat bilgisini bulabilirsiniz.",
        "Sisteminize uygun ürünü seçerken güç, kapasite ve gerilim değerlerinin diğer bileşenlerle uyumunu birlikte değerlendirmenizi öneririz.",
        "Kararsız kaldığınız konularda ekibimizden ürün seçimi ve kurulum öncesi bilgi desteği alabilirsiniz.",
        "Siparişlerinizi web sitemiz üzerinden güvenle oluşturabilir, kargo sürecini hesabınızdan takip edebilirsiniz.",
        "Ürün açıklamalarını ve teknik tabloları okuyarak ihtiyacınıza en uygun seçimi yapabilirsiniz.",
    ]
    kw_sent = [f"{kw} hakkında merak ettiklerinizi bize iletebilirsiniz.",
               f"{kw} seçeneklerini sayfamızdan karşılaştırabilirsiniz.",
               f"{kw} ile ilgili güncel stok durumunu ürün sayfasında görebilirsiniz."]
    body = list(s)
    fi = 0
    while word_count(" ".join(body)) < 95 and fi < len(filler):
        body.append(filler[fi]); fi += 1
    head = f"<h2>{_html.escape(kw)}</h2>"

    def render(b):
        half = max(1, len(b) // 2)
        return head + "".join(f"<p>{_html.escape(' '.join(x))}</p>" for x in (b[:half], b[half:]) if x)
    h, ki = render(body), 0
    for _ in range(12):
        n_w, c = word_count(h), kw_count(h, kw)
        lo, hi = occ_range(n_w)
        if c < lo and ki < len(kw_sent):
            body.insert(len(body) // 2 + ki, kw_sent[ki]); ki += 1
        elif c > hi and fi < len(filler):
            body.append(filler[fi]); fi += 1
        elif c > hi and samples:
            body = [x for x in body if not x.startswith("Örnek olarak")]; samples = []
        else:
            break
        h = render(body)
    return h


def ai_content(cfg, llm_text, kb, kind, kw, facts, existing="", store="Kamusolar", queries=None):
    """(html, kaynak, not). Önce yerel AI, kurallara uymazsa 3 kez geri bildirimle yeniden yazdırır, sonra şablon."""
    target_words = 110
    lo, hi = occ_range(target_words)
    what = {"brand": "marka sayfasının alt içerik metni", "category": "kategori sayfasının alt içerik metni",
            "product": "ürün açıklamasının devamı"}[kind]
    rules = [
        f"Türkçe, {what}; okuyucu için yaz, kriter için değil (IdeaSoft yardım belgesi).",
        f"{target_words - 10}-{target_words + 30} kelime; <h2> başlıkla başla, ardından 2-3 <p> paragraf.",
        f"Hedef kelime '{kw}' metinde AYNEN {lo}-{hi} kez geçsin (yaklaşık her 50 kelimede bir), fazlası anahtar kelime doldurmadır.",
        "Yalnızca dogrulanmis_bilgiler içindeki bilgileri kullan; kuruluş yılı, ülke, sertifika, yüzde, puan UYDURMA.",
        "dogrulanmis_bilgiler dışında hiçbir rakam yazma.",
        "Abartılı iddia yok ('en iyi', 'lider', 'en ucuz', '%100').",
        "Kelime listesi gibi yazma, düzgün cümleler kur. TAMAMI BÜYÜK HARF yazma.",
    ]
    if existing:
        rules.append("mevcut_metin silinmeyecek; senin metnin onun SONUNA eklenecek, tekrar etme.")
    if queries:
        rules.append("google_arama_sorgulari: insanların bu sayfayı Google'da bulduğu GERÇEK aramalar (Search Console). "
                     "Sayfayla gerçekten ilgili olanların ifadesini cümlelerde doğal biçimde kullan; içlerindeki rakam ve "
                     "özellikler bilgi DEĞİLDİR, dogrulanmis_bilgiler'de yoksa yazma.")
    base = json.dumps({"tur": kind, "hedef_kelime": kw, "magaza": store, "dogrulanmis_bilgiler": facts,
                       "google_arama_sorgulari": [q["sorgu"] for q in (queries or [])][:8],
                       "mevcut_metin": plain(existing)[:1500], "kurallar": rules,
                       "istek": 'Yalnızca JSON döndür: {"html": "<h2>...</h2><p>...</p>"}'}, ensure_ascii=False)
    feedback, note = "", ""
    for n in range(1, 4):
        raw = llm_text(cfg, kb, base + feedback, max_tokens=900, json_mode=True)
        if not raw:
            note = "yerel AI yanıt vermedi"
            break
        try:
            h = str(json.loads(re.search(r"\{.*\}", raw, re.S).group(0)).get("html") or "")
        except Exception:
            note, feedback = "geçersiz JSON", "\n\nGERİ BİLDİRİM: Yalnızca geçerli JSON döndür."
            continue
        h = tune_density(re.sub(r"\s+", " ", h).strip(), kw, existing)
        full = (existing or "") + h
        why = content_issues(h, kw, facts)
        if existing:  # IdeaSoft oranı alanın TAMAMI üzerinden ölçer
            c, w = kw_count(full, kw), word_count(full)
            flo, fhi = occ_range(w)
            why = [x for x in why if "kez geçiyor" not in x]
            if not flo <= c <= fhi:
                why.append(f"mevcut metinle birlikte '{kw}' {c} kez geçiyor, toplam {w} kelimede {flo}-{fhi} olmalı "
                           f"(mevcut metinde zaten {kw_count(existing, kw)} kez var)")
        if not why:
            return h, "ai", ""
        note = "; ".join(why)
        feedback = f"\n\nGERİ BİLDİRİM: Önceki yanıt reddedildi: {note}. Önceki yanıt: {h[:800]}. Düzeltilmiş JSON döndür."
    return template_content(kind, kw, facts, store), "şablon", note


def meta_template(kind, kw, n, store):
    """Marka/etiket için başlık ve meta açıklama şablonu (20-60 / 50-155, hedef kelime ikisinde de)."""
    kw = tr_title(kw) if kw == kw.lower() else kw
    if kind == "brand":
        titles = [f"{kw} Ürünleri ve Fiyatları | {store}", f"{kw} Ürünleri | {store}", f"{kw} | {store}"]
        metas = [f"{kw} ürünleri {store} mağazasında. " + (f"{n} ürünü " if n else "Ürünleri ") +
                 "teknik özellikleri ve güncel fiyatlarıyla inceleyin, karşılaştırın.", f"{kw} ürünlerini {store} mağazasında inceleyin ve karşılaştırın."]
    else:  # tag / category
        titles = [f"{kw} Fiyatları ve Modelleri | {store}", f"{kw} Modelleri | {store}", f"{kw} | {store}"]
        metas = [f"{kw} modelleri {store} mağazasında. " + (f"{n} ürünü " if n else "Ürünleri ") +
                 "teknik özellikleriyle karşılaştırın, size uygun olanı seçin.", f"{kw} modellerini {store} mağazasında karşılaştırın."]
    t = next((x for x in titles if TITLE_MIN <= len(x) <= TITLE_MAX), titles[-1][:TITLE_MAX])
    m = next((x for x in metas if META_MIN <= len(x) <= META_MAX), metas[0][:META_MAX])
    return t, m


# ---------------------------------------------------------------- SEO+ etiketleri
def tag_matches(tag_name, product_text, coverage):
    cov, hit = coverage(fold(tag_name), fold(product_text))
    return cov >= 1.0 and any(not h.isdigit() for h in hit)


def mine_tag_phrases(products, kw_rows, coverage, existing_norm, min_products=3, max_new=25, min_volume=10):
    """Yeni SEO+ etiketi adayları. Öncelik: gerçek arama hacmi olan kelimeler; yoksa en az `min_products`
    ürünün adında ortak geçen 2-3 sözcüklük ifadeler (tek ürünlük etiket sayfası ince içeriktir, önerilmez)."""
    texts = {p["id"]: p["_text"] for p in products}
    out = []
    for r in sorted(kw_rows or [], key=lambda r: -r.get("volume", 0)):
        if r.get("volume", 0) < min_volume or tl(r["keyword"]) in existing_norm:
            continue
        ids = [i for i, t in texts.items() if tag_matches(r["keyword"], t, coverage)]
        if len(ids) >= 2:
            out.append({"name": r["keyword"], "products": ids, "why": f"aylık {r['volume']} arama, {len(ids)} üründe geçiyor"})
    if not kw_rows:
        grams = {}
        for p in products:
            toks = [t for t in re.findall(r"[a-zçğıöşü0-9]+", tl(p.get("name") or p.get("fullName") or ""))]
            seen = set()
            for n in (2, 3):
                for i in range(len(toks) - n + 1):
                    g = toks[i:i + n]
                    if all(re.search(r"\d", x) for x in g) or len([x for x in g if not re.search(r"\d", x)]) < 1:
                        continue
                    if any(len(x) < 2 or x in ("ve", "ile", "için", "icin", "tek", "çift") for x in g):
                        continue
                    k = " ".join(g)
                    if k not in seen:
                        seen.add(k); grams.setdefault(k, set()).add(p["id"])
        cands = [(k, ids) for k, ids in grams.items() if len(ids) >= min_products and k not in existing_norm]
        # aynı ürün kümesini daha uzun bir ifade zaten kapsıyorsa kısa olanı atla
        cands = [(k, ids) for k, ids in cands
                 if not any(k != k2 and k in k2 and ids == ids2 for k2, ids2 in cands)]
        cands.sort(key=lambda x: (-len(x[1]), -len(x[0])))
        for k, ids in cands:
            out.append({"name": k, "products": sorted(ids), "why": f"{len(ids)} ürünün adında ortak geçiyor"})
    return out[:max_new]


# ---------------------------------------------------------------- genel SEO ayarları (seo_pref)
# Ayarlar > Genel Ayarlar > SEO Ayarları. Ürün/marka/kategori sayfa türleri DEĞİŞKENLE çalışır (IdeaSoft yardım):
#   {urun_baslik}/{urun_aciklama} = "her ürünün kendi SEO alanından al". Alan boşsa Google başlığı BOŞ kalır;
#   bu yüzden şablon ancak kayıtların tamamı dolduktan sonra değişkene çevrilir.
PREF_VARS = {
    "productPage": ("{urun_baslik}", "{urun_aciklama}", "product"),
    "brandPage": ("{marka_baslik}", "{marka_aciklama}", "brand"),
    "categoryPage": ("{kategori_baslik}", "{kategori_aciklama}", "category"),
}
PREF_LABELS = {"homepage": "Ana sayfa", "productPage": "Ürün sayfası şablonu", "brandPage": "Marka sayfası şablonu",
               "categoryPage": "Kategori sayfası şablonu", "newProductsPage": "Yeni ürünler", "rebateProductsPage": "İndirimli ürünler",
               "featuredProductsPage": "Sponsor/öne çıkan ürünler", "popularProductsPage": "Popüler ürünler",
               "contactPage": "İletişim", "blogPage": "Blog", "categoriesPage": "Tüm kategoriler", "brandsPage": "Tüm markalar",
               "newsPage": "Haberler", "cartPage": "Sepet", "productSearchPage": "Ürün arama", "memberSignUpPage": "Üye ol",
               "memberLoginPage": "Üye girişi", "forgotPassPage": "Şifremi unuttum", "orderTrackingPage": "Sipariş takibi",
               "seoTagPage": "SEO+ etiket sayfası şablonu"}


def pref_issues(title, desc, allow_vars=False):
    why = []
    t, d = (title or "").strip(), (desc or "").strip()
    tl_len = len(re.sub(r"\{[a-z_]+\}", "X" * 25, t)) if allow_vars else len(t)   # değişken ~25 karakter sayılır
    if not t:
        why.append("başlık boş")
    elif not allow_vars and not TITLE_MIN <= tl_len <= TITLE_MAX:
        why.append(f"başlık {tl_len} karakter, {TITLE_MIN}-{TITLE_MAX} olmalı")
    if d and not allow_vars and not META_MIN <= len(d) <= META_MAX:
        why.append(f"açıklama {len(d)} karakter, {META_MIN}-{META_MAX} olmalı")
    if "'" in t + d or '"' in t + d or "’" in t + d:
        why.append("kesme işareti veya çift tırnak kullanılmamalı (IdeaSoft kuralı)")
    return why


def static_pref_texts(store, cats_phrase):
    """Tek adresli standart sayfalar için sabit başlık/açıklama (IdeaSoft: bu sayfalarda değişken gerekmez)."""
    c = cats_phrase or "ürün"
    return {
        "newProductsPage": (f"Yeni Ürünler | {store}", f"{store} mağazasına yeni eklenen {c} ürünlerini inceleyin, teknik özelliklerini karşılaştırın."),
        "rebateProductsPage": (f"İndirimli Ürünler ve Fırsatlar | {store}", f"İndirimdeki {c} ürünlerini {store} mağazasında inceleyin, güncel fırsatları kaçırmayın."),
        "featuredProductsPage": (f"Öne Çıkan Ürünler | {store}", f"{store} tarafından öne çıkarılan {c} ürünlerini inceleyin, size uygun modeli seçin."),
        "popularProductsPage": (f"Popüler Ürünler | {store}", f"En çok ilgi gören {c} ürünlerini {store} mağazasında inceleyin ve karşılaştırın."),
        "contactPage": (f"İletişim | {store}", f"{store} ile iletişime geçin; ürün seçimi, sipariş ve teslimat hakkındaki sorularınız için bize ulaşın."),
        "blogPage": (f"Blog ve Rehber Yazılar | {store}", f"{c} hakkında rehber yazılar, kurulum önerileri ve ürün karşılaştırmaları {store} blogunda."),
        "categoriesPage": (f"Tüm Kategoriler | {store}", f"{store} mağazasındaki tüm ürün kategorilerini inceleyin; {c} ürünlerine kolayca ulaşın."),
        "brandsPage": (f"Tüm Markalar | {store}", f"{store} mağazasında satılan tüm markaları inceleyin, marka sayfalarından ürünlere ulaşın."),
        "newsPage": (f"Haberler ve Duyurular | {store}", f"{store} ile ilgili güncel haberleri, duyuruları ve yeni ürün bilgilerini bu sayfada bulabilirsiniz."),
        "cartPage": (f"Alışveriş Sepetim | {store}", f"{store} alışveriş sepetinizdeki ürünleri görüntüleyin, adetleri düzenleyin ve siparişinizi tamamlayın."),
        "productSearchPage": (f"{{aranan_metin}} Arama Sonuçları | {store}", f"{store} mağazasında aradığınız ürünleri bulun, teknik özelliklerini ve fiyatlarını inceleyin."),
        "memberSignUpPage": (f"Üye Ol ve Hesap Oluştur | {store}", f"{store} üyeliği oluşturun; siparişlerinizi takip edin ve alışverişlerinizi daha hızlı tamamlayın."),
        "memberLoginPage": (f"Üye Girişi | {store}", f"{store} hesabınıza giriş yapın; siparişlerinizi, adreslerinizi ve hesap bilgilerinizi yönetin."),
        "forgotPassPage": (f"Şifremi Unuttum | {store}", f"{store} hesabınızın şifresini sıfırlamak için kayıtlı e-posta adresinizi girin ve yönergeleri izleyin."),
        "orderTrackingPage": (f"Sipariş Takibi | {store}", f"{store} siparişinizin durumunu ve kargo bilgilerini sipariş numaranızla bu sayfadan takip edin."),
        "seoTagPage": (f"{{etiket_adi}} Modelleri ve Fiyatları | {store}", None),   # açıklama değişkeni belgelerde net değil
    }


def homepage_text(cfg, llm_text, store, top_cats, queries, identity=""):
    """(başlık, açıklama, kaynak). Ana sayfa: mağaza adı + gerçekten satılan ana ürün grupları; tırnak/kesme yok."""
    cats = [c for c in top_cats if c][:4]

    def tmpl():
        for k in range(min(3, len(cats)), 0, -1):
            parts = cats[:k]
            t = (", ".join(parts[:-1]) + " ve " + parts[-1] if len(parts) > 1 else parts[0]) + f" | {store}"
            if TITLE_MIN <= len(t) <= TITLE_MAX:
                break
        else:
            t = f"{store} Online Mağaza"
        c3 = _join_tr([tl(x) for x in cats[:3]]) or "tüm"
        d = f"{c3} ürünlerini {store} mağazasında inceleyin; teknik özellikleri karşılaştırın ve size uygun ürünü kolayca seçin."
        d = d[0].upper() + d[1:]
        if len(d) > META_MAX:
            d = f"{store} mağazasında {c3} ürünlerini inceleyin ve karşılaştırın."
        return t, d
    req = {"magaza": store, "ana_urun_gruplari": cats, "google_arama_sorgulari": [q["query"] for q in queries][:10],
           "kimlik": identity[:600],
           "kurallar": [f"başlık {TITLE_MIN}-{TITLE_MAX} karakter, mağaza adı sonda ' | {store}'",
                        f"açıklama {META_MIN}-{META_MAX} karakter, doğal cümle, gerçekten satılan ürün gruplarını say",
                        "kesme işareti (') ve çift tırnak KULLANMA", "rakam, fiyat, kampanya, teslimat süresi uydurma",
                        "anahtar kelime tekrarı yok"],
           "istek": 'Yalnızca JSON: {"title": "...", "description": "..."}'}
    fb = ""
    for _ in range(3):
        raw = llm_text(cfg, "Sen bir e-ticaret SEO uzmanısın. Türkçe yaz.", json.dumps(req, ensure_ascii=False) + fb,
                       max_tokens=300, json_mode=True)
        if not raw:
            break
        try:
            d = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))
            t, ds = str(d.get("title", "")).strip(), str(d.get("description", "")).strip()
        except Exception:
            fb = "\nGERİ BİLDİRİM: yalnız geçerli JSON."
            continue
        why = pref_issues(t, ds)
        if re.search(r"\d", t + ds):
            why.append("rakam kullanma")
        if not why:
            return t, ds, "ai"
        fb = "\nGERİ BİLDİRİM: " + "; ".join(why) + f". Önceki: {t} / {ds}"
    t, d = tmpl()
    return t, d, "şablon"

