import time, threading, os
from flask import Flask, jsonify, request
from collections import deque
app = Flask(__name__)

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

# STRADDLE AI: 0.41 apart - BUY STOP above, SELL STOP below
GRID_DIST = 0.41
lot_cycle = [0.01, 0.02, 0.03, 0.04, 0.05]
lot_index = 0
pending_orders = []

MT5 = None
try:
    import MetaTrader5 as MT5
    if MT5.initialize():
        info = MT5.account_info()
        if info:
            CONFIG["login"] = info.login; CONFIG["server"] = info.server; CONFIG["broker"] = info.server
            CONFIG["account_mode"] = "DEMO" if info.trade_mode == 0 else "REAL"; balance = float(info.balance)
            print(f"MT5 CONNECTED {info.login} {info.server}", flush=True)
except Exception as e: print(f"MT5 {e}", flush=True); MT5 = None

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

def next_lot():
    global lot_index
    lot = lot_cycle[lot_index % len(lot_cycle)]
    lot_index += 1
    return lot

def close_trade(t):
    global wins, losses, total
    if not MT5 or t.get("ticket") is None: return False
    try:
        tick = MT5.symbol_info_tick(t["symbol"])
        if tick is None: return False
        otype = MT5.ORDER_TYPE_SELL if t["type"] == "BUY" else MT5.ORDER_TYPE_BUY
        cprice = tick.bid if t["type"] == "BUY" else tick.ask
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": t["symbol"], "volume": float(t["lot"]), "type": otype, "position": int(t["ticket"]), "price": cprice, "deviation": 30, "magic": 20261229, "comment": "STRADDLE CLOSE", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(t["symbol"])}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            try:
                deals = MT5.history_deals_get(position=int(t["ticket"]))
                profit = deals[-1].profit + deals[-1].swap + deals[-1].commission if deals else 0
            except: profit = 0
            if profit >= 0: wins += 1
            else: losses += 1
            total += profit
            print(f"CLOSED {t['type']} Lot {t['lot']} Entry {t['entry']} Profit={round(profit,2)}", flush=True)
            return True
        return False
    except: return False

def cancel_pending(ticket):
    try:
        if MT5:
            req = {"action": MT5.TRADE_ACTION_REMOVE, "order": int(ticket)}
            MT5.order_send(req)
    except: pass

def cancel_all_pending():
    global pending_orders
    for o in list(pending_orders):
        cancel_pending(o)
    pending_orders = []

