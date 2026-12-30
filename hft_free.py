import time, threading, os
from flask import Flask, jsonify, request
app = Flask(__name__)

# ADAPTIVE NEVER IDLE - NO KILL SWITCH - 3 TRADES AT ONCE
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

LOT = 0.01
MAX_OPEN = 3  # CHANGED: 3 trades at once, was 5
COOLDOWN_BETWEEN_ENTRIES_MS = 200
last_entry_ms = 0
last_close_ms = 0
price_history = []
tick_streak = 0
last_mid = 0.0
current_regime = "WAIT"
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
    if not MT5 or t.get("ticket") is None: return False
    try:
        tick = MT5.symbol_info_tick(t["symbol"])
        if tick is None: return False
        otype = MT5.ORDER_TYPE_SELL if t["type"] == "BUY" else MT5.ORDER_TYPE_BUY
        cprice = tick.bid if t["type"] == "BUY" else tick.ask
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": t["symbol"], "volume": float(t["lot"]), "type": otype, "position": int(t["ticket"]), "price": cprice, "deviation": 30, "magic": 20261229, "comment": "ADAPTIVE 3", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(t["symbol"])}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            try:
                deals = MT5.history_deals_get(position=int(t["ticket"]))
                profit = deals[-1].profit + deals[-1].swap + deals[-1].commission if deals else 0
            except: profit = 0
            if profit >= 0: wins += 1
            else: losses += 1
            total += profit; daily_pnl += profit
            print(f"CLOSED {t['type']} Lot {t['lot']} Entry {t['entry']} Profit={round(profit,2)} Daily={round(daily_pnl,2)} Regime={current_regime}", flush=True)
            return True
        return False
    except: return False
def open_market(sym, signal, lot):
    try:
        bid2, ask2 = get_tick(sym)
        otype = MT5.ORDER_TYPE_BUY if signal == "BUY" else MT5.ORDER_TYPE_SELL
        price = ask2 if signal == "BUY" else bid2
        req = {"action": MT5.TRADE_ACTION_DEAL, "symbol": sym, "volume": float(lot), "type": otype, "price": price, "deviation": 30, "magic": 20261229, "comment": "ADAPTIVE 3", "type_time": MT5.ORDER_TIME_GTC, "type_filling": get_filling_mode(sym)}
        res = MT5.order_send(req)
        if res and res.retcode == MT5.TRADE_RETCODE_DONE:
            poss = MT5.positions_get(symbol=sym)
            ticket = poss[-1].ticket if poss else res.order
            print(f">>> ADAPTIVE {current_regime} {signal} Lot {lot} at {price} Open={len(trades)+1}/3", flush=True)
            return ticket, price
    except Exception as e: print(f"market {e}", flush=True)
    return None, 0

