import time, threading, requests, os
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)

# SYMBOLS - BASE names only. Bot auto-finds broker version below.
SYMBOLS = {
    "BTCUSD": {"binance": "BTCUSDT", "label": "Bitcoin"},
    "XAUUSD": {"binance": "PAXGUSDT", "label": "Gold"},
    "EURUSD": {"binance": "EURUSDT", "label": "Euro/USD"},
    "GBPUSD": {"binance": "GBPUSDT", "label": "GBP/USD"},
    "US30": {"binance": "BTCUSDT", "label": "US30"},
}

# CHANGED: pip = PIP START, sl = separate SL box, BE fixed 3 pips
CONFIG = {"bot_name":"NEXUS AI","broker":"NOT CONNECTED","account_type":"-","account_mode":"NO BROKER","server":"Not Connected","login":"Not Connected","symbol":"BTCUSD","running":False,"lot":0.04,"max_lot":100000,"max_open":3,"pip":1.0,"sl":-1.0}
balance=0.0; wins=0; losses=0; total=0.0
trades=[]; history=deque(maxlen=100); price=0; last_price=0; last_time=0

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

# SYMBOL ONLY - AUTO-DETECT ANY BROKER: BTCUSD -> BTCUSD / BTCUSDz / BTCUSDm / BTCUSD. etc
if MT5:
    try:
        all_syms = [x.name for x in MT5.symbols_get()]
        for base in list(SYMBOLS.keys()):
            if base in all_syms:
                MT5.symbol_select(base, True)
                continue
            for name in all_syms:
                if name.startswith(base):
                    SYMBOLS[name] = SYMBOLS.pop(base)
                    if CONFIG["symbol"] == base:
                        CONFIG["symbol"] = name
                    MT5.symbol_select(name, True)
                    print(f"AUTO SYMBOL: {base} -> {name}", flush=True)
                    break
    except Exception as e:
        print(f"auto symbol error {e}", flush=True)

def get_live_balance():
    global balance
    if MT5:
        try:
            info=MT5.account_info()
            if info: balance=float(info.balance); return balance
        except: pass
    return balance

def get_mt5_snapshot():
    bal=get_live_balance(); equity=bal; floating=0.0; mt5_trades=[]
    if MT5:
        try:
            info=MT5.account_info()
            if info:
                bal=float(info.balance); equity=float(info.equity); floating=float(info.profit)
            poss=MT5.positions_get()
            if poss:
                for pos in poss:
                    mt5_trades.append({"type":"BUY" if pos.type==0 else "SELL","entry":float(pos.price_open),"highest":float(pos.price_open),"lowest":float(pos.price_open),"sl":None,"lot":float(pos.volume),"ticket":int(pos.ticket),"symbol":pos.symbol,"profit":round(float(pos.profit),2),"mode":"MT5"})
        except: pass
    return bal, equity, floating, mt5_trades

def get_price():
    sym=CONFIG["symbol"]
    if MT5:
        try:
            MT5.symbol_select(sym, True)
            tick=MT5.symbol_info_tick(sym)
            if tick and tick.ask>0: return float(tick.ask)
        except: pass
    try:
        bsym=SYMBOLS.get(sym,{}).get("binance","BTCUSDT")
        r=requests.get(f"https://data-api.binance.vision/api/v3/ticker/price?symbol={bsym}",timeout=1)
        return float(r.json()['price'])
    except: return 0

def get_pip_size(sym):
    if "XAU" in sym: return 0.1
    if "BTC" in sym or "US30" in sym: return 1.0
    return 0.0001

# ADDED ONLY - FILLING AUTO-DETECT ANY BROKER
def get_filling_mode(sym):
    if MT5:
        try:
            info = MT5.symbol_info(sym)
            if info:
                if info.filling_mode & 2:
                    return MT5.ORDER_FILLING_IOC
                if info.filling_mode & 1:
                    return MT5.ORDER_FILLING_FOK
        except: pass
    return MT5.ORDER_FILLING_RETURN

