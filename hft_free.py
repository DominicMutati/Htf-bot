import time, os, threading, requests
from flask import Flask

app = Flask(__name__)
@app.route('/')
def home():
    return "BOT IS RUNNING"
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000))), daemon=True).start()

SYMBOL = "BTC-USD"
LOT = 0.08
print(f"HFT FREE TEST - Symbol: {SYMBOL} Lot: {LOT}", flush=True)

ticks = []
open_price = None
open_time = 0
wins = 0
losses = 0
total_profit = 0
balance = 453
open_trades = 0

while True:
    try:
        r = requests.get("https://api.coinbase.com/v2/prices/BTC-USD/spot", timeout=5)
        price = float(r.json()['data']['amount'])
        ticks.append(price)
        if len(ticks) > 4:
            ticks.pop(0)
        print(f"Tick: {price:.2f} | Open Trades: {open_trades} | Ticks: {ticks}", flush=True)
        if open_price is None and len(ticks) == 4:
            if ticks[1] < ticks[2] < ticks[3]:
                open_price = price
                open_time = time.time()
                open_trades = 1
                print(f">>> SELL {SYMBOL} {LOT} @ {price:.2f} - Opened | Open Trades: {open_trades}", flush=True)
            elif ticks[1] > ticks[2] > ticks[3]:
                open_price = price
                open_time = time.time()
                open_trades = 1
                print(f">>> BUY {SYMBOL} {LOT} @ {price:.2f} - Opened | Open Trades: {open_trades}", flush=True)
        if open_price is not None:
            if (price < open_price and ticks[-2] < price) or (time.time() - open_time > 5):
                profit = abs(price - open_price) * 100
                if price < open_price:
                    wins += 1
                    total_profit += profit
                    balance += profit
                    print(f"<<< CLOSE WIN +${profit:.2f} | Wins: {wins} Losses: {losses} | TOTAL: +${total_profit:.2f} | BALANCE: ${balance:.2f} | Open Trades: 0", flush=True)
                else:
                    losses += 1
                    total_profit -= profit
                    balance -= profit
                    print(f"<<< CLOSE LOSS -${profit:.2f} | Wins: {wins} Losses: {losses} | TOTAL: ${total_profit:.2f} | BALANCE: ${balance:.2f} | Open Trades: 0", flush=True)
                open_price = None
                open_trades = 0
                ticks = []
        time.sleep(1)
    except Exception as e:
        print(f"Retry... {e}", flush=True)
        time.sleep(2)
