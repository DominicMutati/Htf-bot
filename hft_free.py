import time, os, threading
from flask import Flask
import yfinance as yf

# Keep-alive for Render FREE Web Service - does NOT touch trading logic
app = Flask(__name__)
@app.route('/')
def home():
    return "BOT IS RUNNING"
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000))), daemon=True).start()

# YOU CHANGE SYMBOL HERE IN CLOUD - like Enzo's left phone
SYMBOL = os.getenv("TRADE_SYMBOL", "BTC-USD")  # BTC today, XAUUSD tomorrow = GC=F
LOT = float(os.getenv("LOT_SIZE", "0.08"))

print(f"HFT FREE TEST - Symbol: {SYMBOL} Lot: {LOT} - 3 ticks entry, 1 opposite tick exit", flush=True)

ticks = []
open_price = None
open_time = 0
wins = 0
losses = 0
balance = 453  # same as Enzo video start

while True:
    try:
      df = yf.download(SYMBOL, period="1d", interval="1m", progress=False)
price = float(df['Close'].iloc[-1])
        ticks.append(price)
        if len(ticks) > 4: ticks.pop(0)
        print(f"Tick: {price:.2f} | Ticks: {ticks}", flush=True)

        # ENTRY: 3 ticks same direction
        if open_price is None and len(ticks) == 4:
            if ticks[1] < ticks[2] < ticks[3]:
                open_price = price
                open_time = time.time()
                print(f">>> SELL {SYMBOL} {LOT} @ {price:.2f} - Opened", flush=True)
            elif ticks[1] > ticks[2] > ticks[3]:
                open_price = price
                open_time = time.time()
                print(f">>> BUY {SYMBOL} {LOT} @ {price:.2f} - Opened", flush=True)

        # EXIT: 1 opposite tick OR 5 sec
        if open_price is not None:
            if (price < open_price and ticks[-2] < price) or (time.time() - open_time > 5):
                profit = abs(price - open_price) * 100  # paper profit calc
                if price < open_price:
                    wins += 1
                    print(f"<<< CLOSE WIN +${profit:.2f} | Wins: {wins} Losses: {losses}", flush=True)
                else:
                    losses += 1
                    print(f"<<< CLOSE LOSS -${profit:.2f} | Wins: {wins} Losses: {losses}", flush=True)
                open_price = None
                ticks = []
        time.sleep(1)
    except Exception as e:
        print(f"Retry... {e}", flush=True)
        time.sleep(2)
