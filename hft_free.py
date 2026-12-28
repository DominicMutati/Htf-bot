import time, threading, requests, os
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)

SYMBOLS = {
    "BTCUSDz": {"binance": "BTCUSDT", "label": "Bitcoin"},
    "XAUUSDz": {"binance": "PAXGUSDT", "label": "Gold"},
    "EURUSDz": {"binance": "EURUSDT", "label": "Euro/USD"},
    "GBPUSDz": {"binance": "GBPUSDT", "label": "GBP/USD"},
    "US30z": {"binance": "BTCUSDT", "label": "US30"},
}

CONFIG = {"bot_name":"NEXUS AI","broker":"NOT CONNECTED","account_type":"-","account_mode":"NO BROKER","server":"Not Connected","login":"Not Connected","symbol":"BTCUSDz","running":False,"lot":0.04,"max_lot":100000,"max_open":3,"pip":1.0}
balance=0.0; wins=0; losses=0; total=0.0
trades=[]; history=deque(maxlen=100); price=0; last_price=0; last_time=0

MT5 = None
try:
    import MetaTrader5 as MT5
    if MT5.initialize():
        info = MT5.account_info()
        if info:
            CONFIG["login"] = info.login
            CONFIG["server"] = info.server
            CONFIG["broker"] = info.server
            CONFIG["account_mode"] = "DEMO" if info.trade_mode == 0 else "REAL"
            if "Zero" in info.server or "ZERO" in info.server or "zero" in info.server:
                CONFIG["account_type"] = "ZERO"
            elif "Standard" in info.server or "standard" in info.server:
                CONFIG["account_type"] = "STANDARD"
            elif "Pro" in info.server:
                CONFIG["account_type"] = "PRO"
            else:
                CONFIG["account_type"] = info.server
            balance = float(info.balance)
            print(f"MT5 CONNECTED: {info.login} {info.server} {CONFIG['account_mode']} Bal={balance}", flush=True)
except Exception as e:
    print(f"MT5 not available: {e}", flush=True)
    MT5 = None

def get_live_balance():
    global balance
    if MT5:
        try:
            info = MT5.account_info()
            if info:
                CONFIG["login"] = info.login
                CONFIG["server"] = info.server
                CONFIG["broker"] = info.server
                CONFIG["account_mode"] = "DEMO" if info.trade_mode == 0 else "REAL"
                if "Zero" in info.server or "ZERO" in info.server or "zero" in info.server:
                    CONFIG["account_type"] = "ZERO"
                elif "Standard" in info.server or "standard" in info.server:
                    CONFIG["account_type"] = "STANDARD"
                elif "Pro" in info.server:
                    CONFIG["account_type"] = "PRO"
                else:
                    CONFIG["account_type"] = info.server
                balance = float(info.balance)
                return balance
        except: pass
        return balance
    return balance

def get_price():
    sym = CONFIG["symbol"]
    if MT5:
        try:
            tick = MT5.symbol_info_tick(sym)
            if tick and tick.ask > 0:
                return float(tick.ask)
        except: pass
    try:
        bsym = SYMBOLS.get(sym, {}).get("binance", "BTCUSDT")
        r=requests.get(f"https://data-api.binance.vision/api/v3/ticker/price?symbol={bsym}",timeout=1)
        return float(r.json()['price'])
    except:
        return 0

def get_book(threshold):
    if MT5:
        return None,50
    try:
        bsym = SYMBOLS.get(CONFIG["symbol"], {}).get("binance", "BTCUSDT")
        r=requests.get(f"https://data-api.binance.vision/api/v3/depth?symbol={bsym}&limit=20",timeout=1)
        d=r.json()
        bids=sum(float(b[1]) for b in d['bids']); asks=sum(float(a[1]) for a in d['asks'])
        tot=bids+asks
        if tot==0:
            return None,50
        pct=bids/tot*100
        if pct>=threshold:
            return "BUY",pct
        if pct<=(100-threshold):
            return "SELL",100-pct
        return None,pct
    except:
        return None,50

