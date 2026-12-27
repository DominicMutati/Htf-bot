import time, os, threading, requests
from flask import Flask, jsonify, Response, request

app = Flask(__name__)
running = False
ticks = []
history = []
trades = []
wins = 0
losses = 0
total_profit = 0
balance = 457.19
current_price = 0
current_mode = "OBSERVING..."
mode_reason = "Watching market first 30s..."
start_time = time.time()
SYMBOL = "BTCUSDT"
price_source = "---"

YAHOO_MAP = {
    "BTCUSDT": "BTC-USD",
    "ETHUSDT": "ETH-USD",
    "SOLUSDT": "SOL-USD",
    "BNBUSDT": "BNB-USD",
    "XRPUSDT": "XRP-USD",
    "DOGEUSDT": "DOGE-USD",
    "ADAUSDT": "ADA-USD",
    "LINKUSDT": "LINK-USD",
    "XAUUSD": "GC=F",
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "US30": "^DJI",
    "NAS100": "^IXIC",
    "SPX500": "^GSPC",
    "XAGUSD": "SI=F",
    "USOIL": "CL=F",
}
MULT = {"XAUUSD": 8, "XAGUSD": 40, "EURUSD": 8000, "GBPUSD": 8000, "USDJPY": 8000, "US30": 0.08, "NAS100": 0.08, "SPX500": 0.08, "USOIL": 8}
def get_mult(sym):
    return MULT.get(sym, 0.08)

MANIFEST = """{"name":"JUST VIPER","short_name":"JUST VIPER","start_url":"/","display":"standalone","background_color":"#111111","theme_color":"#000000","icons":[{"src":"https://cdn-icons-png.flaticon.com/512/4712/4712107.png","sizes":"512x512","type":"image/png"}]}"""

@app.route('/manifest.json')
def manifest():
    return Response(MANIFEST, mimetype='application/json')

