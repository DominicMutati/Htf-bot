import time, threading, requests, os
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)

SYMBOLS = {
    "BTCUSD": {"binance": "BTCUSDT", "label": "Bitcoin", "pip": 1.0, "tp": 3.0, "sl": 2.0},
    "XAUUSD": {"binance": "PAXGUSDT", "label": "Gold", "pip": 0.1, "tp": 0.3, "sl": 0.2},
}
CONFIG = {"bot_name":"NEXUS OMEGA","broker":"NOT CONNECTED","account_type":"-","account_mode":"NO BROKER","server":"Not Connected","login":"Not Connected","symbol":"BTCUSD","running":False,"lot":0.01,"max_open":6,"trade_mode":"BOTH"}
balance=0.0; wins=0; losses=0; total=0.0
trades=[]; price_data={}; last_predator={}; signals={}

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

def get_lot_by_conf(conf, is_pred):
    if conf>=90: lot=0.08
    elif conf>=80: lot=0.05
    elif conf>=70: lot=0.03
    elif conf>=60: lot=0.02
    else: lot=0.01
    if is_pred and lot<0.08:
        if lot==0.01: lot=0.02
        elif lot==0.02: lot=0.03
        elif lot==0.03: lot=0.05
        elif lot==0.05: lot=0.08
    return min(0.08, lot)

