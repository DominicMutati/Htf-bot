import time, threading, os
from flask import Flask, jsonify, request
app = Flask(__name__)

# THEE IT - FLIP BOT - VIRTUAL - ONLY 1 TRADE - START 0.20 TRAIL 0.20 = 2 PIPS - LOT 0.02 - NO KILL
ALL_SYMBOLS = {
    "GOLD": {"names": ["XAUUSD", "GOLD", "XAU"]},
    "BTC": {"names": ["BTCUSD", "BTC"]},
    "EURUSD": {"names": ["EURUSD"]},
    "GBPUSD": {"names": ["GBPUSD"]},
    "USDJPY": {"names": ["USDJPY"]},
}
CONFIG = {"broker": "NOT CONNECTED", "account_mode": "NO BROKER", "server": "Not Connected", "login": "Not Connected", "running": False, "selected": "GOLD", "active_symbol": "XAUUSD"}
balance = 0.0; wins = 0; losses = 0; total = 0.0; trades = []
daily_pnl = 0.0; daily_trades = 0

LOT = 0.02  # THEE IT - small lot, changeable from dashboard
GAP = 0.20  # THEE IT - WAITING: BUY STOP +0.20, SELL STOP -0.20
START_DIST = 0.20  # THEE IT - EXACT VIDEO: 3518.13 -> SELL STOP 3517.93 = 0.20 = 2 pips
TRAIL_DIST = 0.20  # THEE IT - trails 0.20 behind price, hugging
state = {"mode": "WAITING", "buy_stop": 0, "sell_stop": 0, "trade": None, "opp_stop": 0}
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
    global wins, losses, total, daily_pnl
    if not MT5 or t.get("ticket") is None: return False, 0
    try:
        tick = MT5.symbol_info_tick(t["symbol"])
        if tick is None: return False, 0
        otype = MT5.ORDER_TYPE_SELL if t["type"] == "BUY" else MT5.ORDER_TYPE_BUY
        cprice = tick.bid if t["type"] == "BUY" else tick.ask
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": t["symbol"], "volume": float(t["lot"]), "type": otype, "position": int(t["ticket"]), "price": cprice, "deviation": 30, "magic": 20261229, "comment": "THEE IT", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(t["symbol"])}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            try:
                deals = MT5.history_deals_get(position=int(t["ticket"]))
                profit = deals[-1].profit + deals[-1].swap + deals[-1].commission if deals else 0
            except: profit = 0
            if profit >= 0: wins += 1
            else: losses += 1
            total += profit; daily_pnl += profit
            print(f"THEE IT CLOSED BY OPPOSITE STOP {t['type']} Entry {t['entry']} Profit={round(profit,2)}", flush=True)
            return True, profit
        return False, 0
    except: return False, 0
def open_market(sym, signal, lot):
    try:
        bid2, ask2 = get_tick(sym)
        otype = MT5.ORDER_TYPE_BUY if signal == "BUY" else MT5.ORDER_TYPE_SELL
        price = ask2 if signal == "BUY" else bid2
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": sym, "volume": float(lot), "type": otype, "price": price, "sl": 0, "tp": 0, "deviation": 30, "magic": 20261229, "comment": "THEE IT", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            poss = MT5.positions_get(symbol=sym)
            ticket = poss[-1].ticket if poss else res.order
            print(f"THEE IT >>> {signal} Lot {lot} at {price} - Opposite stop now behind", flush=True)
            return ticket, price
    except Exception as e: print(f"THEE IT market {e}", flush=True)
    return None, 0

