"""Official US weather briefing for Digital Orbit, sourced from NOAA/National Weather Service.

This is a representative multi-region sample, not a claim to cover every US state.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE = "https://api.weather.gov"
HEADERS = {
    "User-Agent": "DigitalOrbitWeatherBriefing/1.0 (news automation; contact: channel owner)",
    "Accept": "application/geo+json, application/ld+json",
}

# Representative locations across the US. Temperatures are explicitly labelled
# as station observations when available, otherwise as forecast values.
CITIES = [
    ("Seattle", "WA", 47.6062, -122.3321),
    ("Sacramento", "CA", 38.5816, -121.4944),
    ("Denver", "CO", 39.7392, -104.9903),
    ("Dallas", "TX", 32.7767, -96.7970),
    ("Minneapolis", "MN", 44.9778, -93.2650),
    ("Chicago", "IL", 41.8781, -87.6298),
    ("Atlanta", "GA", 33.7490, -84.3880),
    ("Miami", "FL", 25.7617, -80.1918),
    ("New York City", "NY", 40.7128, -74.0060),
    ("Boston", "MA", 42.3601, -71.0589),
]

STATE_FIPS = {
    "01":"AL","02":"AK","04":"AZ","05":"AR","06":"CA","08":"CO","09":"CT","10":"DE",
    "11":"DC","12":"FL","13":"GA","15":"HI","16":"ID","17":"IL","18":"IN","19":"IA",
    "20":"KS","21":"KY","22":"LA","23":"ME","24":"MD","25":"MA","26":"MI","27":"MN",
    "28":"MS","29":"MO","30":"MT","31":"NE","32":"NV","33":"NH","34":"NJ","35":"NM",
    "36":"NY","37":"NC","38":"ND","39":"OH","40":"OK","41":"OR","42":"PA","44":"RI",
    "45":"SC","46":"SD","47":"TN","48":"TX","49":"UT","50":"VT","51":"VA","53":"WA",
    "54":"WV","55":"WI","56":"WY","60":"AS","66":"GU","69":"MP","72":"PR","78":"VI",
}

def _get(url):
    response = requests.get(url, headers=HEADERS, timeout=18)
    response.raise_for_status()
    return response.json()

def _f_to_c(value):
    return round((value - 32) * 5 / 9)

def _temperature_observation(stations_url):
    data = _get(stations_url)
    features = data.get("features") or []
    for feature in features[:3]:
        station_url = feature.get("id")
        if not station_url:
            continue
        try:
            latest = _get(station_url.rstrip("/") + "/observations/latest")
            props = latest.get("properties") or {}
            temp = (props.get("temperature") or {}).get("value")
            if temp is not None:
                return {
                    "fahrenheit": round(temp * 9 / 5 + 32),
                    "celsius": round(temp),
                    "timestamp": props.get("timestamp"),
                    "station": (latest.get("id") or "").rstrip("/").split("/")[-1],
                    "source_type": "observed",
                }
        except Exception:
            continue
    return None

def _city_weather(city):
    name, state, lat, lon = city
    point = _get(f"{BASE}/points/{lat},{lon}")
    props = point.get("properties") or {}
    forecast_url = props.get("forecast")
    stations_url = props.get("observationStations")
    if not forecast_url:
        raise RuntimeError(f"No NWS forecast endpoint for {name}, {state}")
    forecast = _get(forecast_url)
    periods = (forecast.get("properties") or {}).get("periods") or []
    observation = None
    if stations_url:
        try:
            observation = _temperature_observation(stations_url)
        except Exception:
            observation = None
    first_periods = []
    for period in periods[:4]:
        first_periods.append({
            "name": period.get("name"),
            "temperature": period.get("temperature"),
            "unit": period.get("temperatureUnit"),
            "short_forecast": period.get("shortForecast"),
            "precipitation_probability": (period.get("probabilityOfPrecipitation") or {}).get("value"),
            "wind": period.get("windSpeed"),
            "start_time": period.get("startTime"),
        })
    current = observation
    if current is None and first_periods:
        p = first_periods[0]
        if p.get("temperature") is not None:
            value = p["temperature"]
            unit = p.get("unit", "F")
            fahrenheit = round(value if unit == "F" else value * 9 / 5 + 32)
            current = {
                "fahrenheit": fahrenheit,
                "celsius": _f_to_c(fahrenheit),
                "timestamp": p.get("start_time"),
                "station": None,
                "source_type": "forecast",
            }
    return {
        "city": name, "state": state, "temperature": current,
        "forecast": first_periods,
        "forecast_url": forecast_url,
    }

def _active_alerts():
    data = _get(f"{BASE}/alerts/active")
    results = []
    for feature in data.get("features") or []:
        p = feature.get("properties") or {}
        event = (p.get("event") or "").strip()
        severity = (p.get("severity") or "Unknown").strip()
        if not event:
            continue
        same_codes = ((p.get("geocode") or {}).get("SAME") or [])
        states = sorted({
            STATE_FIPS.get(str(code)[1:3] if len(str(code)) >= 6 else str(code)[:2])
            for code in same_codes if len(str(code)) >= 2
            and STATE_FIPS.get(str(code)[1:3] if len(str(code)) >= 6 else str(code)[:2])
        })
        results.append({
            "event": event,
            "severity": severity,
            "urgency": p.get("urgency"),
            "certainty": p.get("certainty"),
            "headline": p.get("headline") or event,
            "area": p.get("areaDesc") or "Affected area not specified",
            "states": states,
            "effective": p.get("effective"),
            "expires": p.get("expires"),
            "instruction": p.get("instruction"),
            "url": feature.get("id") or "https://www.weather.gov/",
        })
    rank = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}
    results.sort(key=lambda x: (
        rank.get(x["severity"], 4),
        0 if "warning" in x["event"].lower() else 1,
        x["event"]
    ))
    return results

def build_weather_briefing(output_dir="output_videos"):
    """Return structured NWS weather data and a concise English Short script."""
    errors = []
    city_rows = []
    for city in CITIES:
        try:
            row = _city_weather(city)
            if row.get("temperature"):
                city_rows.append(row)
        except Exception as exc:
            errors.append(f"{city[0]}, {city[1]}: {str(exc)[:160]}")
    if len(city_rows) < 4:
        raise RuntimeError(
            f"Weather briefing skipped: only {len(city_rows)} city observations/forecasts succeeded."
        )

    alerts = []
    try:
        alerts = _active_alerts()
    except Exception as exc:
        errors.append("Active alerts unavailable: " + str(exc)[:180])

    now = datetime.now(timezone.utc)
    observed = [x for x in city_rows if x["temperature"]["source_type"] == "observed"]
    basis = observed if len(observed) >= 3 else city_rows
    coldest = min(basis, key=lambda x: x["temperature"]["fahrenheit"])
    warmest = max(basis, key=lambda x: x["temperature"]["fahrenheit"])

    # Keep the spoken alert list concise and only mention alerts returned by NWS.
    priority_alerts = [
        x for x in alerts
        if x["severity"] in ("Extreme", "Severe", "Moderate")
        and any(term in x["event"].lower() for term in (
            "warning", "watch", "advisory"
        ))
    ][:1]

    alert_line = ""
    if priority_alerts:
        alert = priority_alerts[0]
        state_text = ", ".join(alert["states"][:2]) if alert["states"] else alert["area"][:55]
        alert_line = f' NWS alert: {alert["event"]} for {state_text}.'
    else:
        alert_line = " No severe or moderate warning appeared in the active-alert check."

    forecast_bits = []
    for row in city_rows:
        for period in row["forecast"][:2]:
            desc = (period.get("short_forecast") or "").strip()
            if desc and re.search(r"rain|snow|storm|thunder|wind|flood|ice", desc, re.I):
                forecast_bits.append(f'{row["city"]}: {desc}')
                break
        if len(forecast_bits) >= 1:
            break
    forecast_line = ""
    if forecast_bits:
        forecast_line = " Next forecast: " + forecast_bits[0] + "."

    spotlights = []
    for row in (city_rows[1:4]):
        temp = row["temperature"]["fahrenheit"]
        spotlights.append(f'{row["city"]} is {temp} degrees')
    spotlight_line = " " + "; ".join(spotlights) + "." if spotlights else ""

    source_summary = [
        f"Briefing generated at {now.isoformat()}.",
        "Temperatures are a sample from ten representative US cities, not all fifty states.",
    ]
    for row in city_rows:
        temp = row["temperature"]
        label = "observed" if temp["source_type"] == "observed" else "forecast fallback"
        source_summary.append(
            f'{row["city"]}, {row["state"]}: {temp["fahrenheit"]} degrees Fahrenheit '
            f'({temp["celsius"]} Celsius), {label}.'
        )
        for period in row["forecast"][:3]:
            if period.get("short_forecast"):
                source_summary.append(
                    f'{row["city"]}, {row["state"]}, {period.get("name")}: '
                    f'{period.get("short_forecast")}; temperature {period.get("temperature")} '
                    f'{period.get("unit")}; precipitation chance '
                    f'{period.get("precipitation_probability")} percent.'
                )
    for alert in alerts[:30]:
        source_summary.append(
            f'ALERT: {alert["event"]}; severity {alert["severity"]}; '
            f'areas {alert["area"]}; states {",".join(alert["states"])}; '
            f'expires {alert["expires"]}; {alert["headline"]}.'
        )

    temp_line = (
        f'Across our {len(city_rows)}-city US sample, readings range from '
        f'{coldest["temperature"]["fahrenheit"]} degrees in {coldest["city"]}, '
        f'{coldest["state"]}, to {warmest["temperature"]["fahrenheit"]} degrees in '
        f'{warmest["city"]}, {warmest["state"]}.'
    )
    script = (
        "Here is your United States weather briefing. "
        + temp_line + spotlight_line + alert_line + forecast_line
        + " These are selected city readings, not all fifty states. "
        + "Check your county alert before travelling. "
        + "For clear US news and weather updates, subscribe to Digital Orbit."
    )
    if len(script.split()) > 85:
        script = (
            "Here is your United States weather briefing. "
            + temp_line + spotlight_line + alert_line
            + " These are selected city readings, not all fifty states. "
            + "Check your county alert before travelling. "
            + "For clear US news and weather updates, subscribe to Digital Orbit."
        )
    if len(script.split()) < 60:
        script = script.replace(
            "Check your county alert before travelling.",
            "Forecasts can change quickly, so check your county alert before travelling."
        )

    headline = f"USA Weather Briefing — {now.strftime('%b %d %Y %H%M UTC')}"
    result = {
        "generated_at": now.isoformat(),
        "headline": headline,
        "script": script,
        "cities": city_rows,
        "alerts": alerts,
        "errors": errors,
        "source": "https://www.weather.gov/",
        "api_source": BASE,
        "coverage_note": f'{len(city_rows)} representative cities across {len({row["state"] for row in city_rows})} states; not a complete 50-state temperature survey.',
    }
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "usa_weather_report.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    report_lines = [
        "DIGITAL ORBIT — USA WEATHER BRIEFING",
        f"Generated: {now.isoformat()}",
        result["coverage_note"],
        "",
        "CITY TEMPERATURES (Fahrenheit / Celsius; observed where available, otherwise forecast fallback)",
    ]
    for row in city_rows:
        t = row["temperature"]
        report_lines.append(
            f'{row["city"]}, {row["state"]}: {t["fahrenheit"]} F / {t["celsius"]} C '
            f'({t["source_type"]})'
        )
        for p in row["forecast"][:3]:
            report_lines.append(
                f'  {p.get("name")}: {p.get("short_forecast")} | '
                f'{p.get("temperature")} {p.get("unit")} | precip {p.get("precipitation_probability")}%'
            )
    report_lines.extend(["", "ACTIVE NWS ALERTS"])
    if alerts:
        for a in alerts[:30]:
            report_lines.append(
                f'{a["event"]} | {a["severity"]} | {a["area"]} | '
                f'States: {",".join(a["states"]) or "see affected area"} | Expires: {a["expires"]}'
            )
    else:
        report_lines.append("No active alerts returned or alert service unavailable.")
    report_lines.extend(["", "SOURCE: https://www.weather.gov/", "API: https://api.weather.gov/"])
    if errors:
        report_lines.extend(["", "DATA WARNINGS"] + errors)
    (out / "usa_weather_report.txt").write_text("\n".join(report_lines), encoding="utf-8")
    return result
