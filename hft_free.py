import time, threading, requests, os
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)

# OMEGA ACTIVE - REAL - NO DAILY STOP - NO SPREAD FILTER
SYMBOLS = {
    "BTCUSD": {"binance": "BTCUSDT", "label": "Bitcoin", "pip": 1.0, "tp": 3.0, "sl": 2.0},
    "XAUUSD": {"binance": "PAXGUSDT", "label": "Gold", "pip": 0.1, "tp": 0.3, "sl": 0.2},
}
CONFIG = {"bot_name":"NEXUS OMEGA","broker":"NOT CONNECTED","account_type":"-","account_mode":"NO BROKER","server":"Not Connected","login":"Not Connected","symbol":"BTCUSD","running":False,"lot":0.01,"max_open":4}
balance=0.0; wins=0; losses=0; total=0.0
trades=[]; price_data={}; last_predator={}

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

for sym in SYMBOLS:
    price_data[sym]={"ticks":deque(maxlen=200),"last_tick_time":0,"flicker":0,"micro":0,"dna_score":0,"predator":False,"last_price":0}
    last_predator[sym]=0

def get_tick(sym):
    if MT5:
        try:
            MT5.symbol_select(sym, True)
            t=MT5.symbol_info_tick(sym)
            if t and t.ask>0: return float(t.bid), float(t.ask), float(t.ask)-float(t.bid)
        except: pass
    return 0,0,0

def get_book_micro(sym):
    try:
        bsym=SYMBOLS[sym]["binance"]
        r=requests.get(f"https://data-api.binance.vision/api/v3/depth?symbol={bsym}&limit=5",timeout=0.5)
        d=r.json()
        bid=float(d['bids'][0][0]); ask=float(d['asks'][0][0])
        bid_vol=float(d['bids'][0][1]); ask_vol=float(d['asks'][0][1])
        tot=bid_vol+ask_vol
        if tot==0: return (bid+ask)/2, 50
        micro=(bid*ask_vol + ask*bid_vol)/tot
        imb=bid_vol/tot*100
        return micro, imb
    except: return 0,50

def detect_omega(sym, bid, ask, now_ms):
    pd=price_data[sym]
    mid=(bid+ask)/2
    if pd["last_price"]>0:
        gap_ms=now_ms-pd["last_tick_time"]
        if gap_ms<100: pd["flicker"]+=1
        else: pd["flicker"]=max(0,pd["flicker"]-1)
        pd["ticks"].append({"p":mid,"t":now_ms,"gap":gap_ms,"delta":mid-pd["last_price"]})
    pd["last_price"]=mid; pd["last_tick_time"]=now_ms
    ticks=list(pd["ticks"])
    if len(ticks)<10: return None, False, 0
    last5=[x["delta"] for x in ticks[-5:]]
    echo_up=all(d>0 for d in last5)
    echo_down=all(d<0 for d in last5)
    recent=[x for x in ticks if now_ms-x["t"]<1000]
    flicker_rate=len(recent)
    gaps=[x["gap"] for x in ticks[-10:]]
    avg_gap=sum(gaps)/len(gaps) if gaps else 100
    dna=False
    if avg_gap<60 and flicker_rate>20:
        if max(gaps)-min(gaps)<30: dna=True
    pd["predator"]=dna
    if dna: last_predator[sym]=now_ms
    micro, imb = get_book_micro(sym)
    pd["micro"]=micro
    signal=None; is_pred=False
    pip=SYMBOLS[sym]["pip"]
    if dna and micro>0:
        if micro>mid+pip*0.2 and echo_up: signal="BUY"; is_pred=True
        if micro<mid-pip*0.2 and echo_down: signal="SELL"; is_pred=True
    if not signal:
        if flicker_rate>8 and echo_up and micro>mid: signal="BUY"
        if flicker_rate>8 and echo_down and micro<mid: signal="SELL"
    return signal, is_pred, flicker_rate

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
            if profit>0: wins+=1
            else: losses+=1
            total+=profit
            return True
        return False
    except Exception as e:
        print(f"close error {e}",flush=True); return False

