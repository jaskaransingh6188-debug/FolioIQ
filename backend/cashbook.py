"""Per-workspace cash confirmation and recorded sale ledger. No broker connection."""
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from fastapi import HTTPException
from pydantic import BaseModel, Field


def money(x):
    return float(Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def ensure(c):
    c.execute('CREATE TABLE IF NOT EXISTS cash_tracking (id INTEGER PRIMARY KEY CHECK(id=1), confirmed INTEGER NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS recorded_sales (id INTEGER PRIMARY KEY AUTOINCREMENT, holding_id INTEGER, symbol TEXT, quantity REAL, sale_price REAL, cost_basis REAL, proceeds REAL, realized_pnl REAL, recorded_at TEXT)')


def state(c,p):
    ensure(c)
    row=c.execute('SELECT confirmed FROM cash_tracking WHERE id=1').fetchone()
    cost=c.execute('SELECT COALESCE(SUM(quantity*average_price),0) FROM holdings').fetchone()[0]
    confirmed=bool(row and row[0] and p.get('dedicated_cash') is not None)
    return {'cash_confirmed':confirmed,'cash_suggestion':money(max(0,(p.get('investable_capital') or 0)-cost))}


def confirm(c,amount):
    ensure(c)
    if not c.execute('UPDATE profile SET dedicated_cash=? WHERE id=1',(money(amount),)).rowcount:
        raise HTTPException(400,'Complete your profile first.')
    c.execute('INSERT INTO cash_tracking VALUES(1,1) ON CONFLICT(id) DO UPDATE SET confirmed=1')


def change_cash(c,delta):
    ensure(c)
    row=c.execute('SELECT dedicated_cash FROM profile WHERE id=1').fetchone()
    flag=c.execute('SELECT confirmed FROM cash_tracking WHERE id=1').fetchone()
    if not row or row[0] is None or not flag or not flag[0]:
        raise HTTPException(400,'Confirm your available cash in My portfolio before recording a purchase or sale.')
    new=money(row[0]+delta)
    if new<0: raise HTTPException(400,'Not enough recorded cash. Update the cash balance or record an existing holding instead.')
    c.execute('UPDATE profile SET dedicated_cash=? WHERE id=1',(new,))
    return new


def realized(c):
    ensure(c)
    return money(c.execute('SELECT COALESCE(SUM(realized_pnl),0) FROM recorded_sales').fetchone()[0])


class CashIn(BaseModel):
    amount: float=Field(ge=0,le=1e10,allow_inf_nan=False)


class SaleIn(BaseModel):
    quantity: float=Field(gt=0,le=1e9,allow_inf_nan=False)
    sale_price: float=Field(gt=0,le=1e10,allow_inf_nan=False)


def sell(c,holding_id,data):
    ensure(c)
    h=c.execute('SELECT * FROM holdings WHERE id=?',(holding_id,)).fetchone()
    if not h: raise HTTPException(404,'Holding not found.')
    if data.quantity>h['quantity']: raise HTTPException(422,'You cannot sell more shares than you own.')
    proceeds=money(data.quantity*data.sale_price); basis=money(data.quantity*h['average_price']); pnl=money(proceeds-basis)
    cash=change_cash(c,proceeds)
    if data.quantity==h['quantity']: c.execute('DELETE FROM holdings WHERE id=?',(holding_id,))
    else: c.execute('UPDATE holdings SET quantity=? WHERE id=?',(h['quantity']-data.quantity,holding_id))
    c.execute('INSERT INTO recorded_sales(holding_id,symbol,quantity,sale_price,cost_basis,proceeds,realized_pnl,recorded_at) VALUES(?,?,?,?,?,?,?,?)',(holding_id,h['symbol'],data.quantity,data.sale_price,basis,proceeds,pnl,datetime.now(timezone.utc).isoformat()))
    return {'cash':cash,'realized_pnl':pnl,'proceeds':proceeds}
