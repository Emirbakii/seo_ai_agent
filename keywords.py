# -*- coding: utf-8 -*-
"""Anahtar kelime verisi: arama hacmini okur (CSV veya Google Ads API) ve ürüne en uygun en çok aranan kelimeleri seçer."""
import csv
import os
import re

KW_COLS = {
    "keyword", "anahtar kelime", "kelime", "search term", "arama terimi",
    "sorgu", "query", "queries", "en çok yapılan sorgular", "top queries", "arama sorgusu",
}
VOL_COLS = {
    "avg. monthly searches", "aylık ortalama arama sayısı", "ortalama aylık arama",
    "ortalama aylık arama sayısı", "volume", "search volume", "arama hacmi",
    "hacim", "impressions", "gösterim", "gösterimler", "clicks", "tıklama", "tıklamalar",
}
STOP = {
    "ve", "ile", "için", "bir", "mi", "mı", "en", "fiyat", "fiyatı", "fiyatları",
    "fiyatlari", "ucuz", "nedir", "kaç", "satın", "al", "satış", "modelleri",
    "çeşitleri", "tl", "ne", "kadar", "online", "sipariş",
}
UNITS = {"watt", "w", "wp", "kw", "kwh", "ah", "volt", "v", "amper", "a"}
SKIP_SEEDS = {"katalog", "ürünler", "anasayfa", "diğer", "genel", "test", "deneme", "ev sistemi"}

# Google Ads API'de Google Cloud projesi erişim seviyesi üzerinden kimlik doğrulama kullanılır;
# developer token eski hesaplar için opsiyonel tutulur.
GOOGLE_ADS_ENV_KEYS = (
    "GOOGLE_ADS_CLIENT_ID",
    "GOOGLE_ADS_CLIENT_SECRET",
    "GOOGLE_ADS_REFRESH_TOKEN",
    "GOOGLE_ADS_CUSTOMER_ID",
)


def load_dotenv(path):
    """Basit .env okuyucu: mevcut ortam değişkenlerini ezmeden yükler."""
    if not path or not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()
            if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                val = val[1:-1]
            if key and key not in os.environ:
                os.environ[key] = val


def tl(s):
    return re.sub(r"\s+", " ", (s or "")).replace("İ", "i").replace("I", "ı").lower().strip()


def parse_volume(v):
    """'1K – 10K' -> 1000 (alt sınır), '12.500' -> 12500, '—' -> 0."""
    v = tl(str(v)).replace("\u2013", "-").replace("\u2014", "-")
    if not v or v == "-":
        return 0
    first = re.split(r"\s*-\s*", v)[0] if "-" in v[1:] else v
    m = re.match(r"([\d.,]+)\s*([km])?", first)
    if not m:
        return 0
    num, unit = m.group(1), m.group(2)
    num = num.replace(",", ".") if unit else re.sub(r"[.,](?=\d{3}\b)", "", num).replace(",", ".")
    try:
        return int(float(num) * {"k": 1000, "m": 1000000}.get(unit, 1))
    except ValueError:
        return 0


def load_csv(path):
    """Keyword Planner (UTF-16/TSV), Search Console veya basit 'kelime,hacim' dosyalarını okur."""
    raw = open(path, "rb").read()
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8-sig", errors="replace")
    lines = [l for l in text.splitlines() if l.strip()]
    for i, line in enumerate(lines):
        for d in ("\t", ";", ","):
            cells = [c.strip().strip('"').lower() for c in line.split(d)]
            if len(cells) > 1 and any(c in KW_COLS for c in cells):
                rows = list(csv.reader(lines[i:], delimiter=d))
                head = [c.strip().lower() for c in rows[0]]
                k = next(j for j, c in enumerate(head) if c in KW_COLS)
                vcol = next((j for j, c in enumerate(head) if c in VOL_COLS), None)
                out = {}
                for r in rows[1:]:
                    if len(r) <= k or not r[k].strip():
                        continue
                    vol = parse_volume(r[vcol]) if vcol is not None and len(r) > vcol else 0
                    key = tl(r[k])
                    out[key] = max(out.get(key, 0), vol)
                return [{"keyword": a, "volume": b} for a, b in out.items()]
    raise ValueError("CSV'de anahtar kelime sütunu bulunamadı (başlıkta 'Keyword' / 'Anahtar kelime' / 'Sorgu' olmalı)")


