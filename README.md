# Kamusolar SEO Ajanı

Siteyi tarar, SEO sorunlarını bulur, rapor yazar, düzeltme önerir ve **her değişiklik için sizden izin isteyerek** IdeaSoft SEO alanlarına (title / meta description) yazar. Her yazmadan önce yedek alır, sonra doğrular; `rollback` ile geri alınır.

## Kurulum
    pip install -r requirements.txt
    python selftest.py          # sahte site + sahte IdeaSoft ile tüm akışı test eder (gerçek siteye dokunmaz)

## Yerel AI (Ollama, API anahtarı gerekmez)
    brew install ollama        # Mac (diğer sistemler: ollama.com)   |  ollama serve
    ollama pull qwen2.5:7b     # Türkçe için iyi bir başlangıç; daha iyi sonuç için qwen2.5:14b veya gemma2:9b
    python seo_agent.py llm-test   # Ollama + model çalışıyor mu, geçerli metin üretiyor mu?
Model/adres `config.json > llm` içinde (`provider`: `ollama` | `none` (yalnız şablon) | `anthropic` (opsiyonel, API anahtarı ister)).
Ollama kapalıysa veya model geçersiz/uydurma rakamlı metin üretirse ajan otomatik olarak güvenli şablona düşer.
Hiçbir veri internete çıkmaz: tarama dışında her şey makinenizde çalışır.

## Ayarlar
1. `config.json` içinde `ideasoft.base_url` -> `https://MAĞAZAADINIZ.myideasoft.com`
2. Ortam değişkenleri (Mac/Linux):
       export IDEASOFT_ACCESS_TOKEN="..."          # IdeaSoft Admin API OAuth token
   Token otomatik yenilensin istiyorsanız: IDEASOFT_CLIENT_ID, IDEASOFT_CLIENT_SECRET, IDEASOFT_REFRESH_TOKEN
3. **Alan adlarını doğrulayın (önemli):** `python seo_agent.py discover`
   Çıkan alan adlarına göre `config.json > ideasoft.field_map` değerlerini düzeltin (varsayılan: pageTitle / metaDescription tahminidir).

