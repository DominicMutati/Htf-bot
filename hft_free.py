import time, threading, requests, os, datetime
from flask import Flask, jsonify, request
from collections import deque

app = Flask(__name__)

# === SETTINGS ===
SYMBOLS = {
    "BTCUSD": {"binance": "BTCUSDT", "pip": 1.0, "tp": 30.0, "sl": 15.0},
    "XAUUSD": {"binance": "PAXGUSDT", "pip": 0.1, "tp": 3.0, "sl": 1.5},
}
CONFIG = {"broker": "NOT CONNECTED", "account_mode": "NO BROKER", "server": "Not Connected",
          "login": "Not Connected", "running": False, "max_open": 6, "trade_mode": "BOTH"}

BE_AT = 3.0      # Break Even at +$3
TRAIL_AT = 10.0  # Trail after +$10
TRAIL_LOCK = 5.0 # Lock +$5
MAX_HOLD = 60    # seconds

balance = 0.0
wins = 0
losses = 0
total = 0.0
trades = []
price_data = {}
signals = {}
today_str = datetime.date.today().isoformat()
daily_stats = {"date": today_str, "BASE": {"wins": 0, "total": 0}, "PRED": {"wins": 0, "total": 0},
               "HIST_BASE": {"wins": 0, "total": 0}, "HIST_PRED": {"wins": 0, "total": 0}}

def real_conf(key):
    live = daily_stats[key]
    hist = daily_stats["HIST_" + key]
    tot = live["total"] + hist["total"]
    if tot < 5:
        return None
    return round((live["wins"] + hist["wins"]) / tot * 100)

def backtest_history():
    for base, cfg in list(SYMBOLS.items()):
        try:
            r = requests.get(f"https://data-api.binance.vision/api/v3/klines?symbol={cfg['binance']}&interval=1s&limit=500", timeout=5)
            closes = [float(x[4]) for x in r.json()]
            pip, tp, sl = cfg["pip"], cfg["tp"] * cfg["pip"], cfg["sl"] * cfg["pip"]
            for i in range(5, len(closes) - 65):
                diffs = [closes[i - 4 + j + 1] - closes[i - 4 + j] for j in range(4)]
                is_pred = all(d > 0 for d in diffs) or all(d < 0 for d in diffs)
                last2 = diffs[-2:]
                sig = "BUY" if all(d > 0 for d in last2) else "SELL" if all(d < 0 for d in last2) else None
                if not sig:
                    continue
                entry = closes[i]
                win = None
                for k in range(i + 1, min(i + 61, len(closes))):
                    p = closes[k]
                    if sig == "BUY":
                        if p >= entry + tp: win = True; break
                        if p <= entry - sl: win = False; break
                    else:
                        if p <= entry - tp: win = True; break
                        if p >= entry + sl: win = False; break
                if win is None:
                    continue
                key = "HIST_PRED" if is_pred else "HIST_BASE"
                daily_stats[key]["total"] += 1
                if win: daily_stats[key]["wins"] += 1
        except Exception as e:
            print(f"history {base} {e}", flush=True)
    print(f"HISTORY: BASE {real_conf('BASE')}% | PRED {real_conf('PRED')}%", flush=True)

# === MT5 ===
MT5 = None
try:
    import MetaTrader5 as MT5
    if MT5.initialize():
        info = MT5.account_info()
        if info:
            CONFIG["login"] = info.login
            CONFIG["server"] = info.server
            CONFIG["broker"] = info.server
            CONFIG["account_mode"] = "DEMO" if info.trade_mode == 0 else "REAL"
            balance = float(info.balance)
            print(f"MT5 CONNECTED {info.login} {info.server} {CONFIG['account_mode']} Bal={balance}", flush=True)
except Exception as e:
    print(f"MT5 not available: {e}", flush=True)
    MT5 = None

if MT5:
    try:
        all_syms = [x.name for x in MT5.symbols_get()]
        for base in list(SYMBOLS.keys()):
            if base in all_syms:
                MT5.symbol_select(base, True)
                continue
            for name in all_syms:
                if name.startswith(base):
                    SYMBOLS[name] = SYMBOLS.pop(base)
                    MT5.symbol_select(name, True)
                    print(f"AUTO SYMBOL {base} -> {name}", flush=True)
                    break
    except Exception as e:
        print(f"auto symbol {e}", flush=True)

backtest_history()