@app.route('/')
def home():
    opts = "".join([f'<option value="{k}" {"selected" if k==CONFIG["symbol"] else ""}>{k} - {v["label"]}</option>' for k,v in SYMBOLS.items()])
    return f"""
    <html><head><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>NEXUS AI</title>
    <style>
    body{{background:#0a0a12;color:white;font-family:Arial;text-align:center;padding:15px}}
    .card{{background:#1a1a2e;border-radius:15px;padding:15px;margin:10px 0}}
    h1{{color:#00ff88;font-size:28px;margin:5px}}
    .price{{font-size:32px;font-weight:bold;color:#00ff88}}
    .bal{{font-size:22px}}
    button{{padding:15px 30px;font-size:18px;border:none;border-radius:10px;margin:5px;cursor:pointer;font-weight:bold;width:45%}}
    .start{{background:#00ff88;color:black}}
    .stop{{background:#ff3333;color:white}}
    .lotbtn{{background:#333;color:white;padding:10px 15px;width:28%;font-size:16px}}
    .lotbtn.active{{background:#00ff88;color:black}}
    input,select{{padding:12px;font-size:18px;width:60%;border-radius:10px;border:none;text-align:center;background:#222;color:white}}
    label{{font-size:14px;color:#aaa}}
    </style></head><body>
    <h1>NEXUS AI</h1><div id="brokerLine" style="font-size:15px;color:#00ff88;font-weight:bold">NOT CONNECTED | - | NO BROKER</div>
    <div id="serverLine" style="font-size:13px;color:#aaa">Server: Not Connected | Login: Not Connected</div>
    <div class="card"><div>PRICE - <span id="symLabel">BTCUSDz</span></div><div class="price" id="price">---</div><div id="running">---</div></div>
    <div class="card"><div class="bal">Balance: $<span id="balance">0</span></div>
    <div>Profit: $<span id="total">0</span> | Wins: <span id="wins">0</span> | Losses: <span id="losses">0</span> | Open: <span id="open">0</span>/<span id="maxopen">3</span></div>
    <div id="trades" style="font-size:13px;margin-top:8px"></div></div>
    <div class="card"><div>SYMBOL - CHANGE ANYTIME</div><br>
    <select id="symbolSelect" onchange="setSymbol()">{opts}</select>
    <div style="font-size:12px;margin-top:5px">Pick BTC for Bitcoin, XAUUSDz for Gold</div><br><br>
    <label>LOT SIZE - UNLIMITED</label><br>
    <input id="lotInput" type="number" step="0.01" min="0.01" max="100000" value="0.04">
    <button class="lotbtn active" style="width:30%" onclick="setLotManual()">SET LOT</button>
    <br><br>
    <label>MAX OPEN TRADES</label><br>
    <input id="openInput" type="number" step="1" min="1" max="10" value="3">
    <button class="lotbtn active" style="width:30%" onclick="setOpenManual()">SET OPEN</button>
    <br><br>
    <button class="lotbtn" onclick="setLotQuick(0.02)">0.02</button>
    <button class="lotbtn" onclick="setLotQuick(0.03)">0.03</button>
    <button class="lotbtn" onclick="setLotQuick(0.04)">0.04</button>
    <div style="font-size:12px;margin-top:5px">Lot UNLIMITED - type any | Open 1 to 10 | Changes apply instantly</div></div>
    <button class="start" onclick="doAction('start')">START</button>
    <button class="stop" onclick="doAction('stop')">STOP</button>
    <div id="msg" style="margin-top:10px;color:#00ff88"></div>
    <script>
    async function refresh(){{
      try{{
        let r=await fetch('/status?v='+Date.now());
        let d=await r.json();
        document.getElementById('price').innerText='$'+Number(d.price).toLocaleString();
        document.getElementById('balance').innerText=d.balance;
        document.getElementById('total').innerText=d.total;
        document.getElementById('wins').innerText=d.wins;
        document.getElementById('losses').innerText=d.losses;
        document.getElementById('open').innerText=d.open;
        document.getElementById('maxopen').innerText=d.config.max_open;
        document.getElementById('running').innerText=d.running?'RUNNING':'STOPPED';
        document.getElementById('running').style.color=d.running?'#00ff88':'#ff3333';
        document.getElementById('brokerLine').innerText=d.config.broker+' | '+d.config.account_type+' | '+d.config.account_mode;
        document.getElementById('serverLine').innerText='Server: '+d.config.server+' | Login: '+d.config.login;
        document.getElementById('symLabel').innerText=d.config.symbol;
        let t='';
        (d.trades||[]).forEach(x=>{{t+=x.mode+' '+x.type+' @ $'+Math.round(x.entry)+' Lot '+x.lot+'<br>';}});
        document.getElementById('trades').innerHTML=t||'No open trades';
      }}catch(e){{}}
    }}
    async function doAction(a){{
      document.getElementById('msg').innerText='Please wait...';
      await fetch('/'+a+'?v='+Date.now());
      document.getElementById('msg').innerText=a=='start'?'NEXUS AI STARTED':'NEXUS AI STOPPED';
      setTimeout(refresh,500);
    }}
    async function setSymbol(){{
      let s=document.getElementById('symbolSelect').value;
      await fetch('/set_config?symbol='+s);
      document.getElementById('msg').innerText='Symbol changed to '+s;
      setTimeout(refresh,500);
    }}
    async function setLotManual(){{
      let l=parseFloat(document.getElementById('lotInput').value);
      if(isNaN(l)||l<=0){{alert('Lot must be more than 0');return;}}
      await fetch('/set_config?lot='+l+'&v='+Date.now());
      document.getElementById('msg').innerText='Lot set to '+l;
    }}
    async function setOpenManual(){{
      let o=parseInt(document.getElementById('openInput').value);
      if(isNaN(o)||o<1||o>10){{alert('Open must be 1 to 10');return;}}
      await fetch('/set_config?max_open='+o+'&v='+Date.now());
      document.getElementById('msg').innerText='Max Open set to '+o;
      setTimeout(refresh,500);
    }}
    async function setLotQuick(l){{
      document.getElementById('lotInput').value=l;
      await fetch('/set_config?lot='+l+'&v='+Date.now());
      document.getElementById('msg').innerText='Lot set to '+l;
    }}
    setInterval(refresh,2000); refresh();
    </script></body></html>
    """
