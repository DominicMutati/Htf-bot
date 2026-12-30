import time, threading, requests, os
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)

# ALL symbols - user picks ONE in APK
ALL_SYMBOLS = {
    "GOLD": {"names": ["XAUUSD", "GOLD", "XAU"], "pip": 0.1},
    "BTC": {"names": ["BTCUSD", "BTC"], "pip": 1.0},
    "EURUSD": {"names": ["EURUSD"], "pip": 0.0001},
    "GBPUSD": {"names": ["GBPUSD"], "pip": 0.0001},
    "USDJPY": {"names": ["USDJPY"], "pip": 0.01},
}
CONFIG = {"broker": "NOT CONNECTED", "account_mode": "NO BROKER", "server": "Not Connected", "login": "Not Connected", "running": False, "selected": "GOLD", "active_symbol": "XAUUSD"}
balance = 0.0; wins = 0; losses = 0; total = 0.0; trades = []; price_data = {}; signals = {}
price_data["CURRENT"] = {"moves": deque(maxlen=50), "last_price": 0}
signals["CURRENT"] = {"signal": "WAIT", "strength": 0}

MT5 = None
try:
    import MetaTrader5 as MT5
    if MT5.initialize():
        info = MT5.account_info()
        if info:
            CONFIG["login"] = info.login; CONFIG["server"] = info.server; CONFIG["broker"] = info.server
            CONFIG["account_mode"] = "DEMO" if info.trade_mode == 0 else "REAL"; balance = float(info.balance)
            print(f"MT5 CONNECTED {info.login} {info.server} Broker={info.server}", flush=True)
except Exception as e: print(f"MT5 {e}", flush=True); MT5 = None

# ANY BROKER - auto find symbol name with suffix .a, m, etc
def find_broker_symbol(want):
    if not MT5: return ALL_SYMBOLS[want]["names"][0]
    try:
        all_syms = [x.name for x in MT5.symbols_get()]
        for base in ALL_SYMBOLS[want]["names"]:
            if base in all_syms:
                MT5.symbol_select(base, True); return base
            for name in all_syms:
                if name.startswith(base):
                    MT5.symbol_select(name, True); print(f"BROKER SYMBOL {want} -> {name}", flush=True); return name
    except Exception as e: print(f"find symbol {e}", flush=True)
    return ALL_SYMBOLS[want]["names"][0]

CONFIG["active_symbol"] = find_broker_symbol(CONFIG["selected"])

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
def get_tick(sym):
    if MT5:
        try:
            MT5.symbol_select(sym, True); t = MT5.symbol_info_tick(sym)
            if t and t.ask > 0: return float(t.bid), float(t.ask)
        except: pass
    return 0, 0
def detect(bid, ask):
    pd = price_data["CURRENT"]; mid = (bid + ask) / 2
    if pd["last_price"] > 0 and mid != pd["last_price"]: pd["moves"].append(mid - pd["last_price"])
    pd["last_price"] = mid; moves = list(pd["moves"])
    if len(moves) < 4: signals["CURRENT"] = {"signal": "WAIT", "strength": 0}; return
    last4 = moves[-4:]
    sig = None
    # REVERSAL ENTRY - FIXED: buy at bottom, sell at top, NOT chase
    # DOWN DOWN DOWN UP = bottom formed -> BUY
    if last4[0] < 0 and last4[1] < 0 and last4[2] < 0 and last4[3] > 0:
        sig = "BUY"
    # UP UP UP DOWN = top formed -> SELL
    elif last4[0] > 0 and last4[1] > 0 and last4[2] > 0 and last4[3] < 0:
        sig = "SELL"
    # Small dip: DOWN DOWN UP = BUY
    elif last4[1] < 0 and last4[2] < 0 and last4[3] > 0:
        sig = "BUY"
    # Small top: UP UP DOWN = SELL
    elif last4[1] > 0 and last4[2] > 0 and last4[3] < 0:
        sig = "SELL"
    signals["CURRENT"] = {"signal": sig or "WAIT", "strength": 70 if sig else 0}

