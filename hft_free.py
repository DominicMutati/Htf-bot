import time, os, threading, requests
from flask import Flask

app = Flask(__name__)
@app.route('/')
def home():
    return "BOT IS RUNNING"
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000))), daemon=True).start()

SYMBOL = "BTC-USDT"
LOT = 0.08
MAX_TRADES = 3
print(f"HFT - MAX 3 - INVERTED ONLY - BINANCE", flush=True)

ticks = []
trades = []
wins = 0
losses = 0
total_profit = 0
balance = 453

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
        ticks.append(price)
        if len(ticks) > 3:
            ticks.pop(0)

        # SAME OLD MODEL - ONLY INVERTED
        if len(trades) < MAX_TRADES and len(ticks) == 3 and ticks[1] != ticks[2]:
            # INVERTED: up = SELL, down = BUY
            new_type = "SELL" if ticks[1] < ticks[2] else "BUY"
            if len(trades) == 0 or trades[0]["type"] == new_type:
                trades.append({"price": price, "time": time.time(), "type": new_type})
                print(f">>> INVERTED {new_type} {SYMBOL} {LOT} @ {price:.2f} | Open Trades: {len(trades)}/{MAX_TRADES} | Direction: {new_type}", flush=True)

        # CLOSE after 5 sec
        still_open = []
        for t in trades:
            if time.time() - t["time"] > 5:
                move = price - t["price"]
                profit = move * LOT if t["type"] == "BUY" else -move * LOT
                if profit > 0:
                    wins += 1
                else:
                    losses += 1
                total_profit += profit
                balance += profit
                print(f"<<< CLOSE {t['type']} {'WIN' if profit>0 else 'LOSS'} {profit:+.2f} | Wins: {wins} Losses: {losses} | TOTAL: {total_profit:+.2f} | BALANCE: ${balance:.2f} | Open Trades: {len(trades)-1}/{MAX_TRADES}", flush=True)
            else:
                still_open.append(t)
        trades = still_open

        print(f"Tick: {price:.2f} | Open Trades: {len(trades)}/{MAX_TRADES} | Ticks: {ticks}", flush=True)
        time.sleep(1)
    except Exception as e:
        print(f"Retry... {e}", flush=True)
        time.sleep(2)
