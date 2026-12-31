import time, threading, os, random
from flask import Flask, jsonify, request
app = Flask(__name__)

# THEE IT SCALPER BOT - ONE ACTIVATES OTHER DIES - BECOMES INVISIBLE SL - NO TRAILING ORDERS - WAIT FOR NEW BATCH - LOT 0.02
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

LOT = 0.02
GAP = 0.30  # WAITING pendings +-0.30
START_DIST = 0.30  # dead order price becomes invisible SL 0.30 behind
SL_START_PIPS = 0.80  # invisible SL trails after 8 pips
SL_TRAIL = 0.11  # 1.1 pips invisible trailing
CLOSE_MIN = 0.20  # random 2 pips
CLOSE_MAX = 0.80  # random 8 pips
state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": 0.30, "be_done": False}
signals = {"CURRENT": {"signal": "WAIT", "strength": 0}}
last_fail_ms = 0

def pick_random_close():
    return round(random.uniform(CLOSE_MIN, CLOSE_MAX), 2)

MT5 = None
try:
    import MetaTrader5 as MT5
    if MT5.initialize():
        info = MT5.account_info()
        if info:
            CONFIG["login"] = info.login; CONFIG["server"] = info.server; CONFIG["broker"] = info.server
            CONFIG["account_mode"] = "DEMO" if info.trade_mode == 0 else "REAL"; balance = float(info.balance)
            print(f"THEE IT SCALPER BOT MT5 CONNECTED {info.login} {info.server}", flush=True)
except Exception as e: print(f"THEE IT SCALPER BOT MT5 {e}", flush=True); MT5 = None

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
    except Exception as e: print(f"THEE IT SCALPER BOT find symbol {e}", flush=True)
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
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": t["symbol"], "volume": float(t["lot"]), "type": otype, "position": int(t["ticket"]), "price": cprice, "deviation": 30, "magic": 20261229, "comment": "THEE IT SCALPER BOT", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(t["symbol"])}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            try:
                deals = MT5.history_deals_get(position=int(t["ticket"]))
                profit = deals[-1].profit + deals[-1].swap + deals[-1].commission if deals else 0
            except: profit = 0
            if profit >= 0: wins += 1
            else: losses += 1
            total += profit; daily_pnl += profit
            print(f"THEE IT SCALPER BOT CLOSED {t['type']} Entry {t['entry']} Profit={round(profit,2)}", flush=True)
            return True, profit
        else:
            err = MT5.last_error() if MT5 else "no MT5"
            print(f"THEE IT SCALPER BOT CLOSE FAILED Retcode {res.retcode if res else 'NO RES'} Comment {res.comment if res else ''} LastError {err}", flush=True)
        return False, 0
    except Exception as e: print(f"THEE IT SCALPER BOT close err {e}", flush=True); return False, 0
def open_market(sym, signal, lot):
    try:
        bid2, ask2 = get_tick(sym)
        otype = MT5.ORDER_TYPE_BUY if signal == "BUY" else MT5.ORDER_TYPE_SELL
        price = ask2 if signal == "BUY" else bid2
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": sym, "volume": float(lot), "type": otype, "price": price, "deviation": 30, "magic": 20261229, "comment": "THEE IT SCALPER BOT", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            poss = MT5.positions_get(symbol=sym)
            ticket = poss[-1].ticket if poss else res.order
            print(f"THEE IT SCALPER BOT {signal} Lot {lot} at {price}", flush=True)
            return ticket, price
        else:
            err = MT5.last_error() if MT5 else "no MT5"
            print(f"THEE IT SCALPER BOT OPEN FAILED {signal} Retcode {res.retcode if res else 'NO RES'} Comment {res.comment if res else ''} LastError {err}", flush=True)
    except Exception as e: print(f"THEE IT SCALPER BOT market {e}", flush=True)
    return None, 0