def place_pending(sym, ptype, price, lot):
    # STRADDLE: BUY_STOP above, SELL_STOP below - NEVER LIMIT
    global pending_orders
    try:
        if not MT5: return None
        otype = MT5.ORDER_TYPE_BUY_STOP if ptype == "BUY_STOP" else MT5.ORDER_TYPE_SELL_STOP
        req = {"action": MT5.TRADE_ACTION_PENDING, "symbol": sym, "volume": float(lot), "type": otype, "price": float(price), "deviation": 30, "magic": 20261229, "comment": "STRADDLE", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            print(f">>> STRADDLE {ptype} Lot {lot} at {round(price,3)}", flush=True)
            return res.order
    except Exception as e: print(f"pending {e}", flush=True)
    return None

@app.route('/')
def home():
    return f"""<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px;margin:0'>
<h1 style='color:#00ff88;margin:5px'>STRADDLE AI</h1>
<div style='font-size:12px;color:#aaa'>Broker: {CONFIG['broker']} | {CONFIG['account_mode']}</div>
<div style='font-size:16px;margin:8px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b></div>
<div style='font-size:18px;margin:8px'>Balance: $<span id='b'>0</span> | Profit: $<span id='p'>0</span></div>
<div style='font-size:14px'>Wins: <span id='w'>0</span> Losses: <span id='l'>0</span></div>
<div style='font-size:14px;margin:5px'>Straddle: <b id='sig'>WAIT</b></div>
<div id='trades' style='font-size:13px;min-height:40px;margin:10px'></div>
<div style='display:flex;justify-content:center;align-items:center;margin:25px 0'>
<button id='runBtn' onclick="toggleRun()" style='width:180px;height:180px;border-radius:50%;border:none;font-size:28px;font-weight:bold;color:white;background:#00c853;box-shadow:0 0 30px #00c853;cursor:pointer'>RUN</button>
</div>
<div id='runState' style='font-size:20px;color:#ff3333'>STOPPED</div>
<div style='margin:15px'><p style='font-size:13px;color:#aaa'>Pick ONE symbol:</p>
<button onclick="setSym('GOLD')" style='padding:12px;background:#FFD700;color:black;border:none;border-radius:8px;margin:2px'>GOLD</button>
<button onclick="setSym('BTC')" style='padding:12px;background:#f7931a;color:white;border:none;border-radius:8px;margin:2px'>BTC</button>
<button onclick="setSym('EURUSD')" style='padding:12px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>EURUSD</button>
<button onclick="setSym('GBPUSD')" style='padding:12px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>GBPUSD</button>
<button onclick="setSym('USDJPY')" style='padding:12px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>USDJPY</button></div>
<script>
async function toggleRun(){{ await fetch('/toggle'); }}
async function setSym(s){{let r=await fetch('/set_symbol?sym='+s);let d=await r.json();document.getElementById('sel').innerText=d.selected+' ('+d.active_symbol+')';}}
setInterval(async()=>{{let r=await fetch('/status');let d=await r.json();
document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('p').innerText=d.total;
document.getElementById('sel').innerText=d.config.selected+' ('+d.config.active_symbol+')';
document.getElementById('sig').innerText=d.signals.CURRENT.signal;
let btn=document.getElementById('runBtn');let st=document.getElementById('runState');
if(d.running){{btn.innerText='STOP';btn.style.background='#ff1744';btn.style.boxShadow='0 0 30px #ff1744';st.innerText='RUNNING';st.style.color='#00ff88';}}
else{{btn.innerText='RUN';btn.style.background='#00c853';btn.style.boxShadow='0 0 30px #00c853';st.innerText='STOPPED';st.style.color='#ff3333';}}
document.getElementById('trades').innerHTML=(d.trades||[]).map(x=>x.type+' '+x.symbol+' Lot '+x.lot+' Entry '+x.entry+' Profit $'+(x.floating||0)+'<br>').join('')||'No open';
}},1000)</script></body></html>"""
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
@app.route('/toggle')
def toggle():
    CONFIG["running"] = not CONFIG["running"]
    if not CONFIG["running"]:
        cancel_all_pending()
    print(f"TOGGLE running={CONFIG['running']}", flush=True)
    return "RUNNING" if CONFIG["running"] else "STOPPED"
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
print(f"STRADDLE AI - {CONFIG['selected']} {CONFIG['active_symbol']}", flush=True)

while True:
    try:
        now_ms = time.time() * 1000
        sym = CONFIG["active_symbol"]
        bid, ask = get_tick(sym)
        if bid <= 0:
            time.sleep(0.05); continue
        mid = (bid + ask) / 2

        if MT5:
            try:
                poss = MT5.positions_get(symbol=sym)
                live = set([int(x.ticket) for x in poss]) if poss else set()
                trades = [t for t in trades if t.get("ticket") in live]
                known = set([t.get("ticket") for t in trades])
                for p in (poss or []):
                    if int(p.ticket) not in known:
                        ttype = "BUY" if p.type == 0 else "SELL"
                        trades.append({"type": ttype, "entry": float(p.price_open), "symbol": sym, "lot": float(p.volume), "ticket": int(p.ticket), "time": now_ms})
                        print(f">>> STRADDLE FILLED {ttype} Lot {p.volume} Entry {p.price_open}", flush=True)
                        # STRADDLE RULE: one fills, cancel the other instantly
                        cancel_all_pending()
                try:
                    orders = MT5.orders_get(symbol=sym)
                    live_orders = set([int(o.ticket) for o in orders]) if orders else set()
                    pending_orders = [o for o in pending_orders if o in live_orders]
                except: pass
            except Exception as e: print(f"sync {e}", flush=True)

        if CONFIG["running"]:
            # 1. CLOSE EACH TRADE ALONE - enters in profit, never holds loss
            for t in list(trades):
                try:
                    pos = MT5.positions_get(ticket=int(t["ticket"]))
                    floating = pos[0].profit if pos else 0
                    should = False; reason = ""
                    if t["type"] == "BUY":
                        move = bid - t["entry"]
                        # Take 0.41 price move - dollar profit = lot x 0.41, looks random
                        if move >= GRID_DIST:
                            should = True; reason = f"STRADDLE +0.41 move={round(move,3)}"
                        # Never hold loss: if 1 tick back against us, close instantly at ~0
                        elif move <= -0.05:
                            should = True; reason = "NEVER HOLD LOSS - tick back"
                    else:
                        move = t["entry"] - ask
                        if move >= GRID_DIST:
                            should = True; reason = f"STRADDLE +0.41 move={round(move,3)}"
                        elif move <= -0.05:
                            should = True; reason = "NEVER HOLD LOSS - tick back"
                    if should:
                        if close_trade(t):
                            print(f">>> CLOSED {reason} floating {round(floating,2)}", flush=True)
                            trades = [x for x in trades if x.get("ticket") != t.get("ticket")]
                except: pass

            # 2. ALWAYS HAVE STRADDLE - BUY STOP above, SELL STOP below, 0.41 apart
            # TRAILING: re-place every time price moves, so stops hug price like his
            # Only place when no open trade and no pending - then place fresh straddle
            if len(trades) == 0 and len(pending_orders) == 0:
                buy_stop = round(ask + GRID_DIST/2, 3)  # above price
                sell_stop = round(bid - GRID_DIST/2, 3)  # below price
                signals["CURRENT"] = {"signal": f"STRADDLE {sell_stop} / {buy_stop}", "strength": 70}
                lot1 = next_lot(); oid1 = place_pending(sym, "BUY_STOP", buy_stop, lot1)
                if oid1: pending_orders.append(oid1)
                lot2 = next_lot(); oid2 = place_pending(sym, "SELL_STOP", sell_stop, lot2)
                if oid2: pending_orders.append(oid2)
            # If pending straddle is too far from price (price ran away), cancel and re-straddle
            elif len(trades) == 0 and len(pending_orders) > 0:
                try:
                    orders = MT5.orders_get(symbol=sym) or []
                    if orders:
                        # If price moved > 0.82 away from pending prices, they are stale - re-place
                        far = False
                        for o in orders:
                            if abs(o.price_open - mid) > GRID_DIST * 2:
                                far = True
                        if far:
                            print("STRADDLE STALE - re-place around price", flush=True)
                            cancel_all_pending()
                except: pass
        time.sleep(0.05)
    except Exception as e: print(f"Retry {e}", flush=True); time.sleep(0.1)
