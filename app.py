import os,time,json,threading,queue
import requests,numpy as np,pandas as pd,streamlit as st
st.set_page_config(page_title='FX signal lab',layout='wide')
def key(n):
    try:return st.secrets.get(n,os.getenv(n,''))
    except Exception:return os.getenv(n,'')
def indicators(a):
    s=pd.Series(a,dtype=float); e=s.ewm(span=9,adjust=False).mean(); f=s.ewm(span=21,adjust=False).mean(); d=s.diff(); up=d.clip(lower=0).ewm(alpha=1/14,adjust=False).mean(); dn=(-d.clip(upper=0)).ewm(alpha=1/14,adjust=False).mean(); r=100*up/(up+dn).replace(0,np.nan); m=s.ewm(span=12,adjust=False).mean()-s.ewm(span=26,adjust=False).mean(); h=m-m.ewm(span=9,adjust=False).mean(); mid=s.rolling(20).mean(); sd=s.rolling(20).std(); return e,f,r,h,mid,sd

def signal(a):
    if len(a)<35:return 'WAIT'
    e,f,r,h,mid,sd=indicators(a); i=-1; p=a[-1]
    if e.iloc[i]>f.iloc[i] and 50<r.iloc[i]<70 and h.iloc[i]>0 and p<mid.iloc[i]+2*sd.iloc[i]:return 'BUY'
    if e.iloc[i]<f.iloc[i] and 30<r.iloc[i]<50 and h.iloc[i]<0 and p>mid.iloc[i]-2*sd.iloc[i]:return 'SELL'
    return 'WAIT'

class Feed:
    def __init__(self,source,pair,token):
        self.q=queue.Queue(maxsize=20000); self.stop=threading.Event(); self.error='Connecting'; self.source=source; self.pair=pair; self.token=token; threading.Thread(target=self.run,daemon=True).start()
    def put(self,t,p):
        if not self.q.full():self.q.put((float(t),float(p)))
    def run(self):
        try:
            if self.source=='Synthetic demo':
                rng=np.random.default_rng(); p=1.08
                while not self.stop.wait(.5):
                    p+=rng.normal(0,.00004); self.put(time.time(),p); self.error='Synthetic feed'
            elif self.source=='OTCharts OTC':
                with requests.get('https://otcharts.com/v1/stream',params={'venue':'otc','symbol':self.pair},headers={'Authorization':'Bearer '+self.token},stream=True,timeout=(10,35)) as r:
                    r.raise_for_status(); event=''
                    for line in r.iter_lines(chunk_size=1,decode_unicode=True):
                        if self.stop.is_set():break
                        if line.startswith('event:'):event=line[6:].strip()
                        if line.startswith('data:'):
                            b=json.loads(line[5:]);
                            if event=='closed':raise ValueError('Instrument closed')
                            if event=='tick':self.put(float(b['time'])-7200,b['price']); self.error='Receiving OTC ticks'
            else:
                import websocket
                ws=websocket.create_connection('wss://ws.twelvedata.com/v1/quotes/price?apikey='+self.token,timeout=10)
                try:
                    ws.send(json.dumps({'action':'subscribe','params':{'symbols':self.pair}}))
                    while not self.stop.is_set():
                        b=json.loads(ws.recv());
                        if b.get('event')=='price':self.put(b['timestamp'],b['price']); self.error='Receiving forex ticks'
                        elif b.get('status')=='error':raise ValueError('Subscription rejected')
                finally:ws.close()
        except Exception as e:self.error='Feed stopped: '+type(e).__name__+' (check key, plan and market hours)'

