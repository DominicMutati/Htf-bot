import time, os, threading, requests
from flask import Flask

app = Flask(__name__)
@app.route('/')
def home():
    return "BOT IS RUNNING"
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000))), daemon=True).start()

SYMBOL = "BTC-USD"
LOT = 0.08
MAX_TRADES = 3
print(f"HFT - MAX 3 - INVERTED ENTRIES", flush=True)

ticks = []
trades = []
wins = 0
losses = 0
total_profit = 0
balance = 453

while True:
    try:
        r = requests.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=5)
        price = float(r.json()['data']['amount'])
        ticks.append(price)
        if len(ticks) > 4:
            ticks.pop(0)

        # INVERTED: Up trend = SELL, Down trend = BUY
        if len(trades) < MAX_TRADES and len(ticks) == 4:
            up = ticks[0] < ticks[1] < ticks[2] < ticks[3]
            down = ticks[0] > ticks[1] > ticks[2] > ticks[3]
            move = abs(ticks[3] - ticks[0])
            new_type = None
            if up and move > 1.0:
                new_type = "SELL"  # INVERTED - was BUY
            elif down and move > 1.0:
                new_type = "BUY"   # INVERTED - was SELL

            if new_type and (len(trades) == 0 or trades[0]["type"] == new_type):
                trades.append({"price": price, "time": time.time(), "type": new_type})
                print(f">>> INVERTED {new_type} {SYMBOL} {LOT} @ {price:.2f} | Open Trades: {len(trades)}/{MAX_TRADES} | Direction: {new_type} | Move: {move:.2f}", flush=True)

        # CLOSE after 5 sec
        still_open = []
        for t in trades:
            if time.time() - t["time"] > 5:
                move2 = price - t["price"]
                profit = move2 * LOT if t["type"] == "BUY" else -move2 * LOT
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