def get_filling_mode(sym):
    if MT5:
        try:
            info = MT5.symbol_info(sym)
            if info:
                if info.filling_mode & 2: return MT5.ORDER_FILLING_IOC
                if info.filling_mode & 1: return MT5.ORDER_FILLING_FOK
        except: pass
    return MT5.ORDER_FILLING_RETURN

def get_live_balance():
    global balance
    if MT5:
        try:
            info = MT5.account_info()
            if info: balance = float(info.balance)
        except: pass
    return balance

def get_lot(strength, is_pred):
    lot = 0.05 if strength >= 85 else 0.03 if strength >= 70 else 0.02 if strength >= 60 else 0.01
    if is_pred:
        lot = {0.01: 0.02, 0.02: 0.03, 0.03: 0.05, 0.05: 0.08}.get(lot, lot)
    return min(0.08, lot)

for sym in SYMBOLS:
    price_data[sym] = {"moves": deque(maxlen=50), "last_price": 0}
    signals[sym] = {"signal": "WAIT", "strength": 0, "real_conf": real_conf("BASE"), "pred": False}

def get_tick(sym):
    if MT5:
        try:
            MT5.symbol_select(sym, True)
            t = MT5.symbol_info_tick(sym)
            if t and t.ask > 0: return float(t.bid), float(t.ask)
        except: pass
    return 0, 0

def detect(sym, bid, ask, now_ms):
    pd = price_data[sym]
    mid = (bid + ask) / 2
    if pd["last_price"] > 0 and mid != pd["last_price"]:
        pd["moves"].append(mid - pd["last_price"])
    pd["last_price"] = mid
    moves = list(pd["moves"])
    if len(moves) < 2:
        return
    last2 = moves[-2:]
    signal = "BUY" if all(d > 0 for d in last2) else "SELL" if all(d < 0 for d in last2) else None
    is_pred, strength = False, 60
    if len(moves) >= 5:
        last5 = moves[-5:]
        if all(d > 0 for d in last5) or all(d < 0 for d in last5):
            is_pred, strength = True, 85
    key = "PRED" if is_pred else "BASE"
    rc = real_conf(key)
    # NO BLOCK - always trade
    signals[sym] = {"signal": signal or "WAIT", "strength": strength if signal else 30,
                    "real_conf": rc, "pred": is_pred, "allowed": True}

def close_trade(t, close_price):
    global wins, losses, total
    if not MT5 or t.get("ticket") is None: return False
    try:
        tick = MT5.symbol_info_tick(t["symbol"])
        if tick is None: return False
        otype = MT5.ORDER_TYPE_SELL if t["type"] == "BUY" else MT5.ORDER_TYPE_BUY
        cprice = tick.bid if t["type"] == "BUY" else tick.ask
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": t["symbol"], "volume": float(t["lot"]),
               "type": otype, "position": int(t["ticket"]), "price": cprice, "deviation": 30,
               "magic": 20261229, "comment": "OMEGA CLOSE", "type_time": MT5.ORDER_TIME_GTC,
               "type_filling": get_filling_mode(t["symbol"])}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            pip = SYMBOLS.get(t["symbol"], {"pip": 1.0})["pip"]
            profit = (close_price - t["entry"]) / pip * t["lot"] if t["type"] == "BUY" else (t["entry"] - close_price) / pip * t["lot"]
            if profit > 0: wins += 1
            else: losses += 1
            total += profit
            key = "PRED" if t.get("pred") else "BASE"
            daily_stats[key]["total"] += 1
            if profit > 0: daily_stats[key]["wins"] += 1
            print(f"CLOSED {t['type']} {t['symbol']} Profit={round(profit,2)} Wins={wins} Losses={losses}", flush=True)
            return True
        return False
    except Exception as e:
        print(f"close error {e}", flush=True)
        return False

