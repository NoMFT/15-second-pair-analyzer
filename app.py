import streamlit as st
import pandas as pd
import numpy as np
import requests, time, math

st.set_page_config(page_title='Pair Analyzer V2', page_icon='📈')
st.title('📈 Pair Analyzer V2')
st.caption('Research and paper testing only. No broker orders. Historical rates are not guaranteed probabilities.')
market=st.radio('Market',['Regular forex','Pocket Option OTC'],horizontal=True)
def saved_key(name):
    try:
        return str(st.secrets.get(name, "")).strip()
    except Exception:
        return ""

twelve_key = saved_key("TWELVE_DATA_API_KEY")
otc_key = saved_key("OTCHARTS_API_KEY")
st.sidebar.caption("Twelve Data: " + ("Key saved" if twelve_key else "Key not configured"))
st.sidebar.caption("OTCharts: " + ("Key saved" if otc_key else "Key not configured"))
key = otc_key if market.endswith("OTC") else twelve_key
if not key:
    st.sidebar.warning("Configure both API keys in Streamlit app Settings > Secrets.")
pair=st.text_input('Search currency pair','EUR/USD').upper().strip().replace('/','').replace(' ','')
if len(pair)!=6 or not pair.isalpha(): st.error('Enter a pair such as EUR/USD.'); st.stop()
symbol=pair[:3]+'/'+pair[3:]

def otc(path,params=None):
    r=requests.get('https://otcharts.com/v1/'+path,params=params,headers={'Authorization':'Bearer '+key},timeout=20)
    if not r.ok: raise ValueError(f'OTCharts returned HTTP {r.status_code}. Check key, selected book and plan.')
    return r.json()

def lower(w,n):
    if not n:return 0
    p=w/n; z=1.645
    return (p+z*z/(2*n)-z*math.sqrt(p*(1-p)/n+z*z/(4*n*n)))/(1+z*z/n)

def research(raw,step):
    d=raw.sort_index(); d=d[~d.index.duplicated(keep='last')].dropna()
    # Each pattern uses only the last 60 seconds; exclude gaps and overlapping outcomes.
    k=15//step; look=60//step
    p=d.close; r=p.pct_change(); trend=np.sign(p-p.shift(look)); mom=np.sign(p-p.shift(k)); vol=r.rolling(look).std()
    pattern=trend.astype(str)+'|'+mom.astype(str)+'|'+(abs(r)>vol).astype(str)
    seconds=d.index.to_series().diff().dt.total_seconds()
    good=seconds.eq(step).rolling(look+k).sum().eq(look+k).shift(-k,fill_value=False)
    out=pd.DataFrame({'pattern':pattern,'up':p.shift(-k)>p,'down':p.shift(-k)<p,'good':good},index=d.index)
    cut=int(len(out)*.7); current=pattern.iloc[-1]
    if len(d)<look+1 or not seconds.tail(look).eq(step).all(): return 'WAIT',[]
    rows=[]; candidate='WAIT'
    for name,col in [('BUY','up'),('SELL','down')]:
        stats=[]
        for part in [out.iloc[:max(0,cut-k):k],out.iloc[cut:-k:k]]:
            m=part[(part.pattern==current)&part.good]; n=len(m); w=int(m[col].sum()); stats.append((n,w/n if n else 0,lower(w,n)))
        rows.append({'Direction':name,'Training matches':stats[0][0],'Training hit rate':stats[0][1],'Test matches':stats[1][0],'Test hit rate':stats[1][1],'Test lower bound':stats[1][2]})
        if all(n>=100 and lb>=.75 for n,rate,lb in stats): candidate=name
    return candidate,rows

if market.endswith('OTC') and st.button('Check API access'):
    if not key: st.warning('Configure OTCHARTS_API_KEY in Streamlit Secrets.')
    else:
        try: st.json(otc('venues')); st.json(otc('usage'))
        except Exception as e: st.error(str(e))
if st.button('Analyze pair',type='primary'):
    if not key: st.warning('Configure TWELVE_DATA_API_KEY in Streamlit Secrets.')
    else:
        try:
            if market.endswith('OTC'):
                data=otc('candles',{'venue':'otc','symbol':pair+'_otc','tf':5,'limit':5000})
                d=pd.DataFrame(data['candles']); d.index=pd.to_datetime(pd.to_numeric(d.time)-7200,unit='s',utc=True); d['close']=pd.to_numeric(d.close); d=d.sort_index(); d=d[d.index+pd.Timedelta(seconds=5)<=pd.Timestamp.now(tz='UTC')]
                if d.empty: raise ValueError('No completed candles returned.')
                st.metric('Last completed candle',f'{d.close.iloc[-1]:.6f}'); st.line_chart(d.close.tail(500)); st.write('Latest candle timestamp (UTC):',str(d.index[-1])); st.write('Rows:',len(d)); st.write('Reported gaps:',data.get('gaps','Not reported'))
                candidate,rows=research(d,5); st.dataframe(rows,hide_index=True); st.info('Historical candle research candidate: '+candidate); st.warning('LIVE SIGNAL: WAIT — 5-second candle closes are only a proxy for actual broker entries and settlements; live tick validation is not connected.')
            else:
                r=requests.get('https://api.twelvedata.com/time_series',params={'symbol':symbol,'interval':'1min','outputsize':500,'apikey':key,'timezone':'UTC'},timeout=20)
                if not r.ok: raise ValueError(f'Twelve Data returned HTTP {r.status_code}')
                data=r.json(); d=pd.DataFrame(data.get('values',[]));
                if d.empty: raise ValueError('No prices returned. Check API key, pair and market hours.')
                d.index=pd.to_datetime(d.datetime,utc=True); d['close']=pd.to_numeric(d.close); d=d.sort_index(); st.metric('Latest reported close',f'{d.close.iloc[-1]:.6f}'); st.line_chart(d.close); st.warning('LIVE SIGNAL: WAIT — minute data cannot validate a 15-second outcome.')
        except ValueError as e: st.error(str(e))
        except Exception: st.error('Data retrieval or parsing failed. Check provider access and try again.')
st.subheader('Paper research: matching tick / one-second CSV')
up=st.file_uploader('CSV with timestamp (ISO UTC) and close or price',type='csv')
if up:
    try:
        d=pd.read_csv(up); d.index=pd.to_datetime(d.timestamp,utc=True); d['close']=pd.to_numeric(d['close'] if 'close' in d else d['price']); d=d.sort_index().resample('1s').last()[['close']].dropna(); candidate,rows=research(d,1); st.dataframe(rows,hide_index=True); st.info('Historical research candidate: '+candidate)
    except Exception: st.error('Could not analyze CSV. Verify timestamp and price columns.')
    st.warning('LIVE SIGNAL: WAIT — uploaded history is not a live executable quote.')
st.caption('No automatic orders, no live stream or countdown yet. Test feed alignment, latency and settlement in demo mode before any real-money use.')