def calc_lot():
    moves = list(price_data["CURRENT"]["moves"])[-10:]
    if len(moves) < 5: return 0.02
    vol = sum(abs(d) for d in moves) / len(moves)
    if vol == 0: return 0.02
    # VOL LOT 0.01-0.08 - quiet = big lot, wild = small lot
    sel = CONFIG["selected"]
    if sel == "GOLD": raw = 0.08 * (0.05 / max(vol, 0.02))
    elif sel == "BTC": raw = 0.08 * (1.0 / max(vol, 0.5))
    elif sel == "USDJPY": raw = 0.08 * (0.02 / max(vol, 0.01))
    else: raw = 0.08 * (0.0002 / max(vol, 0.0001))
    lot = max(0.01, min(0.08, round(raw, 2)))
    print(f"LOT {sel} vol={round(vol,5)} -> lot {lot}", flush=True)
    return lot

def close_trade(t):
    global wins, losses, total
    if not MT5 or t.get("ticket") is None: return False
    try:
        tick = MT5.symbol_info_tick(t["symbol"])
        if tick is None: return False
        otype = MT5.ORDER_TYPE_SELL if t["type"] == "BUY" else MT5.ORDER_TYPE_BUY
        cprice = tick.bid if t["type"] == "BUY" else tick.ask
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": t["symbol"], "volume": float(t["lot"]), "type": otype, "position": int(t["ticket"]), "price": cprice, "deviation": 30, "magic": 20261229, "comment": "SCALP CLOSE", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(t["symbol"])}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            try:
                deals = MT5.history_deals_get(position=int(t["ticket"]))
                profit = deals[-1].profit + deals[-1].swap + deals[-1].commission if deals else 0
            except: profit = 0
            if profit >= 0: wins += 1
            else: losses += 1
            total += profit
            print(f"CLOSED {t['type']} {t['symbol']} Lot {t['lot']} Profit={round(profit,2)} Wins={wins} Losses={losses}", flush=True)
            return True
        return False
    except: return False

@app.route('/')
def home():
    return f"""<html><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px'><h1 style='color:#00ff88'>QUIET SCALPER</h1><div>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | Any Broker | 1 Symbol Only</div><div style='font-size:20px;margin:10px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b></div><div id='runState' style='font-size:24px;color:#ff3333'>STOPPED</div><div>Balance: $<span id='b'>0</span> | Wins: <span id='w'>0</span> Losses: <span id='l'>0</span> | Profit: $<span id='p'>0</span></div><div>Signal: <b id='sig' style='font-size:24px'>WAIT</b></div><div id='trades'></div><div style='margin:15px'><p>Pick ONE symbol - like his APK:</p><button onclick="setSym('GOLD')" style='padding:15px;background:#FFD700;color:black'>GOLD</button><button onclick="setSym('BTC')" style='padding:15px;background:#f7931a;color:white'>BTC</button><button onclick="setSym('EURUSD')" style='padding:15px;background:#333;color:white'>EURUSD</button><button onclick="setSym('GBPUSD')" style='padding:15px;background:#333;color:white'>GBPUSD</button><button onclick="setSym('USDJPY')" style='padding:15px;background:#333;color:white'>USDJPY</button></div><button onclick="doStart()" style='padding:15px 30px;background:#00ff88'>START</button><button onclick="doStop()" style='padding:15px 30px;background:#ff3333;color:white'>STOP</button><script>async function doStart(){{await fetch('/start');}} async function doStop(){{await fetch('/stop');}} async function setSym(s){{let r=await fetch('/set_symbol?sym='+s);let d=await r.json();document.getElementById('sel').innerText=d.selected+' ('+d.active_symbol+')';}} setInterval(async()=>{{let r=await fetch('/status');let d=await r.json();document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('p').innerText=d.total;document.getElementById('runState').innerText=d.running?'RUNNING':'STOPPED';document.getElementById('sel').innerText=d.config.selected+' ('+d.config.active_symbol+')';document.getElementById('sig').innerText=d.signals.CURRENT.signal;document.getElementById('trades').innerHTML=(d.trades||[]).map(x=>x.type+' '+x.symbol+' Lot '+x.lot+' Profit $'+(x.floating||0)+'<br>').join('')||'No open';}},1000)</script></body></html>"""
