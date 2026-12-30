# F1 Strategy Sim — Veri Şemaları ve API Kontratları

Her işlenmiş seans `data/processed/{race_id}/` klasörü altında saklanır (ör. `2022_hungary_R`).

---

## 1. Dizin Yapısı ve Dosya Şemaları

### `session_meta.json`
| Alan | Tip | Açıklama |
| :--- | :--- | :--- |
| `race_id` | `string` | Benzersiz kimlik (`{year}_{gp_slug}_{session_type}`) |
| `year` | `int` | Sezon yılı |
| `gp` | `string` | Grand Prix adı |
| `session_type` | `string` | `"R"`, `"Q"`, `"S"`, vb. |
| `event_name` | `string` | Resmi etkinlik adı |
| `circuit_name` | `string` | Pist / lokasyon adı |
| `total_laps` | `int` | Toplam tur sayısı |
| `driver_count` | `int` | Pilot sayısı |
| `telemetry_hz` | `float` | Yeniden örnekleme frekansı (varsayılan `2.0`) |
| `rotation_deg` | `float` | Pist kanonik döndürme açısı |
| `bounds` | `object` | `{min_x, max_x, min_y, max_y, width, height, scale}` |
| `session_duration_sec` | `float` | Telemetri zaman ekseni toplam süresi (sn) |
| `has_telemetry` | `bool` | Telemetri Parquet dosyasının üretilip üretilmediği |
| `has_calibration` | `bool` | `calibration.json` dosyasının üretilip üretilmediği |
| `ingested_at_utc` | `string` | ISO-8601 UTC zaman damgası |

### `drivers.parquet`
| Kolon | Tip | Açıklama |
| :--- | :--- | :--- |
| `driver` | `string` | 3 harfli kısaltma (`VER`, `ALO`, `LEC`) |
| `driver_number` | `string` | Araç numarası |
| `full_name` | `string` | Pilot tam adı |
| `team` | `string` | Takım adı |
| `team_color` | `string` | `#RRGGBB` formatında takım rengi |
| `grid_position` | `int64` (nullable) | Başlangıç pozisyonu |
| `finish_position` | `int64` (nullable) | Bitiş pozisyonu |
| `status` | `string` | Bitiş / yarış dışı durumu |

### `track_geometry.parquet`
| Kolon | Tip | Açıklama |
| :--- | :--- | :--- |
| `point_index` | `int64` | Sıralı pist noktası indeksi |
| `x`, `y`, `z` | `float64` | Döndürülmüş gerçek metre/koordinat değerleri |
| `distance` | `float64` | Start-finish çizgisinden kümülatif mesafe (m) |
| `norm_x`, `norm_y` | `float64` | En-boy oranı korunmuş `[0, 1]` normalize koordinat |
| `sector_hint` | `int64` | Yaklaşık sektör (1, 2 veya 3) |
| `drs_active` | `bool` | Referans hızlı turda DRS açık mı |

### `corners.parquet`
| Kolon | Tip | Açıklama |
| :--- | :--- | :--- |
| `number` | `int64` | Viraj numarası |
| `letter` | `string` | Varsa alt harf (`""`, `"A"`, `"B"`) |
| `x`, `y` | `float64` | Döndürülmüş viraj koordinatı |
| `norm_x`, `norm_y` | `float64` | Normalize `[0, 1]` koordinat |
| `distance` | `float64` | Start-finish mesafesi (m) |
| `angle` | `float64` | Pist etiketi yerleşim açısı |

