# -*- coding: utf-8 -*-
"""Canlı arama verisi: Google Autocomplete üzerinden güncel kullanıcı arama kalıplarını çeker."""
import re
import time
import requests

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

NOISE_SEEDS = {"test", "deneme", "urun", "ürün", "kategori", "sayfa", "genel", "diger", "diğer", "ev sistemi"}
BAD_TREND_WORDS = {
    "omvormer", "kontrollpanel", "och", "für", "with", "battery monitor",
    "manual", "wiring diagram", "reset", "password", "price",
    "3 phase", "stick logger", "data logger", "configuration",
    "telefon tutucu", "lnb", "astroloji", "hoparlör", "kamera",
    "testere", "testosteron", "saha", "kol tutucu",
}


def tl(s):
    return re.sub(r"\s+", " ", (s or "")).replace("İ", "i").replace("I", "ı").lower().strip()


def clean_seeds(raw_seeds, max_seeds=100):
    """Tohum kelimelerdeki parça kodlarını, eksik watt kalıplarını ve gürültülü ifadeleri temizler."""
    cleaned, seen = [], set()
    for s in raw_seeds or []:
        txt = re.sub(r"\s+", " ", (s or "")).strip()
        low = tl(txt)
        if not low or low in NOISE_SEEDS:
            continue
        if re.search(r"[a-zçğıöşü]*\d{5,}[a-zçğıöşü0-9]*", low):
            continue
        tokens = [
            tok for tok in re.findall(r"[a-zçğıöşü0-9]+", low)
            if tok not in NOISE_SEEDS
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


def clean_trends(trends_map):
    """Yabancı dilli veya alakasız arama tamamlamalarını temizler."""
    out = {}
    for seed, items in (trends_map or {}).items():
        if not clean_seeds([seed]):
            continue
        good = []
        for tr in items or []:
            t_low = tl(tr)
            if not t_low or any(w in t_low for w in BAD_TREND_WORDS):
                continue
            if tr not in good:
                good.append(tr)
        out[seed] = good
    return out


def google_autocomplete(query, hl="tr", gl="tr"):
    """Google arama çubuğundaki anlık tamamlanan aramaları döndürür."""
    url = "https://suggestqueries.google.com/complete/search"
    params = {"client": "firefox", "hl": hl, "gl": gl, "q": query}
    try:
        r = requests.get(url, params=params, headers={"User-Agent": UA}, timeout=10)
        r.raise_for_status()
        data = r.json()
        if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
            return [s.strip().lower() for s in data[1] if isinstance(s, str) and s.strip()]
    except Exception:
        pass
    return []


def fetch_live_trends(seeds, max_per_seed=5, delay=0.4):
    """Temizlenmiş tohum kelimeler için anlık Google arama önerilerini toplar."""
    trends = {}
    for base in clean_seeds(seeds):
        found = []
        for q in (base, f"{base} fiyatları", f"{base} nedir", f"en iyi {base}"):
            for item in google_autocomplete(q):
                t_low = tl(item)
                if (
                    t_low
                    and t_low != base
                    and item not in found
                    and not any(w in t_low for w in BAD_TREND_WORDS)
                ):
                    found.append(item)
                if len(found) >= max_per_seed:
                    break
            time.sleep(delay)
            if len(found) >= max_per_seed:
                break
        trends[base] = found
    return trends