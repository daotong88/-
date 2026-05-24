# ...existing code...
import warnings
import requests
import pandas as pd
import sys
import os
from datetime import datetime

warnings.filterwarnings("ignore", message="urllib3 v2 only supports OpenSSL")

IFIND_API_URL = "https://api-mcp.51ifind.com:8643/ds-mcp-servers/hexin-ifind-ds-edb-mcp"
IFIND_HEADERS = {
    "Authorization": "eyJhbGciOiJSU0EtT0FFUC0yNTYiLCJlbmMiOiJBMjU2R0NNIn0.QJqbw453iQS_KTL-eXIN6I4Gu54GD0xY2Q9bcZxlXOACWdIwOffwSC-qPkT0FFFnfwaEptvC4wx_qBkBlw1kgSChviueKUIc0SHM-FiYt5jIVTR5q5tsIu2muLIb5eCqsqC463gRbTaiDwDkwBPn2I1VWmTha-fWQEA8m7aSM3WM4HSkW_Mwi9a_z1MIPbL0XrY9wDScZ8GXSKSpMenXFjD5kvwtffU8ZyqW5YDRNb6fDw-TLivyRPHBXBXLX-C-fYvwKD5aW6PZg4KpNQfWB8FgOLqmqlOlJNM9-QKyOdopCnsMbyu_DQqbsR5NheTF3t9yowtnTbfyHrhr5ItXEg.C1l7gJ8OyxHVcMS2.FbFO4gFNgTqWZBxyzJjeGbNdSXe88mPoyUqlN3hjOs5LBUADMA4D3IDbXz7sHt3D99V1BkxD1Hn1fmYqy15hWj0Bn0szafNJOycPLFp2RdlSCAYfqSRgZ2E2mzTae9BkVyyFcfvtH-mA8HUoUl6x65amqiXnOLuvJVE2f37ELZm3N5-K5tcyASo4gjJKs6EPHHou5KCgiztS39gmlFSWbI5fUYJz0d-_LmXlodpgGUo2aURizwC7K2z9NpUFtcaNYJeuQy3Ebe7Ty3dTBLPoZEZqsmeMx7LvNuSvgg.xovhDApYXqkNQUZu8eCYpw",
    "Content-Type": "application/json"
}

LOCAL_CSV = "39y_treasury.csv"

def fetch_ifind_39y(timeout=20):
    payload = {
        "id": 1,
        "jsonrpc": "2.0",
        "method": "query",
        "params": {
            "sql": (
                "select trade_date as Date, close as Price, yield as Yield "
                "from edb_39y_treasury "
                "order by trade_date asc"
            )
        }
    }
    resp = requests.post(IFIND_API_URL, headers=IFIND_HEADERS, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    rows = None
    for key in ("result", "records", "data", "rows"):
        if key in data and data[key]:
            rows = data[key]
            break
    if rows is None and isinstance(data.get("result"), dict):
        rows = data["result"].get("rows") or data["result"].get("data")
    if not rows:
        raise ValueError(f"IFIND 响应中没有数据, keys={list(data.keys())}")
    df = pd.DataFrame(rows)
    colmap = {}
    for c in df.columns:
        cl = c.lower()
        if "date" in cl and "Date" not in df.columns:
            colmap[c] = "Date"
        if cl in ("close", "price") and "Price" not in df.columns:
            colmap[c] = "Price"
        if "yield" in cl and "Yield" not in df.columns:
            colmap[c] = "Yield"
    if colmap:
        df = df.rename(columns=colmap)
    if "Date" not in df.columns:
        raise ValueError("无法识别 IFIND 返回的日期字段")
    df["Date"] = pd.to_datetime(df["Date"])
    for col in ("Price", "Yield"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.sort_values("Date").reset_index(drop=True)

def load_local():
    if not os.path.exists(LOCAL_CSV):
        raise FileNotFoundError(LOCAL_CSV)
    df = pd.read_csv(LOCAL_CSV, parse_dates=["Date"])
    return df.sort_values("Date").reset_index(drop=True)

def compute_signals(df, short_window=60, long_window=200):
    df = df.copy()
    df["Yield_MA_short"] = df["Yield"].rolling(short_window, min_periods=1).mean()
    df["Yield_MA_long"] = df["Yield"].rolling(long_window, min_periods=1).mean()
    df["Signal"] = 0
    df.loc[df["Yield_MA_short"] < df["Yield_MA_long"], "Signal"] = 1
    df.loc[df["Yield_MA_short"] > df["Yield_MA_long"], "Signal"] = -1
    df["Signal"] = df["Signal"].shift(1).fillna(0)
    return df

def backtest(df):
    df = df.copy()
    df["Price_Return"] = df["Price"].pct_change().fillna(0)
    df["Strategy_Return"] = df["Signal"] * df["Price_Return"]
    df["Cum_BuyHold"] = (1 + df["Price_Return"]).cumprod()
    df["Cum_Strategy"] = (1 + df["Strategy_Return"]).cumprod()
    return df

def main():
    try:
        df = fetch_ifind_39y()
        source = "IFIND"
    except Exception as e:
        print(f"{datetime.now().isoformat()} - IFIND 拉取失败: {e}", file=sys.stderr)
        try:
            df = load_local()
            source = f"LOCAL:{LOCAL_CSV}"
        except Exception as e2:
            print(f"本地文件读取失败: {e2}", file=sys.stderr)
            sys.exit(1)
    if not {"Price", "Yield", "Date"}.issubset(df.columns):
        print(f"数据缺少必要字段: {df.columns.tolist()}", file=sys.stderr)
        sys.exit(1)
    df = compute_signals(df)
    df = backtest(df)
    last = df.iloc[-1]
    out = {
        "source": source,
        "Date": str(last["Date"].date()),
        "Yield": None if pd.isna(last["Yield"]) else float(last["Yield"]),
        "Yield_MA_short": None if pd.isna(last["Yield_MA_short"]) else float(last["Yield_MA_short"]),
        "Yield_MA_long": None if pd.isna(last["Yield_MA_long"]) else float(last["Yield_MA_long"]),
        "Signal": int(last["Signal"]),
        "Cum_Strategy": None if pd.isna(last["Cum_Strategy"]) else float(last["Cum_Strategy"]),
    }
    print(out)

if __name__ == "__main__":
    main()
# ...existing code...