def place_pending(sym, kind, price, lot):
    try:
        otype = MT5.ORDER_TYPE_BUY_STOP if kind == "BUY STOP" else MT5.ORDER_TYPE_SELL_STOP
        req = {"action": MT5.TRADE_ACTION_PENDING, "symbol": sym, "volume": float(lot), "type": otype, "price": float(price), "deviation": 30, "magic": 20261229, "comment": "THEE IT SCALPER BOT", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            print(f"THEE IT SCALPER BOT {kind} Lot {lot} at {round(price,2)} - VISIBLE ON MT5", flush=True)
            return res.order
        else:
            err = MT5.last_error() if MT5 else "no MT5"
            print(f"THEE IT SCALPER BOT PENDING FAILED {kind} at {round(price,2)} Retcode {res.retcode if res else 'NO RES'} Comment {res.comment if res else ''} LastError {err}", flush=True)
    except Exception as e: print(f"THEE IT SCALPER BOT pending {e}", flush=True)
    return None
def delete_pending(order_ticket):
    try:
        if order_ticket is None: return
        if MT5:
            res = MT5.order_send({"action": MT5.TRADE_ACTION_REMOVE, "order": int(order_ticket)})
            if res and res.retcode == MT5.TRADE_RETCODE_DONE:
                print(f"THEE IT SCALPER BOT DELETED PENDING {order_ticket}", flush=True)
    except: pass
def delete_all_pendings(sym):
    try:
        if MT5:
            for o in (MT5.orders_get(symbol=sym) or []):
                delete_pending(int(o.ticket))
    except: pass

@app.route('/')
def home():
    return f"""<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px;margin:0'>
<h1 style='color:#00ff88;margin:5px'>THEE IT SCALPER BOT</h1>
<div style='font-size:12px;color:#aaa'>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | One Activates Other Dies -> Invisible SL | No Trailing Orders | Wait New Batch | Close Random 2-8 Pips | BE Instant | Invisible SL Trail 1.1 Pips</div>
<div style='font-size:16px;margin:8px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b> | Lot: <b id='lotShow' style='color:#FFD700'>{LOT}</b></div>
<div style='font-size:18px;margin:8px'>Balance: $<span id='b'>0</span> | Profit: $<span id='p'>0</span> | Daily: $<span id='d'>0</span></div>
<div style='font-size:14px'>Wins: <span id='w'>0</span> Losses: <span id='l'>0</span> Trades Today: <span id='dt'>0</span></div>
<div style='font-size:14px;margin:5px'>Signal: <b id='sig'>WAIT</b></div>
<div id='trades' style='font-size:13px;min-height:40px;margin:10px'></div>
<div style='display:flex;justify-content:center;align-items:center;margin:25px 0'>
<button id='runBtn' onclick="toggleRun()" style='width:180px;height:180px;border-radius:50%;border:none;font-size:28px;font-weight:bold;color:white;background:#00c853;box-shadow:0 0 30px #00c853;cursor:pointer'>RUN</button>
</div>
<div id='runState' style='font-size:20px;color:#ff3333'>STOPPED</div>
<div style='margin:15px 0 5px;font-size:14px;color:#aaa'>LOT SIZE:</div>
<div style='margin:5px'><button onclick="setLot(0.02)" style='padding:12px 18px;background:#00c853;color:white;border:none;border-radius:8px;margin:2px;font-weight:bold'>0.02</button>
<button onclick="setLot(0.05)" style='padding:12px 18px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>0.05</button>
<button onclick="setLot(0.10)" style='padding:12px 18px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>0.10</button>
<button onclick="setLot(0.20)" style='padding:12px 18px;background:#333;color:white;border:none;border-radius:8px;margin:2px'>0.20</button></div>
<div style='margin:5px'><input id='lotInput' type='number' step='0.01' min='0.01' placeholder='Custom lot e.g. 0.03' style='padding:10px;width:170px;border-radius:8px;border:1px solid #555;background:#111;color:white;text-align:center'><button onclick="setLotCustom()" style='padding:10px 14px;background:#FFD700;color:black;border:none;border-radius:8px;margin-left:5px;font-weight:bold'>SET</button></div>
<div style='margin:15px 0 5px;font-size:14px;color:#aaa'>SYMBOL:</div>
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
    try:
        if MT5:
            for o in (MT5.orders_get() or []):
                out.append({"type": "BUY STOP" if o.type == 2 else "SELL STOP" if o.type == 3 else "PENDING", "entry": round(o.price_open, 2), "symbol": o.symbol, "lot": o.volume_initial, "ticket": int(o.ticket), "floating": 0})
    except: pass
    return jsonify({"balance": round(get_live_balance(), 2), "wins": wins, "losses": losses, "total": round(total, 2), "daily_pnl": round(daily_pnl, 2), "daily_trades": daily_trades, "running": CONFIG["running"], "config": CONFIG, "trades": out, "signals": signals, "lot": LOT})
@app.route('/start')
def start(): CONFIG["running"] = True; return "STARTED"
@app.route('/stop')
def stop(): CONFIG["running"] = False; return "STOPPED"
@app.route('/toggle')
def toggle():
    global trades, state, last_fail_ms
    CONFIG["running"] = not CONFIG["running"]
    state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
    last_fail_ms = 0
    if not CONFIG["running"]:
        try:
            if MT5:
                for p in (MT5.positions_get() or []):
                    try:
                        t = {"type": "BUY" if p.type == 0 else "SELL", "ticket": int(p.ticket), "symbol": p.symbol, "lot": float(p.volume)}
                        close_trade(t)
                    except: pass
                delete_all_pendings(CONFIG["active_symbol"])
                trades = []
        except: pass
    print(f"THEE IT SCALPER BOT TOGGLE running={CONFIG['running']}", flush=True)
    return "RUNNING" if CONFIG["running"] else "STOPPED"
@app.route('/set_symbol')
def set_symbol():
    global state
    sym = request.args.get("sym", "GOLD")
    if sym in ALL_SYMBOLS:
        try: delete_all_pendings(CONFIG["active_symbol"])
        except: pass
        CONFIG["selected"] = sym
        CONFIG["active_symbol"] = find_broker_symbol(sym)
        state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
        print(f"THEE IT SCALPER BOT SWITCHED TO {sym} -> {CONFIG['active_symbol']}", flush=True)
    return jsonify({**CONFIG, "lot": LOT})
@app.route('/set_lot')
def set_lot():
    global LOT
    try:
        v = float(request.args.get("lot", LOT))
        if 0.01 <= v <= 5.0:
            LOT = round(v, 2)
            print(f"THEE IT SCALPER BOT LOT CHANGED TO {LOT}", flush=True)
    except: pass
    return jsonify({"lot": LOT, **CONFIG})

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print(f"THEE IT SCALPER BOT ONE DIES INVISIBLE SL NO TRAILING ORDERS WAIT NEW BATCH LOT {LOT} - {CONFIG['selected']} {CONFIG['active_symbol']}", flush=True)

while True:
    try:
        now_ms = time.time() * 1000
        sym = CONFIG["active_symbol"]
        bid, ask = get_tick(sym)
        if bid <= 0:
            time.sleep(0.002); continue
        mid = (bid + ask) / 2
        spread = round(ask - bid, 2)

        pendings = []; poss = []
        if MT5:
            try:
                poss = MT5.positions_get(symbol=sym) or []
                pendings = MT5.orders_get(symbol=sym) or []
                live = set([int(x.ticket) for x in poss])
                trades = [t for t in trades if t.get("ticket") in live]
            except: pass

        if CONFIG["running"]:
            if now_ms - last_fail_ms < 2000 and state["mode"] == "WAITING":
                signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT WAIT 2s after fail - Lot {LOT}", "strength": 0}
                time.sleep(0.1); continue

            if state["mode"] == "WAITING":
                if len(pendings) == 0 and len(trades) == 0:
                    buy_price = round(mid + GAP, 2)
                    sell_price = round(mid - GAP, 2)
                    print(f"THEE IT SCALPER BOT NEW BATCH Placing BUY STOP {buy_price} / SELL STOP {sell_price} Price {round(mid,2)} Gap 0.30 Lot {LOT}", flush=True)
                    bp = place_pending(sym, "BUY STOP", buy_price, LOT)
                    if bp is None:
                        last_fail_ms = now_ms
                        time.sleep(0.1); continue
                    time.sleep(0.3)
                    sp = place_pending(sym, "SELL STOP", sell_price, LOT)
                    if sp is None:
                        delete_pending(bp)
                        last_fail_ms = now_ms
                        time.sleep(0.1); continue
                    state["buy_pending"] = bp; state["sell_pending"] = sp
                    state["buy_price"] = buy_price; state["sell_price"] = sell_price
                    signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT NEW BATCH WAITING BUY STOP {buy_price} / SELL STOP {sell_price} - VISIBLE ON MT5", "strength": 50}
                else:
                    if len(trades) == 0 and len(poss) >= 1:
                        p = poss[0]
                        ptype = "BUY" if p.type == 0 else "SELL"
                        entry = float(p.price_open)
                        state["close_target"] = pick_random_close()
                        # ONE ACTIVATES - OTHER DIES COMPLETELY - NO FLIP - NO TRAILING ORDER
                        delete_all_pendings(sym)
                        t = {"type": ptype, "entry": entry, "symbol": sym, "lot": float(p.volume), "ticket": int(p.ticket), "time": now_ms}
                        trades = [t]; daily_trades += 1
                        state["be_done"] = False
                        if ptype == "BUY":
                            state["mode"] = "IN_BUY"; state["trade"] = t
                            # Dead SELL STOP price becomes INVISIBLE SL
                            state["inv_sl"] = round(entry - START_DIST, 2)
                        else:
                            state["mode"] = "IN_SELL"; state["trade"] = t
                            state["inv_sl"] = round(entry + START_DIST, 2)
                        state["buy_pending"] = None; state["sell_pending"] = None
                        print(f"THEE IT SCALPER BOT {ptype} ACTIVATED at {entry} - OTHER ORDER DIED COMPLETELY - BECAME INVISIBLE SL at {state['inv_sl']} - NO TRAILING ORDERS - Close target random +{state['close_target']}", flush=True)
                    else:
                        signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT NEW BATCH WAITING BUY STOP {state.get('buy_price',0)} / SELL STOP {state.get('sell_price',0)} Price {round(mid,2)}", "strength": 50}

            elif state["mode"] == "IN_BUY":
                t = state["trade"]
                if len(poss) == 0:
                    print(f"THEE IT SCALPER BOT BUY closed externally, wait for NEW BATCH", flush=True)
                    trades = []
                    state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
                else:
                    profit_dist = bid - t["entry"]
                    # 1) INVISIBLE SL HIT - close by bot, broker never saw SL
                    if bid <= state["inv_sl"]:
                        print(f"THEE IT SCALPER BOT INVISIBLE SL HIT BUY at {round(bid,2)} Inv SL {state['inv_sl']} Entry {t['entry']} - Closing, wait NEW BATCH", flush=True)
                        ok, prof = close_trade(t)
                        if ok:
                            trades = []
                            state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
                            signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT INVISIBLE SL HIT - Closed - Wait NEW BATCH", "strength": 100}
                            time.sleep(0.1); continue
                    # 2) RANDOM CLOSE 2-8 PIPS
                    if profit_dist >= state.get("close_target", 0.30):
                        print(f"THEE IT SCALPER BOT CLOSE RANDOM BUY +{round(profit_dist,2)} target was {state.get('close_target',0.30)} at {round(bid,2)} Entry {t['entry']} - Wait NEW BATCH", flush=True)
                        ok, prof = close_trade(t)
                        if ok:
                            trades = []
                            state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
                            signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT CLOSED RANDOM PROFIT +{round(profit_dist,2)} Profit ${round(prof,2)} - Wait NEW BATCH", "strength": 100}
                            time.sleep(0.1); continue
                    # 3) BE INSTANT - invisible SL jumps to Entry+Spread, no giving back
                    if not state.get("be_done", False) and profit_dist > spread:
                        be_sl = round(t["entry"] + spread, 2)
                        if be_sl < bid and be_sl > state["inv_sl"]:
                            state["inv_sl"] = be_sl; state["be_done"] = True
                            print(f"THEE IT SCALPER BOT BREAK EVEN INSTANT INVISIBLE SL -> {be_sl} for BUY Entry {t['entry']} - Spread covered", flush=True)
                    # 4) TRAIL INVISIBLE SL 1.1 pips after 8 pips - still invisible, NO trailing order
                    if profit_dist >= SL_START_PIPS:
                        new_sl = round(bid - SL_TRAIL, 2)
                        if new_sl > state["inv_sl"]:
                            state["inv_sl"] = new_sl
                            print(f"THEE IT SCALPER BOT TRAIL INVISIBLE SL -> {new_sl} Price {round(bid,2)} - 1.1 pips behind, NO ORDER", flush=True)
                    signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT IN BUY Entry {t['entry']} Price {round(bid,2)} Profit {round(profit_dist,2)} / Target {state.get('close_target',0.30)} Inv SL {round(state['inv_sl'],2)} BE {'ON' if state.get('be_done') else 'OFF'} - NO ORDERS - Wait for close then NEW BATCH", "strength": 80}

            elif state["mode"] == "IN_SELL":
                t = state["trade"]
                if len(poss) == 0:
                    print(f"THEE IT SCALPER BOT SELL closed externally, wait for NEW BATCH", flush=True)
                    trades = []
                    state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
                else:
                    profit_dist = t["entry"] - ask
                    if ask >= state["inv_sl"]:
                        print(f"THEE IT SCALPER BOT INVISIBLE SL HIT SELL at {round(ask,2)} Inv SL {state['inv_sl']} Entry {t['entry']} - Closing, wait NEW BATCH", flush=True)
                        ok, prof = close_trade(t)
                        if ok:
                            trades = []
                            state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
                            signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT INVISIBLE SL HIT - Closed - Wait NEW BATCH", "strength": 100}
                            time.sleep(0.1); continue
                    if profit_dist >= state.get("close_target", 0.30):
                        print(f"THEE IT SCALPER BOT CLOSE RANDOM SELL +{round(profit_dist,2)} target was {state.get('close_target',0.30)} at {round(ask,2)} Entry {t['entry']} - Wait NEW BATCH", flush=True)
                        ok, prof = close_trade(t)
                        if ok:
                            trades = []
                            state = {"mode": "WAITING", "buy_pending": None, "sell_pending": None, "trade": None, "inv_sl": 0, "close_target": pick_random_close(), "be_done": False}
                            signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT CLOSED RANDOM PROFIT +{round(profit_dist,2)} Profit ${round(prof,2)} - Wait NEW BATCH", "strength": 100}
                            time.sleep(0.1); continue
                    if not state.get("be_done", False) and profit_dist > spread:
                        be_sl = round(t["entry"] - spread, 2)
                        if be_sl > ask and be_sl < state["inv_sl"]:
                            state["inv_sl"] = be_sl; state["be_done"] = True
                            print(f"THEE IT SCALPER BOT BREAK EVEN INSTANT INVISIBLE SL -> {be_sl} for SELL Entry {t['entry']} - Spread covered", flush=True)
                    if profit_dist >= SL_START_PIPS:
                        new_sl = round(ask + SL_TRAIL, 2)
                        if new_sl < state["inv_sl"]:
                            state["inv_sl"] = new_sl
                            print(f"THEE IT SCALPER BOT TRAIL INVISIBLE SL -> {new_sl} Price {round(ask,2)} - 1.1 pips behind, NO ORDER", flush=True)
                    signals["CURRENT"] = {"signal": f"THEE IT SCALPER BOT IN SELL Entry {t['entry']} Price {round(ask,2)} Profit {round(profit_dist,2)} / Target {state.get('close_target',0.30)} Inv SL {round(state['inv_sl'],2)} BE {'ON' if state.get('be_done') else 'OFF'} - NO ORDERS - Wait for close then NEW BATCH", "strength": 80}
        time.sleep(0.05)
    except Exception as e: print(f"THEE IT SCALPER BOT Retry {e}", flush=True); time.sleep(0.05)