def save_csv(rows, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Keyword", "Avg. monthly searches"])
        for r in sorted(rows, key=lambda x: -x["volume"]):
            w.writerow([r["keyword"], r["volume"]])


def clean_seeds(raw_seeds, max_seeds=100):
    """Tohum kelimelerdeki parça kodlarını, ölçü/versiyon eklerini, eksik watt kalıplarını ve gürültüyü temizler."""
    cleaned, seen = [], set()
    for s in raw_seeds or []:
        txt = re.sub(r"\s+", " ", (s or "")).strip()
        low = tl(txt)
        if not low or low in SKIP_SEEDS:
            continue
        if re.search(r"[a-zçğıöşü]*\d{5,}[a-zçğıöşü0-9]*", low):
            continue
        tokens = [
            tok for tok in re.findall(r"[a-zçğıöşü0-9]+", low)
            if tok not in STOP
            and tok not in SKIP_SEEDS
            and tok != "watt"
            and not re.fullmatch(r"v\d+", tok)
            and not re.fullmatch(r"\d+(?:[.,]\d+)?(?:w|wp|kw|kwh|ah|v|a|mm2?|m|cm)?", tok)
        ]
        if len(tokens) < 2:
            continue
        phrase = " ".join(tokens[:4])
        if len(phrase) >= 3 and phrase not in seen:
            seen.add(phrase)
            cleaned.append(phrase)
            if len(cleaned) >= max_seeds:
                break
    return cleaned


def build_seeds(pages, max_seeds=100):
    """Taranan ürün ve kategori sayfalarından Keyword Planner için temiz tohum kelimeler üretir."""
    raw = []
    for p in pages or []:
        if p.get("status") != 200 or p.get("kind") not in ("product", "category"):
            continue
        facts = p.get("facts") or {}
        for field in ("name", "category"):
            val = (facts.get(field) or "").strip()
            if val:
                raw.append(val)
    return clean_seeds(raw, max_seeds=max_seeds)


def missing_google_ads_env(env=os.environ):
    return [k for k in GOOGLE_ADS_ENV_KEYS if not (env.get(k) or "").strip()]


def fetch_google_ads(seeds, env=os.environ):
    """Google Ads API (Keyword Planner) ile Türkiye/Türkçe aylık arama hacmi çeker."""
    miss = missing_google_ads_env(env)
    if miss:
        raise RuntimeError("Eksik Google Ads ortam değişkenleri: " + ", ".join(miss))

    from google.ads.googleads.client import GoogleAdsClient

    conf = {
        "client_id": env["GOOGLE_ADS_CLIENT_ID"].strip(),
        "client_secret": env["GOOGLE_ADS_CLIENT_SECRET"].strip(),
        "refresh_token": env["GOOGLE_ADS_REFRESH_TOKEN"].strip(),
        "use_proto_plus": True,
    }
    if (env.get("GOOGLE_ADS_DEVELOPER_TOKEN") or "").strip():
        conf["developer_token"] = env["GOOGLE_ADS_DEVELOPER_TOKEN"].strip()
    if (env.get("GOOGLE_ADS_LOGIN_CUSTOMER_ID") or "").strip():
        conf["login_customer_id"] = env["GOOGLE_ADS_LOGIN_CUSTOMER_ID"].replace("-", "").strip()

    client = GoogleAdsClient.load_from_dict(conf)
    svc = client.get_service("KeywordPlanIdeaService")
    out = {}
    unique_seeds = clean_seeds(seeds, max_seeds=200)

    for i in range(0, len(unique_seeds), 20):
        req = client.get_type("GenerateKeywordIdeasRequest")
        req.customer_id = env["GOOGLE_ADS_CUSTOMER_ID"].replace("-", "").strip()
        req.language = client.get_service("GoogleAdsService").language_constant_path("1037")
        req.geo_target_constants.append(
            client.get_service("GeoTargetConstantService").geo_target_constant_path("2792")
        )
        req.keyword_plan_network = client.enums.KeywordPlanNetworkEnum.GOOGLE_SEARCH
        req.keyword_seed.keywords.extend(unique_seeds[i : i + 20])
        for idea in svc.generate_keyword_ideas(request=req):
            key = tl(idea.text)
            vol = int(getattr(idea.keyword_idea_metrics, "avg_monthly_searches", 0) or 0)
            out[key] = max(out.get(key, 0), vol)

    return [{"keyword": k, "volume": v} for k, v in out.items()]


def stem(t):
    return t if t.isdigit() or len(t) <= 4 else t[:5]


def words(s):
    return re.findall(r"[a-zçğıöşü0-9]+", tl(s))


def coverage(kw, text):
    """Anahtar kelimenin sözcüklerinin ne kadarı metinde geçiyor (0-1) ve eşleşen sözcükler. Türkçe ekleri tolere eder."""
    pt = words(text)
    ps = {stem(t) for t in pt}
    counted, hit = 0, []
    for k in words(kw):
        if k in STOP or k in UNITS:
            continue
        counted += 1
        ok = (any(t == k or (re.match(r"\d+", t) and t.startswith(k)) for t in pt) if k.isdigit() else stem(k) in ps)
        if ok:
            hit.append(k)
    return (len(hit) / counted if counted else 0.0), hit


def pick(rows, product_text, n=3, min_volume=10, min_cov=0.8):
    """Ürünle ilgili en çok aranan n kelime. Her yeni seçim önceki seçimlere en az bir yeni sözcük eklemeli (çeşitlilik)."""
    cands = []
    for r in rows:
        if r["volume"] < min_volume:
            continue
        cov, hit = coverage(r["keyword"], product_text)
        if cov >= min_cov and any(not h.isdigit() for h in hit):
            cands.append((r, set(hit)))
    cands.sort(key=lambda x: (-x[0]["volume"], -len(x[1])))
    chosen, seen = [], set()
    for r, hit in cands:
        if hit - seen or not chosen:
            chosen.append(r)
            seen |= hit
        if len(chosen) == n:
            break
    return [{"kelime": r["keyword"], "aylik_arama": r["volume"]} for r in chosen]