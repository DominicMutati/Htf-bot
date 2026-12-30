import time, threading, os
from flask import Flask, jsonify, request
app = Flask(__name__)

ALL_SYMBOLS = {
    "GOLD": {"names": ["XAUUSD", "GOLD", "XAU"], "pip": 0.1},
    "BTC": {"names": ["BTCUSD", "BTC"], "pip": 1.0},
    "EURUSD": {"names": ["EURUSD"], "pip": 0.0001},
    "GBPUSD": {"names": ["GBPUSD"], "pip": 0.0001},
    "USDJPY": {"names": ["USDJPY"], "pip": 0.01},
}
CONFIG = {"broker": "NOT CONNECTED", "account_mode": "NO BROKER", "server": "Not Connected", "login": "Not Connected", "running": False, "selected": "GOLD", "active_symbol": "XAUUSD"}
balance = 0.0; wins = 0; losses = 0; total = 0.0; trades = []
# FIXED
CUT_MOVE = 0.32  # cut if price moves 0.32 against after 1 sec - spread 0.22 + 0.10 real move
CUT_TIME_MS = 1000  # wait 1 sec, give price time to cover spread - was 50ms, cut every trade
TRAIL_GIVEBACK = 0.50  # close winner when it gives back 0.50 from peak floating
ENTRY_MOVE = 0.10  # open only after price moved 0.10 in direction
LOT = 0.01  # always 0.01 - 0.05 lost -1.10 spread
lot_index = 0
next_direction = "BUY"
winner_peak_floating = 0.0
v_mid = 0.0
v_time = 0
last_close_ms = 0
signals = {"CURRENT": {"signal": "WAIT", "strength": 0}}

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
                    MT5.symbol_select(name, True); return name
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

def open_market(sym, signal, lot):
    try:
        bid2, ask2 = get_tick(sym)
        otype = MT5.ORDER_TYPE_BUY if signal == "BUY" else MT5.ORDER_TYPE_SELL
        price = ask2 if signal == "BUY" else bid2
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": sym, "volume": float(lot), "type": otype, "price": price, "deviation": 30, "magic": 20261229, "comment": "STRADDLE", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            poss = MT5.positions_get(symbol=sym)
            ticket = poss[-1].ticket if poss else res.order
            print(f">>> CHAIN {signal} Lot {lot} at {price} - just appeared", flush=True)
            return ticket, price
    except Exception as e: print(f"market {e}", flush=True)
    return None, 0