st.title('FX signal lab')
st.warning('Experimental paper-trading signals only. No verified trading edge. Feed prices, Telegram latency and broker execution can differ.')
source=st.sidebar.selectbox('Data source',['Synthetic demo','Twelve Data forex','OTCharts OTC']); pair=st.sidebar.selectbox('Pair',['EURUSD_otc','GBPUSD_otc','USDJPY_otc','AUDUSD_otc'] if source=='OTCharts OTC' else ['EUR/USD','GBP/USD','USD/JPY','AUD/USD']); expiry=st.sidebar.selectbox('Expiry / bar duration (seconds)',[5,15,30,60]); payout=st.sidebar.number_input('Simulated payout %',1,100,92); alerts=st.sidebar.checkbox('Telegram paper alerts'); token=key('OTCHARTS_API_KEY' if source=='OTCharts OTC' else 'TWELVE_DATA_API_KEY'); tg=key('TELEGRAM_BOT_TOKEN'); chat=key('TELEGRAM_CHAT_ID')
if 'feed' not in st.session_state:st.session_state.feed=None
if st.sidebar.button('Stop') and st.session_state.feed:st.session_state.feed.stop.set();st.session_state.feed=None
if st.sidebar.button('Start / reset'):
    if st.session_state.feed:st.session_state.feed.stop.set();st.session_state.feed=None
    if source!='Synthetic demo' and not token:st.error('Missing API key in Secrets')
    else:
        st.session_state.feed=Feed(source,pair,token);st.session_state.lab={'config':(source,pair,expiry,payout,alerts),'bars':{},'trades':[],'last':0,'call':'WAIT','tick':0,'price':0,'telegram':''}
@st.fragment(run_every=1)
def dashboard():
    feed=st.session_state.feed
    if not feed:st.info('Select a feed and press Start / reset. Demo needs no keys.');return
    x=st.session_state.lab; src,sym,n,pay,notify=x['config'];st.caption(f'{src} | {sym} | {n}s | {feed.error}');
    if (source,pair,expiry,payout,alerts)!=x['config']:st.warning('Settings changed; press Start / reset to apply.')
    while not feed.q.empty():
        t,p=feed.q.get();
        if t<x['tick']:continue
        x['tick']=t;x['price']=p;b=int(t//n)*n; x['bars'][b]=p
        for trade in x['trades']:
            if trade['result']=='OPEN' and t>=trade['due']:
                trade['result']='VOID' if t-trade['due']>max(2,n/2) else ('TIE' if p==trade['entry'] else ('WIN' if (p>trade['entry'])==(trade['signal']=='BUY') else 'LOSS'))
        done=sorted(k for k in x['bars'] if k<b)
        if done and done[-1]>x['last']:
            x['last']=done[-1]; recent=done[-35:]; fresh=abs(time.time()-t)<3; contiguous=len(recent)==35 and all(v-u==n for u,v in zip(recent,recent[1:])) and b-recent[-1]==n
            x['call']=signal([x['bars'][k] for k in done[-150:]]) if fresh and contiguous else 'WAIT'
            if x['call']!='WAIT':
                tr={'signal':x['call'],'entry':p,'due':t+n,'result':'OPEN'};x['trades'].append(tr)
                if notify and tg and chat:
                    msg=f'PAPER ONLY | {src} | {sym} | {x["call"]} | {n}s | entry {p:.6f} | not a verified trade recommendation'
                    def send(message):
                        try:requests.post('https://api.telegram.org/bot'+tg+'/sendMessage',json={'chat_id':chat,'text':message},timeout=5).raise_for_status();x['telegram']='Telegram sent'
                        except Exception:x['telegram']='Telegram failed; check token/chat ID'
                    threading.Thread(target=send,args=(msg,),daemon=True).start()
        if len(x['bars'])>300:del x['bars'][min(x['bars'])]
    stale=not x['tick'] or abs(time.time()-x['tick'])>3
    st.metric('Experimental paper signal','WAIT' if stale else x['call']);st.caption('Stale / no recent tick' if stale else f'Latest price {x["price"]:.6f}');st.caption(x['telegram']);
    if x['bars']:st.line_chart(pd.Series(x['bars']).rename('Price'))
    trades=x['trades']; w=sum(t['result']=='WIN' for t in trades); l=sum(t['result']=='LOSS' for t in trades); a,b,c=st.columns(3);a.metric('Settled wins / losses',f'{w} / {l}');b.metric('Paper win rate',f'{w/(w+l):.1%}' if w+l else '—');c.metric('Paper P/L (1 unit stake)',f'{w*pay/100-l:.2f}');st.caption('Ties, voids and open contracts excluded from win rate. Entry/expiry approximated by feed ticks.');st.dataframe(pd.DataFrame(trades[-100:]),use_container_width=True)
dashboard()