for sym in SYMBOLS:
    price_data[sym]={"ticks":deque(maxlen=200),"last_tick_time":0,"flicker":0,"micro":0,"predator":False,"last_price":0}
    last_predator[sym]=0
    signals[sym]={"signal":"WAIT","conf":0,"pred":False,"flicker":0,"updated":0}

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
        return micro, bid_vol/tot*100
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
    if len(ticks)<10:
        signals[sym]={"signal":"WAIT","conf":5,"pred":False,"flicker":0,"updated":now_ms}
        return None, False, 0, 5
    # FIXED: 3 ticks not 5
    last3=[x["delta"] for x in ticks[-3:]]
    echo_up=all(d>0 for d in last3); echo_down=all(d<0 for d in last3)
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
    conf=0
    if echo_up or echo_down: conf+=25
    # FIXED: flicker >3 not >8
    if flicker_rate>3: conf+=20
    if flicker_rate>20: conf+=10
    if dna: conf+=25
    if micro>0:
        if echo_up and micro>mid: conf+=15
        if echo_down and micro<mid: conf+=15
    conf=min(95,conf)
    if dna and micro>0:
        if micro>mid+pip*0.2 and echo_up: signal="BUY"; is_pred=True
        if micro<mid-pip*0.2 and echo_down: signal="SELL"; is_pred=True
    if not signal:
        if flicker_rate>3 and echo_up and micro>mid: signal="BUY"
        if flicker_rate>3 and echo_down and micro<mid: signal="SELL"
    # FIXED: ALWAYS show live confidence, never reset to 0
    signals[sym]={"signal":signal if signal else "WAIT","conf":conf,"pred":is_pred,"flicker":flicker_rate,"updated":now_ms}
    return signal, is_pred, flicker_rate, conf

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
    return f"""
    <html><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px'>
    <h1 style='color:#00ff88'>NEXUS OMEGA - REAL</h1>
    <div>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | Auto-Switch: ON | Max Open: 6</div>
    <div id='runState' style='font-size:24px;color:#ff3333;margin:10px'>STOPPED</div>
    <div style='font-size:20px;margin:10px'>Balance: $<span id='b'>0</span> | Wins: <span id='w'>0</span> Losses: <span id='l'>0</span> | Open: <span id='open'>0</span>/6</div>
    <div>Trading: <b id='mode' style='color:#00ff88'>BOTH</b></div>
    <div style='display:flex;justify-content:center;gap:10px;margin:15px'>
      <div style='background:#1a1a2e;border-radius:15px;padding:15px;width:45%'><b>BTC SIGNAL</b><div id='btcSig' style='font-size:24px;color:#00ff88'>WAIT</div><div id='btcConf' style='font-size:18px'>0%</div><div id='btcLot' style='font-size:14px;color:#00ff88'>Lot: 0.01</div><div id='btcPred' style='font-size:12px;color:#aaa'></div><div id='btcFlick' style='font-size:12px;color:#aaa'></div></div>
      <div style='background:#1a1a2e;border-radius:15px;padding:15px;width:45%'><b>GOLD SIGNAL</b><div id='goldSig' style='font-size:24px;color:#ffcc00'>WAIT</div><div id='goldConf' style='font-size:18px'>0%</div><div id='goldLot' style='font-size:14px;color:#00ff88'>Lot: 0.01</div><div id='goldPred' style='font-size:12px;color:#aaa'></div><div id='goldFlick' style='font-size:12px;color:#aaa'></div></div>
    </div>
    <div id='trades' style='margin:10px'></div>
    <div style='margin:15px'><b>WHAT TO TRADE:</b><br><br>
    <button onclick="setMode('BTC')" style='padding:15px 20px;background:#333;color:white;font-size:16px;border-radius:10px'>BTC ONLY</button>
    <button onclick="setMode('GOLD')" style='padding:15px 20px;background:#333;color:white;font-size:16px;border-radius:10px'>GOLD ONLY</button>
    <button onclick="setMode('BOTH')" style='padding:15px 20px;background:#00ff88;color:black;font-size:16px;border-radius:10px'>BOTH - AUTO SWITCH</button>
    </div>
    <div style='margin:10px;font-size:13px;color:#aaa'>Lot auto by strength: 40% = 0.01 | 60% = 0.02 | 70% = 0.03 | 80% = 0.05 | 90%+ = 0.08 MAX</div>
    <button onclick="doStart()" style='padding:15px 30px;background:#00ff88;font-size:18px;border-radius:10px'>START</button>
    <button onclick="doStop()" style='padding:15px 30px;background:#ff3333;color:white;font-size:18px;border-radius:10px'>STOP</button>
    <div id='msg' style='margin-top:10px;color:#00ff88'></div>
    <script>
    async function doStart(){{await fetch('/start');document.getElementById('runState').innerText='RUNNING - TRADING';document.getElementById('runState').style.color='#00ff88';document.getElementById('msg').innerText='STARTED - check CMD for OMEGA lines';}}
    async function doStop(){{await fetch('/stop');document.getElementById('runState').innerText='STOPPED';document.getElementById('runState').style.color='#ff3333';document.getElementById('msg').innerText='STOPPED';}}
    async function setMode(m){{await fetch('/set_mode?mode='+m);document.getElementById('mode').innerText=m=='BOTH'?'BOTH - AUTO SWITCH':m;document.getElementById('msg').innerText='Now trading: '+m;}}
    function lotForConf(c){{if(c>=90) return '0.08'; if(c>=80) return '0.05'; if(c>=70) return '0.03'; if(c>=60) return '0.02'; return '0.01';}}
    function showSig(elSig,elConf,elLot,elPred,elFlick,s){{elSig.innerText=s.signal;elSig.style.color=s.signal=='BUY'?'#00ff88':s.signal=='SELL'?'#ff3333':'#aaa';elConf.innerText=s.conf+'% confidence';elConf.style.color=s.conf>=80?'#00ff88':s.conf>=60?'#ffcc00':'#aaa';elLot.innerText='Lot: '+lotForConf(s.conf)+(s.pred?' + PREDATOR boost':'');elPred.innerText=s.pred?'PREDATOR - DNA FOUND':'BASE';elFlick.innerText='Flicker: '+s.flicker+'/sec';}}
    setInterval(async()=>{{let r=await fetch('/status');let d=await r.json();document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('open').innerText=(d.trades||[]).length;document.getElementById('runState').innerText=d.running?'RUNNING - TRADING':'STOPPED';document.getElementById('runState').style.color=d.running?'#00ff88':'#ff3333';document.getElementById('mode').innerText=d.config.trade_mode=='BOTH'?'BOTH - AUTO SWITCH':d.config.trade_mode;document.getElementById('trades').innerHTML=(d.trades||[]).map(x=>x.type+' '+x.symbol+' @ '+x.entry+' Lot '+x.lot+' Pred:'+x.pred+'<br>').join('')||'No open';let sigs=d.signals||{{}};let b=Object.keys(sigs).find(k=>k.startsWith('BTC'))||'BTCUSD';let g=Object.keys(sigs).find(k=>k.startsWith('XAU'))||'XAUUSD';if(sigs[b]) showSig(document.getElementById('btcSig'),document.getElementById('btcConf'),document.getElementById('btcLot'),document.getElementById('btcPred'),document.getElementById('btcFlick'),sigs[b]);if(sigs[g]) showSig(document.getElementById('goldSig'),document.getElementById('goldConf'),document.getElementById('goldLot'),document.getElementById('goldPred'),document.getElementById('goldFlick'),sigs[g]);}},1000)
    </script></body></html>
    """
