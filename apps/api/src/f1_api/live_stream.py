"""Rate-limit-safe OpenF1 Live Timing Tower, Mini-Sectors, Weather, Race Control & Team Radio."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from f1_data_pipeline import OpenF1Client


def _parse_dt(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except ValueError:
        return None


class OpenF1LiveService:
    """Aggregates OpenF1 endpoints into a broadcast-ready live timing tower snapshot."""

    def __init__(self, client: OpenF1Client | None = None) -> None:
        self.client = client or OpenF1Client(min_interval_sec=0.45)

    async def get_snapshot(self, session_key: int | str = "latest") -> dict[str, Any]:
        sess_rows = await self.client.get_sessions(session_key=session_key)
        if not sess_rows:
            raise FileNotFoundError(f"OpenF1 session '{session_key}' not found.")
        sess = sess_rows[0]
        sk = int(sess["session_key"])

        now = datetime.now(UTC)
        d_start = _parse_dt(sess.get("date_start"))
        d_end = _parse_dt(sess.get("date_end"))
        is_live_now = bool(d_start and d_end and d_start <= now <= d_end)
        ttl_fast = 8.0 if is_live_now else 60.0

        # Sequential paced calls respect OpenF1's strict rate limit and hit TTL cache
        drivers_raw = await self.client.get_drivers(sk)
        pos_raw = await self.client.get_position(sk, ttl_sec=ttl_fast)
        intervals_raw = await self.client.get_intervals(sk, ttl_sec=ttl_fast)
        laps_raw = await self.client.get_laps(sk, ttl_sec=ttl_fast)
        stints_raw = await self.client.get_stints(sk, ttl_sec=ttl_fast * 2)
        weather_raw = await self.client.get_weather(sk, ttl_sec=ttl_fast * 2)
        rc_raw = await self.client.get_race_control(sk, ttl_sec=ttl_fast)
        radio_raw = await self.client.get_team_radio(sk, ttl_sec=ttl_fast * 2)

        # Latest position per driver
        latest_pos: dict[int, int] = {}
        for p in pos_raw:
            dn = p.get("driver_number")
            if dn is not None and p.get("position") is not None:
                latest_pos[int(dn)] = int(p["position"])

        # Latest gap/interval per driver
        latest_int: dict[int, dict[str, Any]] = {}
        for iv in intervals_raw:
            dn = iv.get("driver_number")
            if dn is not None:
                latest_int[int(dn)] = iv

        # Latest lap with valid timing/segments per driver
        latest_lap: dict[int, dict[str, Any]] = {}
        for lp in laps_raw:
            dn = lp.get("driver_number")
            if dn is None:
                continue
            d_i = int(dn)
            prev = latest_lap.get(d_i)
            if prev is None or int(lp.get("lap_number") or 0) >= int(prev.get("lap_number") or 0):
                latest_lap[d_i] = lp

        # Latest stint per driver
        latest_stint: dict[int, dict[str, Any]] = {}
        for st in stints_raw:
            dn = st.get("driver_number")
            if dn is None:
                continue
            d_i = int(dn)
            prev = latest_stint.get(d_i)
            if prev is None or int(st.get("stint_number") or 0) >= int(prev.get("stint_number") or 0):
                latest_stint[d_i] = st

        drv_map: dict[int, dict[str, Any]] = {}
        tower: list[dict[str, Any]] = []
        for idx, d in enumerate(drivers_raw):
            dnum = int(d["driver_number"])
            color = str(d.get("team_colour") or "9CA3AF").strip().lstrip("#")
            if len(color) != 6:
                color = "9CA3AF"
            hex_color = f"#{color.upper()}"
            drv_map[dnum] = {
                "driver": str(d.get("name_acronym") or dnum).upper(),
                "team_color": hex_color,
                "full_name": str(d.get("full_name") or ""),
            }
            lp = latest_lap.get(dnum, {})
            iv = latest_int.get(dnum, {})
            st = latest_stint.get(dnum, {})
            lap_num = int(lp.get("lap_number") or 0)
            lap_start = int(st.get("lap_start") or 1)
            tyre_age = max(1, lap_num - lap_start + 1 + int(st.get("tyre_age_at_start") or 0)) if lap_num else 1
            tower.append(
                {
                    "position": latest_pos.get(dnum, idx + 1),
                    "driver_number": dnum,
                    "driver": str(d.get("name_acronym") or dnum).upper(),
                    "full_name": str(d.get("full_name") or ""),
                    "team": str(d.get("team_name") or ""),
                    "team_color": hex_color,
                    "headshot_url": d.get("headshot_url"),
                    "gap_to_leader": iv.get("gap_to_leader"),
                    "interval": iv.get("interval"),
                    "compound": str(st.get("compound") or "UNKNOWN").upper(),
                    "tyre_age": tyre_age,
                    "lap_number": lap_num,
                    "last_lap_sec": lp.get("lap_duration"),
                    "sector_1": lp.get("duration_sector_1"),
                    "sector_2": lp.get("duration_sector_2"),
                    "sector_3": lp.get("duration_sector_3"),
                    "segments_sector_1": lp.get("segments_sector_1") or [],
                    "segments_sector_2": lp.get("segments_sector_2") or [],
                    "segments_sector_3": lp.get("segments_sector_3") or [],
                    "speed_trap_kmh": lp.get("st_speed"),
                }
            )

        tower.sort(key=lambda r: (r["position"], r["driver_number"]))

        weather = weather_raw[-1] if weather_raw else None
        rc_events = [
            {
                "date": r.get("date"),
                "lap": r.get("lap_number"),
                "category": r.get("category"),
                "flag": r.get("flag"),
                "message": r.get("message"),
                "scope": r.get("scope"),
            }
            for r in rc_raw[-12:][::-1]
        ]
        radios = [
            {
                "date": r.get("date"),
                "driver_number": r.get("driver_number"),
                "driver": drv_map.get(int(r["driver_number"]), {}).get("driver", str(r.get("driver_number"))),
                "team_color": drv_map.get(int(r["driver_number"]), {}).get("team_color", "#94A3B8"),
                "recording_url": r.get("recording_url"),
            }
            for r in radio_raw[-10:][::-1]
            if r.get("recording_url")
        ]

        return {
            "session": {
                "session_key": sk,
                "year": sess.get("year"),
                "country_name": sess.get("country_name"),
                "location": sess.get("location"),
                "circuit_short_name": sess.get("circuit_short_name"),
                "session_name": sess.get("session_name"),
                "session_type": sess.get("session_type"),
                "date_start": sess.get("date_start"),
                "date_end": sess.get("date_end"),
            },
            "is_live_now": is_live_now,
            "mode_label": "LIVE STREAM" if is_live_now else "LATEST COMPLETED SESSION",
            "fetched_at_utc": now.isoformat(),
            "timing_tower": tower,
            "weather": weather,
            "race_control": rc_events,
            "team_radio": radios,
        }

    async def get_driver_telemetry(self, session_key: int, driver_number: int) -> dict[str, Any]:
        sess_rows = await self.client.get_sessions(session_key=session_key)
        if not sess_rows:
            return {"session_key": session_key, "driver_number": driver_number, "samples": []}
        d_end = _parse_dt(sess_rows[0].get("date_end")) or datetime.now(UTC)
        ref_end = min(datetime.now(UTC), d_end)
        ref_start = ref_end - timedelta(seconds=30)
        car = await self.client.get_car_data(
            session_key,
            driver_number=driver_number,
            date_gte=ref_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            date_lte=ref_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            ttl_sec=10.0,
        )
        return {
            "session_key": session_key,
            "driver_number": driver_number,
            "samples": car[-40:],
        }
