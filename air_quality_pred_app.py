import streamlit as st
import pandas as pd
import numpy as np
import requests
import joblib
import plotly.graph_objects as go
import os
import xgboost as xgb

st.set_page_config(page_title="Prognoza PM2.5", page_icon="🌫️", layout="wide")
st.title("Prognoza jakości powietrza (PM2.5) dla miasta Poznania")
st.caption("Prognoza jest wykonywana rekurencyjnie, dlatego przewidywane wartości mogą różnić się od rzeczywistych pomiarów.")

# Stacje GIOŚ w kolejności: podstawowa, potem zapasowe.
# typ "sensor": id = identyfikator stanowiska PM2,5 (używany bezpośrednio)
# typ "stacja": id = identyfikator stacji (stanowisko PM2,5 jest wyszukiwane automatycznie)
STACJE_GIOS = [
    {"nazwa": "ul. Szwajcarska", "typ": "sensor", "id": 26997},
    {"nazwa": "ul. Hetmańska", "typ": "sensor", "id": 32700},      # stacja 10148
    {"nazwa": "ul. Dąbrowskiego", "typ": "sensor", "id": 20176},   # stacja 944
]
MAX_WIEK_DANYCH_H = 6    # starsze dane uznajemy za brak danych
MIN_POMIAROW_24H = 12    # minimum pomiarów z ostatniej doby, potrzebnych do cechy lag24
DNI_MAX = 7              # prognoza zawsze liczona na tyle dni, suwak tylko ogranicza wyświetlanie

LAT = 52.390879
LON = 16.998053

GIOS_API = "https://api.gios.gov.pl/pjp-api/v1/rest"


@st.cache_resource
def wczytaj_model():
    katalog = os.path.dirname(os.path.abspath(__file__))
    model = xgb.XGBRegressor()
    model.load_model(os.path.join(katalog, "model_finalny.json"))
    features = joblib.load(os.path.join(katalog, "features_lista.pkl"))
    return model, features

model, features_lista = wczytaj_model()

# pobieranie danych pogodowych
@st.cache_data(ttl=3600)
def pobierz_prognoze_pogody(lat, lon, dni_wstecz=2, dni_wprzod=7):
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat, "longitude": lon,
        "hourly": "temperature_2m,windspeed_10m,winddirection_10m,"
                   "surface_pressure,pressure_msl,relative_humidity_2m,precipitation",
        "past_days": dni_wstecz,
        "forecast_days": dni_wprzod,
        "timezone": "Europe/Warsaw"
    }
    r = requests.get(url, params=params, timeout=15)
    r.raise_for_status()
    dane = r.json()["hourly"]
    df = pd.DataFrame(dane)
    df["Data"] = pd.to_datetime(df["time"])
    df = df.rename(columns={
        "temperature_2m": "temp_powietrza",
        "windspeed_10m": "fwr_predkosc_wiatru",
        "winddirection_10m": "krwr_kierunek_wiatru",
        "surface_pressure": "ppps_cisnienie_stacja",
        "pressure_msl": "pppm_cisnienie_morze",
        "relative_humidity_2m": "wlgw_wilgotnosc",
        "precipitation": "wo6g_opad_6h",
    })
    return df

# pobieranie danych z GIOŚ
@st.cache_data(ttl=3600)
def pobierz_ostatnie_pm25(sensor_id):
    url = f"{GIOS_API}/data/getData/{sensor_id}"
    r = requests.get(url, timeout=15)
    r.raise_for_status()
    dane = r.json()
    wartosci = dane.get("Lista danych pomiarowych", dane.get("values", []))
    if not wartosci:
        return pd.DataFrame(columns=["Data", "pm25"])
    df = pd.DataFrame(wartosci)

    kol_data = "Data" if "Data" in df.columns else "date"
    kol_wart = "Wartość" if "Wartość" in df.columns else "value"

    df["Data"] = pd.to_datetime(df[kol_data])
    df["pm25"] = pd.to_numeric(df[kol_wart], errors="coerce")
    df = df.dropna(subset=["pm25"]).sort_values("Data")
    return df[["Data", "pm25"]]


def _znajdz_liste(dane):
    """Zwraca listę słowników z odpowiedzi API (niezależnie od dokładnej nazwy klucza)."""
    if isinstance(dane, list):
        return dane
    for klucz, wartosc in dane.items():
        if "lista" in klucz.lower() and isinstance(wartosc, list):
            return wartosc
    for wartosc in dane.values():
        if isinstance(wartosc, list) and wartosc and isinstance(wartosc[0], dict):
            return wartosc
    return []


@st.cache_data(ttl=86400)
def znajdz_sensor_pm25(stacja_id):
    """Zwraca ID stanowiska PM2,5 na danej stacji albo None, jeśli stacja go nie ma."""
    r = requests.get(f"{GIOS_API}/station/sensors/{stacja_id}", timeout=15)
    r.raise_for_status()
    for stanowisko in _znajdz_liste(r.json()):
        tekst = " ".join(str(v) for v in stanowisko.values()).upper().replace(",", ".")
        if "PM2.5" in tekst:
            for klucz, wartosc in stanowisko.items():
                if "identyfikator stanowiska" in klucz.lower() or klucz.lower() in ("id", "sensorid"):
                    return int(wartosc)
    return None


