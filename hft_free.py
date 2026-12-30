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
CUT_LOSS = 0.10  # loser cut at -0.10, before it appears
TRAIL_PULLBACK = 0.10  # winner closes when price pulls back 0.10 from peak, NO fixed TP
lot_cycle = [0.01, 0.02, 0.03, 0.04, 0.05]
lot_index = 0
# Hedge state
hedge_lot = 0.01
hedge_mid = 0.0
hedge_time = 0
# Winner trailing peak
winner_peak = 0.0
winner_type = ""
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
            print(f">>> JUST APPEARED {signal} Lot {lot} at {price}", flush=True)
            return ticket, price
    except Exception as e: print(f"market {e}", flush=True)
    return None, 0

@app.route('/')
def home():
    return f"""<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px;margin:0'>
<h1 style='color:#00ff88;margin:5px'>STRADDLE AI - CUT LOSER 0.1s</h1>
<div style='font-size:12px;color:#aaa'>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | Hedge, Cut -0.10 in 0.1s, Trail Winner No Fixed TP</div>
<div style='font-size:16px;margin:8px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b></div>
<div style='font-size:18px;margin:8px'>Balance: $<span id='b'>0</span> | Profit: $<span id='p'>0</span></div>
<div style='font-size:14px'>Wins: <span id='w'>0</span> Losses: <span id='l'>0</span></div>
<div style='font-size:14px;margin:5px'>Hedge: <b id='sig'>WAIT</b></div>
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
    global hedge_mid, winner_peak, winner_type
    CONFIG["running"] = not CONFIG["running"]
    hedge_mid = 0.0; winner_peak = 0.0; winner_type = ""
    if not CONFIG["running"]:
        try:
            if MT5:
                for o in (MT5.orders_get() or []):
                    MT5.order_send({"action": MT5.TRADE_ACTION_REMOVE, "order": int(o.ticket)})
        except: pass
    print(f"TOGGLE running={CONFIG['running']}", flush=True)
    return "RUNNING" if CONFIG["running"] else "STOPPED"
@app.route('/set_symbol')
def set_symbol():
    global hedge_mid, winner_peak, winner_type
    sym = request.args.get("sym", "GOLD")
    if sym in ALL_SYMBOLS:
        CONFIG["selected"] = sym
        CONFIG["active_symbol"] = find_broker_symbol(sym)
        hedge_mid = 0.0; winner_peak = 0.0; winner_type = ""
        print(f"SWITCHED TO {sym} -> {CONFIG['active_symbol']}", flush=True)
    return jsonify(CONFIG)

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print(f"STRADDLE AI CUT LOSER 0.1s - {CONFIG['selected']} {CONFIG['active_symbol']}", flush=True)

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
            # === 0. NO TRADES - OPEN HEDGE BUY + SELL AT SAME PRICE ===
            # NO PENDING, NO LIMIT, NO STOP - MARKET only, trades just appear
            if len(trades) == 0:
                hedge_lot = next_lot()
                hedge_mid = round(mid, 3)
                hedge_time = now_ms
                winner_peak = 0.0; winner_type = ""
                signals["CURRENT"] = {"signal": f"HEDGE at {hedge_mid} Lot {hedge_lot} - cut loser 0.1s", "strength": 70}
                # Open BUY first, then SELL, same second
                t1, e1 = open_market(sym, "BUY", hedge_lot)
                if t1:
                    trades.append({"type": "BUY", "entry": e1, "symbol": sym, "lot": hedge_lot, "ticket": t1, "time": now_ms})
                t2, e2 = open_market(sym, "SELL", hedge_lot)
                if t2:
                    trades.append({"type": "SELL", "entry": e2, "symbol": sym, "lot": hedge_lot, "ticket": t2, "time": now_ms})
                print(f">>> HEDGE OPENED Mid {hedge_mid} Lot {hedge_lot} BUY {e1} SELL {e2}", flush=True)

            # === 1. 2 TRADES OPEN - CUT LOSER IN 0.1s, BEFORE IT APPEARS RED ===
            # Spread catered: BUY tracked with Ask, SELL tracked with Bid, both start at 0.00
            elif len(trades) == 2:
                age = now_ms - hedge_time
                # Only cut after 100ms, so both trades have had a chance to show a tick
                if age > 100:
                    buy_t = [x for x in trades if x["type"] == "BUY"][0]
                    sell_t = [x for x in trades if x["type"] == "SELL"][0]
                    buy_move = ask - buy_t["entry"]
                    sell_move = sell_t["entry"] - bid
                    # Price went UP - SELL is loser at -0.10, cut it, keep BUY
                    if sell_move <= -CUT_LOSS:
                        print(f">>> CUT LOSER SELL in 0.1s move={round(sell_move,3)} BUY winner {round(buy_move,3)} - loser never appears", flush=True)
                        if close_trade(sell_t):
                            trades = [x for x in trades if x.get("ticket") != sell_t.get("ticket")]
                            # Winner trailing starts now - peak = current price
                            winner_type = "BUY"
                            winner_peak = ask
                    # Price went DOWN - BUY is loser at -0.10, cut it, keep SELL
                    elif buy_move <= -CUT_LOSS:
                        print(f">>> CUT LOSER BUY in 0.1s move={round(buy_move,3)} SELL winner {round(sell_move,3)} - loser never appears", flush=True)
                        if close_trade(buy_t):
                            trades = [x for x in trades if x.get("ticket") != buy_t.get("ticket")]
                            winner_type = "SELL"
                            winner_peak = bid
                    # Safety: if hedge lived 3 sec and still no loser (price sideways), close both at net, follow new price
                    elif age > 3000:
                        print(f">>> HEDGE SIDEWAYS 3s - close both, follow new price", flush=True)
                        for t in list(trades):
                            close_trade(t)
                        trades = []
                        hedge_mid = 0.0; winner_peak = 0.0; winner_type = ""

            # === 2. 1 TRADE LEFT - WINNER, TRAIL IT, NO FIXED TP ===
            # Winner profit is variable: 0.14, 0.82, 2.70 - depends on how far price runs before pullback
            elif len(trades) == 1:
                t = trades[0]
                if t["type"] == "BUY":
                    move = ask - t["entry"]
                    # Update peak - highest Ask since winner started
                    if winner_peak == 0.0: winner_peak = ask
                    if ask > winner_peak: winner_peak = ask
                    pullback = winner_peak - ask
                    # Close winner only when price pulls back 0.10 from peak - NOT at fixed +0.41
                    if move > 0.05 and pullback >= TRAIL_PULLBACK:
                        print(f">>> TRAIL CLOSE BUY move={round(move,3)} peak={round(winner_peak,3)} pullback={round(pullback,3)} - variable profit", flush=True)
                        if close_trade(t):
                            trades = []
                        hedge_mid = 0.0; winner_peak = 0.0; winner_type = ""
                    # Safety: if winner turned back to 0.00 after being +0.20, close it, don't let it go red
                    elif move <= -0.05:
                        print(f">>> WINNER TURNED RED - cut at {round(move,3)}", flush=True)
                        if close_trade(t):
                            trades = []
                        hedge_mid = 0.0; winner_peak = 0.0; winner_type = ""
                else:  # SELL winner
                    move = t["entry"] - bid
                    if winner_peak == 0.0: winner_peak = bid
                    if bid < winner_peak: winner_peak = bid
                    pullback = bid - winner_peak  # bid went up = pullback for SELL
                    if move > 0.05 and pullback >= TRAIL_PULLBACK:
                        print(f">>> TRAIL CLOSE SELL move={round(move,3)} peak={round(winner_peak,3)} pullback={round(pullback,3)} - variable profit", flush=True)
                        if close_trade(t):
                            trades = []
                        hedge_mid = 0.0; winner_peak = 0.0; winner_type = ""
                    elif move <= -0.05:
                        print(f">>> WINNER TURNED RED - cut at {round(move,3)}", flush=True)
                        if close_trade(t):
                            trades = []
                        hedge_mid = 0.0; winner_peak = 0.0; winner_type = ""
                signals["CURRENT"] = {"signal": f"WINNER {t['type']} trailing peak {round(winner_peak,3)}", "strength": 90}
        time.sleep(0.005)
    except Exception as e: print(f"Retry {e}", flush=True); time.sleep(0.1)
