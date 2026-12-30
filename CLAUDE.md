# F1 Strategy Sim

Kullanıcıyla Türkçe konuş. F1 telemetri oynatma, strateji simülasyonu ve yerel AI yarış mühendisi.

## Yapı
- `packages/`: data-pipeline, sim-engine, ml-models, ai-engineer (Python 3.12, uv workspace)
- `apps/api`: FastAPI, port 8000. `apps/web`: Next.js 15, port 3000
- `data/`: indirilen veriler, git dışı

## Komutlar (Windows PowerShell 5.1: `&&` yok, `;` kullan)
```powershell
uv sync --all-packages --python 3.12          # --all-packages şart
uv run --no-sync --python 3.12 f1-pipeline sync-github
uv run --no-sync --python 3.12 f1-pipeline ingest --year 2022 --gp Hungary --session R
uv run --no-sync --python 3.12 f1-pipeline learn-history   # yarış özetlerini race_history.json'a yazar
uv run --no-sync --python 3.12 uvicorn f1_api.main:app --host 127.0.0.1 --port 8000
cd apps/web; npm install; npm run dev
# Kontrol
uv run --no-sync --python 3.12 ruff check .
uv run --no-sync --python 3.12 pytest -q -rs
cd apps/web; npx tsc --noEmit
```
`BASLAT.bat` kurulum, veri indirme ve başlatmayı tek seferde yapar. `uv sync` öncesi çalışan uvicorn'u kapat.
`next dev` çalışırken `.next` klasörünü silme, `npm run build` çalıştırma.

