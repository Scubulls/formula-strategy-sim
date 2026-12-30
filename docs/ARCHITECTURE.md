# F1 Strategy Sim — Sistem Mimarisi ve Teknik Tasarım

Bu doküman, **F1 Strategy Sim** platformunun uçtan uca mimarisini, matematiksel yarış simülasyon modelini, çift katmanlı yapay zekâ tasarımını ve 60 FPS yayın seviyesindeki (broadcast-grade) arayüz spesifikasyonunu tanımlar.

---

## 1. Uçtan Uca Veri Akışı

1. **Veri Toplama (`packages/data-pipeline`):**
   - **FastF1** (birincil): Resmi F1 zamanlama, telemetri (`Speed`, `RPM`, `nGear`, `Throttle`, `Brake`, `DRS`), konum (`X, Y, Z`), viraj koordinatları ve pist dönüş açısı (`circuit_info.rotation`).
   - **OpenF1** (zenginleştirme / Faz 2+): Gerçek takım radyosu ses kayıtları (`team_radio`), canlı seans olayları ve stint güncellemeleri.
   - **Jolpica-F1** (tarihsel): Ergast devamı olarak sezon puanları ve kariyer istatistikleri.
2. **Lakehouse Depolama (`data/processed/{race_id}/`):**
   - Tüm yüksek hacimli tablolar kolon bazlı **Apache Parquet** formatında saklanır.
   - **DuckDB**, bellek içi (`:memory:`) sorgu motoru olarak Parquet dosyalarını diske dokunup tüm dosyayı RAM'e yüklemeden milisaniye seviyesinde sorgular.
3. **API Ağ Geçidi (`apps/api`):**
   - **FastAPI** üzerinden REST (ve Faz 2+ için WebSocket replay akışı) ile frontend ve AI orkestratörüne tip güvenli JSON yanıtları sunar.
4. **Görselleştirme (`apps/web`):**
   - Next.js 15 / React 19 + TypeScript + Tailwind CSS + HTML5 Canvas / D3.js / uPlot.

---

## 2. Yarış Stratejisi Simülasyon Motoru (Matematiksel Model)

### 2.1 Tur Zamanı Ayrıştırma Denklemi

Her pilotun $l$. turdaki tur zamanı şu bileşenlerin toplamıdır:

$$T_{\text{lap}}(l) = T_{\text{base}} + \Delta_{\text{fuel}}(l) + \Delta_{\text{tyre}}(c, a) + \Delta_{\text{track}}(l) + \Delta_{\text{traffic}}(l) + \Delta_{\text{pit}}(l) + \Delta_{\text{driver/car}} + \varepsilon$$

- **Yakıt Etkisi ($\Delta_{\text{fuel}}$):** Yakıt yanması kaynaklı doğrusal hızlanma. Varsayılan fiziksel ön bilgi (prior) `fuel_effect_sec_per_lap = 0.055 sn/tur` olarak sabitlenir (`(total_laps - l) * 0.055`). Böylece yakıt etkisi ile pist evrimi arasındaki eşdoğrusallık (collinearity) engellenir.
- **Lastik Modeli ($\Delta_{\text{tyre}}$):** Bileşik ($c \in \{\text{SOFT, MEDIUM, HARD}\}$) ve lastik yaşı ($a$) fonksiyonu:
  $$\Delta_{\text{tyre}}(c, a) = b_c + d_{1,c} \cdot (a - 1) + d_{2,c} \cdot \max(0, a - a_{\text{cliff}, c})^2$$
  - $b_c$: Çapa bileşiğe (en çok kullanılan bileşik, genellikle `MEDIUM`) göre temel hız farkı.
  - $d_{1,c} \ge 0$: Doğrusal aşınma eğimi (`sn/tur`).
  - $d_{2,c} \ge 0$: Stint sonu uçurum (cliff) terimi.
- **Pist Evrimi ($\Delta_{\text{track}}$):** Pistin kauçuklanmasıyla (rubbering-in) zamanla oluşan genel hızlanma eğimi.
- **Kirli Hava ve Geçiş Eşiği ($\Delta_{\text{traffic}}$):** Faz 3'te araç öndekine `< 1.2 sn` yaklaştığında `+0.2–0.5 sn/tur` kirli hava cezası eklenir. Geçiş için pist bazlı **Overtake Delta** eşiğinin (örn. Monako `2.5 sn`, Macaristan `1.2 sn`, Bahreyn/Monza `0.6 sn`) aşılması gerekir; aksi halde araç DRS treninde kalır.
- **Pit Stop Kaybı ($\Delta_{\text{pit}}$):**
  - Yeşil bayrak (Green): Gözlenen `(lap_in + lap_out) - 2 * local_clean_pace` medyanı (varsayılan prior `21.5 sn`).
  - VSC: ~%37 indirim (prior `13.5 sn`).
  - Safety Car (SC): ~%51 indirim (prior `10.5 sn`).

### 2.2 Faz 1 Robust Kalibrasyon Yöntemi

`packages/data-pipeline/src/f1_data_pipeline/calibration.py`:
- Sadece temiz yeşil bayrak turlarını seçer (`LapNumber > 1`, `TrackStatus == "1"`, pit giriş/çıkış hariç, `IsAccurate == True`).
- Pilot bazlı medyan mutlak sapma / `%107` eşiği ile pist dışı taşma (off-track) ve aşırı yavaş turları eler.
- `scipy.optimize.least_squares(..., loss="soft_l1")` ile sürücü hız farklarını, bileşik ofsetlerini, doğrusal + kuadratik lastik aşınmasını ve pist evrimini aynı anda tahmin eder.
- Model uyum kalitesini `lap_time_mae_sec`, `lap_time_rmse_sec`, `r2_score` ve `clean_lap_count` olarak `calibration.json` dosyasına yazar.

