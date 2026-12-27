import time, threading, requests, os
from flask import Flask, jsonify, request
from collections import deque

app = Flask(__name__)

# --- OUR RULES - DO NOT CHANGE OUTSIDE APP ---
CONFIG = {
    "broker": "BINANCE",
    "symbol": "BTCUSDT",
    "running": False,
    "mode": "DEMO",
    "lot": 0.02,        # Start 0.02, can change to 0.03, max 0.04
    "max_lot": 0.04,
    "max_open": 3,     # Max OPEN trades only
    "pip": 1.0         # 1 point = $1.00 for BTC
}

balance = 1000.0
wins = 0
losses = 0
total = 0.0
trades = []
ticks = deque(maxlen=100)
history = deque(maxlen=100)
price = 0
last_price = 0
last_time = 0

def get_price():
    try:
        r = requests.get("https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT", timeout=1)
        return float(r.json()['price'])
    except:
        return 0

def get_book(threshold):
    # threshold 65 for trending, 75 for sideways
    try:
        r = requests.get("https://api.binance.com/api/v3/depth?symbol=BTCUSDT&limit=20", timeout=1)
        d = r.json()
        bids = sum(float(b[1]) for b in d['bids'])
        asks = sum(float(a[1]) for a in d['asks'])
        tot = bids + asks
        if tot == 0:
            return None, 50
        pct = bids / tot * 100
        if pct >= threshold:
            return "BUY", pct
        if pct <= (100 - threshold):
            return "SELL", 100 - pct
        return None, pct
    except:
        return None, 50
@app.route('/')
def home():
    return "HFT BOT LIVE - Use /status"
@app.route('/status')
def status():
    return jsonify({
        "running": CONFIG["running"],
        "price": price,
        "balance": round(balance, 2),
        "wins": wins,
        "losses": losses,
        "total": round(total, 2),
        "open": len(trades),
        "config": CONFIG,
        "trades": trades
    })

@app.route('/start')
def start():
    CONFIG["running"] = True
    return "STARTED"

@app.route('/stop')
def stop():
    CONFIG["running"] = False
    return "STOPPED"

@app.route('/set_config')
def set_cfg():
    # App will call: /set_config?lot=0.03
    if "lot" in request.args:
        new_lot = float(request.args["lot"])
        if new_lot <= CONFIG["max_lot"]:
            CONFIG["lot"] = new_lot
        else:
            return f"Lot too high, max is {CONFIG['max_lot']}"
    if "pip" in request.args:
        CONFIG["pip"] = float(request.args["pip"])
    return jsonify(CONFIG)

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print("HFT BOT STARTED - MICRO + ORDERBOOK - TRENDING + SIDEWAYS - DEMO", flush=True)

while True:
    try:
        p = get_price()
        if p == 0:
            time.sleep(0.05)
            continue
        price = p
        ticks.append(p)
        history.append(p)
        now_ms = time.time() * 1000

        # --- ENTRY - Only check Max OPEN = 3, Total UNLIMITED ---
        if CONFIG["running"] and len(trades) < CONFIG["max_open"]:
            signal = None
            mode_used = ""

            # MODE A: TRENDING - Velocity $1.5 in <80ms + Book 65%
            if last_price != 0:
                dt_ms = now_ms - last_time
                move = p - last_price
                book_sig, book_pct = get_book(65)
                if dt_ms < 80 and abs(move) >= 1.5 and book_sig:
                    if (move > 0 and book_sig == "BUY") or (move < 0 and book_sig == "SELL"):
                        signal = book_sig
                        mode_used = "TRENDING"

            # MODE B: SIDEWAYS - Book 75% alone, price flat
            if not signal:
                sw_sig, sw_pct = get_book(75)
                if sw_sig and len(history) >= 10:
                    last10 = list(history)[-10:]
                    if abs(last10[-1] - last10[0]) < 1.5:
                        signal = sw_sig
                        mode_used = "SIDEWAYS"

            if signal:
                trades.append({
                    "type": signal,
                    "entry": p,
                    "highest": p,
                    "lowest": p,
                    "sl": None,
                    "mode": mode_used,
                    "lot": CONFIG["lot"]
                })
                print(f">>> {mode_used} {signal} @ {p} Lot {CONFIG['lot']}", flush=True)

        last_price = p
        last_time = now_ms

        # --- EXIT RULES - +1 Breakeven, -1 Close, 1-Point Trailing ---
        if CONFIG["running"]:
            still = []
            for t in trades:
                pip = CONFIG["pip"]
                # Lot multiplier for profit calc: lot 0.02 = 0.02 * move
                mult = t["lot"]

                if t["type"] == "BUY":
                    # +1 = Breakeven
                    if p >= t["entry"] + pip and t["sl"] is None:
                        t["sl"] = t["entry"]
                        print(f"BREAKEVEN BUY @ {p}", flush=True)
                    # -1 = Close instantly
                    if p <= t["entry"] - pip and t["sl"] is None:
                        losses += 1
                        loss = pip * mult
                        total -= loss
                        balance -= loss
                        print(f"CLOSE -1 BUY Loss -{loss:.2f}", flush=True)
                        continue
                    # Trailing after breakeven
                    if t["sl"] is not None:
                        if p > t["highest"]:
                            t["highest"] = p
                        new_sl = t["highest"] - pip
                        if new_sl > t["sl"]:
                            t["sl"] = new_sl
                            print(f"TRAIL BUY SL -> {new_sl}", flush=True)
                        if p <= t["sl"]:
                            profit = (t["sl"] - t["entry"]) * mult
                            if profit > 0:
                                wins += 1
                            else:
                                losses += 1
                            total += profit
                            balance += profit
                            print(f"CLOSE TRAIL BUY +{profit:.2f} Bal ${balance:.2f}", flush=True)
                            continue
                    still.append(t)

                else:  # SELL
                    if p <= t["entry"] - pip and t["sl"] is None:
                        t["sl"] = t["entry"]
                        print(f"BREAKEVEN SELL @ {p}", flush=True)
                    if p >= t["entry"] + pip and t["sl"] is None:
                        losses += 1
                        loss = pip * mult
                        total -= loss
                        balance -= loss
                        print(f"CLOSE -1 SELL Loss -{loss:.2f}", flush=True)
                        continue
                    if t["sl"] is not None:
                        if p < t["lowest"]:
                            t["lowest"] = p
                        new_sl = t["lowest"] + pip
                        if new_sl < t["sl"]:
                            t["sl"] = new_sl
                            print(f"TRAIL SELL SL -> {new_sl}", flush=True)
                        if p >= t["sl"]:
                            profit = (t["entry"] - t["sl"]) * mult
                            if profit > 0:
                                wins += 1
                            else:
                                losses += 1
                            total += profit
                            balance += profit
                            print(f"CLOSE TRAIL SELL +{profit:.2f} Bal ${balance:.2f}", flush=True)
                            continue
                    still.append(t)
            trades = still

        time.sleep(0.05)  # 50ms loop
    except Exception as e:
        print(f"Retry {e}", flush=True)
        time.sleep(0.1)
