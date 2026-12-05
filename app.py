app_code = """import streamlit as st
import sys
import subprocess

# --- OTOMATİK KÜTÜPHANE KURULUM VE KONTROL MEKANİZMASI ---
for package in ["matplotlib", "mplfinance", "requests", "pandas", "numpy", "six"]:
    try:
        __import__(package)
    except ImportError:
        try:
            subprocess.check_call([sys.executable, "-m", "pip", "install", package])
        except Exception as e:
            pass

import pandas as pd
import numpy as np
import requests
import xml.etree.ElementTree as ET
from urllib.parse import quote
from datetime import datetime, date, timezone
import matplotlib.pyplot as plt
import mplfinance as mpf

# --- SAYFA YAPILANDIRMASI ---
st.set_page_config(
    page_title="AI Super Scalp & Futures Dashboard",
    page_icon="🤖",
    layout="wide"
)

# --- ŞİFRE KORUMA MEKANİZMASI ---
def check_password():
    def password_entered():
        if st.session_state["password"] == "scalp123":
            st.session_state["password_correct"] = True
            del st.session_state["password"]
        else:
            st.session_state["password_correct"] = False

    if "password_correct" not in st.session_state:
        st.subheader("🔐 AI Trading Bot Giriş Paneli")
        st.text_input(
            "Lütfen erişim şifresini girin:", type="password", on_change=password_entered, key="password"
        )
        if "password_correct" in st.session_state and not st.session_state["password_correct"]:
            st.error("❌ Hatalı şifre! Lütfen tekrar deneyin.")
        return False
    return True

if check_password():
    # --- GLOBAL CONFIG VE SESSION STATE INITIALIZATION ---
    if "balance" not in st.session_state:
        st.session_state["balance"] = 1000.0
    if "positions" not in st.session_state:
        st.session_state["positions"] = {}
    if "trade_history" not in st.session_state:
        st.session_state["trade_history"] = []

    CONFIG = {
        "symbols": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT"],
        "timeframe": "3m",
        "candle_limit": 100,
        "max_open_positions": 3,
        "max_leverage": 20,
        "stop_loss_atr": 1.0,
        "take_profit_atr": 1.8,
        "trading_fee": 0.0004,
        "slippage": 0.0002,
        "min_score": 2
    }

    # --- API FONKSİYONLARI ---
    @st.cache_data(ttl=60)
    def get_klines(symbol):
        try:
            url = "https://api.binance.us/api/v3/klines"
            params = {"symbol": symbol, "interval": CONFIG["timeframe"], "limit": CONFIG["candle_limit"]}
            r = requests.get(url, params=params, timeout=10)
            r.raise_for_status()
            columns = ["time", "open", "high", "low", "close", "volume", "close_time", "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "ignore"]
            df = pd.DataFrame(r.json(), columns=columns)
            for col in ["open", "high", "low", "close", "volume", "taker_buy_base"]:
                df[col] = pd.to_numeric(df[col])
            df["time"] = pd.to_datetime(df["time"], unit="ms")
            return df
        except Exception as e:
            return None

    def get_mark_price(symbol):
        try:
            url = "https://api.binance.us/api/v3/ticker/price"
            r = requests.get(url, params={"symbol": symbol}, timeout=10)
            return float(r.json()["price"])
        except:
            return None

    # --- TEKNİK VE DUYGU ANALİZİ ---
    def add_indicators(df):
        df = df.copy()
        close = df["close"]
        df["EMA20"] = close.ewm(span=20, adjust=False).mean()
        df["EMA50"] = close.ewm(span=50, adjust=False).mean()

        delta = close.diff()
        gain = delta.clip(lower=0)
        loss = -delta.clip(upper=0)
        avg_gain = gain.ewm(alpha=1/14, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1/14, adjust=False).mean()
        rs = avg_gain / avg_loss.replace(0, np.nan)
        df["RSI"] = 100 - (100 / (1 + rs))

        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        df["MACD"] = ema12 - ema26
        df["MACD_SIGNAL"] = df["MACD"].ewm(span=9, adjust=False).mean()

        tr = pd.concat([df["high"] - df["low"], (df["high"]-close.shift(1)).abs(), (df["low"]-close.shift(1)).abs()], axis=1).max(axis=1)
        df["ATR"] = tr.ewm(alpha=1/14, adjust=False).mean()
        df["VOLUME_MA"] = df["volume"].rolling(20).mean()
        df["CVD"] = (2 * df["taker_buy_base"] - df["volume"]).cumsum()
        return df

    def find_support_resistance_levels(df, window=15):
        highs, lows = df[\'high\'].values, df[\'low\'].values
        supports, resistances = [], []
        for i in range(window, len(df) - window):
            if lows[i] == min(lows[i - window : i + window + 1]):
                supports.append(lows[i])
            if highs[i] == max(highs[i - window : i + window + 1]):
                resistances.append(highs[i])
        return sorted(list(set([round(x, 4) for x in supports]))), sorted(list(set([round(x, 4) for x in resistances])))

    def get_market_sentiment_score(symbol):
        try:
            encoded_query = quote(f"{symbol.replace(\'USDT\', \'\')} cryptocurrency news")
            url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-US&gl=US&ceid=US:en"
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=5)
            root = ET.fromstring(r.content)
            total_score = 0
            for item in root.findall(\'.//item\')[:10]:
                title = item.find(\'title\').text.lower()
                total_score += sum(1 for w in [\'bullish\', \'launch\', \'upgrade\', \'partnership\', \'buy\', \'growth\', \'gain\', \'support\'] if w in title) - sum(1 for w in [\'bearish\', \'hack\', \'exploit\', \'scam\', \'ban\', \'dump\', \'drop\'] if w in title)
            return max(-5, min(5, total_score))
        except:
            return 0

    def technical_signal(df, symbol):
        last, previous = df.iloc[-1], df.iloc[-2]
        score = 0
        reasons = []

        score += 1 if last["EMA20"] > last["EMA50"] else -1
        reasons.append("EMA bullish" if last["EMA20"] > last["EMA50"] else "EMA bearish")

        rsi_val = last["RSI"].item() if hasattr(last["RSI"], \'item\') else last["RSI"]
        score += 1 if rsi_val > 50 else -1
        reasons.append("RSI positive" if rsi_val > 50 else "RSI negative")

        score += 1 if last["MACD"] > last["MACD_SIGNAL"] else -1
        reasons.append("MACD bullish" if last["MACD"] > last["MACD_SIGNAL" ] else "MACD bearish")
        score += 1 if last["CVD"] > previous["CVD"] else -1
        reasons.append("CVD buying pressure" if last["CVD" ] > previous["CVD"] else "CVD selling pressure")

        supports, resistances = find_support_resistance_levels(df)
        if [r for r in resistances if r < last["close"]][-3:]:
            score += 1
            reasons.append("Direnç kırılımı (Breakout)")

        news_score = get_market_sentiment_score(symbol)
        reasons.append(f"Haber Duyarlılığı: {news_score:+.1f}")
        return score, reasons

    # --- POZİSYON İŞLEMLERİ ---
    def open_leveraged_position(symbol, direction, price, atr, allocated_usdt, leverage):
        leverage = min(leverage, CONFIG["max_leverage"])
        notional_value = allocated_usdt * leverage
        quantity = notional_value / price

        stop_distance = atr * CONFIG["stop_loss_atr"]
        target_distance = atr * CONFIG["take_profit_atr"]

        entry = price * (1 + CONFIG["slippage"]) if direction == "LONG" else price * (1 - CONFIG["slippage"])
        stop = entry - stop_distance if direction == "LONG" else entry + stop_distance
        target = entry + target_distance if direction == "LONG" else entry - target_distance

        entry_fee = notional_value * CONFIG["trading_fee"]
        if (allocated_usdt + entry_fee) > st.session_state["balance"]:
            st.error("❌ Yetersiz Bakiye!")
            return

        st.session_state["balance"] -= (allocated_usdt + entry_fee)
        st.session_state["positions"][symbol] = {
            "symbol": symbol, "direction": direction, "entry": entry, "quantity": quantity,
            "leverage": leverage, "margin": allocated_usdt, "stop": stop, "target": target,
            "entry_fee": entry_fee, "opened_at": datetime.now(timezone.utc).strftime(\'%Y-%m-%d %H:%M:%S\')
        }
        st.success(f"🚀 {symbol} {direction} Pozisyonu Başarıyla Açıldı!")

    def close_position(symbol, exit_price, reason):
        if symbol not in st.session_state["positions"]: return
        p = st.session_state["positions"].pop(symbol)
        exit_price = exit_price * (1 - CONFIG["slippage"]) if p["direction"] == "LONG" else exit_price * (1 + CONFIG["slippage"])

        gross_pnl = (exit_price - p["entry"]) * p["quantity"] if p["direction"] == "LONG" else (p["entry" ] - exit_price) * p["quantity"]
        exit_fee = (exit_price * p["quantity"] * CONFIG["trading_fee"])
        net_pnl = gross_pnl - exit_fee - p["entry_fee"]

        st.session_state["balance"] += p["margin"] + gross_pnl - exit_fee
        st.session_state["trade_history"].append({
            "symbol": symbol, "direction": p["direction"], "entry": p["entry"], "exit": exit_price,
            "net_pnl": net_pnl, "reason": reason, "time": datetime.now().strftime(\'%Y-%m-%d %H:%M:%S\')
        })
        st.warning(f"🔴 {symbol} Pozisyonu Kapatıldı ({reason}). Net PnL: {net_pnl:+.2f} USDT")

    # --- STREAMLIT ARAYÜZ TASARIMI ---
    st.title("🤖 AI Crypto Scalping & Futures Paneli (20x)")
    st.markdown("Binance.US verileriyle entegre, anlık indikatör ve haber duygu analizi destekli kaldıraçlı simülasyon botu.")

    # --- YUKARI KISIM: KPI KARTLARI ---
    col1, col2, col3, col4 = st.columns(4)
    locked_margin = sum(p["margin"] for p in st.session_state["positions"].values())
    total_pnl = sum(t["net_pnl" ] for t in st.session_state["trade_history"])

    col1.metric("Cüzdan Serbest Bakiye", f"{st.session_state[\'balance\']:.2f} USDT")
    col2.metric("Pozisyondaki Teminatlar", f"{locked_margin:.2f} USDT")
    col3.metric("Toplam Hesap Değeri", f"{(st.session_state[\'balance\'] + locked_margin):.2f} USDT")
    col4.metric("Kapatılan Net PnL", f"{total_pnl:+.2f} USDT")

    # --- SOL SÜTUN: MANUEL İŞLEMLER VE PİYASA TARAYICI ---
    col_left, col_right = st.columns([1, 2])

    with col_left:
        st.header("🛠️ Manuel Pozisyon Aç")
        m_symbol = st.selectbox("Varlık Çifti", CONFIG["symbols"])
        m_dir = st.radio("İşlem Yönü", ["LONG", "SHORT"])
        m_margin = st.number_input("İşlem Marjini (USDT)", min_value=10.0, max_value=500.0, value=150.0)
        m_lev = st.slider("Kaldıraç Oranı", 1, CONFIG["max_leverage"], 5)

        if st.button("⚡ Pozisyonu Başlat"):
            current_price = get_mark_price(m_symbol)
            df_temp = get_klines(m_symbol)
            if current_price and df_temp is not None:
                df_temp = add_indicators(df_temp)
                open_leveraged_position(m_symbol, m_dir, current_price, float(df_temp["ATR"].iloc[-1]), m_margin, m_lev)
            else:
                st.error("Veri alınamadı!")

        # --- TEK TUŞLA OTOMATİK TARAYICI ---
        st.markdown("--- ")
        st.header("🔍 Akıllı Piyasa Taraması")
        if st.button("🚀 Fırsat Bul ve Otomatik İşlem Aç"):
            active_signals = []
            for s in CONFIG["symbols"]:
                df_s = get_klines(s)
                if df_s is not None and len(df_s) >= 60:
                    df_s = add_indicators(df_s)
                    score, reasons = technical_signal(df_s, s)
                    direction = "WAIT"
                    if score >= CONFIG["min_score"]: direction = "LONG"
                    elif score <= -CONFIG["min_score"]: direction = "SHORT"

                    if direction != "WAIT":
                        active_signals.append({
                            "symbol": s, "score": score, "direction": direction,
                            "df": df_s, "price": float(df_s["close"].iloc[-1]),
                            "atr": float(df_s["ATR"].iloc[-1]), "reasons": reasons
                        })
            if active_signals:
                best = max(active_signals, key=lambda x: abs(x["score"]))
                st.success(f"⭐ En İyi Fırsat: {best[\'symbol\']} ({best[\'direction\']}) | Skor: {best[\'score\']}")
                if best[\'symbol\'] in st.session_state["positions"]:
                    st.info("Zaten açık bir pozisyon mevcut.")
                else:
                    open_leveraged_position(best[\'symbol\'], best[\'direction\'], best[\'price\'], best[\'atr\'], 150.0, 10)
            else:
                st.warning("Kriterleri sağlayan güvenli bir sinyal bulunamadı.")

    # --- SAĞ SÜTUN: AKTİF POZİSYONLAR VE MQLFINANCE MUM GRAFİĞİ ---
    with col_right:
        st.header("📈 Canlı Grafik ve Pozisyon İzleyici")

        # Aktif Pozisyonları Listele ve Canlı PnL
        if st.session_state["positions"]:
            st.subheader("🔴 Açık Pozisyonlar")
            for sym, p in list(st.session_state["positions"].items()):
                live_p = get_mark_price(sym)
                if live_p:
                    if p["direction"] == "LONG":
                        pnl_val = (live_p - p["entry"]) * p["quantity"]
                    else:
                        pnl_val = (p["entry"] - live_p) * p["quantity"]

                    # SL/TP tetikleyici kontrolü
                    if p["direction"] == "LONG" and live_p <= p["stop"]:
                        close_position(sym, p["stop"], "STOP LOSS")
                    elif p["direction"] == "LONG" and live_p >= p["target"]:
                        close_position(sym, p["target"], "TAKE PROFIT")
                    elif p["direction"] == "SHORT" and live_p >= p["stop"]:
                        close_position(sym, p["stop"], "STOP LOSS")
                    elif p["direction"] == "SHORT" and live_p <= p["target"]:
                        close_position(sym, p["target"], "TAKE PROFIT")

                    st.markdown(f"**{sym} ({p[\'direction\']})** | Kaldıraç: {p[\'leverage\']}x | PnL: **{pnl_val:+.2f} USDT** | Giriş: {p[\'entry\']:.3f} | Anlık: {live_p:.3f}")
                    if st.button(f"❌ Kapat {sym}"):
                        close_position(sym, live_p, "Manuel Kapatma")
        else:
            st.info("Şu anda açık pozisyon bulunmuyor.")

        # Canlı Grafik Gösterimi (Örn: BTCUSDT)
        st.markdown("--- ")
        st.subheader("📊 Canlı Mum ve Gösterge Grafik Ekranı")
        g_symbol = st.selectbox("Grafiği Çizilecek Çift", CONFIG["symbols"])
        df_g = get_klines(g_symbol)
        if df_g is not None:
            df_g = add_indicators(df_g)
            plot_df = df_g.tail(40).copy()
            plot_df.set_index(\'time\', inplace=True)
            plot_df.index.name = \'Date\'
            plot_df.rename(columns={\'open\': \'Open\', \'high\': \'High\', \'low\': \'Low\', \'close\': \'Close\', \'volume\': \'Volume\'}, inplace=True)

            # Mplfinance ile Grafik Hazırlama
            fig, axlist = mpf.plot(
                plot_df, type=\'candle\', style=\'charles\', volume=True, returnfig=True,
                title=f"{g_symbol} - EMA 20/50 ve Hacim", ylabel=\'Fiyat (USDT)\', ylabel_lower=\'Hacim\', figsize=(12, 6)
            )
            st.pyplot(fig)

    # --- ALT KISIM: GEÇMİŞ İŞLEMLER ---
    st.markdown("--- ")
    st.header("📜 Kapatılmış İşlem Geçmişi")
    if st.session_state["trade_history"]:
        st.dataframe(pd.DataFrame(st.session_state["trade_history"]))
    else:
        st.info("Henüz kapatılmış bir işlem bulunmuyor.")
"""

with open("app.py", "w") as f:
    f.write(app_code)

print("✅ 'app.py' başarıyla diske kaydedildi!")
