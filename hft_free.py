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
print(f"HFT - MAX OPEN TRADES: {MAX_TRADES} - Faster Mode", flush=True)

ticks = []
trades = []  # each trade = {price, time, type}
wins = 0
losses = 0
total_profit = 0
balance = 453

while True:
    try:
        r = requests.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=5)
        price = float(r.json()['data']['amount'])
        ticks.append(price)
        if len(ticks) > 3:
            ticks.pop(0)

        # OPEN - only if less than 3 open, and price actually moved
        if len(trades) < MAX_TRADES and len(ticks) == 3 and ticks[1] != ticks[2]:
            if ticks[1] < ticks[2]:
                trades.append({"price": price, "time": time.time(), "type": "BUY"})
                print(f">>> BUY {SYMBOL} {LOT} @ {price:.2f} | Open Trades: {len(trades)}/{MAX_TRADES}", flush=True)
            else:
                trades.append({"price": price, "time": time.time(), "type": "SELL"})
                print(f">>> SELL {SYMBOL} {LOT} @ {price:.2f} | Open Trades: {len(trades)}/{MAX_TRADES}", flush=True)

        # CLOSE - check every trade, close after 5 sec
        still_open = []
        for t in trades:
            if time.time() - t["time"] > 5:
                move = price - t["price"]
                if t["type"] == "BUY":
                    profit = move * LOT
                else:
                    profit = -move * LOT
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
