"""
varpy.data
==========
Funciones para la extracción automática de datos macroeconómicos y financieros
desde el BCRP, Banco Mundial (World Bank), FRED y Yahoo Finance.

Autor : alexsibu09@gmail.com
"""

# ─────────────────────────────────────────────────────────────────────────────
#  Librerías
# ─────────────────────────────────────────────────────────────────────────────
import re
import html
import datetime
import requests
import numpy as np
import pandas as pd
import yfinance as yf
import fredapi as fa

from io import StringIO
from typing import List, Optional, Dict


# ═════════════════════════════════════════════════════════════════════════════
#  1. BCRP  —  Banco Central de Reserva del Perú
# ═════════════════════════════════════════════════════════════════════════════

# Parser universal de fechas (anual, trimestral, mensual y diario)
_MESES_ES = {
    "Ene": "Jan", "Feb": "Feb", "Mar": "Mar", "Abr": "Apr",
    "May": "May", "Jun": "Jun", "Jul": "Jul", "Ago": "Aug",
    "Set": "Sep", "Sep": "Sep", "Oct": "Oct", "Nov": "Nov", "Dic": "Dec",
}


def _parse_bcrp_date(s: str) -> pd.Timestamp:
    """Convierte cadenas de fecha del BCRP a pd.Timestamp."""
    s = s.strip()

    # 1) Anual: '2010'
    if re.fullmatch(r"\d{4}", s):
        return pd.Timestamp(f"{s}-01-01")

    # 2) Trimestral: 'IT.2010', 'IIT.2010', 'IIIT.2010', 'IVT.2010'
    m = re.fullmatch(r"(IV|III|II|I)T\.(\d{2,4})", s)
    if m:
        trimestre_map = {"I": 1, "II": 4, "III": 7, "IV": 10}
        mes  = trimestre_map[m.group(1)]
        anio = int(m.group(2))
        if anio < 100:
            anio += 2000 if anio < 50 else 1900
        return pd.Timestamp(f"{anio}-{mes:02d}-01")

    # Traducir meses español → inglés
    for es, en in _MESES_ES.items():
        s = s.replace(es, en)

    # 3) Diario: '01.Jan.10'
    if re.match(r"\d{2}\.\w{3}\.\d{2}$", s):
        try:
            return pd.to_datetime(s.replace(".", " "), format="%d %b %y")
        except ValueError:
            return pd.to_datetime(s.replace(".", " "), format="mixed", dayfirst=True)

    # 4) Mensual año 4 dígitos: 'Jan.2000'
    if re.match(r"\w{3}\.\d{4}$", s):
        try:
            return pd.to_datetime(s.replace(".", " "), format="%b %Y")
        except ValueError:
            return pd.to_datetime(s.replace(".", " "), format="mixed")

    # 5) Mensual año 2 dígitos: 'Jan.00'
    if re.match(r"\w{3}\.\d{2}$", s):
        try:
            return pd.to_datetime(s.replace(".", " "), format="%b %y")
        except ValueError:
            return pd.to_datetime(s.replace(".", " "), format="mixed")

    # 6) Intento genérico
    return pd.to_datetime(s, dayfirst=True)


def bcrp_fetch(
    series: List[str],
    fecha_inicio: str,
    fecha_fin: str,
    formato: str = "json",
    idioma: str = "ing",
    nombres: Optional[List[str]] = None,
) -> pd.DataFrame:
    """
    Descarga series económicas del API del BCRP.

    Parámetros
    ----------
    series       : list[str]         Códigos de series BCRP.
    fecha_inicio : str               'YYYY-MM-DD' | 'YYYY-MM' | 'YYYY'
    fecha_fin    : str               Mismo formato que fecha_inicio.
    nombres      : list[str], opt    Nombres personalizados de columnas.

    Catálogo de series → https://estadisticas.bcrp.gob.pe/estadisticas/series/ayuda/metadatos

    ⚠ No mezcles series de distinta frecuencia en una misma llamada.
    """
    url_base   = "https://estadisticas.bcrp.gob.pe/estadisticas/series/api/"
    series_str = "-".join(series)
    url        = f"{url_base}{series_str}/csv/{fecha_inicio}/{fecha_fin}/{idioma}"

    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
    except requests.exceptions.RequestException as e:
        raise ConnectionError(f"Error al conectar con el API del BCRP: {e}")

    texto = html.unescape(response.text.replace("<br>", "\n"))
    df    = pd.read_csv(StringIO(texto))

    col_names = ["Fecha"] + (nombres if nombres else series)
    if len(df.columns) != len(col_names):
        raise ValueError(
            f"Se esperaban {len(col_names)} columnas pero el API devolvió {len(df.columns)}.\n"
            "Tip: no mezcles series de distinta frecuencia en una misma llamada."
        )
    df.columns = col_names
    df["Fecha"] = df["Fecha"].astype(str).apply(_parse_bcrp_date)
    df.set_index("Fecha", inplace=True)
    df = df.apply(pd.to_numeric, errors="coerce")

    print(f"✔ BCRP: {len(df)} obs | {df.index.min().date()} → {df.index.max().date()}")
    return df


