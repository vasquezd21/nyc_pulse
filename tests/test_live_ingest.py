import pytest
import requests


@pytest.mark.live
def test_live_nyc_311_endpoint_schema():
    url = "https://data.cityofnewyork.us/resource/erm2-nwe9.json"
    params = {"$limit": 5, "$order": "created_date DESC"}
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    rows = resp.json()
    assert isinstance(rows, list) and len(rows) > 0
    sample = rows[0]
    for col in ("unique_key", "created_date", "complaint_type"):
        assert col in sample, f"Missing expected 311 column: {col}"


@pytest.mark.live
def test_live_nypd_crashes_endpoint_schema():
    url = "https://data.cityofnewyork.us/resource/h9gi-nx95.json"
    params = {"$limit": 5, "$order": "crash_date DESC"}
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    rows = resp.json()
    assert isinstance(rows, list) and len(rows) > 0
    sample = rows[0]
    for col in ("collision_id", "crash_date", "number_of_persons_injured"):
        assert col in sample, f"Missing expected crash column: {col}"


@pytest.mark.live
def test_live_open_meteo_astoria_schema():
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": 40.7644,
        "longitude": -73.9235,
        "hourly": "temperature_2m,precipitation",
        "temperature_unit": "fahrenheit",
        "forecast_days": 1,
    }
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    payload = resp.json()
    assert "hourly" in payload
    for key in ("time", "temperature_2m", "precipitation"):
        assert key in payload["hourly"] and len(payload["hourly"][key]) > 0