### `laps.parquet`
| Kolon | Tip | Açıklama |
| :--- | :--- | :--- |
| `Driver` | `string` | Pilot kodu |
| `Team` | `string` | Takım adı |
| `LapNumber` | `int64` | Tur numarası |
| `Stint` | `int64` | Stint numarası |
| `Compound` | `string` | Lastik bileşiği (`SOFT`, `MEDIUM`, `HARD`, `INTERMEDIATE`, `WET`) |
| `TyreLife` | `float64` | Lastik yaşı (tur) |
| `LapTimeSeconds` | `float64` | Tur zamanı (sn) |
| `Sector1Seconds`, `Sector2Seconds`, `Sector3Seconds` | `float64` | Sektör süreleri (sn) |
| `LapStartSeconds` | `float64` | Seans başından tur başlangıcına (sn) |
| `Position` | `float64` | Tur sonu sıralaması |
| `TrackStatus` | `string` | FIA pist durumu kodu (`"1"`=Green, `"4"`=SC, `"6"`/`"7"`=VSC) |
| `IsPitIn`, `IsPitOut` | `bool` | Pit giriş/çıkış turu bayrakları |
| `IsAccurate` | `bool` | FastF1 zamanlama doğruluk bayrağı |

### `stints.parquet`
| Kolon | Tip | Açıklama |
| :--- | :--- | :--- |
| `Driver` | `string` | Pilot kodu |
| `Team` | `string` | Takım adı |
| `Stint` | `int64` | Stint numarası |
| `Compound` | `string` | Lastik bileşiği |
| `StartLap`, `EndLap`, `LapCount` | `int64` | Stint aralığı ve uzunluğu |
| `StartTyreLife` | `float64` | Stint başlangıcındaki lastik yaşı |

### `telemetry.parquet`
| Kolon | Tip | Açıklama |
| :--- | :--- | :--- |
| `session_time_sec` | `float64` | Tek tip zaman ızgarası (`0, 0.5, 1.0, ...`) |
| `driver` | `string` | Pilot kodu |
| `x`, `y`, `z` | `float64` | Döndürülmüş ve spline-interpolasyonlu konum |
| `norm_x`, `norm_y` | `float64` | Normalize `[0, 1]` harita konumu |
| `speed` | `float64` | Araç hızı (`km/h`, `>= 0`) |
| `rpm` | `float64` | Motor devri |
| `gear` | `int64` | Vites (`0..8`) |
| `throttle` | `float64` | Gaz yüzdesi (`0..100`) |
| `brake` | `int64` | Fren durumu (`0` veya `1`) |
| `drs` | `int64` | Ham DRS durum kodu |
| `drs_active` | `bool` | DRS açık mı (`drs in {10, 12, 14}`) |

### `weather.parquet` & `race_control.parquet`
- `weather.parquet`: `session_time_sec`, `air_temp`, `track_temp`, `humidity`, `pressure`, `rainfall`, `wind_direction`, `wind_speed`.
- `race_control.parquet`: `session_time_sec`, `lap`, `category`, `message`, `flag`, `scope`, `sector`.

### `calibration.json`
`RaceCalibration` Pydantic modelinin serileştirilmiş hali:
- `base_lap_time_sec` (`float`)
- `anchor_compound` (`string`)
- `fuel_effect_sec_per_lap` (`float`)
- `track_evolution_sec_per_lap` (`float`)
- `overtake_delta_sec` (`float`)
- `compounds` (`list[CompoundModel]`)
- `pit_loss` (`PitLossEstimate`)
- `driver_residuals` (`list[DriverPaceResidual]`)
- `fit_metrics` (`CalibrationFitMetrics`: `lap_time_mae_sec`, `lap_time_rmse_sec`, `r2_score`, `clean_lap_count`)

---

## 2. REST API Kontratı Örnekleri

### `GET /api/v1/races/{race_id}/telemetry/frame?t=120.5`
```json
{
  "race_id": "2022_hungary_R",
  "requested_time_sec": 120.5,
  "actual_time_sec": 120.5,
  "drivers": [
    {
      "driver": "VER",
      "session_time_sec": 120.5,
      "x": 1234.5,
      "y": -567.2,
      "z": 241.0,
      "norm_x": 0.42,
      "norm_y": 0.31,
      "speed": 268.4,
      "rpm": 11420.0,
      "gear": 7,
      "throttle": 100.0,
      "brake": 0,
      "drs": 0,
      "drs_active": false
    }
  ]
}
```

### `GET /api/v1/ai/status`
```json
{
  "available": false,
  "base_url": "http://localhost:11434",
  "model": "qwen2.5:7b",
  "installed_models": [],
  "error": "Ollama server is not reachable"
}
```
