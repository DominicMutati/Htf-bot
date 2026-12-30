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
GRID_DIST = 0.41
lot_cycle = [0.01, 0.02, 0.03, 0.04, 0.05]
lot_index = 0
# VIRTUAL ONLY - never in MT5 Orders, trades just appear
v_low = 0.0; v_high = 0.0; v_mid = 0.0; v_time = 0
pair_lot = 0.01
has_buy = False; has_sell = False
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
            print(f">>> JUST APPEARED {signal} Lot {lot} at {price} - virtual LOW/HIGH touched", flush=True)
            return ticket, price
    except Exception as e: print(f"market {e}", flush=True)
    return None, 0

@app.route('/')
def home():
    return f"""<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px;margin:0'>
<h1 style='color:#00ff88;margin:5px'>STRADDLE AI - JUST APPEAR</h1>
<div style='font-size:12px;color:#aaa'>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | NO PENDING - Virtual LOW/HIGH, MARKET on touch</div>
<div style='font-size:16px;margin:8px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b></div>
<div style='font-size:18px;margin:8px'>Balance: $<span id='b'>0</span> | Profit: $<span id='p'>0</span></div>
<div style='font-size:14px'>Wins: <span id='w'>0</span> Losses: <span id='l'>0</span></div>
<div style='font-size:14px;margin:5px'>Virtual: <b id='sig'>WAIT</b></div>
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
    global v_low, v_high, v_mid, has_buy, has_sell
    CONFIG["running"] = not CONFIG["running"]
    v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False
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
    global v_low, v_high, v_mid, has_buy, has_sell
    sym = request.args.get("sym", "GOLD")
    if sym in ALL_SYMBOLS:
        CONFIG["selected"] = sym
        CONFIG["active_symbol"] = find_broker_symbol(sym)
        v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False
        print(f"SWITCHED TO {sym} -> {CONFIG['active_symbol']}", flush=True)
    return jsonify(CONFIG)

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print(f"STRADDLE AI JUST APPEAR - {CONFIG['selected']} {CONFIG['active_symbol']}", flush=True)

while True:
    try:
        now_ms = time.time() * 1000
        sym = CONFIG["active_symbol"]
        bid, ask = get_tick(sym)
        if bid <= 0:
            time.sleep(0.01); continue
        mid = (bid + ask) / 2

        if MT5:
            try:
                poss = MT5.positions_get(symbol=sym)
                live = set([int(x.ticket) for x in poss]) if poss else set()
                trades = [t for t in trades if t.get("ticket") in live]
            except: pass

        if CONFIG["running"]:
            # === SET VIRTUAL PAIR IF NONE ===
            if v_low == 0.0 or v_high == 0.0:
                spread_now = ask - bid
                v_mid = round(mid, 3)
                v_low = round(mid - GRID_DIST/2, 3)
                v_high = round(mid + GRID_DIST/2, 3)
                pair_lot = next_lot()
                has_buy = False; has_sell = False
                v_time = now_ms
                print(f"VIRTUAL PAIR Mid {v_mid} Low {v_low} High {v_high} Lot {pair_lot} - NO PENDING", flush=True)
            signals["CURRENT"] = {"signal": f"VIRTUAL LOW {v_low} / HIGH {v_high} - just appear", "strength": 70}

            # === 1. PRICE TOUCHES VIRTUAL LOW -> MARKET BUY JUST APPEARS ===
            if not has_buy and bid <= v_low:
                ticket, entry = open_market(sym, "BUY", pair_lot)
                if ticket:
                    trades.append({"type": "BUY", "entry": entry, "symbol": sym, "lot": pair_lot, "ticket": ticket, "time": now_ms})
                    has_buy = True
            # === 2. PRICE TOUCHES VIRTUAL HIGH -> MARKET SELL JUST APPEARS ===
            if not has_sell and ask >= v_high:
                ticket, entry = open_market(sym, "SELL", pair_lot)
                if ticket:
                    trades.append({"type": "SELL", "entry": entry, "symbol": sym, "lot": pair_lot, "ticket": ticket, "time": now_ms})
                    has_sell = True

            # === 3. IF WE HAVE 2 TRADES - CLOSE BOTH TOGETHER WHEN PRICE BACK IN MIDDLE ===
            if len(trades) >= 2:
                net = 0.0
                for t in trades:
                    if t["type"] == "BUY":
                        net += (ask - t["entry"]) * t["lot"] * 100  # spread catered, starts 0.00
                    else:
                        net += (t["entry"] - bid) * t["lot"] * 100
                is_middle = abs(mid - v_mid) < 0.10
                is_breakout = (mid < v_low - 0.10 or mid > v_high + 0.10)
                age = now_ms - v_time
                if (is_middle and net > 0.10) or is_breakout or (age > 2000 and net > 0.10):
                    print(f">>> CLOSE PAIR net={round(net,2)} middle={is_middle} breakout={is_breakout}", flush=True)
                    for t in list(trades):
                        close_trade(t)
                    trades = []; v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False
                elif age > 5000 and net < -0.20:
                    print(f">>> CLOSE PAIR TIME 5s net={round(net,2)} - follow new middle", flush=True)
                    for t in list(trades):
                        close_trade(t)
                    trades = []; v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False

            # === 4. IF ONLY 1 TRADE AND OTHER SIDE NEVER TOUCHED IN 1s - TRICK CUT ===
            elif len(trades) == 1:
                t = trades[0]
                age = now_ms - t["time"]
                if t["type"] == "BUY":
                    move = ask - t["entry"]
                else:
                    move = t["entry"] - bid
                # After 1s, if single is not in profit, close it fast before phone shows red
                if age > 1000 and move <= 0.00:
                    print(f">>> SINGLE TRICK CUT 1s move={round(move,3)} - follow new middle", flush=True)
                    if close_trade(t):
                        trades = []
                    v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False
                elif move >= GRID_DIST:
                    print(f">>> SINGLE WIN +0.41", flush=True)
                    if close_trade(t):
                        trades = []
                    v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False
                # If virtual pair is stale >2s and price moved far, follow new middle
                elif (now_ms - v_time) > 2000 and abs(mid - v_mid) > 0.20 and age > 2000:
                    print(f">>> VIRTUAL STALE - follow new middle", flush=True)
                    if close_trade(t):
                        trades = []
                    v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False

            # === 5. IF NO TRADES AND VIRTUAL PAIR STALE >2s - FOLLOW NEW MIDDLE ===
            elif len(trades) == 0:
                if (now_ms - v_time) > 2000 and abs(mid - v_mid) > 0.20:
                    print(f">>> VIRTUAL STALE no trades - follow new middle {round(mid,3)}", flush=True)
                    v_low = 0.0; v_high = 0.0; v_mid = 0.0; has_buy = False; has_sell = False
        time.sleep(0.01)
    except Exception as e: print(f"Retry {e}", flush=True); time.sleep(0.1)
