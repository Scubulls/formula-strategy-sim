# F1 Strategy Sim — Web Frontend (Phase 2 Blueprint)

Bu klasör, Faz 2'de geliştirilecek **Next.js 15 / React 19 / TypeScript** arayüzünün tasarım tokenlarını (`src/styles/tokens.css`) ve FastAPI yanıt kontratlarını (`src/types/api.ts`) barındırır.

## Planlanan Bileşenler
- **Leaderboard Strip:** 1–20 canlı sıralama, takım renk çubuğu, mini-sektör/lastik rozeti (`tabular-nums`).
- **Radial Telemetry Gauge (SVG):** Dış RPM shift-lights, Throttle/Brake yayları, merkezde hız (`KM/H`), `RPM`, `GEAR`, `DRS`.
- **Track Canvas (60 FPS):** 3 katmanlı pist çizimi, DRS bölgeleri, dinamik izler ve force-directed çarpışmasız pilot etiketleri (`RUSHAM` / `STROCO` çakışmasını çözer).
- **Strategy Lab (Faz 3):** Sürükle-bırak stint zaman çizelgesi, Race Trace grafiği (`uPlot`) ve haritada Gerçek vs. Simüle **Ghost Replay**.
- **AI Race Engineer Drawer (Faz 5):** Lokal Ollama destekli doğal dil simülasyon sohbeti ve yarış içi mühendislik brifing kartları.

## Faz 2 Kurulum Notu
```powershell
cd apps/web
npm install
npm run dev
```
