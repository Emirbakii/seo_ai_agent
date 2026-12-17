# Google resmi kuralları (özet)
Kaynaklar (Google Search Central, doğrudan okunarak doğrulandı):
- https://developers.google.com/search/docs/appearance/title-link
- https://developers.google.com/search/docs/appearance/snippet
Güncel ve daha geniş özet için: `python seo_agent.py rules-update` (aynı sayfaları indirir, yerel modelle özetler).

## Meta description / snippet
- Meta description uzunluğu için RESMİ bir sınır yoktur; snippet gerektiğinde cihaz genişliğine göre kısaltılır. (Bu projedeki 110-158 karakter yalnızca pratik hedeftir.)
- Google snippet'i öncelikle sayfa içeriğinden üretir; meta description sayfayı daha iyi anlatıyorsa onu kullanabilir.
- Her sayfaya benzersiz açıklama yazın. Tüm sayfalarda aynı açıklama kötü örnektir.
- Anahtar kelime listesinden oluşan açıklamalar kullanıcıya sayfayı anlatmaz ve snippet olarak daha az gösterilir.
- Açıklama; net etiketli gerçekleri (fiyat, üretici, özellikler) içerebilir. Ürün sayfalarında dağınık bilgiler tek açıklamada toplanabilir.

## Title link
- Google başlığı birden çok kaynaktan belirler: <title>, sayfadaki ana görsel başlık, H1, og:title, sayfadaki diğer metinler ve sayfaya verilen bağlantı metinleri. Bu yüzden title, H1 ve sayfa içeriğiyle tutarlı olmalı.
- Google tercih ettiğiniz başlığı değiştirebilir; yine de <title> içeriği sıralama için kullanılır.
- Yarım boş <title> öğelerinden kaçının.
