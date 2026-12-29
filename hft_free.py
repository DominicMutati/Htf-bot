import time, threading, requests, os, datetime
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)

SYMBOLS = {
    "BTCUSD": {"binance": "BTCUSDT", "label": "Bitcoin", "pip": 1.0, "tp": 3.0, "sl": 2.0},
    "XAUUSD": {"binance": "PAXGUSDT", "label": "Gold", "pip": 0.1, "tp": 0.3, "sl": 0.2},
}
CONFIG = {"bot_name":"NEXUS OMEGA","broker":"NOT CONNECTED","account_type":"-","account_mode":"NO BROKER","server":"Not Connected","login":"Not Connected","symbol":"BTCUSD","running":False,"lot":0.01,"max_open":6,"trade_mode":"BOTH","min_real":55}
balance=0.0; wins=0; losses=0; total=0.0
trades=[]; price_data={}; signals={}
today_str=datetime.date.today().isoformat()
daily_stats={"date":today_str,"BASE":{"wins":0,"total":0},"PRED":{"wins":0,"total":0},"HIST_BASE":{"wins":0,"total":0},"HIST_PRED":{"wins":0,"total":0}}

def check_new_day():
    global today_str, daily_stats
    d=datetime.date.today().isoformat()
    if d!=today_str:
        today_str=d
        daily_stats={"date":d,"BASE":{"wins":0,"total":0},"PRED":{"wins":0,"total":0},"HIST_BASE":daily_stats["HIST_BASE"],"HIST_PRED":daily_stats["HIST_PRED"]}
        print(f"NEW DAY {d} - live reset, history kept",flush=True)

def real_conf(key):
    live=daily_stats[key]; hist=daily_stats["HIST_"+key]
    tot=live["total"]+hist["total"]
    if tot<5: return None
    return round((live["wins"]+hist["wins"])/tot*100)

def backtest_history():
    print("BUILDING CONFIDENCE FROM LAST DATA...",flush=True)
    for base, cfg in list(SYMBOLS.items()):
        try:
            bsym=cfg["binance"]
            r=requests.get(f"https://data-api.binance.vision/api/v3/klines?symbol={bsym}&interval=1s&limit=500",timeout=5)
            closes=[float(x[4]) for x in r.json()]
            pip=cfg["pip"]; tp=cfg["tp"]*pip; sl=cfg["sl"]*pip
            for i in range(5, len(closes)-5):
                last5=closes[i-5:i]
                diffs=[last5[j+1]-last5[j] for j in range(4)]
                is_pred=all(d>0 for d in diffs) or all(d<0 for d in diffs)
                last2=diffs[-2:]
                sig=None
                if all(d>0 for d in last2): sig="BUY"
                if all(d<0 for d in last2): sig="SELL"
                if not sig: continue
                entry=closes[i]
                win=None
                for k in range(i+1, min(i+4, len(closes))):
                    p=closes[k]
                    if sig=="BUY":
                        if p>=entry+tp: win=True; break
                        if p<=entry-sl: win=False; break
                    else:
                        if p<=entry-tp: win=True; break
                        if p>=entry+sl: win=False; break
                if win is None: continue
                key="HIST_PRED" if is_pred else "HIST_BASE"
                daily_stats[key]["total"]+=1
                if win: daily_stats[key]["wins"]+=1
        except Exception as e:
            print(f"history {base} error {e}",flush=True)
    print(f"HISTORY DONE: BASE {daily_stats['HIST_BASE']['wins']}/{daily_stats['HIST_BASE']['total']} = {real_conf('BASE')}% | PRED {daily_stats['HIST_PRED']['wins']}/{daily_stats['HIST_PRED']['total']} = {real_conf('PRED')}%",flush=True)

MT5 = None
try:
    import MetaTrader5 as MT5
    if MT5.initialize():
        info = MT5.account_info()
        if info:
            CONFIG["login"]=info.login; CONFIG["server"]=info.server; CONFIG["broker"]=info.server
            CONFIG["account_mode"]="DEMO" if info.trade_mode==0 else "REAL"
            balance=float(info.balance)
            print(f"MT5 CONNECTED: {info.login} {info.server} {CONFIG['account_mode']} Bal={balance}",flush=True)
