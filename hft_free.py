import time, os, threading, requests
from flask import Flask, jsonify, Response

app = Flask(__name__)
running = False
ticks = []
trades = []
wins = 0
losses = 0
total_profit = 0
balance = 457.19  # continuing from your last profit $457.19
current_price = 0
current_mode = "INVERTED"
fast_until = 0

MANIFEST = """{"name":"JUST VIPER","short_name":"JUST VIPER","start_url":"/","display":"standalone","background_color":"#111111","theme_color":"#000000","icons":[{"src":"https://cdn-icons-png.flaticon.com/512/4712/4712107.png","sizes":"512x512","type":"image/png"}]}"""

@app.route('/manifest.json')
def manifest():
    return Response(MANIFEST, mimetype='application/json')

@app.route('/')
def home():
    return """
    <html><head><title>JUST VIPER</title><meta name="viewport" content="width=device-width, initial-scale=1">
    <link rel="manifest" href="/manifest.json">
    <meta name="theme-color" content="#000000">
    <style>
    body{background:#0a0f0a;color:white;font-family:Arial;text-align:center;padding:20px}
    .card{background:#1a2a1a;border-radius:15px;padding:20px;margin:10px;border:1px solid #00c853}
    button{width:90%;padding:20px;font-size:22px;border:none;border-radius:15px;margin:10px;color:white;font-weight:bold}
    .run{background:#00c853}.stop{background:#d50000}
    </style></head>
    <body>
    <h1>🐍 JUST VIPER</h1>
    <div class="card"><h2 id="status">Loading...</h2><h2 id="price">Price: ---</h2><h2 id="mode">Mode: INVERTED</h2></div>
    <div class="card"><h2 id="stats">Wins: 0 | Losses: 0</h2><h2 id="bal">Balance: $457.19</h2><h2 id="open">Open: 0/3</h2></div>
    <button class="run" onclick="fetch('/start').then(()=>update())">▶ RUN VIPER</button>
    <button class="stop" onclick="fetch('/stop').then(()=>update())">■ STOP VIPER</button>
    <p>Slow = INVERTED | Fast Candle = NORMAL</p>
    <script>
    async function update(){
      let r = await fetch('/status'); let d = await r.json();
      document.getElementById('status').innerText = d.running ? '🟢 RUNNING' : '🔴 STOPPED';
      document.getElementById('price').innerText = 'Price: $' + d.price;
      document.getElementById('mode').innerText = 'Mode: ' + d.mode;
      document.getElementById('stats').innerText = 'Wins: '+d.wins+' | Losses: '+d.losses+' | Total: $'+d.total;
      document.getElementById('bal').innerText = 'Balance: $'+d.balance;
      document.getElementById('open').innerText = 'Open: '+d.open+'/3';
    }
    setInterval(update, 2000); update();
    </script></body></html>
    """

@app.route('/start')
def start():
    global running
    running = True
    return "started"

@app.route('/stop')
def stop():
    global running
    running = False
    return "stopped"

@app.route('/status')
def status():
    return jsonify({"running": running, "price": current_price, "mode": current_mode, "wins": wins, "losses": losses, "total": round(total_profit,2), "balance": round(balance,2), "open": len(trades)})

threading.Thread(target=lambda: app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000))), daemon=True).start()

SYMBOL = "BTC-USDT"
LOT = 0.08
MAX_TRADES = 3
FAST_MOVE = 15.0
print(f"JUST VIPER - INVERTED slow + NORMAL fast - BINANCE", flush=True)

def get_price():
    try:
        r = requests.get("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT", timeout=5)
        return float(r.json()['price'])
    except:
        r = requests.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=5)
        return float(r.json()['data']['amount'])

while True:
    try:
        price = get_price()
        current_price = price
        ticks.append(price)
        if len(ticks) > 3:
            ticks.pop(0)

        if len(ticks) == 3 and abs(ticks[2] - ticks[0]) > FAST_MOVE:
            fast_until = time.time() + 30
            print(f"!!! FAST CANDLE {ticks[0]:.2f} -> {ticks[2]:.2f} - VIPER SWITCH TO NORMAL for 30s", flush=True)

        if time.time() < fast_until:
            current_mode = "NORMAL"
        else:
            current_mode = "INVERTED"

        if running:
            if len(trades) < MAX_TRADES and len(ticks) == 3 and ticks[1] != ticks[2]:
                if current_mode == "INVERTED":
                    new_type = "SELL" if ticks[1] < ticks[2] else "BUY"
                else:
                    new_type = "BUY" if ticks[1] < ticks[2] else "SELL"
                if len(trades) == 0 or trades[0]["type"] == new_type:
                    trades.append({"price": price, "time": time.time(), "type": new_type})
                    print(f">>> {current_mode} {new_type} {SYMBOL} {LOT} @ {price:.2f} | Open Trades: {len(trades)}/{MAX_TRADES}", flush=True)

            still_open = []
            for t in trades:
                if time.time() - t["time"] > 5:
                    move = price - t["price"]
                    profit = move * LOT if t["type"] == "BUY" else -move * LOT
                    if profit > 0: wins += 1
                    else: losses += 1
                    total_profit += profit
                    balance += profit
                    print(f"<<< CLOSE {t['type']} {'WIN' if profit>0 else 'LOSS'} {profit:+.2f} | Wins: {wins} Losses: {losses} | TOTAL: {total_profit:+.2f} | BALANCE: ${balance:.2f}", flush=True)
                else:
                    still_open.append(t)
            trades = still_open
        time.sleep(1)
    except Exception as e:
        print(f"Retry... {e}", flush=True)
        time.sleep(2)