## Durum (2026-12-30)
Proje bu Windows makinesinde kurulu ve çalışıyor. Eski adı ApexPulse F1; tarayıcıdaki kayıt anahtarları (`apexpulse_*`) kullanıcı verisi kaybolmasın diye eski adla kaldı.
Yedek: `Desktop\Apex_yedek.zip` (22 Aralık'tan kurtarılan ilk hâl, sonraki düzeltmelerin hiçbiri içinde yok).

İnen yarışlar: 2022 Macaristan, 2026 Avustralya, 2026 Abu Dabi. Sezon tabloları (2022–2026) `data/catalog/` içinde.

### Simülasyon motoru (`packages/sim-engine`)
- `simulator.py` (what-if), `monte_carlo.py` (what-if olasılıkları), `optimizer.py`, `continuation.py` (Devam Sim), `game.py` (Oyun Modu)
  Ortak kurallar: `racecraft.py` (geçiş), `pit_plan.py`, `retirement.py`
- What-if tüm yarışı kullanır. Gerçek plan aynen verilirse hiçbir pilotun sonucu değişmemeli; gerçekte çekilen araç geri dönmez; yağmurlu yarış `WetRaceError` (422 `wet_race`) verir
- SC/VSC pit kaybı herkesin yavaşladığı süreyi içermez ve normal pitten pahalı olamaz
- Devam Sim yalnızca başlangıç turuna kadarki turları, sıralama turlarını ve önceki yarışları kullanır. Yarışın devamını tahmine sızdırma
- Oyun Modu varsayılan olarak kapalı; kapalıyken sonuçlar birebir aynı kalmalı. Emir, kendinden önceki turları değiştiremez; arayüz geleceği göstermemeli. Bastır/Koru güçleri oyun varsayımıdır, ölçüm değildir
- `data/processed/race_history.json`: 93 yarışın özeti, git dışı. Silinirse Devam Sim yalnızca inen yarışlardan öğrenir
- `replay_fill.py`: telemetrisi olmayan bölümlerde araç konumunu tur sürelerinden hesaplar (`estimated: true`)
- `race_story.py`: Hikâye verisi, pit/lastik kayıtlarını pit çıkış turlarına göre okurken düzeltir

Ayarlar 2023–2024 ile seçildi, 2025–2026'daki 37 yarışta ölçüldü (ortalama sıra hatası):

| Yarışın | %1'i | %10'u | %25'i | %50'si | %75'i |
|---|---|---|---|---|---|
| Motor | 2,30 | 2,19 | 1,88 | 1,51 | 1,20 |
| Herkes yerinde kalır | 2,19 | 2,10 | 2,23 | 1,77 | 1,26 |

2025–2026'ya birkaç kez bakıldı; motoru aynı yarışlarla yeniden ayarlama. Temiz sınav: yeni sezonun yarışları:
```powershell
uv run --no-sync --python 3.12 f1-pipeline sync-github --years 2027 --force      # sıralama süreleri
uv run --no-sync --python 3.12 python scripts/measure_engine.py download --year 2027
uv run --no-sync --python 3.12 python scripts/measure_engine.py measure --years 2027 --save data/measure/2027.csv
```
`sync-github` şimdilik yalnızca 2022–2026'yı tanır; yeni sezon için `github_datasets.py`'ye dosya adlarını ekle.

### Arayüz (`apps/web/src`)
- `lib/useTelemetryBuffer.ts`: oynatma tamponu; en son istenen an kazanır, eski yarışın cevabı atılır
- `lib/urlState.ts`: adres çubuğunda yarış, sekme, pilot, tur
- `components/RaceStoryView.tsx` + `charts/`: Hikâye. `charts/StrategyVerdict.tsx`: strateji karar kartı
- `components/GamePanel.tsx`, `lib/gameMode.ts`, `lib/gameSession.ts`: Oyun Modu

### Bilinen eksikler
- İlk turlarda motor "herkes yerinde kalır" tahmininden iyi değil; yağmurlu yarışlarda zayıf
- Devam Sim, Macaristan 2022 tam 67. turdan başlatılırsa çekilen BOT'u geri getiriyor (80 yarışta 7 benzer durum; `continuation.py`)
- What-if'te lastik aşınmasının üst sınırı yok: pitsiz Soft planı 900 saniyeden fazla kaybettiriyor
- Hesaplanan konumlarda gaz, fren ve vites yaklaşık; Kapışma yalnızca gerçek telemetrili turları karşılaştırır
- Telefon düzeni eksik: dar ekranda harita çok küçülüyor, Kapışma seçicileri taşıyor
- İndirmede ilerleme bilgisi yok; canlı yayın sırasında OpenF1 ücretli hesap istiyor, arayüz bunu söylemiyor
- İngilizcede büyük harfler noktalı İ gösteriyor ("PROBABİLİTY")
- `npm audit`: Next üzerinden gelen postcss'te 2 bulgu
- Oyun sırasında sayfa yenilenirse oyun uyarısız kapanıyor
- Denenmedi: `BASLAT.bat` (sunucular açıkken ikinci kez çalıştırmak sorun çıkarabilir), gerçek ekranda oynatma akıcılığı. `scripts/dev.ps1` `.next` klasörünü siler; `next dev` açıkken çalıştırma

## Sıradaki işler
1. Telefon düzeni ve oynatma akıcılığı (`page.tsx` her karede tüm sayfayı çiziyor)
2. İndirme ilerlemesi ve canlı yayın mesajı
3. `BASLAT.bat`'ı dene
4. Yeni sezon yarışları gelince motoru, ayarlarına dokunmadan `scripts/measure_engine.py` ile sına
5. Oyun Modu'na yakıt ve pil (ERS) yönetimi (kullanıcı istedi). Kurallar yıla göre ayrılmalı: 2022–2025'te pilin payı küçük,
   2026'da gücün yaklaşık yarısı elektrikten. Açık veride yakıt ve pil durumu yok: etkiler oyun varsayımı olarak etiketlenmeli,
   Oyun Modu kapalıyken sonuçlar değişmemeli. Kodlamadan önce FIA teknik kurallarındaki sınırları doğrula
6. Yerel AI (Gemma/Qwen, Unsloth) bağlantısı: kullanıcı bunu bilerek EN SONA bıraktı.
   Başlarken `orchestrator.py`'deki `delta_vs_actual_sec` kullanımını ve yeni hata kodlarını kontrol et

Git: özel depo `Scubulls/f1-strategy-sim`. Her push için kullanıcı onayı gerekir.

## Kurallar
- Kullanıcı onayı olmadan dosya veya klasör silme, `git push` yapma
- API anahtarlarını koda, commit'e veya çıktıya yazma (`data/ai_settings.json` git dışı kalmalı)
- Üçüncü taraf F1 verisini depoya ekleme