## IdeaSoft Admin MCP Server (token yerine önerilen bağlantı)
IdeaSoft'un resmi MCP sunucusu: `https://mcp.myideasoft.com/mcp` (Streamable HTTP, OAuth 2.1). Ajan bu sunucuya doğrudan bağlanır;
onay, yedek, çakışma kontrolü ve geri okuma doğrulaması aynen çalışır (yazmalar MCP'nin `writeApi` aracıyla yapılır).
1. IdeaSoft paneli > Entegrasyonlar > API > Ekle. Redirect URL: `https://mcp.myideasoft.com/setup/callback`. Ürün ve kategori için okuma/yazma izni verin, kaydedin.
2. `python seo_agent.py mcp-login`: tarayıcıda IdeaSoft bağlan sayfası açılır. Mağaza adresini (`magaza.myideasoft.com`) ve 1. adımdaki Client ID/Secret'ı
   orada girip onaylayın. Bu bilgiler ajana gelmez; ajan yalnız MCP token'ını `data/.ideasoft-mcp-token.json` içinde saklar (otomatik yenilenir).
3. `config.json > ideasoft.backend` = `"mcp"` (varsayılan `"api"`: eski token yolu).
4. `python seo_agent.py mcp-test`: araçlar ve ürün/kategori okuma kontrolü.
5. `python seo_agent.py mcp-schema` (backend=mcp iken `discover` da bunu çalıştırır): `PUT /admin-api/products/{id}` ve kategori şemasından SEO alanlarını okur,
   `field_map` alanlarının şemada olup olmadığını söyler -> `data/ideasoft-mcp-schema.json`.
- `python seo_agent.py mcp-search "ürün seo"`: Admin API işlemlerinde arama. `mcp-logout`: token'ı siler.
- Sınırlar: dakikada 40 istek (ajan istekleri ~1,6 sn aralıkla gönderir, 429'da bekler); `readApi` yanıtı en çok 100 KB; 60 gün kullanılmayan bağlantı düşer.
- MCP belgeleri bilgi tabanında: `python seo_agent.py ideasoft-docs mcp` yalnız MCP kaynağını yeniden tarar (diğer IdeaSoft belgeleri korunur).

## IdeaSoft SEO Sonuçları'nı doldurma (hedef kelime, marka/kategori içeriği, ürün açıklaması, SEO+ etiketleri)
Paneldeki "SEO Sonuçları" kriterleri IdeaSoft yardım belgelerinden alınıp ajana öğretildi (ürün 7+6, marka/kategori 3+4+4+6 kriter).
    python seo_agent.py seoplus                    # mağazayı okur, puanlar, öneri üretir (YAZMAZ) -> reports/ideasoft-seo-puan.md, data/seoplus.json
    python seo_agent.py seoplus-review             # DRY-RUN: önerileri tek tek gösterir
    python seo_agent.py seoplus-review --live --limit 20   # onayladıklarınızı yazar (yedekli; rollback ile geri alınır)
    python seo_agent.py propose && python seo_agent.py review --live   # ürün/kategori sayfa başlığı + meta açıklama, hedef kelimeyle
Neler yapılır:
- **Hedef kelime** (ürün/marka/kategori): adın içinden seçilir (IdeaSoft kriteri). Uzun ürün adlarında marka+model (ör. "HEGEL TC6248"),
  `anahtar-kelimeler.csv` varsa adda geçen en çok aranan ifade. Kısa adlarda ad olduğu gibi kalır.
- **Marka ve kategori alt içeriği**: boş ya da 50 kelimeden kısaysa ~110 kelimelik, yalnız mağaza verisine dayanan metin; hedef kelime %2-3.
  Alan `config.json > seoplus.content_field` (varsayılan alt içerik; IdeaSoft üst içeriğin boş bırakılabileceğini, alt içeriğin doldurulmasını öneriyor).
- **Marka sayfa başlığı / meta açıklama**: kriterleri geçmiyorsa 20-60 / 50-155 karakter şablon.
- **Ürün açıklaması**: yalnız 50 kelimeden kısa olanlara, mevcut metnin SONUNA yerel AI ile ek yapılır. Ürünlerde şablon kullanılmaz (kopya içerik olur);
  yeterli bilgi yoksa ürün atlanır ve raporda kalır. Uzun açıklamalara dokunulmaz.
- **SEO+ etiketleri**: mevcut etiketler adında tüm sözcükleri geçen ürünlere bağlanır (ürün başına en çok 10), boş etiket başlık/açıklamaları doldurulur;
  yeni etiket yalnız en az 3 ürünün adında ortak geçen (veya arama hacmi olan) ifadelerden önerilir.
- Bilerek yapılmayan: uzun açıklamalarda %2-3 oranı için hedef kelimeyi tekrar tekrar yazmak. IdeaSoft da "metni kriter için değil, okuyucu için yazın" diyor.

## Yerel model ajanı: Ollama + IdeaSoft MCP (model araçları kendisi çağırır)
Ajan bir MCP istemcisidir: IdeaSoft MCP araçlarını (readApi, writeApi, searchEndpoints, getEndpointSchema) yerel modele
(Ollama, varsayılan `qwen2.5:7b`; araç çağırmayı destekleyen bir model olmalı) "tool" olarak verir. Model kaydı okur, IdeaSoft
kriterlerine göre eksikleri bulur ve düzeltmeyi kendisi yazar. Ek araçlar: `seoPuani` (IdeaSoft SEO Sonuçları), `ideasoftBelge`
(öğretilen IdeaSoft belgelerinde arama), `bitir`.
    ollama serve                                   # ayrı terminalde
    python seo_agent.py agent                      # DRY-RUN: en düşük puanlı 10 kayıt, yazmaz -> data/agent-oneriler.json
    python seo_agent.py agent marka --live         # yalnız markalar; her yazmayı size sorar
    python seo_agent.py agent "Hegel markasının SEO'sunu düzelt" --live      # serbest talimat
    python seo_agent.py agent --live --auto --limit 5                        # sormadan, 5 kayıtla sınırlı
    python seo_agent.py agent-demo                 # SİMÜLASYON mağazasında gerçek modelle izleyin
Güvenlik kapısı (model writeApi çağırsa bile sunucuya gitmeden önce): yalnız SEO alanları (targetKeyword, pageTitle, metaDescription,
alt/üst içerik, etiket başlık/açıklama, ürün açıklamasına SONA ekleme, ürün-etiket bağı); ürün adı/fiyat/stok/slug/kategori ve DELETE
reddedilir. IdeaSoft kriterleri, uydurma rakam, yasak ifade, BÜYÜK HARF ve ilgisiz etiket kontrol edilir; ret nedeni modele döner, model düzeltir.
Sonra onayınız, yedek ve geri okuma doğrulaması. `rollback backups/agent-*.jsonl` ile geri alınır.
`config.json > llm.agent_model` ile ajan için ayrı model seçilebilir (gemma3 araç çağırmayı desteklemez).

## Tek komut: `oto` (IdeaSoft MCP + Search Console + belgeler)

```
python seo_agent.py oto                          # DRY-RUN: araştırır, önerir, hiçbir şey yazmaz
python seo_agent.py oto --live                   # her değişikliği tek tek sorar, onaylananı yazar
python seo_agent.py oto --live --auto --limit 20 # sormadan en fazla 20'şer öneri (yedek + doğrulama)
python seo_agent.py oto --ajan --live            # öneriyi kural akışı yerine yerel model ajanı (Ollama) yapsın
```

Sırası: 1) IdeaSoft bağlantısı (MCP) 2) Search Console verisi (7 günden eskiyse yenilenir) 3) IdeaSoft yardım/API/MCP belgeleri
4) öneriler: hedef kelime, marka/kategori alt içeriği, ürün açıklaması, SEO+ etiketleri, **genel SEO ayarları**, ürün/kategori
başlık-açıklama 5) inceleme ve yazma. Her yazma öncesi yedek alınır, sonra okunarak doğrulanır; `rollback` ile geri alınır.