@app.route('/status')
def status():
    live_bal = get_live_balance()
    return jsonify({"bot_name":CONFIG["bot_name"],"running":CONFIG["running"],"price":price,"balance":round(live_bal,2),"wins":wins,"losses":losses,"total":round(total,2),"open":len(trades),"config":CONFIG,"trades":trades})
@app.route('/start')
def start():
    CONFIG["running"]=True
    return "NEXUS AI STARTED"
@app.route('/stop')
def stop():
    CONFIG["running"]=False
    return "NEXUS AI STOPPED"
@app.route('/set_config')
def set_cfg():
    global price, last_price, history
    if "lot" in request.args:
        new_lot=float(request.args["lot"])
        if new_lot<=CONFIG["max_lot"]:
            CONFIG["lot"]=new_lot
        else:
            return f"Lot too high, max is {CONFIG['max_lot']}"
    if "max_open" in request.args:
        CONFIG["max_open"]=int(request.args["max_open"])
    if "pip" in request.args:
        CONFIG["pip"]=float(request.args["pip"])
    if "symbol" in request.args:
        sym = request.args["symbol"]
        if sym in SYMBOLS:
            CONFIG["symbol"]=sym
            price=0; last_price=0; history.clear()
            if MT5:
                try: MT5.symbol_select(sym, True)
                except: pass
    return jsonify(CONFIG)