def bcrp_metadata_url() -> str:
    """Imprime y retorna la URL del catálogo de metadatos del BCRP."""
    url = "https://estadisticas.bcrp.gob.pe/estadisticas/series/ayuda/metadatos"
    print(f"📋 Catálogo BCRP: {url}")
    return url


# ═════════════════════════════════════════════════════════════════════════════
#  2. WORLD BANK  —  Banco Mundial
# ═════════════════════════════════════════════════════════════════════════════

LATAM: List[str] = [
    "ARG", "BOL", "BRA", "CHL", "COL", "ECU",
    "PRY", "PER", "URY", "VEN", "MEX", "GTM",
    "BLZ", "SLV", "HND", "NIC", "CRI", "PAN",
    "CUB", "DOM", "HTI",
]
"""Códigos ISO3 de América Latina y el Caribe."""


def wb_fetch(
    paises: List[str],
    indicadores: List[str],
    año_inicio: int,
    año_fin: int,
    nombres: Optional[Dict[str, str]] = None,
    batch_size: int = 10_000,
) -> pd.DataFrame:
    """
    Descarga indicadores del API del Banco Mundial.

    Parámetros
    ----------
    paises      : list[str]         Códigos ISO3.  Ej: ['PER', 'CHL', 'COL']
    indicadores : list[str]         Ej: ['NY.GDP.MKTP.CD', 'FP.CPI.TOTL.ZG']
    año_inicio  : int
    año_fin     : int
    nombres     : dict, opt         Renombrar indicadores. Ej: {'NY.GDP.MKTP.CD': 'PIB'}

    Catálogo de indicadores → https://databank.worldbank.org/metadataglossary/all/series
    """
    base_url  = "https://api.worldbank.org/v2/country"
    registros = []

    for indicador in indicadores:
        for pais in paises:
            params = {"date": f"{año_inicio}:{año_fin}", "format": "json", "per_page": batch_size}
            url    = f"{base_url}/{pais}/indicator/{indicador}"
            try:
                response = requests.get(url, params=params, timeout=15)
                response.raise_for_status()
            except requests.exceptions.RequestException as e:
                print(f"  ✘ Error {pais} - {indicador}: {e}")
                continue

            json_data = response.json()
            if not isinstance(json_data, list) or len(json_data) < 2 or not json_data[1]:
                print(f"  ✘ Sin datos: {pais} - {indicador}")
                continue

            for obs in json_data[1]:
                registros.append({
                    "Pais":      obs["country"]["value"],
                    "ISO3":      pais.upper(),
                    "Año":       int(obs["date"]),
                    "Indicador": indicador,
                    "Valor":     obs["value"],
                })

    if not registros:
        raise ValueError("No se descargaron datos. Verifica los parámetros.")

    df_long = pd.DataFrame(registros)
    df_wide = df_long.pivot_table(
        index=["Pais", "ISO3", "Año"],
        columns="Indicador",
        values="Valor",
        aggfunc="first",
    ).reset_index()
    df_wide.columns.name = None

    if nombres:
        df_wide.rename(columns=nombres, inplace=True)

    df_wide.sort_values(["Pais", "Año"], inplace=True)
    df_wide.reset_index(drop=True, inplace=True)

    print(f"✔ World Bank: {len(df_wide)} filas | {df_wide['Pais'].nunique()} países "
          f"| {df_wide['Año'].min()} → {df_wide['Año'].max()}")
    return df_wide


def wb_metadata_url() -> str:
    """Imprime y retorna la URL del catálogo del Banco Mundial."""
    url = "https://databank.worldbank.org/metadataglossary/all/series"
    print(f"📋 Catálogo World Bank: {url}")
    return url


# ═════════════════════════════════════════════════════════════════════════════
#  3. FRED  —  Federal Reserve Economic Data
# ═════════════════════════════════════════════════════════════════════════════

def get_fred_data(
    series_codes: List[str],
    series_names: List[str],
    frequency: str,
    api_key: str,
    start_period: str = '2003-1',
    end_period: Optional[str] = None,
) -> pd.DataFrame:
    """
    Descarga series del FRED (Federal Reserve Economic Data).

    Parámetros
    ----------
    series_codes : list[str]   IDs de series.  Ej: ['GDP', 'UNRATE', 'CPIAUCSL']
    series_names : list[str]   Nombres de columnas.  Ej: ['pbi', 'desempleo', 'inflacion']
    frequency    : str         'a' anual | 'q' trimestral | 'm' mensual
    api_key      : str         Tu API key de FRED (https://fred.stlouisfed.org)
    start_period : str         Inicio 'yyyy-m'  (default '2003-1')
    end_period   : str, opt    Fin 'yyyy-m'     (default: mes actual)

    Returns
    -------
    pd.DataFrame  columnas: date + series_names
    """
    if end_period is None:
        end_period = datetime.datetime.now().strftime("%Y-%m")

    fred    = fa.Fred(api_key=api_key)
    df_fred = pd.DataFrame()

    for code, name in zip(series_codes, series_names):
        series = fred.get_series(
            code,
            observation_start=start_period,
            observation_end=end_period,
            frequency=frequency,
        )
        series.name = name
        df_fred = pd.concat([df_fred, series], axis=1)

    df_fred.reset_index(inplace=True)
    df_fred.rename(columns={'index': 'date'}, inplace=True)
    df_fred['date'] = pd.to_datetime(df_fred['date'])

    print(f"✔ FRED: {len(df_fred)} obs | {df_fred['date'].min().date()} → {df_fred['date'].max().date()}")
    return df_fred