@app.route('/')
def home():
    return f"<html><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial'><h1 style='color:#00ff88'>NEXUS OMEGA - REAL</h1><div>Broker: {CONFIG['broker']} | {CONFIG['account_mode']}</div><div>Balance: $<span id='b'>0</span> | Wins: <span id='w'>0</span> Losses: <span id='l'>0</span></div><div id='trades'></div><button onclick=\"fetch('/start')\" style='padding:15px;background:#00ff88;font-size:18px'>START</button><button onclick=\"fetch('/stop')\" style='padding:15px;background:#ff3333;color:white;font-size:18px'>STOP</button><script>setInterval(async()=>{{let r=await fetch('/status');let d=await r.json();document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('trades').innerHTML=(d.trades||[]).map(x=>x.type+' '+x.symbol+' @ '+x.entry+' Lot '+x.lot+' Pred:'+x.pred+'<br>').join('')||'No open';}},1000)</script></body></html>"
@app.route('/status')
def status():
    bal=get_live_balance()
    return jsonify({"balance":round(bal,2),"wins":wins,"losses":losses,"total":round(total,2),"running":CONFIG["running"],"config":CONFIG,"trades":trades})
@app.route('/start')
def start(): CONFIG["running"]=True; return "OMEGA STARTED"
@app.route('/stop')
def stop(): CONFIG["running"]=False; return "OMEGA STOPPED"
@app.route('/set_config')
def set_cfg():
    if "lot" in request.args: CONFIG["lot"]=float(request.args["lot"])
    return jsonify(CONFIG)

PORT=int(os.environ.get("PORT",10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0",port=PORT),daemon=True).start()
print("NEXUS OMEGA ACTIVE STARTED - REAL - BTC+GOLD - NO STOP - NO SPREAD FILTER",flush=True)

last_trade_time={sym:0 for sym in SYMBOLS}
while True:
    try:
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
                sym=t["symbol"]; bid,ask,spread=get_tick(sym)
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
                    if close_trade(t,p): print(f">>> OMEGA CLOSED {t['type']} {sym} @ {p} Pred={t.get('pred')}",flush=True)
                    else: still.append(t)
                else: still.append(t)
            trades=still
        if CONFIG["running"] and len(trades)<CONFIG["max_open"]:
            for sym in list(SYMBOLS.keys()):
                if now_ms-last_trade_time[sym]<2000: continue
                if len([x for x in trades if x["symbol"]==sym])>=2: continue
                bid,ask,spread=get_tick(sym)
                if bid==0: continue
                # NO SPREAD FILTER - REMOVED
                signal, is_pred, flicker = detect_omega(sym, bid, ask, now_ms)
                if not signal: continue
                lot=CONFIG["lot"]*3 if is_pred else CONFIG["lot"]
                tp_pips=SYMBOLS[sym]["tp"]*1.5 if is_pred else SYMBOLS[sym]["tp"]
                sl_pips=SYMBOLS[sym]["sl"]
                ticket=None
                if MT5:
                    try:
                        otype=MT5.ORDER_TYPE_BUY if signal=="BUY" else MT5.ORDER_TYPE_SELL
                        price=ask if signal=="BUY" else bid
                        req={"action":MT5.TRADE_ACTION_DEAL,"symbol":sym,"volume":float(lot),"type":otype,"price":price,"deviation":30,"magic":20261229,"comment":"OMEGA","type_time":MT5.ORDER_TIME_GTC,"type_filling":get_filling_mode(sym)}
                        res=MT5.order_send(req)
                        print(f"OMEGA {sym} {signal} Pred={is_pred} Flicker={flicker} -> {res.retcode if res else None}",flush=True)
                        if res and res.retcode==MT5.TRADE_RETCODE_DONE:
                            poss=MT5.positions_get(symbol=sym)
                            ticket=poss[-1].ticket if poss else res.order
                    except Exception as e: print(f"order error {e}",flush=True)
                if ticket is not None:
                    entry=ask if signal=="BUY" else bid
                    trades.append({"type":signal,"entry":entry,"symbol":sym,"lot":lot,"ticket":ticket,"time":now_ms,"tp_pips":tp_pips,"sl_pips":sl_pips,"sl":None,"pred":is_pred})
                    last_trade_time[sym]=now_ms
                    print(f">>> OMEGA REAL {sym} {signal} @ {entry} Lot {lot} Pred={is_pred}",flush=True)
        time.sleep(0.01)
    except Exception as e:
        print(f"Retry {e}",flush=True); time.sleep(0.1)
