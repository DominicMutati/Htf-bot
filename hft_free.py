import time, yfinance as yf

# YOU CHANGE SYMBOL HERE IN CLOUD - like Enzo's left phone
import os
SYMBOL = os.getenv("TRADE_SYMBOL", "BTC-USD")  # BTC today, XAUUSD tomorrow = GC=F
LOT = float(os.getenv("LOT_SIZE", "0.08"))

print(f"HFT FREE TEST - Symbol: {SYMBOL} Lot: {LOT} - 3 ticks entry, 1 opposite tick exit")

ticks = []
open_price = None
open_time = 0
wins = 0
losses = 0
balance = 453  # same as Enzo video start

while True:
    try:
        price = yf.Ticker(SYMBOL).fast_info['lastPrice']
        ticks.append(price)
        if len(ticks) > 4: ticks.pop(0)
        print(f"Tick: {price:.2f} | Ticks: {ticks}")

        # ENTRY: 3 ticks same direction
        if open_price is None and len(ticks) == 4:
            if ticks[1] < ticks[2] < ticks[3]:
                open_price = price
                open_time = time.time()
                print(f">>> SELL {SYMBOL} {LOT} @ {price:.2f} - Opened")
            elif ticks[1] > ticks[2] > ticks[3]:
                open_price = price
                open_time = time.time()
                print(f">>> BUY {SYMBOL} {LOT} @ {price:.2f} - Opened")

        # EXIT: 1 opposite tick OR 5 sec
        if open_price is not None:
            # If price moved opposite 1 tick = close
            if (price < open_price and ticks[-2] < price) or (time.time() - open_time > 5):
                profit = abs(price - open_price) * 100  # paper profit calc
                if price < open_price:
                    wins += 1
                    print(f"<<< CLOSE WIN +${profit:.2f} | Wins: {wins} Losses: {losses}")
                else:
                    losses += 1
                    print(f"<<< CLOSE LOSS -${profit:.2f} | Wins: {wins} Losses: {losses}")
                open_price = None
                ticks = []
        time.sleep(1)
    except Exception as e:
        print(f"Retry... {e}")
        time.sleep(2)