@app.route('/')
def home():
    return f"""
    <html><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px'>
    <h1 style='color:#00ff88'>NEXUS OMEGA - REAL</h1>
    <div>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | Max Open: 6 | TP BTC $30 / Gold $3.00 | SL BTC $15 / Gold $1.50 | BE at $3 | Trail after $10 | NO BLOCK - ALWAYS TRADE</div>
    <div id='runState' style='font-size:24px;color:#ff3333;margin:10px'>STOPPED</div>
    <div style='font-size:18px'>Balance: $<span id='b'>0</span> | Wins: <span id='w'>0</span> Losses: <span id='l'>0</span> | Open: <span id='open'>0</span>/6</div>
    <div style='background:#1a1a2e;border-radius:10px;padding:10px;margin:10px'>REAL: BASE <b id='baseReal'>-</b> | PREDATOR <b id='predReal'>-</b> | NO BLOCK</div>
    <div>Trading: <b id='mode'>BOTH</b></div>
    <div style='display:flex;justify-content:center;gap:10px;margin:15px'>
      <div style='background:#1a1a2e;border-radius:15px;padding:15px;width:45%'><b>BTC</b><div id='btcSig' style='font-size:24px'>WAIT</div><div id='btcStrength'>Strength 0</div><div id='btcReal'>Real: -</div></div>
      <div style='background:#1a1a2e;border-radius:15px;padding:15px;width:45%'><b>GOLD</b><div id='goldSig' style='font-size:24px'>WAIT</div><div id='goldStrength'>Strength 0</div><div id='goldReal'>Real: -</div></div>
    </div>
    <div id='trades'></div>
    <div style='margin:15px'><button onclick="setMode('BTC')" style='padding:15px;background:#333;color:white'>BTC ONLY</button>
    <button onclick="setMode('GOLD')" style='padding:15px;background:#333;color:white'>GOLD ONLY</button>
    <button onclick="setMode('BOTH')" style='padding:15px;background:#00ff88;color:black'>BOTH</button></div>
    <button onclick="doStart()" style='padding:15px 30px;background:#00ff88;font-size:18px'>START</button>
    <button onclick="doStop()" style='padding:15px 30px;background:#ff3333;color:white;font-size:18px'>STOP</button>
    <script>
    async function doStart(){{await fetch('/start');document.getElementById('runState').innerText='RUNNING';document.getElementById('runState').style.color='#00ff88';}}
    async function doStop(){{await fetch('/stop');document.getElementById('runState').innerText='STOPPED';document.getElementById('runState').style.color='#ff3333';}}
    async function setMode(m){{await fetch('/set_mode?mode='+m);document.getElementById('mode').innerText=m;}}
    function show(a,b,c,s){{a.innerText=s.signal;a.style.color=s.signal=='BUY'?'#00ff88':s.signal=='SELL'?'#ff3333':'#aaa';b.innerText='Strength '+s.strength;c.innerText='Real: '+(s.real_conf===null?'Learning...':s.real_conf+'%');}}
    setInterval(async()=>{{let r=await fetch('/status');let d=await r.json();document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('open').innerText=(d.trades||[]).length;document.getElementById('runState').innerText=d.running?'RUNNING':'STOPPED';document.getElementById('trades').innerHTML=(d.trades||[]).map(x=>x.type+' '+x.symbol+' @ '+x.entry+' Lot '+x.lot+'<br>').join('')||'No open';let s=d.signals||{{}};let b=Object.keys(s).find(k=>k.startsWith('BTC'));let g=Object.keys(s).find(k=>k.startsWith('XAU'));if(b)show(document.getElementById('btcSig'),document.getElementById('btcStrength'),document.getElementById('btcReal'),s[b]);if(g)show(document.getElementById('goldSig'),document.getElementById('goldStrength'),document.getElementById('goldReal'),s[g]);let bd=d.daily.BASE,pd=d.daily.PRED,hb=d.daily.HIST_BASE,hp=d.daily.HIST_PRED;document.getElementById('baseReal').innerText=(bd.total+hb.total)<5?'Learning...':Math.round((bd.wins+hb.wins)/(bd.total+hb.total)*100)+'%';document.getElementById('predReal').innerText=(pd.total+hp.total)<5?'Learning...':Math.round((pd.wins+hp.wins)/(pd.total+hp.total)*100)+'%';}},1000)
    </script></body></html>
    """

@app.route('/status')
def status():
    return jsonify({"balance": round(get_live_balance(), 2), "wins": wins, "losses": losses, "total": round(total, 2),
                    "running": CONFIG["running"], "config": CONFIG, "trades": trades, "signals": signals, "daily": daily_stats})
@app.route('/start')
def start(): CONFIG["running"] = True; return "STARTED"
@app.route('/stop')
def stop(): CONFIG["running"] = False; return "STOPPED"
@app.route('/set_mode')
def set_mode():
    if request.args.get("mode") in ["BTC", "GOLD", "BOTH"]: CONFIG["trade_mode"] = request.args["mode"]
    return jsonify(CONFIG)

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print("NEXUS OMEGA - CLEAN - NO BLOCK - BE $3 - TRAIL $10 - SL $15", flush=True)