@app.route('/')
def home():
    return """
    <html><head><title>JUST VIPER</title><meta name="viewport" content="width=device-width, initial-scale=1">
    <link rel="manifest" href="/manifest.json"><meta name="theme-color" content="#000000">
    <style>
    body{background:#0a0f0a;color:white;font-family:Arial;text-align:center;padding:10px;margin:0}
    .card{background:#1a2a1a;border-radius:12px;padding:12px;margin:8px;border:1px solid #00c853}
    button{width:44%;padding:15px;font-size:18px;border:none;border-radius:12px;margin:5px;color:white;font-weight:bold}
    .run{background:#00c853}.stop{background:#d50000}.change{background:#2962ff;width:90%}
    select{width:90%;padding:12px;font-size:18px;border-radius:10px;background:#222;color:white;border:1px solid #00c853}
    canvas{background:#000;border-radius:12px;width:100%;height:140px}
    .trade{padding:8px;margin:5px;border-radius:8px;background:#222;text-align:left;font-size:14px}
    .buy{border-left:5px solid #00c853}.sell{border-left:5px solid #ff1744}
    </style></head>
    <body>
    <h2 style="margin:5px">🐍 JUST VIPER</h2>
    <div class="card">
      <h3 style="margin:2px">Change Symbol</h3>
      <select id="sym">
        <optgroup label="🥇 GOLD & FOREX"><option value="XAUUSD">XAUUSD - Gold</option><option value="EURUSD">EURUSD</option><option value="GBPUSD">GBPUSD</option><option value="USDJPY">USDJPY</option><option value="XAGUSD">XAGUSD - Silver</option><option value="USOIL">USOIL - Oil</option></optgroup>
        <optgroup label="📈 INDICES"><option value="US30">US30</option><option value="NAS100">NAS100</option><option value="SPX500">SPX500</option></optgroup>
        <optgroup label="₿ CRYPTO"><option value="BTCUSDT">BTC - Bitcoin</option><option value="ETHUSDT">ETH - Ethereum</option><option value="SOLUSDT">SOL - Solana</option><option value="BNBUSDT">BNB</option><option value="XRPUSDT">XRP</option><option value="DOGEUSDT">DOGE</option></optgroup>
      </select><br><br>
      <button class="change" onclick="changeSym()">🔄 CHANGE SYMBOL</button>
      <p id="symNow" style="font-size:14px;color:#aaa">Current: BTCUSDT</p>
    </div>
    <div class="card"><h3 id="status" style="margin:2px">Loading...</h3><h3 id="price" style="margin:2px">Price: ---</h3><p id="src" style="font-size:12px;color:#aaa"></p><p id="mode" style="margin:2px">Mode: OBSERVING...</p><p id="lock" style="margin:2px;font-size:13px;color:#ffeb3b"></p><p id="reason" style="margin:2px;font-size:12px;color:#aaa"></p></div>
    <div class="card"><h3 id="stats" style="margin:2px">Wins: 0 | Losses: 0</h3><h3 id="bal" style="margin:2px">Balance: $457.19</h3></div>
    <div class="card"><h3 style="margin:2px">📈 LIVE CHART</h3><canvas id="chart" width="340" height="140"></canvas></div>
    <div class="card"><h3 style="margin:2px">🔥 RUNNING TRADES</h3><div id="trades">No open trades</div></div>
    <button class="run" onclick="fetch('/start')">▶ RUN</button><button class="stop" onclick="fetch('/stop')">■ STOP</button>
    <script>
    async function changeSym(){ let s=document.getElementById('sym').value; await fetch('/set_symbol?symbol='+s); alert('Changed to '+s); }
    async function update(){
      let r=await fetch('/status'); let d=await r.json();
      document.getElementById('status').innerText=d.running?'🟢 RUNNING':'🔴 STOPPED';
      document.getElementById('price').innerText='Price: $'+d.price+' ('+d.symbol+')';
      document.getElementById('src').innerText='Source: '+d.source;
      document.getElementById('symNow').innerText='Current: '+d.symbol;
      document.getElementById('mode').innerText='Mode: '+d.mode;
      document.getElementById('lock').innerText=d.locked?'🔒 Mode Locked - Trades Open':'🔓 Mode Free - Checking every 1s';
      document.getElementById('reason').innerText=d.reason;
      document.getElementById('stats').innerText='Wins: '+d.wins+' | Losses: '+d.losses+' | Total: $'+d.total;
      document.getElementById('bal').innerText='Balance: $'+d.balance;
      let th=document.getElementById('trades');
      if(d.trades.length==0) th.innerHTML='No open trades';
      else th.innerHTML=d.trades.map(t=>{let col=t.profit>=0?'#00c853':'#ff1744'; return `<div class="trade ${t.type.toLowerCase()}"><b>${t.type}</b> ${d.symbol} @ $${t.entry} | Now $${d.price} | <b style="color:${col}">${t.profit>=0?'+':''}$${t.profit}</b> | ${t.left}s left</div>`;}).join('');
      let c=document.getElementById('chart'); let ctx=c.getContext('2d'); ctx.clearRect(0,0,c.width,c.height);
      let h=d.history; if(h.length<2) return;
      let mn=Math.min(...h), mx=Math.max(...h); if(mx==mn){mn-=1; mx+=1;}
      ctx.strokeStyle='#00ff00'; ctx.lineWidth=2; ctx.beginPath();
      h.forEach((p,i)=>{let x=i/(h.length-1)*c.width; let y=c.height-(p-mn)/(mx-mn)*(c.height-20)-10; if(i==0)ctx.moveTo(x,y); else ctx.lineTo(x,y);}); ctx.stroke();
    }
    setInterval(update,1000); update();
    </script></body></html>
    """

@app.route('/start')
def start():
    global running
    running=True
    return "started"
@app.route('/stop')
def stop():
    global running
    running=False
    return "stopped"
@app.route('/set_symbol')
def set_symbol():
    global SYMBOL, ticks, history, trades, current_mode, start_time, mode_reason, current_price
    new=request.args.get('symbol','BTCUSDT').upper()
    SYMBOL=new; ticks=[]; history=[]; trades=[]; current_price=0
    current_mode="OBSERVING..."; mode_reason=f"Changed to {new} - Watching 30s..."; start_time=time.time()
    print(f"=== SYMBOL CHANGED TO {SYMBOL} ===", flush=True)
    return "changed"
@app.route('/status')
def status():
    m=get_mult(SYMBOL); live=[]
    for t in trades:
        move=current_price-t["price"]; profit=round(move*m if t["type"]=="BUY" else -move*m,2); left=max(0,int(5-(time.time()-t["time"])))
        live.append({"type":t["type"],"entry":t["price"],"profit":profit,"left":left})
    return jsonify({"running":running,"price":current_price,"symbol":SYMBOL,"source":price_source,"mode":current_mode,"reason":mode_reason,"locked":len(trades)>0,"wins":wins,"losses":losses,"total":round(total_profit,2),"balance":round(balance,2),"open":len(trades),"history":history,"trades":live})

