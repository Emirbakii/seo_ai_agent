# -*- coding: utf-8 -*-
"""IdeaSoft Yardım Merkezi ve API dokümantasyonunu tarar, yerel bilgi tabanına dönüştürür ve ilgili bölümleri sorgular."""
import json
import os
import re
import time
from collections import deque
from urllib.parse import urljoin, urlparse
import requests
from bs4 import BeautifulSoup

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

DEFAULT_SOURCES = [
    {"name": "api", "url": "https://www.ideasoft.com.tr/application-programming-interface-nedir//", "max_pages": 80},
    {"name": "yardim", "url": "https://www.ideasoft.com.tr/yardim/", "max_pages": 120},
    {"name": "mcp", "url": "https://ideasoft.dev/tr/mcp/overview", "prefix": "/tr/mcp", "max_pages": 30,
     "extra": ["https://ideasoft.dev/tr/mcp/setup", "https://ideasoft.dev/tr/mcp/tools.generated",
               "https://ideasoft.dev/tr/admin-api/product", "https://ideasoft.dev/tr/admin-api/category",
               "https://www.ideasoft.com.tr/sayfa/admin-mcp-server"]},
]

STOP_WORDS = {
    "ve", "ile", "için", "bir", "bu", "da", "de", "mi", "mı", "nasıl",
    "nedir", "olan", "olarak", "gibi", "daha", "en", "her", "veya",
}


def _tl(s):
    return re.sub(r"\s+", " ", (s or "")).replace("İ", "i").replace("I", "ı").lower().strip()


def _tokens(s):
    return [t for t in re.findall(r"[a-zçğıöşü0-9_]+", _tl(s)) if len(t) >= 3 and t not in STOP_WORDS]


def _extract_sections(url, html, source_name):
    """Sayfayı başlık/metin bloklarına böler; bulunamazsa gövdeden yedek parça çıkarır."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript", "svg"]):
        tag.decompose()

    page_title = (soup.title.get_text(" ", strip=True) if soup.title else "").strip()
    root = soup.find("article") or soup.find("main") or soup.body
    if not root:
        return []

    sections = []
    cur_heading = page_title or url
    cur_lines = []

    def flush(min_len=35):
        body = re.sub(r"\n{3,}", "\n\n", "\n".join(cur_lines)).strip()
        if len(body) < min_len:
            return
        for i in range(0, len(body), 1800):
            chunk = body[i : i + 1800].strip()
            if len(chunk) >= min_len:
                sections.append({
                    "source": source_name,
                    "url": url,
                    "page_title": page_title,
                    "heading": cur_heading,
                    "text": chunk,
                })

    for el in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "pre", "table", "blockquote", "dd"]):
        if el.name in ("h1", "h2", "h3", "h4"):
            flush()
            h_txt = el.get_text(" ", strip=True)
            if h_txt:
                cur_heading = h_txt
            cur_lines = []
        elif el.name == "pre":
            code = el.get_text("\n", strip=True)
            if code:
                cur_lines.append(f"```\n{code[:1200]}\n```")
        elif el.name == "table":
            rows = []
            for tr in el.find_all("tr")[:25]:
                cells = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                if any(cells):
                    rows.append(" | ".join(cells))
            if rows:
                cur_lines.append("\n".join(rows))
        else:
            txt = el.get_text(" ", strip=True)
            if txt and len(txt) >= 3 and (not cur_lines or cur_lines[-1] != txt):
                cur_lines.append(txt)

    flush()

    if not sections:
        fallback_txt = re.sub(r"\s+", " ", root.get_text(" ", strip=True)).strip()
        if len(fallback_txt) >= 20:
            sections.append({
                "source": source_name,
                "url": url,
                "page_title": page_title,
                "heading": cur_heading,
                "text": fallback_txt[:1800],
            })

    return sections


def _collect_sitemap_urls(start_url, base_host, limit=100):
    """Aynı host altındaki sitemap URL'lerini toplar."""
    base = f"{urlparse(start_url).scheme}://{base_host}"
    found = []
    seen_xml = set()
    xml_queue = deque([f"{base}/sitemap.xml", f"{base}/sitemap_index.xml"])

    while xml_queue and len(found) < limit:
        xurl = xml_queue.popleft()
        if xurl in seen_xml:
            continue
        seen_xml.add(xurl)
        try:
            r = requests.get(xurl, headers={"User-Agent": UA}, timeout=15)
            if r.status_code != 200 or "<" not in r.text:
                continue
        except Exception:
            continue
        for loc in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text, re.I):
            p = urlparse(loc)
            if p.netloc.lower().removeprefix("www.") != base_host.removeprefix("www."):
                continue
            if loc.lower().endswith(".xml"):
                if loc not in seen_xml:
                    xml_queue.append(loc)
            else:
                clean = loc.split("#")[0].rstrip("/")
                if clean and clean not in found:
                    found.append(clean)
                    if len(found) >= limit:
                        break
    return found