def get_book_pct():
    try:
        bsym=SYMBOLS.get(CONFIG["symbol"],{}).get("binance","BTCUSDT")
        r=requests.get(f"https://data-api.binance.vision/api/v3/depth?symbol={bsym}&limit=20",timeout=1)
        d=r.json()
        bids=sum(float(b[1]) for b in d['bids']); asks=sum(float(a[1]) for a in d['asks'])
        tot=bids+asks
        if tot==0: return 50
        return bids/tot*100
    except: return 50

def book_signal(pct, threshold):
    if pct>=threshold: return "BUY"
    if pct<=(100-threshold): return "SELL"
    return None

def close_real_trade(t, close_price):
    global wins, losses, total
    if not MT5 or t.get("ticket") is None: return False
    try:
        MT5.symbol_select(CONFIG["symbol"], True)
        tick=MT5.symbol_info_tick(CONFIG["symbol"])
        if tick is None: return False
        otype=MT5.ORDER_TYPE_SELL if t["type"]=="BUY" else MT5.ORDER_TYPE_BUY
        cprice=tick.bid if t["type"]=="BUY" else tick.ask
        req={"action":MT5.TRADE_ACTION_DEAL,"symbol":CONFIG["symbol"],"volume":float(t["lot"]),"type":otype,"position":int(t["ticket"]),"price":cprice,"deviation":20,"magic":20261228,"comment":"NEXUS AI CLOSE","type_time":MT5.ORDER_TIME_GTC,"type_filling":get_filling_mode(CONFIG["symbol"])}
        res=MT5.order_send(req)
        print(f"MT5 CLOSE {t['type']} ticket={t['ticket']} -> {res}",flush=True)
        if res and res.retcode==MT5.TRADE_RETCODE_DONE:
            pip_dist=CONFIG["pip"]*get_pip_size(CONFIG["symbol"])
            profit=(close_price-t["entry"])/pip_dist*t["lot"] if t["type"]=="BUY" else (t["entry"]-close_price)/pip_dist*t["lot"]
            if profit>0: wins+=1
            else: losses+=1
            total+=profit
            return True
        return False
    except Exception as e:
        print(f"MT5 close error {e}",flush=True); return False