### Araştırma: her alan neye dayanarak doldurulur (`research.py`)
- **Google Search Console**: sayfanın Google'da gerçekten göründüğü sorgular. Ürün adında geçen ve en çok gösterim alan sorgu
  hedef kelime olur (arama hacmi CSV'sinden önce gelir). Sorgular istemlere *bilgi olarak değil* talep sinyali olarak verilir:
  içlerindeki rakamlar ürüne yazılmaz. `--limit` verildiğinde önce çok gösterim alıp az tıklanan sayfalar işlenir.
- **Anahtar kelime hacmi** (CSV / Google Ads), **IdeaSoft yardım belgeleri** (ilgili kural istemin sonuna kaynak olarak eklenir),
  **knowledge.md**.
- Öneri gerekçesinde kanıt görünür, örn: `[GSC: 'victron smartsolar mppt' 320 gösterim/sıra 7.2]`.

### Search Console bağlantısı (bir kez)
1. Google Cloud Console'da "Google Search Console API"yi etkinleştirin. OAuth istemci kimliği oluşturun, tür **Masaüstü uygulaması**.
2. `.env` dosyasına `GSC_CLIENT_ID=...` ve `GSC_CLIENT_SECRET=...` yazın.
3. `config.json > gsc.site_url`: alan adı mülkü ise `sc-domain:kamusolar.com`, URL öneki ise `https://www.kamusolar.com/`.
4. `python seo_agent.py gsc-login`: tarayıcıda Google onayı (yalnız **okuma** izni). Erişilebilen mülkler listelenir.
5. `python seo_agent.py gsc-sync`: son 90 günün sayfa x sorgu verisi `data/gsc.json`'a yazılır.
Alternatif: hizmet hesabı `GSC_SERVICE_ACCOUNT_FILE=/yol/anahtar.json` (+ `pip install google-auth`). Hizmet hesabının
e-postasını Search Console'a kullanıcı olarak ekleyin. Search Console yoksa ajan onsuz çalışır.

### Genel SEO ayarları (Ayarlar > Genel Ayarlar > SEO Ayarları, `/admin-api/seo_pref`)
- **Ana sayfa**: başlık 20-60, açıklama en fazla 160 karakter, kesme işareti/çift tırnak yok. Mağazanın gerçek ürün grupları
  ve Search Console'daki ana sayfa sorguları kullanılır.
- **Standart sayfalar** (iletişim, sepet, üyelik, yeni/indirimli ürünler, blog, arama, SEO+ etiket şablonu...): yalnız boş
  ya da kurala aykırı olanlar doldurulur, iyi olanlara dokunulmaz.
- **Ürün/marka/kategori şablonu**: IdeaSoft'un önerisi `{marka_baslik}` / `{marka_aciklama}` gibi değişkenlerdir. Ama
  değişken, kaydın kendi alanı boşsa Google'da boş başlık demektir. Bu yüzden geçiş yalnız TÜM kayıtların kendi başlık ve
  açıklaması doluyken önerilir. Uygulamadan hemen önce canlı veriden yeniden kontrol edilir; boş kayıt varsa yazılmaz.
- Anahtar kelimeler (metaKeywords) alanına dokunulmaz: Google kullanmıyor (IdeaSoft belgesi).

### Güçlü makinede test
`config.json > llm.model` / `llm.agent_model` ile daha büyük model seçin (örn. `qwen2.5:14b`, `qwen2.5:32b`). Ollama başka
makinedeyse `OLLAMA_HOST=http://ip:11434`. Önce `python seo_agent.py agent-demo` ile simülasyon mağazasında deneyin,
sonra `oto` (dry-run) ve `oto --live`.

## Demo (IdeaSoft hesabı olmadan, gerçek yazma akışını gösterir)
    python seo_agent.py demo            # yerel SİMÜLASYON mağazası açar; tara -> AI öneri -> onay -> yaz -> doğrula
    # tarayıcıda: http://127.0.0.1:8765/admin  (yazılan SEO alanları yeşil görünür; onay verdikçe yenileyin)
Simülasyon gerçek IdeaSoft değildir; ajanın aynı kodunu (onay, yedek, yazma, geri okuma doğrulaması) yerel sahte bir API'ye karşı çalıştırır.

## Anahtar kelime (arama hacmi) ve Google kuralları
    python seo_agent.py keywords        # anahtar-kelimeler.csv'yi okur ve en çok aranan 10 kelimeyi gösterir
    python seo_agent.py rules-update    # Google Search Central belgelerini indirip yerel modelle özetler (data/google-kurallari.md)
- CSV kaynağı (şu an çalışan yol): Google Ads > Araçlar > Anahtar Kelime Planlayıcı > "Arama hacmi ve tahminler al" > dışa aktar, ya da
  Search Console > Performans > Sorgular > dışa aktar. Dosyayı proje klasörüne `anahtar-kelimeler.csv` adıyla koyun.
  (Planlayıcı, aktif reklam harcaması yoksa genellikle "1K – 10K" gibi aralık verir; ajan alt sınırı kullanır.)
- Otomatik çekme (opsiyonel, GERÇEK HESAPLA DENENMEDİ): config.json > keywords.provider = "google_ads" + `pip install google-ads` +
  GOOGLE_ADS_DEVELOPER_TOKEN, GOOGLE_ADS_CLIENT_ID, GOOGLE_ADS_CLIENT_SECRET, GOOGLE_ADS_REFRESH_TOKEN, GOOGLE_ADS_CUSTOMER_ID ortam değişkenleri.
- Ajan her ürün için ürünle ilgili en çok aranan 3 kelimeyi seçer; title'da 1., description'da diğerlerinde kullanmayı ister;
  kullanmazsa ya da kelime listesi gibi yazarsa yanıtı reddedip yeniden yazdırır.
- Her ürün için sayfadaki açıklama ve özellik tablosu da modele verilir; birbirine çok benzeyen açıklamalar reddedilir.

## Kullanım
    python seo_agent.py scan                 # tara + rapor (reports/rapor-*.md)
    python seo_agent.py propose              # öneri üret (data/oneriler.csv)
    python seo_agent.py review               # DRY-RUN: tek tek sorar, hiçbir şey yazmaz
    python seo_agent.py review --live        # onayladıklarınızı IdeaSoft'a yazar (--limit 20 ile küçük partiler)
    python seo_agent.py run --live           # hepsi arka arkaya
    python seo_agent.py content              # blog/içerik yapı önerileri (yerel AI) -> reports/icerik-onerileri.md (taslak, otomatik yayınlanmaz)
    python seo_agent.py dashboard            # aşama aşama görsel panel -> reports/dashboard.html (tarayıcıda açın; scan/propose/review sonrası otomatik yenilenir)
    python seo_agent.py rollback backups/XXXX.jsonl
    python seo_agent.py learn "Kural: ..."   # ajana yeni SEO bilgisi öğret (knowledge.md)

Onay ekranında: [e]vet, [h]ayır, [d]üzenle (kendi metninizi yazın), [t]üm kalanlar, [q]çıkış.

## Güvenlik ilkeleri
- Varsayılan her şey dry-run; yazmak için `--live` şart.
- Yalnızca title/description yazılır. Ürün adı, fiyat, URL, kategori yapısı, tema asla otomatik değişmez (yalnız raporlanır).
- Üretilen metindeki her rakam sayfadan gelen doğrulanmış bilgide olmak zorunda; abartılı iddialar engellenir.
- Yazmadan önce kaydın başkası tarafından değişip değişmediği kontrol edilir; yazdıktan sonra geri okuyup doğrulanır.
- robots.txt'e uyulur, istekler arası bekleme vardır.
