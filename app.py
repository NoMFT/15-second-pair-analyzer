import streamlit as st
import pandas as pd
import numpy as np
import requests
from datetime import datetime, timezone

st.set_page_config(page_title="15-Second Pair Analyzer", page_icon="📈", layout="wide")
st.title("📈 15-Second Pair Analyzer")
st.caption("Research tool only. No trade execution. A BUY/SELL signal is withheld unless suitable high-resolution data supports the test.")

st.sidebar.header("Settings")
api_key = st.sidebar.text_input("Twelve Data API key", type="password", help="Get a free personal API key from Twelve Data. See README.")
pair_input = st.text_input("Search currency pair", value="EUR/USD", placeholder="EUR/USD, GBP/JPY, AUD/CAD")
pair = pair_input.strip().upper().replace(" ", "").replace("-", "/")
if len(pair.replace("/", "")) != 6 or not pair.replace("/", "").isalpha():
    st.error("Enter a six-letter pair, such as EUR/USD.")
    st.stop()
if "/" not in pair:
    pair = pair[:3] + "/" + pair[3:]
pair_code = pair.replace("/", "")

def get_minute_history(symbol, key):
    url="https://api.twelvedata.com/time_series"
    params={"symbol":symbol, "interval":"1min", "outputsize":500, "apikey":key, "format":"JSON"}
    r=requests.get(url, params=params, timeout=20)
    r.raise_for_status()
    data=r.json()
    if data.get("status")=="error" or "values" not in data:
        raise RuntimeError(data.get("message", str(data)))
    x=pd.DataFrame(data["values"])
    x["datetime"]=pd.to_datetime(x["datetime"], utc=True, errors="coerce")
    for c in ["open","high","low","close"]:
        x[c]=pd.to_numeric(x[c], errors="coerce")
    x=x.dropna().sort_values("datetime").set_index("datetime")
    return x, data.get("meta",{})

def indicators(bars):
    close=bars.close
    ema9=close.ewm(span=9, adjust=False).mean()
    ema21=close.ewm(span=21, adjust=False).mean()
    delta=close.diff()
    gain=delta.clip(lower=0).rolling(14).mean()
    loss=(-delta.clip(upper=0)).rolling(14).mean()
    rs=gain/loss.replace(0,np.nan)
    rsi=(100-100/(1+rs)).fillna(50)
    ret5=close.pct_change(5)*100
    return ema9,ema21,rsi,ret5

def highres_signal(raw, threshold=0.75, min_samples=100, conf_floor=0.75):
    # Accept timestamp and close/price columns. Use 1-second resampling.
    cols={str(c).lower().strip():c for c in raw.columns}
    tcol=next((cols[c] for c in ["timestamp","time","datetime","date"] if c in cols),None)
    pcol=next((cols[c] for c in ["close","price","last"] if c in cols),None)
    if not tcol or not pcol: raise ValueError("High-resolution file needs timestamp and close/price columns.")
    x=raw[[tcol,pcol]].copy(); x.columns=["timestamp","close"]
    x["timestamp"]=pd.to_datetime(x.timestamp,utc=True,errors="coerce")
    x["close"]=pd.to_numeric(x.close,errors="coerce")
    x=x.dropna().sort_values("timestamp").drop_duplicates("timestamp").set_index("timestamp")
    x=x.resample("1s").last().ffill().dropna()
    if len(x)<600: raise ValueError("Need at least 10 minutes of tick/second data. More data is strongly recommended.")
    d=x.copy()
    d["ema9"]=d.close.ewm(span=9,adjust=False).mean()
    d["ema21"]=d.close.ewm(span=21,adjust=False).mean()
    delta=d.close.diff(); gain=delta.clip(lower=0).rolling(14).mean(); loss=(-delta.clip(upper=0)).rolling(14).mean()
    rsi=(100-100/(1+gain/loss.replace(0,np.nan))).fillna(50)
    d["trend"]=np.where(d.ema9>=d.ema21,"up","down")
    d["rsi_bin"]=pd.cut(rsi,[-np.inf,30,40,50,60,70,np.inf],labels=False)
    d["mom5"]=d.close.pct_change(5)
    d["mom_bin"]=pd.cut(d.mom5,[-np.inf,-.0002,-.00005,.00005,.0002,np.inf],labels=False)
    d["vol20"]=d.close.pct_change().rolling(20).std()
    d["vol_bin"]=pd.qcut(d.vol20.rank(method="first"),4,labels=False,duplicates="drop")
    d["pattern"]=d.trend.astype(str)+"|"+d.rsi_bin.astype(str)+"|"+d.mom_bin.astype(str)+"|"+d.vol_bin.astype(str)
    d["fwd"]=d.close.shift(-15)
    d["up"]=(d.fwd>d.close).astype(float); d["down"]=(d.fwd<d.close).astype(float)
    d.loc[d.fwd.isna(),["up","down"]]=np.nan
    # Pattern learning on first 70%; evaluate candidates on final chronological 30%.
    split=int(len(d)*.70)
    tr=d.iloc[:split].dropna(subset=["up","down"])
    va=d.iloc[split:].dropna(subset=["up","down"])
    learned=tr.groupby("pattern").agg(upw=("up","sum"),n=("up","count"),downw=("down","sum"),dn=("down","count"))
    va=va.join(learned,on="pattern")
    def wilson_lower(w,n,z=1.645):
        if not n or pd.isna(n): return 0.0
        p=w/n; den=1+z*z/n; center=p+z*z/(2*n); margin=z*np.sqrt((p*(1-p)+z*z/(4*n))/n)
        return max(0,(center-margin)/den)
    va["up_rate"]=va.upw/va.n; va["down_rate"]=va.downw/va.dn
    va["up_l"]=va.apply(lambda r:wilson_lower(r.upw,r.n) if pd.notna(r.n) else 0,axis=1)
    va["down_l"]=va.apply(lambda r:wilson_lower(r.downw,r.dn) if pd.notna(r.dn) else 0,axis=1)
    buy_test=va[(va.n>=min_samples)&(va.up_rate>=threshold)&(va.up_l>=conf_floor)]
    sell_test=va[(va.dn>=min_samples)&(va.down_rate>=threshold)&(va.down_l>=conf_floor)]
    # Use matured outcomes only for current pattern statistics.
    mature=d.iloc[:-15].dropna(subset=["up","down"])
    stats=mature.groupby("pattern").agg(upw=("up","sum"),n=("up","count"),downw=("down","sum"),dn=("down","count"))
    key=d.iloc[-1].pattern
    sig="WAIT"; bp=sp=bl=sl=None; n=0
    if key in stats.index:
        q=stats.loc[key]; n=int(q.n)
        bp=q.upw/q.n if q.n else 0; sp=q.downw/q.dn if q.dn else 0
        bl=wilson_lower(q.upw,q.n); sl=wilson_lower(q.downw,q.dn)
        if n>=min_samples and bp>=threshold and bl>=conf_floor and bp>sp: sig="BUY"
        elif q.dn>=min_samples and sp>=threshold and sl>=conf_floor and sp>bp: sig="SELL"
    return {"signal":sig,"buy":bp,"sell":sp,"n":n,"buy_lb":bl,"sell_lb":sl,
            "validation_buy_n":len(buy_test),"validation_sell_n":len(sell_test),
            "validation_buy_rate":float((buy_test.up==1).mean()) if len(buy_test) else None,
            "validation_sell_rate":float((sell_test.down==1).mean()) if len(sell_test) else None,
            "chart":d.close.tail(800),"last":d.iloc[-1],"last_time":d.index[-1]}