### 2.3 Monte Carlo Belirsizlik Motoru (Faz 3–4)

NumPy / Numba ile vektörize edilen çekirdek, **5.000 yarış simülasyonunu `< 1.0 sn`** içinde koşturmayı hedefler. Pit süresi varyansı, lastik cliff sapması, Safety Car olasılığı ve geçiş başarı olasılığı dağılımlarından örnekleme yaparak strateji bazlı `P1..P20` bitiş olasılık matrisi üretir.

---

## 3. Çift Katmanlı Yapay Zekâ Mimarisi

### Katman 1 — Sayısal ML & Oyun Teorisi (`packages/ml-models`)
- **Lastik Degradasyon Tahmincisi:** Pist sıcaklığı, asfalt pürüzlülüğü, bileşik ve stint yaşına dayalı regresyon modeli (LightGBM / XGBoost).
- **Geçiş Olasılığı Sınıflandırıcısı:** Lastik yaşı farkı, DRS durumu, pist overtake indeksi ve hız farkından geçiş olasılığı tahmini.
- **Reaktif Rakip Stratejist (Faz 4+):** Kullanıcının erken pit hamlesine undercut savunmasıyla karşılık verebilen kural/RL tabanlı rakip ajanlar.

### Katman 2 — Lokal Ollama LLM Yarış Mühendisi (`packages/ai-engineer`)
- **Sağlayıcı:** Lokal **Ollama** (`OLLAMA_BASE_URL=http://localhost:11434`, varsayılan model `qwen2.5:7b`), tamamen sıfır API maliyetli.
- **Sıfır Halüsinasyon Kuralı:** LLM hiçbir tur zamanı, pit kaybı veya bitiş yüzdesini doğrudan tahmin etmez.
- **Araç Çağrısı (Tool Calling) Sözleşmesi:**
  - `get_race_calibration(race_id)` — Kalibre edilmiş fiziksel parametreleri okur.
  - `compare_drivers(race_id, driver_a, driver_b)` — Pilot pace/stint farklarını çeker.
  - `run_what_if_simulation(race_id, driver, strategy_overrides, monte_carlo_runs)` — Simülasyon motorunu tetikler ve gerçek dağılımı yorumlar.
- **Çevrimdışı Dayanıklılık:** Ollama çalışmıyorsa sistem hata vermez; `/api/v1/ai/status` `available: false` döner ve tüm veri/simülasyon özellikleri kesintisiz çalışır.

---

## 4. Yayın Seviyesinde Arayüz Tasarımı (Faz 2 Hedefi)

Resmi F1 Live Timing / F1TV Driver Tracker düzeninden ilham alır ve belirgin UX sorunlarını çözer:

1. **60 FPS Canvas & Ref Mimarisi:** Yüksek frekanslı telemetri verileri React state ağacını her karede yeniden render etmek yerine `requestAnimationFrame` + ref/TypedArray tamponları ile doğrudan Canvas/SVG üzerine çizilir (`< 16 ms` frame time).
2. **Çarpışmasız Pilot Etiketleri:** Resmi yayında görülen `RUSHAM` / `STROCO` çakışmasını önlemek için pist normal vektörü boyunca offset + force-directed çarpışma çözme algoritması ve leader line kullanılır.
3. **3 Katmanlı Pist Çizimi:** Asfalt gövde + sektör/mini-sektör rengi (Mor/Yeşil/Sarı) + kesikli neon yeşil DRS bölgeleri ve viraj numaraları (`T1`–`Tn`).
4. **Radyal Telemetri Göstergesi (SVG):** Dış RPM/Shift Light yayı, sol Throttle yayı, sağ Brake yayı, ortada `tabular-nums` tipografi ile Hız (`KM/H`), `RPM`, `GEAR` ve `DRS` rozeti.
5. **Ghost Replay & Strategy Timeline (Faz 3):** Gerçek yarış konumu soluk kesikli hayalet nokta, simüle strateji konumu parlak nokta olarak aynı pistte yarışır; alt panelde sürükle-bırak stint editörü ve Race Trace grafiği yer alır.

---

## 5. Doğrulama ve Benchmark Hedefleri

| Metrik | Hedef | Faz |
| :--- | :--- | :--- |
| Sentetik Kalibrasyon Kompound Ofset Hatası | `< 0.15 sn` | Faz 1 (Test edildi) |
| Sentetik Kalibrasyon Degradasyon Eğimi Hatası | `< 0.02 sn/tur` | Faz 1 (Test edildi) |
| Gerçek Yarış Kalibrasyon Tur Zamanı MAE | `< 0.60 sn` (Faz 1 baz model) / `< 0.35 sn` (ML) | Faz 1 / Faz 4 |
| Backtest Yarış Sonu Sıralama MAE | `< 1.0 pozisyon` | Faz 3 |
| 5.000x Monte Carlo Simülasyon Süresi | `< 1.0 sn` | Faz 3–4 |
| Frontend Çerçeve Süresi (20 araç + izler) | `< 16 ms` (60 FPS) | Faz 2 |
