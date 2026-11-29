import os,time,json,threading,queue
from datetime import datetime,timezone
import numpy as np,pandas as pd,requests,streamlit as st
st.set_page_config(page_title='FX Forecast Lab',layout='wide')
PAIRS=['EUR/USD','GBP/USD','USD/JPY','AUD/USD','USD/CAD']
def secret(k):
    try:return st.secrets.get(k,os.getenv(k,''))
    except Exception:return os.getenv(k,'')
def features(a):
    s=pd.Series(np.log(a)); d=s.diff(); scale=d.rolling(20).std().clip(lower=1e-10)
    return np.column_stack([(s-s.shift(k))/scale/np.sqrt(k) for k in [1,3,5,10]]+[(s.ewm(span=5).mean()-s.ewm(span=20).mean())/scale])
def forecast(a,h,minimum=.55):
    x=features(a); y=np.log(a); idx=np.arange(20,len(a)-h)
    idx=idx[np.isfinite(x[idx]).all(axis=1)]
    if len(idx)<60 or not np.isfinite(x[-1]).all():return None
    def predict(i,pool):
        if len(pool)<30:return None
        dist=np.sum((np.clip(x[pool],-8,8)-np.clip(x[i],-8,8))**2,axis=1)
        near=pool[np.argsort(dist)[:30]]
        moves=y[near+h]-y[near]
        up=np.mean(moves>0); down=np.mean(moves<0)
        return (up>=down,max(up,down))
    current=predict(len(a)-1,idx)
    if current is None:return None
    direction,agreement=current; hits=[]
    # Chronological evaluation: each prediction sees only already settled outcomes.
    for i in idx[::max(1,h)]:
        q=predict(i,idx[idx+h<i])
        if q is None or q[1]<.55 or q[0]!=direction:continue
        move=y[i+h]-y[i]
        hits.append(move>0 if direction else move<0)
    accuracy=float(np.mean(hits)) if hits else None
    qualified=agreement>=.55 and len(hits)>=30 and accuracy>=minimum
    return direction,agreement,accuracy,len(hits),qualified