except Exception as e:
    print(f"MT5 not available: {e}",flush=True); MT5=None

if MT5:
    try:
        all_syms = [x.name for x in MT5.symbols_get()]
        for base in list(SYMBOLS.keys()):
            if base in all_syms:
                MT5.symbol_select(base, True); continue
            for name in all_syms:
                if name.startswith(base):
                    SYMBOLS[name] = SYMBOLS.pop(base)
                    if CONFIG["symbol"] == base: CONFIG["symbol"] = name
                    MT5.symbol_select(name, True)
                    print(f"AUTO SYMBOL: {base} -> {name}", flush=True); break
    except Exception as e: print(f"auto symbol error {e}",flush=True)

backtest_history()

def get_filling_mode(sym):
    if MT5:
        try:
            info = MT5.symbol_info(sym)
            if info:
                if info.filling_mode & 2: return MT5.ORDER_FILLING_IOC
                if info.filling_mode & 1: return MT5.ORDER_FILLING_FOK
        except: pass
    return MT5.ORDER_FILLING_RETURN

def get_live_balance():
    global balance
    if MT5:
        try:
            info=MT5.account_info()
            if info: balance=float(info.balance); return balance
        except: pass
    return balance

def get_lot_by_strength(strength, is_pred):
    if strength>=85: lot=0.05
    elif strength>=70: lot=0.03
    elif strength>=60: lot=0.02
    else: lot=0.01
    if is_pred and lot<0.08:
        if lot==0.01: lot=0.02
        elif lot==0.02: lot=0.03
        elif lot==0.03: lot=0.05
        elif lot==0.05: lot=0.08
    return min(0.08, lot)

for sym in SYMBOLS:
    price_data[sym]={"moves":deque(maxlen=50),"last_price":0}
    signals[sym]={"signal":"WAIT","strength":0,"real_conf":real_conf("BASE"),"pred":False,"updated":0}

def get_tick(sym):
    if MT5:
        try:
            MT5.symbol_select(sym, True)
            t=MT5.symbol_info_tick(sym)
            if t and t.ask>0: return float(t.bid), float(t.ask)
        except: pass
    return 0,0

def detect_omega(sym, bid, ask, now_ms):
    pd=price_data[sym]
    mid=(bid+ask)/2
    if pd["last_price"]>0 and mid!=pd["last_price"]:
        pd["moves"].append(mid-pd["last_price"])
    pd["last_price"]=mid
    moves=list(pd["moves"])
    if len(moves)<2:
        return None, False, 0, real_conf("BASE")
    last2=moves[-2:]
    echo_up=all(d>0 for d in last2); echo_down=all(d<0 for d in last2)
    signal=None; is_pred=False; strength=0
    if echo_up: signal="BUY"; strength=60
    if echo_down: signal="SELL"; strength=60
    if len(moves)>=5:
        last5=moves[-5:]
        if all(d>0 for d in last5) or all(d<0 for d in last5):
            strength=85; is_pred=True
    key="PRED" if is_pred else "BASE"
    rc=real_conf(key)
    # NO LOSING PATTERNS - if Real <55%, show SKIPPED, do not trade
    allowed = (rc is not None and rc>=CONFIG["min_real"])
    if signal:
        signals[sym]={"signal":signal if allowed else "SKIP","strength":strength,"real_conf":rc,"pred":is_pred,"updated":now_ms,"key":key,"allowed":allowed}
    else:
        signals[sym]={"signal":"WAIT","strength":30,"real_conf":rc,"pred":False,"updated":now_ms,"key":key,"allowed":allowed}
    return signal if allowed else None, is_pred, strength, rc