PORT=int(os.environ.get("PORT",10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0",port=PORT),daemon=True).start()
print("NEXUS AI STARTED - MICRO + ORDERBOOK - TRENDING + SIDEWAYS",flush=True)
while True:
    try:
        p=get_price()
        if p==0:
            time.sleep(0.05)
            continue
        price=p; history.append(p); now_ms=time.time()*1000
        if CONFIG["running"] and len(trades)<CONFIG["max_open"]:
            signal=None; mode_used=""
            if last_price!=0:
                dt_ms=now_ms-last_time; move=p-last_price
                book_sig,book_pct=get_book(65)
                if dt_ms<1000 and abs(move)>=2.0 and book_sig and ((move>0 and book_sig=="BUY") or (move<0 and book_sig=="SELL")):
                    signal=book_sig; mode_used="TRENDING"
            if not signal:
                sw_sig,sw_pct=get_book(75)
                if sw_sig and len(history)>=10:
                    last10=list(history)[-10:]
                    if abs(last10[-1]-last10[0])<1.5:
                        signal=sw_sig; mode_used="SIDEWAYS"
            if signal:
                trades.append({"type":signal,"entry":p,"highest":p,"lowest":p,"sl":None,"mode":mode_used,"lot":CONFIG["lot"]})
                print(f">>> NEXUS AI {mode_used} {signal} @ {p} Lot {CONFIG['lot']} Sym {CONFIG['symbol']}",flush=True)
                if MT5:
                    try:
                        tick = MT5.symbol_info_tick(CONFIG["symbol"])
                        otype = MT5.ORDER_TYPE_BUY if signal=="BUY" else MT5.ORDER_TYPE_SELL
                        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": CONFIG["symbol"], "volume": float(CONFIG["lot"]), "type": otype, "price": tick.ask if signal=="BUY" else tick.bid, "deviation": 20, "magic": 20261228, "comment": "NEXUS AI", "type_time": MT5.ORDER_TIME_GTC, "type_filling": MT5.ORDER_FILLING_IOC}
                        res = MT5.order_send(req)
                        print(f"MT5 Order: {res}", flush=True)
                    except Exception as e: print(f"MT5 order error {e}", flush=True)
        last_price=p; last_time=now_ms
        if CONFIG["running"]:
            still=[]
            for t in trades:
                pip=CONFIG["pip"]; mult=t["lot"]
                if t["type"]=="BUY":
                    if p>=t["entry"]+pip and t["sl"] is None:
                        t["sl"]=t["entry"]
                    if p<=t["entry"]-pip and t["sl"] is None:
                        losses+=1; loss=pip*mult; total-=loss; balance-=loss; continue
                    if t["sl"] is not None:
                        if p>t["highest"]:
                            t["highest"]=p
                        new_sl=t["highest"]-pip
                        if new_sl>t["sl"]:
                            t["sl"]=new_sl
                        if p<=t["sl"]:
                            profit=(t["sl"]-t["entry"])*mult
                            if profit>0: wins+=1
                            else: losses+=1
                            total+=profit; balance+=profit; continue
                    still.append(t)
                else:
                    if p<=t["entry"]-pip and t["sl"] is None:
                        t["sl"]=t["entry"]
                    if p>=t["entry"]+pip and t["sl"] is None:
                        losses+=1; loss=pip*mult; total-=loss; balance-=loss; continue
                    if t["sl"] is not None:
                        if p<t["lowest"]:
                            t["lowest"]=p
                        new_sl=t["lowest"]+pip
                        if new_sl<t["sl"]:
                            t["sl"]=new_sl
                        if p>=t["sl"]:
                            profit=(t["entry"]-t["sl"])*mult
                            if profit>0: wins+=1
                            else: losses+=1
                            total+=profit; balance+=profit; continue
                    still.append(t)
            trades=still
        time.sleep(0.05)
    except Exception as e:
        print(f"Retry {e}",flush=True)
        time.sleep(0.1)
