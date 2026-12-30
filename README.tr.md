# F1 Strategy Sim

**[🇬🇧 English](README.md) | [🇹🇷 Türkçe](README.tr.md)**

![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?logo=next.js&logoColor=white)
![Lisans: MIT](https://img.shields.io/badge/License-MIT-green.svg)

**F1 Strategy Sim**, açık kaynaklı, yayın seviyesinde (broadcast-grade) **Formula 1 telemetri replay, gerçek hava radarı, karşı-olgusal strateji simülatörü, Excel hasar/maliyet defteri ve sıfır-halüsinasyonlu lokal AI Yarış Mühendisi** platformudur.

Tüm arayüz ve AI motoru **Türkçe (`TR`)** ve **İngilizce (`EN`)** çift dil desteklidir; üst çubuktaki `TR | EN` anahtarıyla anında geçiş yapılabilir.

> **Mühendislik İlkesi:** LLM asla tur zamanı, pit kaybı, olasılık veya hasar maliyeti uydurmaz. Tüm hesaplamalar `data-pipeline`, `sim-engine` ve `ml-models` tarafından deterministik olarak üretilir; lokal LLM (Ollama, Unsloth Studio, LM Studio, vLLM, llama.cpp) **Key-Point Dataset Router** ile doğrulanmış verileri alıp net mühendislik özeti yazar.

---

## Öne Çıkan Özellikler

1. **Race Center (60 FPS Replay + Canlı OpenF1 SSE)**
   - Canlı sıralama kulesi (lastik hamuru/yaşı/kalan ömür `%`, hız, pit süresi bildirimi), DRS bölgeleri, kesikli pit yolu (`PIT IN/BOX/EXIT`), çarpışmasız etiketler (`Akıllı / Tümü / Sade`).
   - **Canlı Pit Çıkış Hayaleti:** Seçili pilot *şu an pite girse* pistte temiz havaya mı yoksa trafiğe mi çıkacağını gösterir.
   - **Otomatik Pit Wall Radyo + TTS:** SC/VSC, kırmızı bayrak, yağış ve kritik lastik uyarıları (`tr-TR` / `en-US` sesli okuma).
   - **Canlı OpenF1 SSE:** Rate-limit korumalı (`0.45s` pacing + `429` retry + TTL önbellek) zamanlama kulesi, FIA mini-sektörler ve dinlenebilir takım radyosu.

2. **Gerçek Tarihsel Hava Radarı (Open-Meteo ERA5 5×5 Grid + FIA Sensör)**
   - 26 resmi F1 pisti için yarış tarihindeki **~44 km × 44 km** gerçek bulut ve Doppler yağış (`mm/sa`) verisi, saatlik seçici, 3×3 meteoroloji grid'i ve yarış boyu pist/hava sıcaklığı + yağış grafiği.

3. **Kısmi OpenF1 Yarış Devam Simülatörü**
   - 7–8 dakikalık kısmi OpenF1 yarışlarını (ör. T1–T6) damalı bayrağa kadar kesintisiz 60 FPS harita oynatmasıyla tamamlar.
   - **Gerçekçi Bayrak İhtimal Modeli:** Pist riski (Düşük/Orta/Yüksek) + yağış çarpanı + yakın takip trafiği + aşınmış lastik uçurumu + soğuma penceresi. Her yarışta rastgele bayrak zorlanmaz; **500 koşuluk Monte Carlo Bayrak Denetimi** ile şeffaf raporlanır.
   - Yalnızca başlangıç turunda bilinenleri kullanır: o ana kadarki turlar, hafta sonunun sıralama turları ve önceki yarışlar.
   - **Oyun Modu (isteğe bağlı, varsayılan olarak kapalı):** Bir pilotun yarış mühendisi olursun. Yarış oynarken `Bastır / Normal / Koru` ve pit emri verir, her emrin kazanma, podyum ve puan ihtimalini nasıl değiştirdiğini görürsün. Pili ve fazla yakıtı da sen yönetirsin; 2022–2025 ile elektriğin çok daha önemli olduğu 2026 için kurallar ayrıdır. Gelecekteki olaylar zamanı gelene kadar saklıdır, sayfa yenilenince oyun kaldığı yerden açılır. Bu emirlerin gücü ölçüm değil, oyun varsayımıdır.

4. **Head-to-Head Battle Mode + Viraj Sürüş DNA'sı**
   - Tam genişlik senkron **Hız**, **Gaz** ve **Delta (`Δt`)** grafikleri, 20 segment **Track Dominance** haritası ve viraj bazlı apex hızı / fren / gaza geçiş / `ms` fark tablosu.

5. **Strategy Lab (5.000x Monte Carlo + Rapor Export)**
   - **Önce cevap:** "Bu plan daha iyi miydi?" sorusuna açık cümle, önceki ve sonraki ihtimaller, farkın nereden geldiği (lastik, pit, trafik).
   - Cevaplayamadığını söyler: yağmurlu yarışlar burada desteklenmez, gerçekte yarış dışı kalan araç geri dönmez.
   - Çoklu pit editörü, araç mühendislik ayarları (aero, push modu, yakıt, pit ekibi, pist sıcaklığı, özel SC turu), **Lastik Aşınma Eğrisi Laboratuvarı**, **Çoklu Takım Strateji Savaşı**, **Senaryo Kaydetme/Kıyaslama** ve tek tıkla **HTML/PDF & Markdown** rapor dışa aktarımı.

6. **World Destructors' Championship — Excel Hasar & Maliyet Defteri (`MALİYET`)**
   - `2022–2026` arası gerçek DNF/DNS sonuçlarından oluşturulmuş düzenlenebilir 11 parçalık hasar defteri, takım × yarış ısı haritalı pivot matrisi, düzenlenebilir birim fiyatlar ve **5 sayfalı biçimli `.xlsx` + UTF-8 `.csv`** çıktısı. *(Başlangıç verileri düzenlenebilir tahmini değerlerdir.)*

7. **Sezon Analitiği Hub (`SEASONS`, 2022–2026)**
   - `toUpperCase78/formula1-datasets` desteği: Takvim & tek tıkla OpenF1 aktarım, **Q1/Q2/Q3 Sıralama**, **Takım Arkadaşı H2H**, **Start Ustaları**, **5 Eksenli Pist DNA Radar SVG** ve **WDC/WCC Şampiyona Monte Carlo Simülatörü (2.000 koşu)**.

8. **Lokal AI Yarış Mühendisi (Ollama / Unsloth / LM Studio) + Fine-Tune Export**
   - Canlı `AYARLAR` ekranından `Ollama`, `OpenAI-uyumlu` (Unsloth Studio, LM Studio, vLLM, llama.cpp) ve `Çevrimdışı` mod seçimi.
   - `unsloth/gemma-4-12b-it-GGUF` ile canlı doğrulanmış **Key-Point Dataset Router** (sıfır araç döngüsü, sıfır halüsinasyon).
   - **Dinamik AI Önerileri:** Seçili yarış, pilotlar, hava durumu, aktif sekme ve sohbet geçmişine göre lokal AI tarafından dinamik üretilen hızlı soru önerileri (`POST /api/v1/ai/suggestions`).
   - **İngilizce Öncelikli Token Verimliliği & Dil Koruması:** Daha az token ve daha tutarlı yanıt için iç istekler kompakt İngilizce gönderilir; arayüz `TR` ise çıktı Türkçeye çevrilir. Çince/yabancı alfabe (CJK, Kiril, Arapça) kaçaklarını yakalayıp hedef dile çeviren otomatik dil koruma katmanı içerir.
   - Tek tıkla **Unsloth LoRA `.jsonl`** eğitim veri seti indirme (`/api/v1/ai/export-unsloth-dataset`).

9. **Yarışın Hikâyesi (`HİKÂYE`)**
   - Bütün yarış tek tur ekseninde: sıralar, lidere fark, lastikler, SC/VSC/kırmızı bayrak ve önemli olaylar. Bir tura tıklayınca oynatma oradan açılır.
   - Adres çubuğu yarışı, sekmeyi, pilotu ve turu saklar; bir an paylaşılabilir.

---

## Hızlı Kurulum (Windows PowerShell)

```powershell
# 1. Python 3.12 workspace bağımlılıklarını kur
uv sync --all-packages --python 3.12

# 2. 2022–2026 çoklu sezon veri setini indir
uv run --no-sync --python 3.12 f1-pipeline sync-github

# 3. Frontend bağımlılıklarını kur
cd apps/web; npm install; cd ../..

# 4. Backend (:8000) ve Frontend (:3000) birlikte başlat
.\scripts\dev.ps1
```

### Test & Kod Kalitesi
```powershell
uv run --no-sync --python 3.12 ruff check .
uv run --no-sync --python 3.12 pytest -v
cd apps/web; npx tsc --noEmit
```

---

## Ölçülen Doğruluk

Devam simülatörünün kör testi (2025–2026'dan 37 yarış; motor yalnızca başlangıç noktasına kadar bilinenleri görür). Ortalama bitiş sırası hatası, düşük olan iyidir:

| Başlangıç noktası | %1 | %10 | %25 | %50 | %75 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Motor | 2,30 | 2,19 | **1,88** | **1,51** | 1,20 |
| "Herkes yerinde kalır" | 2,19 | 2,10 | 2,23 | 1,77 | 1,26 |

Kalın sayılar şansın ötesinde daha iyidir (%95). İlk turlarda motor, kimsenin yer değiştirmediğini varsaymaktan **daha iyi değildir**. Bu yarışlara birkaç kez bakıldığı için daha adil sınav yeni yarışlardır. Ölçüm `scripts/measure_engine.py` ile tekrarlanabilir.

---

## Veri Kaynakları, API Atıfları ve Teşekkür

F1 Strategy Sim aşağıdaki açık kaynak veri setleri, kamuya açık API'ler, bilimsel hava durumu arşivleri ve topluluk projeleri sayesinde geliştirilmiştir. Emeği geçen tüm geliştiricilere ve katkı sağlayıcılara teşekkür ederiz:

| Kaynak / Proje | F1 Strategy Sim İçindeki Kullanımı | Lisans / Koşullar |
| :--- | :--- | :--- |
| **[FastF1](https://github.com/theOehrly/Fast-F1)** | Tarihsel zamanlama, turlar, stintler, pist geometrisi, virajlar ve yüksek frekanslı telemetri | MIT Lisansı |
| **[OpenF1 API](https://openf1.org/)** | Canlı SSE zamanlama kulesi, FIA mini-sektörler, yarış kontrol, dinlenebilir takım radyosu ve çoklu pist yarış aktarımı | CC BY-NC-SA 4.0; yalnızca ticari olmayan kullanım (`0.45s` aralık + `429` retry + TTL önbellek) |
| **[toUpperCase78/formula1-datasets](https://github.com/toUpperCase78/formula1-datasets)** | Çoklu sezon (`2022–2026`) takvim, puan durumu, yarış sonuçları ve sıralama (`Q1/Q2/Q3`) veri setleri | GPL-3.0; çalışma sırasında indirilir, bu depoda dağıtılmaz |
| **[Open-Meteo Historical Weather API & ECMWF ERA5](https://open-meteo.com/)** | 26 F1 pisti çevresi için tarihsel 5×5 uzamsal hava radarı (bulutluluk, yağış, rüzgar, basınç, sıcaklık) | CC BY 4.0 (ticari olmayan kullanım için ücretsiz; Copernicus Climate Change Service / ECMWF ERA5 reanalysis) |
| **İsteğe Bağlı Lokal AI Altyapıları:** [Ollama](https://ollama.com/) • [Unsloth](https://unsloth.ai/) • [LM Studio](https://lmstudio.ai/) | Lokal LLM çıkarımı, OpenAI-uyumlu GGUF sunumu ve ChatML LoRA eğitim veri seti aktarımı | İlgili kaynak lisansları |

> **Topluluk İlhamı — World Destructors' Championship:** Etkileşimli kaza ve parça maliyeti defteri, `r/formula1` topluluğunun "World Destructors' Championship" tablo geleneğinden esinlenmiştir. Varsayılan parça birim fiyatları ve DNF kaynaklı hasar kayıtları yalnızca etkileşimli modelleme amaçlı düzenlenebilir *tahmini* değerlerdir; resmi FIA veya takım mali verisi değildir.

### Proje Lisansları ve Belgeler

- **Kod Lisansı:** [MIT License](LICENSE)
- **Üçüncü Taraf Lisans ve Atıf Ayrıntıları:** [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md)
- **Katkı Rehberi:** [CONTRIBUTING.md](CONTRIBUTING.md)
- **Mimari & Şema:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) • [docs/DATA_SCHEMA.md](docs/DATA_SCHEMA.md)

> F1 Strategy Sim bağımsız ve resmi olmayan açık kaynak bir projedir; Formula One Licensing B.V., FIA veya herhangi bir F1 takımıyla resmi bağı yoktur.