def close_trade(t, close_price):
    global wins, losses, total
    if not MT5 or t.get("ticket") is None: return False
    try:
        MT5.symbol_select(t["symbol"], True)
        tick=MT5.symbol_info_tick(t["symbol"])
        if tick is None: return False
        otype=MT5.ORDER_TYPE_SELL if t["type"]=="BUY" else MT5.ORDER_TYPE_BUY
        cprice=tick.bid if t["type"]=="BUY" else tick.ask
        req={"action":MT5.TRADE_ACTION_DEAL,"symbol":t["symbol"],"volume":float(t["lot"]),"type":otype,"position":int(t["ticket"]),"price":cprice,"deviation":30,"magic":20261229,"comment":"OMEGA CLOSE","type_time":MT5.ORDER_TIME_GTC,"type_filling":get_filling_mode(t["symbol"])}
        res=MT5.order_send(req)
        if res and res.retcode==MT5.TRADE_RETCODE_DONE:
            pip=SYMBOLS.get(t["symbol"],{"pip":1.0})["pip"]
            profit=(close_price-t["entry"])/pip*t["lot"] if t["type"]=="BUY" else (t["entry"]-close_price)/pip*t["lot"]
            is_win=profit>0
            if is_win: wins+=1
            else: losses+=1
            total+=profit
            key="PRED" if t.get("pred") else "BASE"
            daily_stats[key]["total"]+=1
            if is_win: daily_stats[key]["wins"]+=1
            print(f"LEARN LIVE {key}: {daily_stats[key]['wins']}/{daily_stats[key]['total']} + HIST = Real {real_conf(key)}%",flush=True)
            return True
        return False
    except Exception as e:
        print(f"close error {e}",flush=True); return False

@app.route('/')
def home():
    return f"""
    <html><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px'>
    <h1 style='color:#00ff88'>NEXUS OMEGA - REAL</h1>
    <div>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | Max Open: 6 | NO LOSING PATTERNS - Min Real 55%</div>
    <div id='runState' style='font-size:24px;color:#ff3333;margin:10px'>STOPPED</div>
    <div style='font-size:18px'>Balance: $<span id='b'>0</span> | Wins: <span id='w'>0</span> Losses: <span id='l'>0</span> | Open: <span id='open'>0</span>/6</div>
    <div style='background:#1a1a2e;border-radius:10px;padding:10px;margin:10px'>REAL (History+Today): BASE <b id='baseReal'>-</b> | PREDATOR <b id='predReal'>-</b><br><span style='font-size:12px;color:#aaa'>Only trades if Real >= 55% - losing patterns SKIPPED</span></div>
    <div>Trading: <b id='mode'>BOTH - AUTO SWITCH</b></div>
    <div style='display:flex;justify-content:center;gap:10px;margin:15px'>
      <div style='background:#1a1a2e;border-radius:15px;padding:15px;width:45%'><b>BTC SIGNAL</b><div id='btcSig' style='font-size:24px'>WAIT</div><div id='btcStrength'>Strength 0</div><div id='btcReal' style='color:#00ff88'>Real: -</div><div id='btcLot'>Lot: 0.01</div></div>
      <div style='background:#1a1a2e;border-radius:15px;padding:15px;width:45%'><b>GOLD SIGNAL</b><div id='goldSig' style='font-size:24px'>WAIT</div><div id='goldStrength'>Strength 0</div><div id='goldReal' style='color:#00ff88'>Real: -</div><div id='goldLot'>Lot: 0.01</div></div>
    </div>
    <div id='trades'></div>
    <div style='margin:15px'><button onclick="setMode('BTC')" style='padding:15px;background:#333;color:white'>BTC ONLY</button>
    <button onclick="setMode('GOLD')" style='padding:15px;background:#333;color:white'>GOLD ONLY</button>
    <button onclick="setMode('BOTH')" style='padding:15px;background:#00ff88;color:black'>BOTH - AUTO SWITCH</button></div>
    <button onclick="doStart()" style='padding:15px 30px;background:#00ff88;font-size:18px'>START</button>
    <button onclick="doStop()" style='padding:15px 30px;background:#ff3333;color:white;font-size:18px'>STOP</button>
    <div id='msg'></div>
    <script>
    async function doStart(){{await fetch('/start');document.getElementById('runState').innerText='RUNNING - TRADING';document.getElementById('runState').style.color='#00ff88';}}
    async function doStop(){{await fetch('/stop');document.getElementById('runState').innerText='STOPPED';document.getElementById('runState').style.color='#ff3333';}}
    async function setMode(m){{await fetch('/set_mode?mode='+m);document.getElementById('mode').innerText=m;}}
    function showSig(a,b,c,d,s){{a.innerText=s.signal;a.style.color=s.signal=='BUY'?'#00ff88':s.signal=='SELL'?'#ff3333':s.signal=='SKIP'?'#ff9900':'#aaa';b.innerText='Strength '+s.strength;c.innerText='Real: '+(s.real_conf===null?'Learning...':s.real_conf+'%')+(s.signal=='SKIP'?' - SKIPPED LOSING':'');d.innerText='Lot: '+(s.strength>=85?'0.05':s.strength>=60?'0.02':'0.01');}}
    setInterval(async()=>{{let r=await fetch('/status');let d=await r.json();document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('open').innerText=(d.trades||[]).length;document.getElementById('runState').innerText=d.running?'RUNNING - TRADING':'STOPPED';document.getElementById('runState').style.color=d.running?'#00ff88':'#ff3333';let bd=d.daily.BASE, pd=d.daily.PRED, hb=d.daily.HIST_BASE, hp=d.daily.HIST_PRED;let bTot=bd.total+hb.total, pTot=pd.total+hp.total;document.getElementById('baseReal').innerText=bTot<5?'Learning...':Math.round((bd.wins+hb.wins)/bTot*100)+'% ('+bTot+' trades)'+(Math.round((bd.wins+hb.wins)/bTot*100)<55?' - BLOCKED':' - ALLOWED');document.getElementById('predReal').innerText=pTot<5?'Learning...':Math.round((pd.wins+hp.wins)/pTot*100)+'% ('+pTot+' trades)'+(Math.round((pd.wins+hp.wins)/pTot*100)<55?' - BLOCKED':' - ALLOWED');document.getElementById('trades').innerHTML=(d.trades||[]).map(x=>x.type+' '+x.symbol+' @ '+x.entry+' Lot '+x.lot+'<br>').join('')||'No open';let s=d.signals||{{}};let b=Object.keys(s).find(k=>k.startsWith('BTC'));let g=Object.keys(s).find(k=>k.startsWith('XAU'));if(b) showSig(document.getElementById('btcSig'),document.getElementById('btcStrength'),document.getElementById('btcReal'),document.getElementById('btcLot'),s[b]);if(g) showSig(document.getElementById('goldSig'),document.getElementById('goldStrength'),document.getElementById('goldReal'),document.getElementById('goldLot'),s[g]);}},1000)
    </script></body></html>
    """