@app.route('/')
def home():
    opts="".join([f'<option value="{k}" {"selected" if k==CONFIG["symbol"] else ""}>{k} - {v["label"]}</option>' for k,v in SYMBOLS.items()])
    return f"""
    <html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>NEXUS AI - REAL</title>
    <style>body{{background:#0a0a12;color:white;font-family:Arial;text-align:center;padding:15px}}.card{{background:#1a1a2e;border-radius:15px;padding:15px;margin:10px 0}}h1{{color:#00ff88;font-size:28px}}.price{{font-size:32px;font-weight:bold;color:#00ff88}}.bal{{font-size:22px}}button{{padding:15px 30px;font-size:18px;border:none;border-radius:10px;margin:5px;cursor:pointer;font-weight:bold;width:45%}}.start{{background:#00ff88;color:black}}.stop{{background:#ff3333;color:white}}.lotbtn{{background:#333;color:white;padding:10px 15px;width:28%;font-size:16px}}input,select{{padding:12px;font-size:18px;width:60%;border-radius:10px;border:none;text-align:center;background:#222;color:white}}label{{font-size:14px;color:#aaa}}</style></head><body>
    <h1>NEXUS AI - REAL</h1><div id="brokerLine" style="font-size:15px;color:#00ff88;font-weight:bold">NOT CONNECTED</div><div id="serverLine" style="font-size:13px;color:#aaa">Server: Not Connected</div>
    <div class="card"><div>PRICE - <span id="symLabel">BTCUSD</span></div><div class="price" id="price">---</div><div id="running">---</div></div>
    <div class="card"><div class="bal">Balance: $<span id="balance">0</span> | Equity: $<span id="equity">0</span></div><div>Floating: $<span id="floating">0</span></div><div>Profit: $<span id="total">0</span> | Wins: <span id="wins">0</span> | Losses: <span id="losses">0</span> | Open: <span id="open">0</span>/<span id="maxopen">3</span></div><div>Pip Start: <span id="pipShow">1</span> | SL: <span id="slShow">-1</span> | Lot: <span id="lotShow">0.04</span></div><div id="trades" style="font-size:13px;margin-top:8px"></div></div>
    <div class="card"><div>SYMBOL</div><br><select id="symbolSelect" onchange="setSymbol()">{opts}</select><br><br>
    <label>LOT SIZE</label><br><input id="lotInput" type="number" step="0.01" min="0.01" value="0.04"><button class="lotbtn" style="width:30%" onclick="setLotManual()">SET LOT</button><br><br>
    <label>MAX OPEN TRADES - MANUAL</label><br><input id="openInput" type="number" step="1" min="1" max="10" value="3"><button class="lotbtn" style="width:30%" onclick="setOpenManual()">SET OPEN</button><br><br>
    <label>PIP START - MANUAL (when trailing starts, 1 = 1 real pip)</label><br><input id="pipInput" type="number" step="0.5" min="0.5" max="100" value="1"><button class="lotbtn" style="width:30%" onclick="setPipManual()">SET PIP START</button><br><br>
    <label>SL - MANUAL (e.g. -1, -3, -9 - closes if loss hits this)</label><br><input id="slInput" type="number" step="0.5" max="0" value="-1"><button class="lotbtn" style="width:30%" onclick="setSlManual()">SET SL</button><br><small style="color:#aaa">BE fixed at +3 pips - locks to +3 no matter PIP START. Trail fixed to 1.</small><br><br>
    <button class="lotbtn" onclick="setLotQuick(0.02)">0.02</button><button class="lotbtn" onclick="setLotQuick(0.03)">0.03</button><button class="lotbtn" onclick="setLotQuick(0.04)">0.04</button></div>
    <button class="start" onclick="doAction('start')">START</button><button class="stop" onclick="doAction('stop')">STOP</button><div id="msg" style="margin-top:10px;color:#00ff88"></div>
    <script>
    async function refresh(){{try{{let r=await fetch('/status?v='+Date.now());let d=await r.json();document.getElementById('price').innerText='$'+Number(d.price).toLocaleString();document.getElementById('balance').innerText=d.balance;document.getElementById('equity').innerText=d.equity;document.getElementById('floating').innerText=d.floating;document.getElementById('total').innerText=d.total;document.getElementById('wins').innerText=d.wins;document.getElementById('losses').innerText=d.losses;document.getElementById('open').innerText=d.open;document.getElementById('maxopen').innerText=d.config.max_open;document.getElementById('pipShow').innerText=d.config.pip;document.getElementById('slShow').innerText=d.config.sl;document.getElementById('lotShow').innerText=d.config.lot;document.getElementById('running').innerText=d.running?'RUNNING':'STOPPED';document.getElementById('running').style.color=d.running?'#00ff88':'#ff3333';document.getElementById('brokerLine').innerText=d.config.broker+' | '+d.config.account_type+' | '+d.config.account_mode;document.getElementById('serverLine').innerText='Server: '+d.config.server+' | Login: '+d.config.login;document.getElementById('symLabel').innerText=d.config.symbol;let t='';(d.trades||[]).forEach(x=>{{t+=x.type+' @ $'+Math.round(x.entry)+' Lot '+x.lot+' Ticket '+x.ticket+' Profit $'+x.profit+'<br>';}});document.getElementById('trades').innerHTML=t||'No open trades';}}catch(e){{}}}}
    async function doAction(a){{document.getElementById('msg').innerText='Please wait...';await fetch('/'+a+'?v='+Date.now());document.getElementById('msg').innerText=a=='start'?'NEXUS AI STARTED':'NEXUS AI STOPPED';setTimeout(refresh,500);}}
    async function setSymbol(){{let s=document.getElementById('symbolSelect').value;await fetch('/set_config?symbol='+s);document.getElementById('msg').innerText='Symbol changed to '+s;setTimeout(refresh,500);}}
    async function setLotManual(){{let l=parseFloat(document.getElementById('lotInput').value);await fetch('/set_config?lot='+l+'&v='+Date.now());document.getElementById('msg').innerText='Lot set to '+l;}}
    async function setOpenManual(){{let o=parseInt(document.getElementById('openInput').value);if(isNaN(o)||o<1||o>10){{alert('Open must be 1 to 10');return;}}await fetch('/set_config?max_open='+o+'&v='+Date.now());document.getElementById('msg').innerText='Max Open set to '+o;setTimeout(refresh,500);}}
    async function setPipManual(){{let p=parseFloat(document.getElementById('pipInput').value);if(isNaN(p)||p<=0){{alert('Pip Start must be >0');return;}}await fetch('/set_config?pip='+p+'&v='+Date.now());document.getElementById('msg').innerText='Pip Start set to '+p;setTimeout(refresh,500);}}
    async function setSlManual(){{let s=parseFloat(document.getElementById('slInput').value);if(isNaN(s)||s>=0){{alert('SL must be negative e.g. -1, -3, -9');return;}}await fetch('/set_config?sl='+s+'&v='+Date.now());document.getElementById('msg').innerText='SL set to '+s;setTimeout(refresh,500);}}
    async function setLotQuick(l){{document.getElementById('lotInput').value=l;await fetch('/set_config?lot='+l+'&v='+Date.now());document.getElementById('msg').innerText='Lot set to '+l;}}
    setInterval(refresh,2000); refresh();
    </script></body></html>
    """