@app.route('/status')
def status():
    out = []
    for t in trades:
        try:
            pos = MT5.positions_get(ticket=int(t["ticket"])); fl = round(pos[0].profit, 2) if pos else 0
        except: fl = 0
        out.append({**t, "floating": fl})
    return jsonify({"balance": round(get_live_balance(), 2), "wins": wins, "losses": losses, "total": round(total, 2), "running": CONFIG["running"], "config": CONFIG, "trades": out, "signals": signals})
@app.route('/start')
def start(): CONFIG["running"] = True; return "STARTED"
@app.route('/stop')
def stop(): CONFIG["running"] = False; return "STOPPED"
@app.route('/set_symbol')
def set_symbol():
    sym = request.args.get("sym", "GOLD")
    if sym in ALL_SYMBOLS:
        CONFIG["selected"] = sym
        CONFIG["active_symbol"] = find_broker_symbol(sym)
        price_data["CURRENT"] = {"moves": deque(maxlen=50), "last_price": 0}
        print(f"SWITCHED TO {sym} -> {CONFIG['active_symbol']}", flush=True)
    return jsonify(CONFIG)
PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print(f"QUIET SCALPER - 1 SYMBOL {CONFIG['selected']} {CONFIG['active_symbol']} - ANY BROKER - VOL LOT", flush=True)
while True:
    try:
        now_ms = time.time() * 1000
        sym = CONFIG["active_symbol"]
        if MT5:
            try:
                poss = MT5.positions_get(); live = set([int(x.ticket) for x in poss]) if poss else set(); trades = [t for t in trades if t.get("ticket") in live]
            except: pass
        if trades and CONFIG["running"]:
            t = trades[0]; bid, ask = get_tick(sym)
            if bid > 0:
                try:
                    pos = MT5.positions_get(ticket=int(t["ticket"])); floating = pos[0].profit if pos else 0
                except: floating = 0
                should = False; reason = ""
                if floating <= -1.5: should = True; reason = "SL -1.5"
                elif floating >= 6: should = True; reason = "TP +6"
                elif floating >= 1.0 and t.get("be_hit") is None: t["be_hit"] = True
                elif t.get("be_hit") and floating <= 0.2: should = True; reason = "BE lock"
                elif now_ms - t["time"] > 8000: should = True; reason = "TIME 8s"
                else:
                    moves = list(price_data["CURRENT"]["moves"])[-2:]
                    if len(moves) == 2:
                        if t["type"] == "BUY" and all(d < 0 for d in moves) and floating > 0: should = True; reason = "REVERSAL"
                        if t["type"] == "SELL" and all(d > 0 for d in moves) and floating > 0: should = True; reason = "REVERSAL"
                if should:
                    if close_trade(t): print(f">>> CLOSED {reason} {round(floating,2)}", flush=True); trades = []
        bid, ask = get_tick(sym)
        if bid > 0: detect(bid, ask)
        if CONFIG["running"] and len(trades) == 0:
            signal = signals["CURRENT"]["signal"]
            if signal in ["BUY", "SELL"]:
                lot = calc_lot(); ticket = None; entry = 0
                if MT5:
                    try:
                        bid2, ask2 = get_tick(sym); otype = MT5.ORDER_TYPE_BUY if signal == "BUY" else MT5.ORDER_TYPE_SELL; price = ask2 if signal == "BUY" else bid2
                        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": sym, "volume": float(lot), "type": otype, "price": price, "deviation": 30, "magic": 20261229, "comment": "SCALP", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
                        res = MT5.order_send(req)
                        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
                            poss = MT5.positions_get(symbol=sym); ticket = poss[-1].ticket if poss else res.order; entry = price
                    except Exception as e: print(f"order {e}", flush=True)
                if ticket is not None:
                    trades.append({"type": signal, "entry": entry, "symbol": sym, "lot": lot, "ticket": ticket, "time": now_ms, "be_hit": None})
                    print(f">>> OPEN {sym} {signal} Lot {lot}", flush=True)
                    time.sleep(0.5)
        time.sleep(0.05)
    except Exception as e: print(f"Retry {e}", flush=True); time.sleep(0.1)