@app.route('/status')
def status():
    bal=get_live_balance()
    return jsonify({"balance":round(bal,2),"wins":wins,"losses":losses,"total":round(total,2),"running":CONFIG["running"],"config":CONFIG,"trades":trades,"signals":signals,"daily":daily_stats})
@app.route('/start')
def start(): CONFIG["running"]=True; return "STARTED"
@app.route('/stop')
def stop(): CONFIG["running"]=False; return "STOPPED"
@app.route('/set_mode')
def set_mode():
    if "mode" in request.args and request.args["mode"] in ["BTC","GOLD","BOTH"]:
        CONFIG["trade_mode"]=request.args["mode"]
    return jsonify(CONFIG)

PORT=int(os.environ.get("PORT",10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0",port=PORT),daemon=True).start()
print("NEXUS OMEGA - NO LOSING PATTERNS - MIN REAL 55%",flush=True)

last_trade_time={sym:0 for sym in SYMBOLS}
while True:
    try:
        check_new_day()
        now_ms=time.time()*1000
        if MT5:
            try:
                poss=MT5.positions_get()
                live=set([int(x.ticket) for x in poss]) if poss else set()
                trades=[t for t in trades if t.get("ticket") in live]
            except: pass
        if CONFIG["running"]:
            still=[]
            for t in trades:
                sym=t["symbol"]; bid,ask=get_tick(sym)
                if bid==0: still.append(t); continue
                p=ask if t["type"]=="BUY" else bid
                pip=SYMBOLS.get(sym,{"pip":1.0})["pip"]
                tp_dist=t["tp_pips"]*pip; sl_dist=t["sl_pips"]*pip
                should=False
                if t["type"]=="BUY":
                    if p>=t["entry"]+tp_dist: should=True
                    if p<=t["entry"]-sl_dist: should=True
                    if p>=t["entry"]+pip*1.5 and t.get("sl") is None: t["sl"]=t["entry"]+pip*0.5
                    if t.get("sl") and p<=t["sl"]: should=True
                else:
                    if p<=t["entry"]-tp_dist: should=True
                    if p>=t["entry"]+sl_dist: should=True
                    if p<=t["entry"]-pip*1.5 and t.get("sl") is None: t["sl"]=t["entry"]-pip*0.5
                    if t.get("sl") and p>=t["sl"]: should=True
                if now_ms-t["time"]>3000: should=True
                if should:
                    if close_trade(t,p): print(f">>> CLOSED {t['type']} {sym} @ {p}",flush=True)
                    else: still.append(t)
                else: still.append(t)
            trades=still
        for sym in list(SYMBOLS.keys()):
            bid,ask=get_tick(sym)
            if bid>0: detect_omega(sym,bid,ask,now_ms)
        if CONFIG["running"] and len(trades)<CONFIG["max_open"]:
            active=[]
            if CONFIG["trade_mode"]=="BTC": active=[s for s in SYMBOLS if s.startswith("BTC")]
            elif CONFIG["trade_mode"]=="GOLD": active=[s for s in SYMBOLS if s.startswith("XAU")]
            else: active=list(SYMBOLS.keys())
            if CONFIG["trade_mode"]=="BOTH":
                active=sorted(active, key=lambda s: signals.get(s,{"strength":0})["strength"], reverse=True)
            for sym in active:
                if len(trades)>=CONFIG["max_open"]: break
                if len([x for x in trades if x["symbol"]==sym])>=3: continue
                if now_ms-last_trade_time[sym]<1000: continue
                sig=signals.get(sym,{"signal":"WAIT","strength":0,"pred":False,"allowed":False})
                # NO LOSING PATTERNS - double check here too
                if not sig.get("allowed"): continue
                signal=sig["signal"] if sig["signal"] in ["BUY","SELL"] else None
                is_pred=sig["pred"]; strength=sig["strength"]
                if not signal: continue
                lot=get_lot_by_strength(strength, is_pred)
                tp_pips=SYMBOLS[sym]["tp"]*1.5 if is_pred else SYMBOLS[sym]["tp"]
                sl_pips=SYMBOLS[sym]["sl"]
                ticket=None
                if MT5:
                    try:
                        bid2,ask2=get_tick(sym)
                        otype=MT5.ORDER_TYPE_BUY if signal=="BUY" else MT5.ORDER_TYPE_SELL
                        price=ask2 if signal=="BUY" else bid2
                        req={"action":MT5.TRADE_ACTION_DEAL,"symbol":sym,"volume":float(lot),"type":otype,"price":price,"deviation":30,"magic":20261229,"comment":"OMEGA","type_time":MT5.ORDER_TIME_GTC,"type_filling":get_filling_mode(sym)}
                        res=MT5.order_send(req)
                        print(f"OMEGA {sym} {signal} Strength={strength} Real={sig.get('real_conf')}% Lot={lot} -> {res.retcode if res else None}",flush=True)
                        if res and res.retcode==MT5.TRADE_RETCODE_DONE:
                            poss=MT5.positions_get(symbol=sym)
                            ticket=poss[-1].ticket if poss else res.order
                    except Exception as e: print(f"order error {e}",flush=True)
                if ticket is not None:
                    entry=ask2 if signal=="BUY" else bid2
                    trades.append({"type":signal,"entry":entry,"symbol":sym,"lot":lot,"ticket":ticket,"time":now_ms,"tp_pips":tp_pips,"sl_pips":sl_pips,"sl":None,"pred":is_pred})
                    last_trade_time[sym]=now_ms
                    print(f">>> OMEGA REAL {sym} {signal} @ {entry} Lot {lot} Strength={strength} Real={sig.get('real_conf')}%",flush=True)
        time.sleep(0.05)
    except Exception as e:
        print(f"Retry {e}",flush=True); time.sleep(0.1)