class Feed:
    def __init__(self,source,pairs,step,token):
        self.q=queue.Queue(maxsize=10000);self.stop=threading.Event();self.status='Loading history';self.source=source;self.pairs=pairs;self.step=step;self.token=token
        threading.Thread(target=self.run,daemon=True).start()
    def emit(self,*v):
        try:self.q.put_nowait(v)
        except queue.Full:pass
    def run(self):
        try:
            n=self.step; now=int(time.time()//n)*n; rng=np.random.default_rng()
            if self.source=='Synthetic demo':
                prices={}
                for s in self.pairs:
                    a=(150 if 'JPY' in s else 1.1)*np.exp(np.cumsum(rng.normal(0,.0001,450)));prices[s]=a[-1];self.emit('history',s,dict(zip(range(now-450*n,now,n),a)))
                self.status='Synthetic prices'
                while not self.stop.wait(.5):
                    for s in self.pairs:
                        prices[s]*=np.exp(rng.normal(0,.00003));self.emit('tick',s,time.time(),prices[s])
                return
            for s in self.pairs:
                if self.stop.is_set():return
                try:
                    if self.source=='OTCharts OTC':
                        r=requests.get('https://otcharts.com/v1/candles',params={'venue':'otc','symbol':s,'tf':n,'limit':500},headers={'Authorization':'Bearer '+self.token},timeout=15);r.raise_for_status();b=r.json(); bars={int(v['time'])-7200:float(v['close']) for v in b['candles']};
                        if b.get('open') is False:self.emit('closed',s,True)
                    else:
                        r=requests.get('https://api.twelvedata.com/time_series',params={'symbol':s,'interval':'1min','outputsize':500,'timezone':'UTC','apikey':self.token},timeout=15);r.raise_for_status();b=r.json();bars={int(pd.Timestamp(v['datetime'],tz='UTC').timestamp()):float(v['close']) for v in b['values']}
                    self.emit('history',s,{t:p for t,p in bars.items() if t+n<=time.time() and p>0})
                except Exception as e:self.emit('error',s,'History unavailable: '+type(e).__name__)
            self.status='Connecting live feed'
            if self.source=='OTCharts OTC':
                with requests.get('https://otcharts.com/v1/stream',params={'venue':'otc','symbol':','.join(self.pairs)},headers={'Authorization':'Bearer '+self.token},stream=True,timeout=(10,35)) as r:
                    r.raise_for_status();event=''
                    for line in r.iter_lines(chunk_size=1,decode_unicode=True):
                        if self.stop.is_set():return
                        if isinstance(line,bytes):line=line.decode()
                        if line.startswith('event:'):event=line[6:].strip()
                        if line.startswith('data:'):
                            b=json.loads(line[5:]);s=b.get('symbol')
                            if event=='tick':self.emit('tick',s,float(b['time'])-7200,float(b['price']));self.status='Receiving ticks'
                            elif event=='closed':self.emit('closed',s,True)
                            elif event=='replaced':raise RuntimeError('Stream replaced')
            else:
                import websocket
                ws=websocket.create_connection('wss://ws.twelvedata.com/v1/quotes/price?apikey='+self.token,timeout=20)
                try:
                    ws.send(json.dumps({'action':'subscribe','params':{'symbols':','.join(self.pairs)}}));last=time.monotonic()
                    while not self.stop.is_set():
                        if time.monotonic()-last>10:ws.send(json.dumps({'action':'heartbeat'}));last=time.monotonic()
                        b=json.loads(ws.recv())
                        if b.get('event')=='price':self.emit('tick',b['symbol'],float(b['timestamp']),float(b['price']));self.status='Receiving ticks'
                        elif b.get('status')=='error':raise RuntimeError('Subscription error')
                finally:ws.close()
            self.status='Feed ended — restart'
        except Exception as e:self.status='Feed unavailable: '+type(e).__name__+' — check plan/key or market hours'

st.title('FX Forecast Lab — Ranked forecasts V5')
st.warning('Experimental paper forecasts only. Historical candle-close patterns are compared with the current tick; exact expiry timing is approximate. Synthetic data is not a market feed.')
source=st.sidebar.selectbox('Source',['Synthetic demo','Twelve Data forex','OTCharts OTC']);expiry=st.sidebar.selectbox('Forecast expiry (seconds)',[5,15,30,60]);options=[s.replace('/','')+'_otc' for s in PAIRS] if source=='OTCharts OTC' else PAIRS
pairs=st.sidebar.multiselect('Pairs to scan (up to five)',options,default=options,max_selections=5)
minimum=st.sidebar.slider('Minimum historical win rate (%)', 50, 90, 55)/100
step=60 if source=='Twelve Data forex' else expiry
if source=='Twelve Data forex' and expiry<60:st.info('Forex history is one-minute resolution. Shorter expiry forecasts are disabled until sufficient same-interval tick history is collected; use 60s for immediate historical analysis.')
if 'feed' not in st.session_state:st.session_state.feed=None
if st.sidebar.button('Start / apply',type='primary'):
    if st.session_state.feed:st.session_state.feed.stop.set()
    st.session_state.feed=None
    token=secret('OTCHARTS_API_KEY' if source=='OTCharts OTC' else 'TWELVE_DATA_API_KEY')
    if not pairs:st.error('Choose at least one pair.')
    elif source!='Synthetic demo' and not token:st.error('Missing API key in Streamlit Secrets.')
    else:
        st.session_state.feed=Feed(source,pairs,step,token);st.session_state.config=(source,tuple(pairs),expiry);st.session_state.states={s:{'bars':{},'tick':0,'price':0,'closed':False,'error':'','pending':None,'results':[],'lastcall':0} for s in pairs}
if st.sidebar.button('Stop'):
    if st.session_state.feed:st.session_state.feed.stop.set()
    st.session_state.feed=None
@st.fragment(run_every=1)
def view():
    f=st.session_state.feed
    if not f:st.info('Choose source and expiry, then press Start / apply.');return
    src,syms,n=st.session_state.config;states=st.session_state.states
    st.caption(f'{src} | {n}s expiry | {f.status}')
    if (source,tuple(pairs),expiry)!=st.session_state.config:st.info('Press Start / apply to change settings.')
    while not f.q.empty():
        typ,s,*v=f.q.get();
        if s not in states:continue
        d=states[s]
        if typ=='history':d['bars'].update(v[0])
        elif typ=='closed':d['closed']=v[0]
        elif typ=='error':d['error']=v[0]
        elif typ=='tick':
            t,p=v
            if t<d['tick'] or p<=0:continue
            d['tick']=t;d['price']=p;k=int(t//n)*n
            if src!='Twelve Data forex' or n==60:d['bars'][k]=p
            else:d.setdefault('short',{})[k]=p
            tr=d['pending']
            if tr and t>=tr[0]:
                if t-tr[0]<=2:d['results'].append(p>tr[1] if tr[2] else p<tr[1])
                d['pending']=None
    ranking=[]
    for s,d in states.items():
        st.subheader(s); now=time.time(); age=now-d['tick']; fresh= -2<=age<=3 and f.status in ('Receiving ticks','Synthetic prices') and not d['closed'];bars=d.get('short',{}) if src=='Twelve Data forex' and n<60 else d['bars'];ks=sorted(k for k in bars if k+n<=now);ks=ks[-501:]
        # Require a contiguous recent window; never invent missing candles.
        for j in range(len(ks)-1,0,-1):
            if ks[j]-ks[j-1]!=n:ks=ks[j:];break
        a=np.array([bars[k] for k in ks]+([d['price']] if fresh and d['price'] else []));res=forecast(a,1,minimum) if len(a)>=65 and fresh and ks and int(d['tick']//n)*n-ks[-1]==n else None
        c1,c2,c3=st.columns(3)
        c1.metric('Qualified signal',('BUY / UP' if res[0] else 'SELL / DOWN') if res and res[4] else ('WAIT' if res else 'UNAVAILABLE'))
        c2.metric('Feed age',f'{max(0,age):.1f}s' if d['tick'] else '—')
        c3.metric('Historical win rate',f'{res[2]:.1%}' if res and res[2] is not None else '—')
        if res:
            direction,agreement,accuracy,count,qualified=res
            st.write('Preferred direction: '+('BUY' if direction else 'SELL'))
            if accuracy is not None and count>=30:
                z=1.96; lower=(accuracy+z*z/(2*count)-z*np.sqrt(accuracy*(1-accuracy)/count+z*z/(4*count*count)))/(1+z*z/count)
                ranking.append((lower,s,direction,accuracy,count,qualified))
            st.caption(f'Historical pattern match: {agreement:.1%} | 30 nearest patterns | {count} chronological evaluation cases for this direction.')
            st.caption('Requires at least 55% pattern agreement, your selected historical threshold and 30 evaluation cases. Ties count as non-wins. Historical rates are not future probabilities.')
            if not qualified:st.info('WAIT — no setup meets all historical filters.')
            if qualified and d['pending'] is None and d['tick']-d['lastcall']>=n:
                d['pending']=(d['tick']+n,d['price'],direction);d['lastcall']=d['tick']
        else:st.caption('Closed instrument, stale feed, history gap or insufficient contiguous history. '+d['error'])
        r=d['results'];st.caption(f'Forward paper results: {sum(r)}/{len(r)} wins | '+(f'{sum(r)/len(r):.1%}' if r else 'No settled forecasts')); 
        if len(a):st.line_chart(pd.DataFrame({'Price':a[-100:]}),height=160)
        for store in [d['bars'],d.get('short',{})]:
            for k in sorted(store)[:-600]:del store[k]
    st.subheader("Pair rankings — historical evidence")
    if ranking:
        ranking.sort(reverse=True)
        st.dataframe(pd.DataFrame([{"Pair":s,"Direction":"BUY" if d else "SELL","Historical win rate":f"{a:.1%}","Cases":c,"Conservative score":f"{l:.1%}","Filter":"Pass" if q else "WAIT"} for l,s,d,a,c,q in ranking]),hide_index=True)
        st.caption("Ranked by a Wilson lower-bound heuristic; overlapping market patterns and pair selection can invalidate statistical confidence. Not a future win probability.")
    else:st.info("No pair has enough fresh data and evaluation cases to rank.")
view()