st.write("**Selected pair:**", pair)
if st.button("Analyze pair", type="primary"):
    if not api_key:
        st.warning("Enter a Twelve Data API key in the sidebar. The free API is useful for 1-minute context, not validated 15-second probabilities.")
    else:
        try:
            bars, meta=get_minute_history(pair,api_key)
            st.subheader("Historical context (1-minute bars)")
            st.caption("Minute-level candles are too coarse to validate 15-second expiration outcomes. This section is context, not a 15-second signal.")
            ema9,ema21,rsi,ret5=indicators(bars)
            latest=bars.iloc[-1]
            a,b,c,dcol=st.columns(4)
            a.metric("Latest close",f"{latest.close:.6f}")
            b.metric("EMA trend","Bullish" if ema9.iloc[-1]>ema21.iloc[-1] else "Bearish")
            c.metric("RSI(14)",f"{rsi.iloc[-1]:.1f}")
            dcol.metric("5-bar momentum",f"{ret5.iloc[-1]:.3f}%" if pd.notna(ret5.iloc[-1]) else "—")
            st.line_chart(bars.close.tail(300))
            st.warning("15-SECOND SIGNAL: WAIT — 1-minute API candles cannot validate a 15-second win probability. This bot will not convert minute-level indicators into a fake 75% claim.")
        except Exception as e:
            st.error(f"Data request failed: {e}")
st.markdown("---")
st.subheader("Optional: analyze high-resolution data")
st.write("To calculate a research BUY/SELL candidate for a 15-second horizon, upload tick or 1-second historical prices for the selected pair. OTC data must be from the same OTC provider/feed.")
upload=st.file_uploader("Upload tick/1-second CSV (timestamp + close/price)",type=["csv"],key="hires")
if upload:
    try:
        raw=pd.read_csv(upload)
        result=highres_signal(raw)
        cols=st.columns(4)
        cols[0].metric("Research signal",result["signal"])
        cols[1].metric("Historical BUY", "—" if result["buy"] is None else f"{result['buy']*100:.1f}%")
        cols[2].metric("Historical SELL", "—" if result["sell"] is None else f"{result['sell']*100:.1f}%")
        cols[3].metric("Pattern matches",result["n"])
        st.write({"15s horizon":"15 seconds","95% lower-bound filter":"75%","BUY patterns in unseen segment":result["validation_buy_n"],"SELL patterns in unseen segment":result["validation_sell_n"],
                  "BUY test hit rate":None if result["validation_buy_rate"] is None else f"{result['validation_buy_rate']*100:.1f}%",
                  "SELL test hit rate":None if result["validation_sell_rate"] is None else f"{result['validation_sell_rate']*100:.1f}%"})
        st.line_chart(result["chart"])
        st.caption("Signals are research estimates. Statistical filters do not guarantee accuracy. Test in paper trading and compare the exact quote source/payout.")
    except Exception as e:
        st.error(f"Could not analyze uploaded file: {e}")
st.caption("This application is for educational research, not financial advice. It does not connect to Pocket Option, place orders, or guarantee results. Free API limits/data latency may apply.")