@app.route('/status')
def status():
    bal, equity, floating, mt5_trades = get_mt5_snapshot()
    return jsonify({"bot_name":CONFIG["bot_name"],"running":CONFIG["running"],"price":price,"balance":round(bal,2),"equity":round(equity,2),"floating":round(floating,2),"wins":wins,"losses":losses,"total":round(total,2),"open":len(mt5_trades),"config":CONFIG,"trades":mt5_trades})
@app.route('/start')
def start():
    CONFIG["running"]=True; return "NEXUS AI STARTED"
@app.route('/stop')
def stop():
    CONFIG["running"]=False; return "NEXUS AI STOPPED"
@app.route('/set_config')
def set_cfg():
    global price, last_price, history
    if "lot" in request.args: CONFIG["lot"]=float(request.args["lot"])
    if "max_open" in request.args: CONFIG["max_open"]=int(request.args["max_open"])
    if "pip" in request.args: CONFIG["pip"]=float(request.args["pip"])
    if "sl" in request.args: CONFIG["sl"]=float(request.args["sl"])
    if "symbol" in request.args:
        sym=request.args["symbol"]
        if sym in SYMBOLS:
            CONFIG["symbol"]=sym; price=0; last_price=0; history.clear()
            if MT5:
                try: MT5.symbol_select(sym,True)
                except: pass
    return jsonify(CONFIG)