def fred_metadata_url() -> str:
    """Imprime y retorna la URL del catálogo de series de FRED."""
    url = "https://fred.stlouisfed.org/categories"
    print(f"📋 Catálogo FRED: {url}")
    return url


# ═════════════════════════════════════════════════════════════════════════════
#  4. YAHOO FINANCE
# ═════════════════════════════════════════════════════════════════════════════

def yf_fetch(
    tickers: List[str],
    names: Optional[List[str]] = None,
    start: str = '2003-01-01',
    end: Optional[str] = None,
    column: str = 'Close',
    frequency: str = '1d',
) -> pd.DataFrame:
    """
    Descarga precios históricos de Yahoo Finance.

    Parámetros
    ----------
    tickers   : list[str]   Tickers.  Ej: ['BVN', 'BAP', 'AAPL']
    names     : list[str]   Nombres de columnas (default = tickers)
    start     : str         Fecha inicio 'yyyy-mm-dd'
    end       : str, opt    Fecha fin    'yyyy-mm-dd'  (default: hoy)
    column    : str         'Close' | 'Open' | 'High' | 'Low' | 'Volume'
    frequency : str         '1d' diario | '1wk' semanal | '1mo' mensual

    Returns
    -------
    pd.DataFrame  columnas: date + names
    """
    if end is None:
        end = datetime.datetime.now().strftime("%Y-%m-%d")
    if names is None:
        names = tickers

    raw = yf.download(tickers, start=start, end=end, interval=frequency, auto_adjust=True)

    if len(tickers) == 1:
        df = raw[[column]].copy()
        df.columns = names
    else:
        df = raw[column].copy()
        df.columns = names

    df.index.name = 'date'
    df.reset_index(inplace=True)
    df['date'] = pd.to_datetime(df['date'])

    print(f"✔ Yahoo Finance: {len(df)} obs | {df['date'].min().date()} → {df['date'].max().date()}")
    return df


def yf_info(ticker: str) -> dict:
    """
    Retorna fundamentales de un ticker: sector, P/E, market cap, beta, etc.

    Parámetros
    ----------
    ticker : str   Ej: 'BAP', 'BVN', 'AAPL'

    Returns
    -------
    dict  con campos clave de fundamentales
    """
    info = yf.Ticker(ticker).info
    campos = [
        'shortName', 'longName', 'sector', 'industry', 'country',
        'marketCap', 'trailingPE', 'forwardPE', 'priceToBook',
        'dividendYield', 'beta', 'fiftyTwoWeekHigh', 'fiftyTwoWeekLow',
        'currency', 'exchange',
    ]
    return {k: info.get(k) for k in campos}


def yf_returns(
    tickers: List[str],
    names: Optional[List[str]] = None,
    start: str = '2003-01-01',
    end: Optional[str] = None,
    frequency: str = '1mo',
    log_returns: bool = False,
) -> pd.DataFrame:
    """
    Calcula retornos simples o logarítmicos a partir de precios de cierre.

    Parámetros
    ----------
    log_returns : bool   False = retornos simples | True = log-retornos

    Returns
    -------
    pd.DataFrame  columnas: date + retornos
    """
    df_prices = yf_fetch(tickers, names=names, start=start, end=end, frequency=frequency)
    cols = df_prices.columns.drop('date')

    if log_returns:
        df_ret = np.log(df_prices[cols] / df_prices[cols].shift(1))
    else:
        df_ret = df_prices[cols].pct_change()

    df_ret.insert(0, 'date', df_prices['date'])
    return df_ret.dropna()


def yf_multi_column(
    tickers: List[str],
    names: Optional[List[str]] = None,
    start: str = '2003-01-01',
    end: Optional[str] = None,
    columns: List[str] = ['Open', 'High', 'Low', 'Close', 'Volume'],
) -> Dict[str, pd.DataFrame]:
    """
    Descarga OHLCV completo para una lista de tickers.

    Returns
    -------
    dict  {name: DataFrame con columnas date + OHLCV}
    """
    if names is None:
        names = tickers
    if end is None:
        end = datetime.datetime.now().strftime("%Y-%m-%d")

    result = {}
    for ticker, name in zip(tickers, names):
        raw = yf.download(ticker, start=start, end=end, auto_adjust=True)
        df  = raw[columns].copy()
        df.index.name = 'date'
        df.reset_index(inplace=True)
        df['date'] = pd.to_datetime(df['date'])
        result[name] = df
        print(f"  ✔ {name}: {len(df)} obs")

    return result