def _crawl_source(start_url, source_name, max_pages=100, delay=0.4, prefix=None, extra=None):
    """Verilen IdeaSoft dokümantasyon/yardım alan adını sitemap ve iç linkler üzerinden tarar."""
    parsed_root = urlparse(start_url)
    base_host = parsed_root.netloc.lower()
    queue = deque([start_url.rstrip("/")] + [u.rstrip("/") for u in (extra or [])])

    def in_scope(u):
        return not prefix or urlparse(u).path.startswith(prefix)

    for sm_url in _collect_sitemap_urls(start_url, base_host, limit=max_pages * (5 if prefix else 1)):
        if sm_url not in queue and in_scope(sm_url):
            queue.append(sm_url)

    visited = set()
    all_sections = []

    while queue and len(visited) < max_pages:
        url = queue.popleft().split("#")[0].rstrip("/")
        if not url or url in visited:
            continue
        visited.add(url)

        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=20, allow_redirects=True)
            ctype = (r.headers.get("Content-Type") or "").lower()
            if r.status_code != 200 or ("html" not in ctype and "xml" not in ctype and "json" not in ctype):
                print(f"    [atlandı] {url} -> HTTP {r.status_code} ({ctype[:30]})")
                continue
        except Exception as e:
            print(f"    [hata] {url} -> {e}")
            continue

        if "charset" not in ctype:  # charset bildirmeyen sayfalar (ör. ideasoft.dev) requests'te latin-1 sanılır
            r.encoding = "utf-8"
        secs = _extract_sections(r.url or url, r.text, source_name)
        all_sections.extend(secs)

        soup = BeautifulSoup(r.text, "html.parser")
        for a in soup.find_all("a", href=True):
            nxt = urljoin(r.url or url, a["href"]).split("#")[0].rstrip("/")
            p = urlparse(nxt)
            cur_host = urlparse(r.url or url).netloc.lower().removeprefix("www.")
            nxt_host = p.netloc.lower().removeprefix("www.")
            if p.scheme in ("http", "https") and nxt_host == cur_host and nxt not in visited and in_scope(nxt):
                if not re.search(r"\.(png|jpg|jpeg|gif|svg|pdf|zip|css|js|woff2?)$", p.path, re.I):
                    queue.append(nxt)

        time.sleep(delay)

    return all_sections, len(visited)


def sync_ideasoft_docs(data_dir, sources=None, delay=0.4, only=None):
    """IdeaSoft kaynaklarını tarayıp data/ideasoft-docs/index.json ve özet dosyasına kaydeder.
    only='mcp' gibi bir kaynak adı verilirse yalnız o kaynak yeniden taranır, diğerlerinin parçaları korunur."""
    out_dir = os.path.join(data_dir, "ideasoft-docs")
    os.makedirs(out_dir, exist_ok=True)
    srcs = sources or DEFAULT_SOURCES
    index_path = os.path.join(out_dir, "index.json")

    all_chunks = []
    if only:
        srcs = [s for s in srcs if s.get("name") == only]
        if not srcs:
            raise SystemExit(f"'{only}' adlı kaynak config.json > ideasoft_docs içinde yok")
        try:
            all_chunks = [c for c in json.load(open(index_path, encoding="utf-8")) if c.get("source") != only]
        except Exception:
            all_chunks = []
    stats = []
    for src in srcs:
        url = src.get("url", "").strip()
        if not url:
            continue
        name = src.get("name") or urlparse(url).netloc
        max_p = int(src.get("max_pages") or 100)
        print(f"  taranıyor [{name}]: {url} (maks {max_p} sayfa)...")
        chunks, page_count = _crawl_source(url, name, max_pages=max_p, delay=delay,
                                           prefix=src.get("prefix"), extra=src.get("extra"))
        all_chunks.extend(chunks)
        stats.append((name, page_count, len(chunks)))
        print(f"    -> {page_count} sayfa, {len(chunks)} bilgi parçası çıkarıldı.")

    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(all_chunks, f, ensure_ascii=False, indent=2)

    summary_path = os.path.join(out_dir, "ozet.md")
    lines = ["# IdeaSoft Yerel Bilgi Tabanı Özeti", ""]
    for name, pc, cc in stats:
        lines.append(f"- **{name}**: {pc} sayfa tarandı, {cc} bilgi parçası indekslendi.")
    lines.append("")
    seen_headings = set()
    for ch in all_chunks:
        key = (ch["source"], ch["page_title"], ch["heading"])
        if key not in seen_headings:
            seen_headings.add(key)
            lines.append(f"- [{ch['source']}] {ch['page_title']} -> {ch['heading']}")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines[:350]))

    return index_path, len(all_chunks)


def search_ideasoft_docs(data_dir, query, source_filter=None, top_k=3, max_chars=2800):
    """Sorguya en uygun IdeaSoft doküman parçalarını döndürür."""
    index_path = os.path.join(data_dir, "ideasoft-docs", "index.json")
    if not os.path.exists(index_path):
        return ""
    try:
        chunks = json.load(open(index_path, encoding="utf-8"))
    except Exception:
        return ""

    q_toks = set(_tokens(query))
    if not q_toks:
        return ""

    scored = []
    for ch in chunks:
        if source_filter and ch.get("source") != source_filter:
            continue
        title_toks = set(_tokens(f"{ch.get('page_title', '')} {ch.get('heading', '')}"))
        body_toks = set(_tokens(ch.get("text", "")))
        score = len(q_toks & title_toks) * 3 + len(q_toks & body_toks)
        if score > 0:
            scored.append((score, ch))

    scored.sort(key=lambda x: -x[0])
    out, used = [], 0
    for _, ch in scored[:top_k]:
        block = f"### [{ch['source']}] {ch['page_title']} - {ch['heading']}\nKaynak: {ch['url']}\n{ch['text']}"
        if used + len(block) > max_chars:
            block = block[: max(0, max_chars - used)]
        if block:
            out.append(block)
            used += len(block)
        if used >= max_chars:
            break
    return "\n\n".join(out)