PORT=int(os.environ.get("PORT",10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0",port=PORT),daemon=True).start()
print("NEXUS AI STARTED - REAL - MT5 MIRROR - PIP START + SL SEPARATE - BE FIXED 3",flush=True)
while True:
    try:
        p=get_price()
        if p==0: time.sleep(0.05); continue
        price=p; history.append(p); now_ms=time.time()*1000
        # CHANGED: split old pip_dist into 3 separate distances
        pip_size=get_pip_size(CONFIG["symbol"])
        pip_start_dist=CONFIG["pip"]*pip_size  # when trailing starts
        sl_dist=CONFIG["sl"]*pip_size  # e.g. -1 * pip_size = -0.1 for XAU
        be_dist=3.0*pip_size  # BE FIXED at +3 pips
        trail_dist=1.0*pip_size  # TRAIL FIXED to 1 pip
        if MT5:
            try:
                poss=MT5.positions_get(symbol=CONFIG["symbol"])
                live_tickets=set([int(x.ticket) for x in poss]) if poss else set()
                trades=[t for t in trades if t.get("ticket") in live_tickets]
            except: pass
        if CONFIG["running"] and len(trades)<CONFIG["max_open"]:
            signal=None; mode_used=""
            book_pct=get_book_pct()
            book_65=book_signal(book_pct,65)
            book_75=book_signal(book_pct,75)
            if len(history)>=5:
                move_5=p-list(history)[-5]
                if abs(move_5)>=pip_start_dist and book_65 and ((move_5>0 and book_65=="BUY") or (move_5<0 and book_65=="SELL")):
                    signal=book_65; mode_used="TRENDING"
            if not signal and book_75 and len(history)>=10:
                last10=list(history)[-10:]
                if abs(last10[-1]-last10[0])<15*pip_start_dist:
                    signal=book_75; mode_used="SIDEWAYS"
            if signal:
                ticket=None
                if MT5:
                    try:
                        MT5.symbol_select(CONFIG["symbol"], True)
                        tick=MT5.symbol_info_tick(CONFIG["symbol"])
                        if tick is None:
                            print(f"MT5 tick is None for {CONFIG['symbol']}, skipping", flush=True)
                        else:
                            otype=MT5.ORDER_TYPE_BUY if signal=="BUY" else MT5.ORDER_TYPE_SELL
                            req={"action":MT5.TRADE_ACTION_DEAL,"symbol":CONFIG["symbol"],"volume":float(CONFIG["lot"]),"type":otype,"price":tick.ask if signal=="BUY" else tick.bid,"deviation":20,"magic":20261228,"comment":"NEXUS AI","type_time":MT5.ORDER_TIME_GTC,"type_filling":get_filling_mode(CONFIG["symbol"])}
                            res=MT5.order_send(req)
                            print(f"MT5 Order: {res}",flush=True)
                            if res and res.retcode==MT5.TRADE_RETCODE_DONE:
                                poss=MT5.positions_get(symbol=CONFIG["symbol"])
                                ticket=poss[-1].ticket if poss else res.order
                            else:
                                print(f"MT5 order FAILED, NOT adding fake trade",flush=True); ticket=None
                    except Exception as e: print(f"MT5 order error {e}",flush=True); ticket=None
                if ticket is not None:
                    trades.append({"type":signal,"entry":p,"highest":p,"lowest":p,"sl":None,"mode":mode_used,"lot":CONFIG["lot"],"ticket":ticket})
                    print(f">>> NEXUS AI REAL {mode_used} {signal} @ {p} Lot {CONFIG['lot']} Sym {CONFIG['symbol']} Ticket {ticket}",flush=True)
        last_price=p; last_time=now_ms
        if CONFIG["running"]:
            still=[]
            for t in trades:
                should_close=False; close_price=p
                # CHANGED LOGIC ONLY - entry, BE, SL, TRAIL split
                if t["type"]=="BUY":
                    # BE - ALWAYS at +3 pips, no matter PIP START
                    if p>=t["entry"]+be_dist and t["sl"] is None: t["sl"]=t["entry"]+be_dist
                    # SL - separate box, only if BE not yet locked
                    if p<=t["entry"]+sl_dist and t["sl"] is None: should_close=True
                    if t["sl"] is not None:
                        if p>t["highest"]: t["highest"]=p
                        # TRAILING - only after PIP START, trail by 1 fixed
                        if p>=t["entry"]+pip_start_dist:
                            new_sl=t["highest"]-trail_dist
                            if new_sl>t["sl"]: t["sl"]=new_sl
                        if p<=t["sl"]: should_close=True
                else:
                    if p<=t["entry"]-be_dist and t["sl"] is None: t["sl"]=t["entry"]-be_dist
                    if p>=t["entry"]-sl_dist and t["sl"] is None: should_close=True
                    if t["sl"] is not None:
                        if p<t["lowest"]: t["lowest"]=p
                        if p<=t["entry"]-pip_start_dist:
                            new_sl=t["lowest"]+trail_dist
                            if new_sl<t["sl"]: t["sl"]=new_sl
                        if p>=t["sl"]: should_close=True
                if should_close:
                    if close_real_trade(t,close_price):
                        print(f">>> NEXUS AI REAL CLOSED {t['type']} @ {close_price} Ticket {t.get('ticket')}",flush=True)
                    else:
                        print(f"CLOSE FAILED - keeping real position open Ticket {t.get('ticket')}",flush=True); still.append(t)
                else: still.append(t)
            trades=still
        time.sleep(0.05)
    except Exception as e:
        print(f"Retry {e}",flush=True); time.sleep(0.1)
