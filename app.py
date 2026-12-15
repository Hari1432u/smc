"""Phone-friendly screen for the 20 EMA scanner.  Run: streamlit run app.py"""
from datetime import datetime

import pandas as pd
import streamlit as st

from ema20_scanner import IST, scan

st.set_page_config(page_title="EMA 20 Scanner", page_icon="📈", layout="centered")
st.title("📈 EMA 20 Scanner")

exchange = st.radio("Exchange", ["NSE", "BSE", "Both"], horizontal=True)
interval = st.radio("Candle", ["15m", "1h", "1d", "1wk"], index=2, horizontal=True)
with st.expander("Filters"):
    min_price = st.number_input("Minimum price (₹)", min_value=0, value=20)
    min_volume = st.number_input("Minimum average volume", min_value=0,
                                 value=50000, step=10000)

if st.button("Scan now", type="primary", use_container_width=True):
    bar = st.progress(0.0, "Loading stock list...")
    try:
        results, no_data, total = scan(
            exchange.lower(), interval, min_price, min_volume,
            progress=lambda d, n, f: bar.progress(d / n, f"{d}/{n} stocks, {f} signals"))
        st.session_state.scan = (results, no_data, total, exchange, interval,
                                 datetime.now(IST))
    except Exception as ex:
        st.error(f"Scan failed: {ex}")
    bar.empty()

if "scan" in st.session_state:
    results, no_data, total, ex_name, candle, when = st.session_state.scan
    st.caption(f"{ex_name} · {candle} · {when:%d %b %H:%M} · "
               f"no data for {no_data} of {total} stocks")
    if total and no_data > total / 2:
        st.warning("Most stocks returned no data. Yahoo may be limiting requests. "
                   "Try again later.")
    if not results:
        st.info("No signals found.")
    else:
        st.subheader(f"{len(results)} signals")
        search = st.text_input("Search stock").strip().upper()
        shown = [r for r in results if search in r["symbol"]]
        for r in shown[:50]:
            name, suffix = r["symbol"].rsplit(".", 1)
            market = "NSE" if suffix == "NS" else "BSE"
            tv = name.replace("&", "_").replace("-", "_")
            with st.container(border=True):
                icon = "🟢" if r["status"] == "TRIGGERED" else "🟡"
                st.markdown(f"**{name}** · {market}  \n{icon} {r['status']}")
                st.markdown(
                    "| Entry | Stop loss | Target | Risk |\n|---|---|---|---|\n"
                    f"| {r['entry']} | {r['stop_loss']} | {r['target']} | {r['risk_pct']}% |")
                st.link_button("Open chart",
                               f"https://www.tradingview.com/chart/?symbol={market}:{tv}",
                               use_container_width=True)
        if len(shown) > 50:
            st.caption("Showing the first 50. Download the file for all.")
        st.download_button("Download all (CSV)", pd.DataFrame(results).to_csv(index=False),
                           "signals.csv", "text/csv", use_container_width=True)