@app.route('/')
def home():
    return f"""<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px;margin:0'>
<h1 style='color:#00ff88;margin:5px'>STRADDLE AI - FIXED</h1>
<div style='font-size:12px;color:#aaa'>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | 1 Trade Chain, Cut -0.32 after 1s, Lot 0.01</div>
<div style='font-size:16px;margin:8px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b></div>
<div style='font-size:18px;margin:8px'>Balance: $<span id='b'>0</span> | Profit: $<span id='p'>0</span></div>
<div style='font-size:14px'>Wins: <span id='w'>0</span> Losses: <span id='l'>0</span></div>
<div style='font-size:14px;margin:5px'>Chain: <b id='sig'>WAIT</b></div>
<div id='trades' style='font-size:13px;min-height:40px;margin:10px'></div>
<div style='display:flex;justify-content:center;align-items:center;margin:25px 0'>
<button id='runBtn' onclick="toggleRun()" style='width:180px;height:180px;border-radius:50%;border:none;font-size:28px;font-weight:bold;color:white;background:#00c853;box-shadow:0 0 30px #00c853;cursor:pointer'>RUN</button>
</div>
<div id='runState' style='font-size:20px;color:#ff3333'>STOPPED</div>
<div style='margin:15px'><button onclick="setSym('GOLD')" style='padding:12px;background:#FFD700;color:black;border:none;border-radius:8px;margin:2px'>GOLD</button>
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
    global next_direction, winner_peak_floating, v_mid, trades
    CONFIG["running"] = not CONFIG["running"]
    next_direction = "BUY"; winner_peak_floating = 0.0; v_mid = 0.0
    if not CONFIG["running"]:
        # FIXED: STOP closes all open trades + pending, no orphan like SELL 0.04 +0.48 left open
        try:
            if MT5:
                for p in (MT5.positions_get() or []):
                    try:
                        t = {"type": "BUY" if p.type == 0 else "SELL", "ticket": int(p.ticket), "symbol": p.symbol, "lot": float(p.volume)}
                        close_trade(t)
                    except: pass
                for o in (MT5.orders_get() or []):
                    MT5.order_send({"action": MT5.TRADE_ACTION_REMOVE, "order": int(o.ticket)})
                trades = []
        except: pass
    print(f"TOGGLE running={CONFIG['running']}", flush=True)
    return "RUNNING" if CONFIG["running"] else "STOPPED"
@app.route('/set_symbol')
def set_symbol():
    global next_direction, winner_peak_floating, v_mid
    sym = request.args.get("sym", "GOLD")
    if sym in ALL_SYMBOLS:
        CONFIG["selected"] = sym
        CONFIG["active_symbol"] = find_broker_symbol(sym)
        next_direction = "BUY"; winner_peak_floating = 0.0; v_mid = 0.0
        print(f"SWITCHED TO {sym} -> {CONFIG['active_symbol']}", flush=True)
    return jsonify(CONFIG)

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print(f"STRADDLE AI FIXED - {CONFIG['selected']} {CONFIG['active_symbol']}", flush=True)

while True:
    try:
        now_ms = time.time() * 1000
        sym = CONFIG["active_symbol"]
        bid, ask = get_tick(sym)
        if bid <= 0:
            time.sleep(0.005); continue
        mid = (bid + ask) / 2

        if MT5:
            try:
                poss = MT5.positions_get(symbol=sym)
                live = set([int(x.ticket) for x in poss]) if poss else set()
                trades = [t for t in trades if t.get("ticket") in live]
            except: pass

        if CONFIG["running"]:
            # === 0. NO TRADE - WAIT FOR MOMENTUM, 0.2s DELAY AFTER LAST CLOSE SO NO STARTED PILE-UP ===
            if len(trades) == 0:
                if now_ms - last_close_ms < 200:
                    time.sleep(0.05); continue
                if v_mid == 0.0:
                    v_mid = round(mid, 3); v_time = now_ms
                    print(f"VIRTUAL MID {v_mid} - waiting for +0.10 / -0.10 momentum", flush=True)
                signals["CURRENT"] = {"signal": f"WAIT Mid {v_mid} - need +0.10 for {next_direction}", "strength": 70}
                if next_direction == "BUY" and ask >= v_mid + ENTRY_MOVE:
                    ticket, entry = open_market(sym, "BUY", LOT)
                    if ticket:
                        trades.append({"type": "BUY", "entry": entry, "symbol": sym, "lot": LOT, "ticket": ticket, "time": now_ms})
                        winner_peak_floating = 0.0
                    v_mid = 0.0
                elif next_direction == "SELL" and bid <= v_mid - ENTRY_MOVE:
                    ticket, entry = open_market(sym, "SELL", LOT)
                    if ticket:
                        trades.append({"type": "SELL", "entry": entry, "symbol": sym, "lot": LOT, "ticket": ticket, "time": now_ms})
                        winner_peak_floating = 0.0
                    v_mid = 0.0
                elif (now_ms - v_time) > 2000:
                    print(f"NO MOMENTUM 2s - flip to {'SELL' if next_direction == 'BUY' else 'BUY'} at new price {round(mid,3)}", flush=True)
                    next_direction = "SELL" if next_direction == "BUY" else "BUY"
                    v_mid = 0.0

            # === 1. 1 TRADE OPEN - FIXED CUT / TRAIL ===
            elif len(trades) == 1:
                t = trades[0]
                age = now_ms - t["time"]
                try:
                    pos = MT5.positions_get(ticket=int(t["ticket"]))
                    floating = pos[0].profit if pos else 0.0
                except: floating = 0.0
                if floating > winner_peak_floating: winner_peak_floating = floating
                # FIXED: move measured with same-side price, starts at 0.00, so spread does not trigger cut
                # BUY: Ask - Entry, SELL: Entry - Bid
                if t["type"] == "BUY":
                    move = ask - t["entry"]
                else:
                    move = t["entry"] - bid
                signals["CURRENT"] = {"signal": f"{t['type']} Lot {t['lot']} floating {round(floating,2)} peak {round(winner_peak_floating,2)} move {round(move,3)}", "strength": 90}
                # FIXED CUT: after 1000ms, if move <= -0.32, close - was 50ms / 0.00, cut every trade, Wins 0
                if age > CUT_TIME_MS and move <= -CUT_MOVE:
                    print(f">>> FIXED CUT {t['type']} move={round(move,3)} floating {round(floating,2)} after 1s - real loss", flush=True)
                    if close_trade(t):
                        trades = []
                        next_direction = "SELL" if t["type"] == "BUY" else "BUY"
                        winner_peak_floating = 0.0; v_mid = 0.0; last_close_ms = now_ms
                # TRAIL: close when floating gives back 0.50 from peak - variable profit, no fixed TP
                elif floating > 0.05 and (winner_peak_floating - floating) >= TRAIL_GIVEBACK:
                    print(f">>> TRAIL CLOSE {t['type']} floating {round(floating,2)} peak {round(winner_peak_floating,2)}", flush=True)
                    if close_trade(t):
                        trades = []
                        next_direction = "SELL" if t["type"] == "BUY" else "BUY"
                        winner_peak_floating = 0.0; v_mid = 0.0; last_close_ms = now_ms
        time.sleep(0.005)
    except Exception as e: print(f"Retry {e}", flush=True); time.sleep(0.1)