threading.Thread(target=lambda: app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000))), daemon=True).start()
LOT=0.08; MAX_TRADES=3
print(f"JUST VIPER FIXED PRICE - MULTI SOURCE", flush=True)

def get_price():
    global price_source
    # 1. Try Yahoo first - works on Render, never blocks
    try:
        y=YAHOO_MAP.get(SYMBOL, "BTC-USD")
        r=requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{y}?interval=1m&range=1d", headers={"User-Agent":"Mozilla/5.0"}, timeout=5)
        p=float(r.json()['chart']['result'][0]['meta']['regularMarketPrice'])
        if p>0:
            price_source="Yahoo"
            return p
    except Exception as e:
        print(f"Yahoo fail: {e}", flush=True)
    # 2. Try Binance for crypto
    try:
        if SYMBOL.endswith("USDT"):
            r=requests.get(f"https://api.binance.com/api/v3/ticker/price?symbol={SYMBOL}", timeout=5)
            p=float(r.json()['price'])
            if p>0:
                price_source="Binance"
                return p
    except Exception as e:
        print(f"Binance fail: {e}", flush=True)
    # 3. Try Coinbase for BTC
    try:
        if SYMBOL=="BTCUSDT":
            r=requests.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=5)
            p=float(r.json()['data']['amount'])
            if p>0:
                price_source="Coinbase"
                return p
    except Exception as e:
        print(f"Coinbase fail: {e}", flush=True)
    price_source="FAILED - retry"
    return 0

def analyze_instant(hist):
    if len(hist)<10:
        return current_mode, mode_reason
    last10=hist[-10:]; net=last10[-1]-last10[0]
    total_move=sum(abs(last10[i+1]-last10[i]) for i in range(len(last10)-1))
    if total_move==0:
        return "INVERTED","Flat - Ranging"
    trend_ratio=abs(net)/total_move
    pct=abs(net)/last10[0]*100 if last10[0]!=0 else 0
    if trend_ratio>0.55 and pct>0.05:
        return "NORMAL", f"Trending INSTANT - Net {net:+.2f} ({pct:.3f}%) in 10s"
    else:
        return "INVERTED", f"Ranging INSTANT - Net {net:+.2f} in 10s - Zigzag"

while True:
    try:
        price=get_price()
        if price==0:
            print("Price 0 - skipping tick, will retry", flush=True)
            time.sleep(1); continue
        current_price=price
        ticks.append(price); history.append(price)
        if len(ticks)>3: ticks.pop(0)
        if len(history)>60: history.pop(0)
        if time.time()-start_time<30:
            current_mode="OBSERVING..."; mode_reason=f"Watching {SYMBOL}... {int(30-(time.time()-start_time))}s left"
        else:
            if len(trades)==0:
                new_mode,new_reason=analyze_instant(history)
                if new_mode!=current_mode:
                    print(f"=== INSTANT SWITCH: {current_mode} -> {new_mode} | {new_reason} ===", flush=True)
                    current_mode=new_mode; mode_reason=new_reason
        if running and current_mode!="OBSERVING..." and len(trades)<MAX_TRADES and len(ticks)==3 and ticks[1]!=ticks[2]:
            if current_mode=="INVERTED":
                new_type="SELL" if ticks[1]<ticks[2] else "BUY"
            else:
                new_type="BUY" if ticks[1]<ticks[2] else "SELL"
            if len(trades)==0 or trades[0]["type"]==new_type:
                trades.append({"price":price,"time":time.time(),"type":new_type})
                print(f">>> {current_mode} {new_type} {SYMBOL} @ {price:.2f} | {mode_reason}", flush=True)
        if running:
            m=get_mult(SYMBOL); still_open=[]
            for t in trades:
                if time.time()-t["time"]>5:
                    move=price-t["price"]; profit=move*m if t["type"]=="BUY" else -move*m
                    if profit>0: wins+=1
                    else: losses+=1
                    total_profit+=profit; balance+=profit
                    print(f"<<< CLOSE {t['type']} {'WIN' if profit>0 else 'LOSS'} {profit:+.2f} | Wins: {wins} Losses: {losses} | TOTAL: {total_profit:+.2f} | BALANCE: ${balance:.2f}", flush=True)
                else:
                    still_open.append(t)
            trades=still_open
        time.sleep(1)
    except Exception as e:
        print(f"Retry... {e}", flush=True)
        time.sleep(2)