last_trade = {sym: 0 for sym in SYMBOLS}
while True:
    try:
        now_ms = time.time() * 1000
        if MT5:
            try:
                poss = MT5.positions_get()
                live = set([int(x.ticket) for x in poss]) if poss else set()
                trades = [t for t in trades if t.get("ticket") in live]
            except: pass
        if CONFIG["running"]:
            still = []
            for t in trades:
                sym = t["symbol"]
                bid, ask = get_tick(sym)
                if bid == 0: still.append(t); continue
                p = ask if t["type"] == "BUY" else bid
                pip = SYMBOLS.get(sym, {"pip": 1.0})["pip"]
                tp_dist, sl_dist = t["tp_pips"] * pip, t["sl_pips"] * pip
                should = False
                # TP / SL
                if t["type"] == "BUY":
                    if p >= t["entry"] + tp_dist: should = True
                    if p <= t["entry"] - sl_dist: should = True
                    # BE at +3 -> SL = entry
                    if p >= t["entry"] + pip * BE_AT and (t.get("sl") is None or t["sl"] < t["entry"]):
                        t["sl"] = t["entry"]
                    # Trail after +10 -> SL = entry +5
                    if p >= t["entry"] + pip * TRAIL_AT:
                        t["sl"] = t["entry"] + pip * TRAIL_LOCK
                    if t.get("sl") is not None and p < t["sl"]: should = True
                else:
                    if p <= t["entry"] - tp_dist: should = True
                    if p >= t["entry"] + sl_dist: should = True
                    if p <= t["entry"] - pip * BE_AT and (t.get("sl") is None or t["sl"] > t["entry"]):
                        t["sl"] = t["entry"]
                    if p <= t["entry"] - pip * TRAIL_AT:
                        t["sl"] = t["entry"] - pip * TRAIL_LOCK
                    if t.get("sl") is not None and p > t["sl"]: should = True
                if now_ms - t["time"] > MAX_HOLD * 1000: should = True
                if should:
                    if close_trade(t, p): print(f">>> CLOSED {t['type']} {sym} @ {p}", flush=True)
                    else: still.append(t)
                else: still.append(t)
            trades = still

        for sym in list(SYMBOLS.keys()):
            bid, ask = get_tick(sym)
            if bid > 0: detect(sym, bid, ask, now_ms)

        if CONFIG["running"] and len(trades) < CONFIG["max_open"]:
            if CONFIG["trade_mode"] == "BTC": active = [s for s in SYMBOLS if s.startswith("BTC")]
            elif CONFIG["trade_mode"] == "GOLD": active = [s for s in SYMBOLS if s.startswith("XAU")]
            else: active = sorted(SYMBOLS.keys(), key=lambda s: signals.get(s, {"strength": 0})["strength"], reverse=True)
            for sym in active:
                if len(trades) >= CONFIG["max_open"]: break
                if len([x for x in trades if x["symbol"] == sym]) >= 3: continue
                if now_ms - last_trade[sym] < 1000: continue
                sig = signals.get(sym, {"signal": "WAIT", "strength": 0, "pred": False})
                signal = sig["signal"] if sig["signal"] in ["BUY", "SELL"] else None
                if not signal: continue
                lot = get_lot(sig["strength"], sig["pred"])
                tp_pips = SYMBOLS[sym]["tp"] * 1.5 if sig["pred"] else SYMBOLS[sym]["tp"]
                sl_pips = SYMBOLS[sym]["sl"]
                ticket = None
                if MT5:
                    try:
                        bid2, ask2 = get_tick(sym)
                        otype = MT5.ORDER_TYPE_BUY if signal == "BUY" else MT5.ORDER_TYPE_SELL
                        price = ask2 if signal == "BUY" else bid2
                        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": sym, "volume": float(lot), "type": otype,
                               "price": price, "deviation": 30, "magic": 20261229, "comment": "OMEGA",
                               "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
                        res = MT5.order_send(req)
                        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
                            poss = MT5.positions_get(symbol=sym)
                            ticket = poss[-1].ticket if poss else res.order
                    except Exception as e: print(f"order error {e}", flush=True)
                if ticket is not None:
                    entry = ask2 if signal == "BUY" else bid2
                    trades.append({"type": signal, "entry": entry, "symbol": sym, "lot": lot, "ticket": ticket,
                                   "time": now_ms, "tp_pips": tp_pips, "sl_pips": sl_pips, "sl": None, "pred": sig["pred"]})
                    last_trade[sym] = now_ms
                    print(f">>> OPEN {sym} {signal} @ {entry} Lot {lot} TP={tp_pips} SL={sl_pips}", flush=True)
        time.sleep(0.05)
    except Exception as e:
        print(f"Retry {e}", flush=True)
        time.sleep(0.1)