def pobierz_pm25_z_zapasem(stacje, max_wiek_h, min_pomiarow_24h):
    """Próbuje kolejnych stacji, aż któraś dostarczy świeże i wystarczające dane.
    Zwraca (dane, nazwa użytej stacji, lista powodów odrzucenia pozostałych)."""
    powody = []
    teraz_pl = pd.Timestamp.now(tz="Europe/Warsaw").tz_localize(None)

    for stacja in stacje:
        nazwa = stacja["nazwa"]
        try:
            if stacja["typ"] == "sensor":
                sensor_id = stacja["id"]
            else:
                sensor_id = znajdz_sensor_pm25(stacja["id"])
            if sensor_id is None:
                powody.append(f"{nazwa}: brak stanowiska PM2,5")
                continue
            df = pobierz_ostatnie_pm25(sensor_id)
        except Exception as e:
            powody.append(f"{nazwa}: błąd pobierania ({type(e).__name__})")
            continue

        if df.empty:
            powody.append(f"{nazwa}: brak pomiarów")
            continue

        daty = df["Data"]
        if getattr(daty.dt, "tz", None) is not None:
            daty = daty.dt.tz_convert("Europe/Warsaw").dt.tz_localize(None)

        wiek_h = (teraz_pl - daty.max()).total_seconds() / 3600
        if wiek_h > max_wiek_h:
            powody.append(f"{nazwa}: ostatni pomiar sprzed {wiek_h:.0f} h")
            continue

        liczba_24h = int((daty >= teraz_pl - pd.Timedelta(hours=24)).sum())
        if liczba_24h < min_pomiarow_24h:
            powody.append(f"{nazwa}: tylko {liczba_24h} pomiarów z ostatniej doby")
            continue

        return df, nazwa, powody

    return pd.DataFrame(columns=["Data", "pm25"]), None, powody


# cechy z trenowania modelu
def przygotuj_cechy(df_pogoda):
    d = df_pogoda.copy().sort_values("Data").reset_index(drop=True)

    d["wiatr_kier_sin"] = np.sin(np.radians(d["krwr_kierunek_wiatru"]))
    d["wiatr_kier_cos"] = np.cos(np.radians(d["krwr_kierunek_wiatru"]))

    d["fwr_roll6"]   = d["fwr_predkosc_wiatru"].rolling(6, min_periods=1).mean()
    d["fwr_roll24"]  = d["fwr_predkosc_wiatru"].rolling(24, min_periods=1).mean()
    d["temp_roll24"] = d["temp_powietrza"].rolling(24, min_periods=1).mean()
    d["cisza_24h"]   = (d["fwr_predkosc_wiatru"] < 2).rolling(24, min_periods=1).sum()

    d["Rok"] = d["Data"].dt.year
    d["Miesiac"] = d["Data"].dt.month
    d["Dzien"] = d["Data"].dt.day
    d["Godzina"] = d["Data"].dt.hour
    d["Dzien_Tygodnia"] = d["Data"].dt.dayofweek
    d["Dzien_Roku"] = d["Data"].dt.dayofyear
    d["Weekend"] = (d["Dzien_Tygodnia"] >= 5).astype(int)
    d["Godzina_sin"] = np.sin(2 * np.pi * d["Godzina"] / 24)
    d["Godzina_cos"] = np.cos(2 * np.pi * d["Godzina"] / 24)
    d["Miesiac_sin"] = np.sin(2 * np.pi * d["Miesiac"] / 12)
    d["Miesiac_cos"] = np.cos(2 * np.pi * d["Miesiac"] / 12)
    d["DzienTyg_sin"] = np.sin(2 * np.pi * d["Dzien_Tygodnia"] / 7)
    d["DzienTyg_cos"] = np.cos(2 * np.pi * d["Dzien_Tygodnia"] / 7)
    return d

# prognoza za pomocą rekurencji
def prognozuj(model, features_lista, df_cechy, df_pm25_historyczne):
    historia_pm25 = df_pm25_historyczne.set_index("Data")["pm25"].to_dict()

    wyniki = []
    for _, wiersz in df_cechy.iterrows():
        czas_lag = wiersz["Data"] - pd.Timedelta(hours=24)
        lag_val = historia_pm25.get(czas_lag, np.nan)

        wejscie = wiersz.copy()
        wejscie["PM25_lag24"] = lag_val

        X = pd.DataFrame([wejscie[features_lista].astype(float)])
        pred = float(model.predict(X)[0])
        pred = max(pred, 0)  # PM2.5 nie może być ujemne

        wyniki.append({"Data": wiersz["Data"], "PM25_pred": pred})
        historia_pm25[wiersz["Data"]] = pred

    return pd.DataFrame(wyniki)