@app.route('/status')
def status():
    bal=get_live_balance()
    return jsonify({"balance":round(bal,2),"wins":wins,"losses":losses,"total":round(total,2),"running":CONFIG["running"],"config":CONFIG,"trades":trades,"signals":signals})
@app.route('/start')
def start(): CONFIG["running"]=True; print(">>> START CLICKED - RUNNING=True",flush=True); return "OMEGA STARTED"
@app.route('/stop')
def stop(): CONFIG["running"]=False; print(">>> STOP CLICKED - RUNNING=False",flush=True); return "OMEGA STOPPED"
@app.route('/set_mode')
def set_mode():
    if "mode" in request.args and request.args["mode"] in ["BTC","GOLD","BOTH"]:
        CONFIG["trade_mode"]=request.args["mode"]
    return jsonify(CONFIG)
@app.route('/set_config')
def set_cfg():
    if "lot" in request.args: CONFIG["lot"]=float(request.args["lot"])
    return jsonify(CONFIG)

PORT=int(os.environ.get("PORT",10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0",port=PORT),daemon=True).start()
print("NEXUS OMEGA ACTIVE STARTED - REAL - MAX 6 - DYNAMIC LOT 0.01-0.08 - FIXED",flush=True)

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
        # SIGNALS - update every loop, even when STOPPED, so dashboard shows % - SINGLE detect, no double
        for sym in list(SYMBOLS.keys()):
            bid,ask,sp=get_tick(sym)
            if bid>0: detect_omega(sym,bid,ask,now_ms)
        if CONFIG["running"] and len(trades)<CONFIG["max_open"]:
            active_syms=[]
            if CONFIG["trade_mode"]=="BTC": active_syms=[s for s in SYMBOLS if s.startswith("BTC")]
            elif CONFIG["trade_mode"]=="GOLD": active_syms=[s for s in SYMBOLS if s.startswith("XAU")]
            else: active_syms=list(SYMBOLS.keys())
            if CONFIG["trade_mode"]=="BOTH":
                active_syms=sorted(active_syms, key=lambda s: signals.get(s,{"conf":0})["conf"], reverse=True)
            for sym in active_syms:
                if len(trades)>=CONFIG["max_open"]: break
                if len([x for x in trades if x["symbol"]==sym])>=3: continue
                if now_ms-last_trade_time[sym]<1000: continue
                # Use already computed signal, do NOT call detect again
                sig=signals.get(sym,{"signal":"WAIT","conf":0,"pred":False,"flicker":0})
                signal=sig["signal"] if sig["signal"] in ["BUY","SELL"] else None
                is_pred=sig["pred"]; flicker=sig["flicker"]; conf=sig["conf"]
                if not signal: continue
                lot=get_lot_by_conf(conf, is_pred)
                tp_pips=SYMBOLS[sym]["tp"]*1.5 if is_pred else SYMBOLS[sym]["tp"]
                sl_pips=SYMBOLS[sym]["sl"]
                ticket=None
                if MT5:
                    try:
                        bid2,ask2,_=get_tick(sym)
                        otype=MT5.ORDER_TYPE_BUY if signal=="BUY" else MT5.ORDER_TYPE_SELL
                        price=ask2 if signal=="BUY" else bid2
                        req={"action":MT5.TRADE_ACTION_DEAL,"symbol":sym,"volume":float(lot),"type":otype,"price":price,"deviation":30,"magic":20261229,"comment":"OMEGA","type_time":MT5.ORDER_TIME_GTC,"type_filling":get_filling_mode(sym)}
                        res=MT5.order_send(req)
                        print(f"OMEGA {sym} {signal} Conf={conf}% Lot={lot} Pred={is_pred} -> {res.retcode if res else None}",flush=True)
                        if res and res.retcode==MT5.TRADE_RETCODE_DONE:
                            poss=MT5.positions_get(symbol=sym)
                            ticket=poss[-1].ticket if poss else res.order
                    except Exception as e: print(f"order error {e}",flush=True)
                if ticket is not None:
                    entry=ask2 if signal=="BUY" else bid2
                    trades.append({"type":signal,"entry":entry,"symbol":sym,"lot":lot,"ticket":ticket,"time":now_ms,"tp_pips":tp_pips,"sl_pips":sl_pips,"sl":None,"pred":is_pred})
                    last_trade_time[sym]=now_ms
                    print(f">>> OMEGA REAL {sym} {signal} @ {entry} Lot {lot} Pred={is_pred} Conf={conf}%",flush=True)
        time.sleep(0.05)
    except Exception as e:
        print(f"Retry {e}",flush=True); time.sleep(0.1)