@app.route('/')
def home():
    return f"""<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head><body style='background:#0a0a12;color:white;text-align:center;font-family:Arial;padding:15px;margin:0'>
<h1 style='color:#00ff88;margin:5px'>ADAPTIVE - 3 TRADES - NO KILL</h1>
<div style='font-size:12px;color:#aaa'>Broker: {CONFIG['broker']} | {CONFIG['account_mode']} | 0.01 Lot x 3 Max | NO Kill Switch - YOU Stop It</div>
<div style='font-size:16px;margin:8px'>Trading: <b id='sel' style='color:#00ff88'>{CONFIG['selected']} ({CONFIG['active_symbol']})</b></div>
<div style='font-size:18px;margin:8px'>Balance: $<span id='b'>0</span> | Profit: $<span id='p'>0</span> | Daily: $<span id='d'>0</span></div>
<div style='font-size:14px'>Wins: <span id='w'>0</span> Losses: <span id='l'>0</span> Trades Today: <span id='dt'>0</span></div>
<div style='font-size:14px;margin:5px'>Regime: <b id='reg'>WAIT</b> | Signal: <b id='sig'>WAIT</b></div>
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
document.getElementById('b').innerText=d.balance;document.getElementById('w').innerText=d.wins;document.getElementById('l').innerText=d.losses;document.getElementById('p').innerText=d.total;document.getElementById('d').innerText=d.daily_pnl;document.getElementById('dt').innerText=d.daily_trades;
document.getElementById('sel').innerText=d.config.selected+' ('+d.config.active_symbol+')';
document.getElementById('sig').innerText=d.signals.CURRENT.signal;document.getElementById('reg').innerText=d.signals.CURRENT.regime||'WAIT';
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
    return jsonify({"balance": round(get_live_balance(), 2), "wins": wins, "losses": losses, "total": round(total, 2), "daily_pnl": round(daily_pnl, 2), "daily_trades": daily_trades, "running": CONFIG["running"], "config": CONFIG, "trades": out, "signals": signals})
@app.route('/start')
def start(): CONFIG["running"] = True; return "STARTED"
@app.route('/stop')
def stop(): CONFIG["running"] = False; return "STOPPED"
@app.route('/toggle')
def toggle():
    global trades, tick_streak, last_mid, price_history
    CONFIG["running"] = not CONFIG["running"]
    tick_streak = 0; last_mid = 0.0; price_history = []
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
    print(f"TOGGLE running={CONFIG['running']}", flush=True)
    return "RUNNING" if CONFIG["running"] else "STOPPED"
@app.route('/set_symbol')
def set_symbol():
    global tick_streak, last_mid, price_history
    sym = request.args.get("sym", "GOLD")
    if sym in ALL_SYMBOLS:
        CONFIG["selected"] = sym
        CONFIG["active_symbol"] = find_broker_symbol(sym)
        tick_streak = 0; last_mid = 0.0; price_history = []
        print(f"SWITCHED TO {sym} -> {CONFIG['active_symbol']}", flush=True)
    return jsonify(CONFIG)

PORT = int(os.environ.get("PORT", 10000))
threading.Thread(target=lambda: app.run(host="0.0.0.0", port=PORT), daemon=True).start()
print(f"ADAPTIVE 3 TRADES NO KILL - {CONFIG['selected']} {CONFIG['active_symbol']}", flush=True)

while True:
    try:
        now_ms = time.time() * 1000
        sym = CONFIG["active_symbol"]
        bid, ask = get_tick(sym)
        if bid <= 0:
            time.sleep(0.002); continue
        mid = (bid + ask) / 2
        spread = ask - bid

        price_history.append((now_ms, mid))
        price_history = [(t, p) for (t, p) in price_history if now_ms - t <= 300000]
        if price_history:
            r_high = max(p for _, p in price_history)
            r_low = min(p for _, p in price_history)
            r_size = r_high - r_low
        else:
            r_high = r_low = mid; r_size = 0.0

        if last_mid != 0.0:
            if mid > last_mid:
                tick_streak = tick_streak + 1 if tick_streak >= 0 else 1
            elif mid < last_mid:
                tick_streak = tick_streak - 1 if tick_streak <= 0 else -1
            else:
                tick_streak = 0
        last_mid = mid

        if r_size > 1.20:
            current_regime = "TRENDING"
            TP = 0.30; SL = 0.30
        elif r_size >= 0.40:
            current_regime = "RANGING"
            TP = 0.30; SL = 0.30
        else:
            current_regime = "QUIET"
            TP = 0.15; SL = 0.15

        if MT5:
            try:
                poss = MT5.positions_get(symbol=sym)
                live = set([int(x.ticket) for x in poss]) if poss else set()
                trades = [t for t in trades if t.get("ticket") in live]
            except: pass

        if CONFIG["running"]:
            if spread > 0.35:
                signals["CURRENT"] = {"signal": f"SPREAD {round(spread,3)} too high - wait", "regime": current_regime, "strength": 0}
                time.sleep(0.1); continue

            new_trades = []
            for t in trades:
                tp = t.get("tp", 0.30); sl = t.get("sl", 0.30)
                if t["type"] == "BUY":
                    move = ask - t["entry"]
                else:
                    move = t["entry"] - bid
                if move >= tp:
                    print(f">>> TP {t['type']} move {round(move,3)} regime {current_regime}", flush=True)
                    if close_trade(t):
                        last_close_ms = now_ms
                        continue
                    else:
                        new_trades.append(t)
                elif move <= -sl:
                    print(f">>> SL {t['type']} move {round(move,3)} regime {current_regime}", flush=True)
                    if close_trade(t):
                        last_close_ms = now_ms
                        continue
                    else:
                        new_trades.append(t)
                else:
                    new_trades.append(t)
            trades = new_trades

            if len(trades) < MAX_OPEN:
                if now_ms - last_entry_ms >= COOLDOWN_BETWEEN_ENTRIES_MS:
                    entry = None
                    if current_regime == "TRENDING":
                        if tick_streak >= 3: entry = "BUY"
                        elif tick_streak <= -3: entry = "SELL"
                        signals["CURRENT"] = {"signal": f"TRENDING Range {round(r_size,2)} Streak {tick_streak} Open {len(trades)}/3", "regime": current_regime, "strength": 70}
                    elif current_regime == "RANGING":
                        dist_high = r_high - mid
                        dist_low = mid - r_low
                        if dist_high <= 0.10: entry = "SELL"
                        elif dist_low <= 0.10: entry = "BUY"
                        signals["CURRENT"] = {"signal": f"RANGING {round(r_low,2)}-{round(r_high,2)} Mid {round(mid,2)} Open {len(trades)}/3", "regime": current_regime, "strength": 70}
                    else:
                        if tick_streak >= 2: entry = "BUY"
                        elif tick_streak <= -2: entry = "SELL"
                        signals["CURRENT"] = {"signal": f"QUIET Range {round(r_size,3)} Streak {tick_streak} Open {len(trades)}/3", "regime": current_regime, "strength": 70}
                    if entry:
                        ticket, entry_price = open_market(sym, entry, LOT)
                        if ticket:
                            trades.append({"type": entry, "entry": entry_price, "symbol": sym, "lot": LOT, "ticket": ticket, "time": now_ms, "tp": TP, "sl": SL})
                            daily_trades += 1
                            last_entry_ms = now_ms
                        tick_streak = 0
            else:
                signals["CURRENT"] = {"signal": f"MAX 3 OPEN - waiting for one to close TP/SL", "regime": current_regime, "strength": 50}
        time.sleep(0.002)
    except Exception as e: print(f"Retry {e}", flush=True); time.sleep(0.05)
