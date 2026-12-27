import time, threading, requests, os
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)
CONFIG = {"bot_name":"NEXUS AI","broker":"BINANCE","symbol":"BTCUSDT","running":False,"mode":"DEMO","lot":0.02,"max_lot":0.04,"max_open":3,"pip":1.0}
balance=1000.0; wins=0; losses=0; total=0.0
trades=[]; history=deque(maxlen=100); price=0; last_price=0; last_time=0
def get_price():
    try:
        r=requests.get("https://data-api.binance.vision/api/v3/ticker/price?symbol=BTCUSDT",timeout=1)
        return float(r.json()['price'])
    except:
        return 0
def get_book(threshold):
    try:
        r=requests.get("https://data-api.binance.vision/api/v3/depth?symbol=BTCUSDT&limit=20",timeout=1)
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
    return """
    <html><head><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>NEXUS AI</title>
    <style>
    body{background:#0a0a12;color:white;font-family:Arial;text-align:center;padding:15px}
    .card{background:#1a1a2e;border-radius:15px;padding:15px;margin:10px 0}
    h1{color:#00ff88;font-size:28px;margin:5px}
    .price{font-size:32px;font-weight:bold;color:#00ff88}
    .bal{font-size:22px}
    button{padding:15px 30px;font-size:18px;border:none;border-radius:10px;margin:5px;cursor:pointer;font-weight:bold;width:45%}
    .start{background:#00ff88;color:black}
    .stop{background:#ff3333;color:white}
    .lotbtn{background:#333;color:white;padding:10px 15px;width:28%;font-size:16px}
    .lotbtn.active{background:#00ff88;color:black}
    </style></head><body>
    <h1>NEXUS AI</h1><div>BTCUSDT | MICRO + ORDER BOOK | DEMO</div>
    <div class="card"><div>PRICE</div><div class="price" id="price">---</div><div id="running">---</div></div>
    <div class="card"><div class="bal">Balance: $<span id="balance">1000</span></div>
    <div>Profit: $<span id="total">0</span> | Wins: <span id="wins">0</span> | Losses: <span id="losses">0</span> | Open: <span id="open">0</span>/3</div>
    <div id="trades" style="font-size:13px;margin-top:8px"></div></div>
    <div class="card"><div>LOT SIZE</div><br>
    <button class="lotbtn active" id="lot002" onclick="setLot(0.02)">0.02</button>
    <button class="lotbtn" id="lot003" onclick="setLot(0.03)">0.03</button>
    <button class="lotbtn" id="lot004" onclick="setLot(0.04)">0.04</button>
    <div style="font-size:12px;margin-top:5px">Max Lot 0.04 | Max Open 3 | Total Trades Unlimited</div></div>
    <button class="start" onclick="doAction('start')">START</button>
    <button class="stop" onclick="doAction('stop')">STOP</button>
    <div id="msg" style="margin-top:10px;color:#00ff88"></div>
    <script>
    async function refresh(){
      try{
        let r=await fetch('/status?v='+Date.now());
        let d=await r.json();
        document.getElementById('price').innerText='$'+Number(d.price).toLocaleString();
        document.getElementById('balance').innerText=d.balance;
        document.getElementById('total').innerText=d.total;
        document.getElementById('wins').innerText=d.wins;
        document.getElementById('losses').innerText=d.losses;
        document.getElementById('open').innerText=d.open;
        document.getElementById('running').innerText=d.running?'RUNNING':'STOPPED';
        document.getElementById('running').style.color=d.running?'#00ff88':'#ff3333';
        let t='';
        (d.trades||[]).forEach(x=>{t+=x.mode+' '+x.type+' @ $'+Math.round(x.entry)+' Lot '+x.lot+'<br>';});
        document.getElementById('trades').innerHTML=t||'No open trades';
      }catch(e){}
    }
    async function doAction(a){
      document.getElementById('msg').innerText='Please wait...';
      await fetch('/'+a+'?v='+Date.now());
      document.getElementById('msg').innerText=a=='start'?'NEXUS AI STARTED':'NEXUS AI STOPPED';
      setTimeout(refresh,500);
    }
    async function setLot(l){
      await fetch('/set_config?lot='+l+'&v='+Date.now());
      document.querySelectorAll('.lotbtn').forEach(b=>b.classList.remove('active'));
      document.getElementById('lot'+String(l).replace('.','')).classList.add('active');
      document.getElementById('msg').innerText='Lot set to '+l;
    }
    setInterval(refresh,2000); refresh();
    </script></body></html>
    """
@app.route('/status')
def status():
    return jsonify({"bot_name":CONFIG["bot_name"],"running":CONFIG["running"],"price":price,"balance":round(balance,2),"wins":wins,"losses":losses,"total":round(total,2),"open":len(trades),"config":CONFIG,"trades":trades})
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
    if "lot" in request.args:
        new_lot=float(request.args["lot"])
        if new_lot<=CONFIG["max_lot"]:
            CONFIG["lot"]=new_lot
        else:
            return f"Lot too high, max is {CONFIG['max_lot']}"
    if "pip" in request.args:
        CONFIG["pip"]=float(request.args["pip"])
    return jsonify(CONFIG)
PORT=int(os.environ.get("PORT",10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0",port=PORT),daemon=True).start()
print("NEXUS AI STARTED - MICRO + ORDERBOOK - TRENDING + SIDEWAYS - DEMO",flush=True)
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
                if dt_ms<80 and abs(move)>=1.5 and book_sig and ((move>0 and book_sig=="BUY") or (move<0 and book_sig=="SELL")):
                    signal=book_sig; mode_used="TRENDING"
            if not signal:
                sw_sig,sw_pct=get_book(75)
                if sw_sig and len(history)>=10:
                    last10=list(history)[-10:]
                    if abs(last10[-1]-last10[0])<1.5:
                        signal=sw_sig; mode_used="SIDEWAYS"
            if signal:
                trades.append({"type":signal,"entry":p,"highest":p,"lowest":p,"sl":None,"mode":mode_used,"lot":CONFIG["lot"]})
                print(f">>> NEXUS AI {mode_used} {signal} @ {p} Lot {CONFIG['lot']}",flush=True)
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