@st.cache_data(ttl=3600, max_entries=3, show_spinner="Pobieranie danych i obliczanie prognozy na 7 dni...")
def oblicz_prognoze(teraz):
    """Pobiera dane, liczy cechy i prognozę na DNI_MAX dni.
    Wynik jest buforowany (klucz zawiera bieżącą godzinę), więc zmiana suwaka
    nie powoduje ponownych obliczeń."""
    df_pogoda = pobierz_prognoze_pogody(LAT, LON, dni_wprzod=DNI_MAX)
    df_pm25_hist, stacja_pm25, uwagi_stacji = pobierz_pm25_z_zapasem(
        STACJE_GIOS, MAX_WIEK_DANYCH_H, MIN_POMIAROW_24H
    )
    df_cechy = przygotuj_cechy(df_pogoda)
    df_cechy_przyszlosc = df_cechy[df_cechy["Data"] >= teraz].reset_index(drop=True)
    df_prognoza = prognozuj(model, features_lista, df_cechy_przyszlosc, df_pm25_hist)
    return df_prognoza, df_cechy, df_pm25_hist, stacja_pm25, uwagi_stacji


# sidebar z ustawieniami i odświeżaniem
with st.sidebar:
    st.header("Ustawienia")
    dni = st.slider("Ilość dni", 1, DNI_MAX, DNI_MAX)
    st.markdown("---")
    odswiez = st.button("Odśwież dane")

if odswiez:
    st.cache_data.clear()

# czas lokalny (serwery Streamlit Cloud zwykle działają w UTC)
teraz = pd.Timestamp.now(tz="Europe/Warsaw").tz_localize(None).floor("h")

# prognoza na 7 dni liczona raz (potem pobierana z pamięci podręcznej)
df_prognoza_pelna, df_cechy, df_pm25_hist, stacja_pm25, uwagi_stacji = oblicz_prognoze(teraz)
pm25_ok = stacja_pm25 is not None

if pm25_ok:
    if stacja_pm25 != STACJE_GIOS[0]["nazwa"]:
        st.warning(
            f"Stacja podstawowa ({STACJE_GIOS[0]['nazwa']}) nie dostarczyła aktualnych danych, "
            f"użyto pomiarów ze stacji zapasowej: {stacja_pm25}."
        )
    st.caption(f"Źródło pomiarów PM2,5: GIOŚ, Poznań {stacja_pm25}")
else:
    st.error(
        "Żadna ze stacji GIOŚ nie dostarczyła aktualnych danych PM2.5 do policzenia cechy lag24. "
        "Prognoza może być mniej dokładna dla pierwszych 24h."
    )
    with st.expander("Szczegóły"):
        for powod in uwagi_stacji:
            st.write(powod)

# wybór liczby dni: tylko filtrowanie gotowej prognozy (dni kalendarzowe, licząc od dzisiaj)
granica = teraz.normalize() + pd.Timedelta(days=dni)
df_prognoza = df_prognoza_pelna[df_prognoza_pelna["Data"] < granica].copy()

# agregacja do wartości dobowych
df_prognoza["Dzien"] = df_prognoza["Data"].dt.date
prognoza_dobowa = df_prognoza.groupby("Dzien")["PM25_pred"].mean().reset_index()
prognoza_dobowa.columns = ["Data", "PM25_srednia"]

# wyświetlanie wyników
col1, col2 = st.columns([2, 1])

with col1:
    st.subheader("Prognoza godzinowa PM2.5")
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=df_prognoza["Data"], y=df_prognoza["PM25_pred"],
        mode="lines", name="Prognoza PM2.5", line=dict(color="#1f77b4")
    ))
    if pm25_ok:
        fig.add_trace(go.Scatter(
            x=df_pm25_hist["Data"], y=df_pm25_hist["pm25"],
            mode="lines", name=f"Dane rzeczywiste ({stacja_pm25})",
            line=dict(color="black", dash="dash")
        ))
    fig.update_layout(
        xaxis_title="Data", yaxis_title="PM2.5 (µg/m³)",
        height=450, hovermode="x unified"
    )
    st.plotly_chart(fig, use_container_width=True)

with col2:
    st.subheader("Średnie dobowe")
    st.dataframe(
        prognoza_dobowa.style.format({"PM25_srednia": "{:.1f}"}),
        use_container_width=True, hide_index=True
    )

with st.expander("Zobacz surowe dane wejściowe (pogoda + PM2.5)"):
    tabela_pogoda = df_cechy[["Data", "temp_powietrza", "fwr_predkosc_wiatru",
                                "ppps_cisnienie_stacja", "wlgw_wilgotnosc"]]

    if pm25_ok:
        tabela = tabela_pogoda.merge(df_pm25_hist, on="Data", how="outer")
    else:
        tabela = tabela_pogoda.copy()
        tabela["pm25"] = np.nan

    tabela_pelna = tabela.dropna()

    st.dataframe(
        tabela_pelna.sort_values("Data").round(2),
        use_container_width=True, hide_index=True
    )