@app.route('/')
def home():
    return f"""<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px;margin:0'>
<h1 style='color:#00ff88;margin:5px'>THEE IT - ONLY 1 TRADE - 2 PIPS</h1>
<div style='font-size:12px;color:#aaa'>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | Start 0.20 Trail 0.20 | Virtual - Broker Sees Nothing | NO Kill</div>
<div style='font-size:16px;margin:8px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b> | Lot: <b id='lotShow' style='color:#FFD700'>{LOT}</b></div>
<div style='font-size:18px;margin:8px'>Balance: $<span id='b'>0</span> | Profit: $<span id='p'>0</span> | Daily: $<span id='d'>0</span></div>
<div style='font-size:14px'>Wins: <span id='w'>0</span> Losses: <span id='l'>0</span> Trades Today: <span id='dt'>0</span></div>
<div style='font-size:14px;margin:5px'>Signal: <b id='sig'>WAIT</b></div>
<div id='trades' style='font-size:13px;min-height:40px;margin:10px'></div>
<div style='display:flex;justify-content:center;align-items:center;margin:25px 0'>
<button id='runBtn' onclick="toggleRun()" style='width:180px;height:180px;border-radius:50%;border:none;font-size:28px;font-weight:bold;color:white;background:#00c853;box-shadow:0 0 30px #00c853;cursor:pointer'>RUN</button>
</div>
<div id='runState' style='font-size:20px;color:#ff3333'>STOPPED</div>
<div style='margin:15px 0 5px;font-size:14px;color:#aaa'>LOT SIZE - Tap to change, next trade uses new lot:</div>
<div style='margin:5px'><button onclick="setLot(0.02)" style='padding:12px 18px;background:#00c853;color:white;border:none;border-radius:8px;margin:2px;font-weight:bold'>0.02</button>
<button onclick="setLot(0.05)" style='padding:12px 18px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>0.05</button>
<button onclick="setLot(0.10)" style='padding:12px 18px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>0.10</button>
<button onclick="setLot(0.20)" style='padding:12px 18px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>0.20</button></div>
<div style='margin:5px'><input id='lotInput' type='number' step='0.01' min='0.01' placeholder='Custom lot e.g. 0.03' style='padding:10px;width:170px;border-radius:8px;border:1px solid #555;background:#111;color:white;text-align:center'><button onclick="setLotCustom()" style='padding:10px 14px;background:#FFD700;color:black;border:none;border-radius:8px;margin-left:5px;font-weight:bold'>SET</button></div>
<div style='margin:15px 0 5px;font-size:14px;color:#aaa'>SYMBOL - Tap to change:</div>
<div style='margin:5px'><button onclick="setSym('GOLD')" style='padding:12px;background:#FFD700;color:black;border:none;border-radius:8px;margin:2px;font-weight:bold'>GOLD</button>
<button onclick="setSym('BTC')" style='padding:12px;background:#f7931a;color:white;border:none;border-radius:8px;margin:2px'>BTC</button>
<button onclick="setSym('EURUSD')" style='padding:12px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>EURUSD</button>
<button onclick="setSym('GBPUSD')" style='padding:12px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>GBPUSD</button>
<button onclick="setSym('USDJPY')" style='padding:12px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>USDJPY</button></div>
<script>
async function toggleRun(){{ await fetch('/toggle'); }}
async function setSym(s){{let r=await fetch('/set_symbol?sym='+s);let d=await r.json();document.getElementById('sel').innerText=d.selected+' ('+d.active_symbol+')';}}
async function setLot(l){{let r=await fetch('/set_lot?lot='+l);let d=await r.json();document.getElementById('lotShow').innerText=d.lot;}}
async function setLotCustom(){{let v=document.getElementById('lotInput').value;if(!v) return;let r=await fetch('/set_lot?lot='+v);let d=await r.json();document.getElementById('lotShow').innerText=d.lot;}}
setInterval(async()=>{{let r=await fetch('/status');let d=await r.json();
document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('p').innerText=d.total;document.getElementById('d').innerText=d.daily_pnl;document.getElementById('dt').innerText=d.daily_trades;
document.getElementById('sel').innerText=d.config.selected+' ('+d.config.active_symbol+')';
document.getElementById('lotShow').innerText=d.lot;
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
    return jsonify({"balance": round(get_live_balance(), 2), "wins": wins, "losses": losses, "total": round(total, 2), "daily_pnl": round(daily_pnl, 2), "daily_trades": daily_trades, "running": CONFIG["running"], "config": CONFIG, "trades": out, "signals": signals, "lot": LOT})
@app.route('/start')
def start(): CONFIG["running"] = True; return "STARTED"
@app.route('/stop')
def stop(): CONFIG["running"] = False; return "STOPPED"
@app.route('/toggle')
def toggle():
    global trades, state
    CONFIG["running"] = not CONFIG["running"]
    state = {"mode": "WAITING", "buy_stop": 0, "sell_stop": 0, "trade": None, "opp_stop": 0}
    if not CONFIG["running"]:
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
    print(f"THEE IT TOGGLE running={CONFIG['running']}", flush=True)
    return "RUNNING" if CONFIG["running"] else "STOPPED"
@app.route('/set_symbol')
def set_symbol():
    global state
    sym = request.args.get("sym", "GOLD")
    if sym in ALL_SYMBOLS:
        CONFIG["selected"] = sym
        CONFIG["active_symbol"] = find_broker_symbol(sym)
        state = {"mode": "WAITING", "buy_stop": 0, "sell_stop": 0, "trade": None, "opp_stop": 0}
        print(f"THEE IT SWITCHED TO {sym} -> {CONFIG['active_symbol']}", flush=True)
    return jsonify({**CONFIG, "lot": LOT})
@app.route('/set_lot')
def set_lot():
    global LOT
    try:
        v = float(request.args.get("lot", LOT))
        if 0.01 <= v <= 5.0:
            LOT = round(v, 2)
            print(f"THEE IT LOT CHANGED TO {LOT} - next trade uses this", flush=True)
    except: pass
    return jsonify({"lot": LOT, **CONFIG})

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print(f"THEE IT FLIP ONLY 1 TRADE START 0.20 TRAIL 0.20 LOT {LOT} - {CONFIG['selected']} {CONFIG['active_symbol']}", flush=True)

while True:
    try:
        now_ms = time.time() * 1000
        sym = CONFIG["active_symbol"]
        bid, ask = get_tick(sym)
        if bid <= 0:
            time.sleep(0.002); continue
        mid = (bid + ask) / 2

        if MT5:
            try:
                poss = MT5.positions_get(symbol=sym)
                live = set([int(x.ticket) for x in poss]) if poss else set()
                trades = [t for t in trades if t.get("ticket") in live]
            except: pass

        if CONFIG["running"]:
            if state["mode"] == "WAITING":
                if state["buy_stop"] == 0:
                    state["buy_stop"] = round(mid + GAP, 2)
                    state["sell_stop"] = round(mid - GAP, 2)
                    print(f"THEE IT WAITING Only BUY STOP {state['buy_stop']} / SELL STOP {state['sell_stop']} Price {round(mid,2)} Lot {LOT} - Wait for one", flush=True)
                signals["CURRENT"] = {"signal": f"THEE IT WAITING Only BUY STOP {state['buy_stop']} / SELL STOP {state['sell_stop']} Price {round(mid,2)} Lot {LOT} - Wait for one", "strength": 50}
                if ask >= state["buy_stop"]:
                    print(f"THEE IT >>> VIRTUAL BUY STOP {state['buy_stop']} HIT - SELL STOP {state['sell_stop']} DELETED - NOT BOTH", flush=True)
                    tk, e = open_market(sym, "BUY", LOT)
                    if tk:
                        t = {"type": "BUY", "entry": e, "symbol": sym, "lot": LOT, "ticket": tk, "time": now_ms}
                        trades = [t]; daily_trades += 1
                        state["mode"] = "IN_BUY"; state["trade"] = t; state["opp_stop"] = round(e - START_DIST, 2)
                        print(f"THEE IT >>> IN BUY Lot {LOT} - SELL STOP behind at {state['opp_stop']} START 0.20 - will trail 0.20", flush=True)
                elif bid <= state["sell_stop"]:
                    print(f"THEE IT >>> VIRTUAL SELL STOP {state['sell_stop']} HIT - BUY STOP {state['buy_stop']} DELETED - NOT BOTH", flush=True)
                    tk, e = open_market(sym, "SELL", LOT)
                    if tk:
                        t = {"type": "SELL", "entry": e, "symbol": sym, "lot": LOT, "ticket": tk, "time": now_ms}
                        trades = [t]; daily_trades += 1
                        state["mode"] = "IN_SELL"; state["trade"] = t; state["opp_stop"] = round(e + START_DIST, 2)
                        print(f"THEE IT >>> IN SELL Lot {LOT} - BUY STOP behind at {state['opp_stop']} START 0.20 - will trail 0.20", flush=True)

            elif state["mode"] == "IN_BUY":
                t = state["trade"]
                new_opp = round(bid - TRAIL_DIST, 2)
                if new_opp > state["opp_stop"]:
                    state["opp_stop"] = new_opp
                    print(f"THEE IT >>> TRAIL SELL STOP up -> {new_opp} Price {round(bid,2)} - 0.20 behind - ONLY 1 TRADE Lot {LOT}", flush=True)
                signals["CURRENT"] = {"signal": f"THEE IT IN BUY Lot {LOT} Entry {t['entry']} Price {round(bid,2)} Opp SELL STOP {round(state['opp_stop'],2)} trail 0.20 - ONLY 1 TRADE", "strength": 90}
                if bid <= state["opp_stop"]:
                    print(f"THEE IT >>> OPPOSITE SELL STOP {state['opp_stop']} HIT - BUY SL - FLIP TO SELL", flush=True)
                    ok, _ = close_trade(t)
                    trades = []
                    tk2, e2 = open_market(sym, "SELL", LOT)
                    if tk2:
                        t2 = {"type": "SELL", "entry": e2, "symbol": sym, "lot": LOT, "ticket": tk2, "time": now_ms}
                        trades = [t2]; daily_trades += 1
                        state["mode"] = "IN_SELL"; state["trade"] = t2; state["opp_stop"] = round(e2 + START_DIST, 2)
                        print(f"THEE IT >>> FLIPPED TO SELL Lot {LOT} at {e2} - BUY STOP behind at {state['opp_stop']} - STILL ONLY 1 TRADE", flush=True)
                    else:
                        state["mode"] = "WAITING"; state["buy_stop"] = 0; state["sell_stop"] = 0

            elif state["mode"] == "IN_SELL":
                t = state["trade"]
                new_opp = round(ask + TRAIL_DIST, 2)
                if new_opp < state["opp_stop"]:
                    state["opp_stop"] = new_opp
                    print(f"THEE IT >>> TRAIL BUY STOP down -> {new_opp} Price {round(ask,2)} - 0.20 behind - ONLY 1 TRADE Lot {LOT}", flush=True)
                signals["CURRENT"] = {"signal": f"THEE IT IN SELL Lot {LOT} Entry {t['entry']} Price {round(ask,2)} Opp BUY STOP {round(state['opp_stop'],2)} trail 0.20 - ONLY 1 TRADE", "strength": 90}
                if ask >= state["opp_stop"]:
                    print(f"THEE IT >>> OPPOSITE BUY STOP {state['opp_stop']} HIT - SELL SL - FLIP TO BUY", flush=True)
                    ok, _ = close_trade(t)
                    trades = []
                    tk2, e2 = open_market(sym, "BUY", LOT)
                    if tk2:
                        t2 = {"type": "BUY", "entry": e2, "symbol": sym, "lot": LOT, "ticket": tk2, "time": now_ms}
                        trades = [t2]; daily_trades += 1
                        state["mode"] = "IN_BUY"; state["trade"] = t2; state["opp_stop"] = round(e2 - START_DIST, 2)
                        print(f"THEE IT >>> FLIPPED TO BUY Lot {LOT} at {e2} - SELL STOP behind at {state['opp_stop']} - STILL ONLY 1 TRADE", flush=True)
                    else:
                        state["mode"] = "WAITING"; state["buy_stop"] = 0; state["sell_stop"] = 0
        time.sleep(0.002)
    except Exception as e: print(f"THEE IT Retry {e}", flush=True); time.sleep(0.05)
