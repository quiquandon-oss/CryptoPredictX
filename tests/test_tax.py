"""The Tax page: the Spanish savings brackets and the oldest-coins-first rule. All rows are invented."""
import shutil
import subprocess
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1] / "site"
HTML = (SITE / "index.html").read_text(encoding="utf-8")
LOGIC = (SITE / "tax.js").read_text(encoding="utf-8") + HTML.split("<script>")[1].split("</script>")[0].split("/* The browser part */")[0]

SETUP = r"""
const assert=require("assert/strict"),near=(a,b)=>assert(Math.abs(a-b)<1e-6,a+" is not "+b);
const row=(day,coin,q,paid,move="")=>[day+"T10:00:00",coin,q,paid,move,""];
const file=(type,...rows)=>({type,rows});
const lots=(...files)=>esLots(files,"2027-12-31T23:59:59","2027",()=>0);
const days=c=>Object.fromEntries(Array.from({length:40},(_,i)=>[dayOf(Date.parse("2026-04-25T00:00:00Z")+i*DAY),{l:c,h:c,c}]));
const market={BTC:days(80000),ETH:days(2000),LINK:days(10),HYPE:days(40),SOL:days(100)},fxDays={"2026-05-08":{USD:1,IDR:17000}};
const RH="Symbol,Type,Quantity,Price,Value,Fees,Date\n",NH="ID,Type,Date,Description,Amount received,Asset received,Amount sent,Asset sent,Fee,Asset of the fee,USD price of asset received\n";
const rev=rows=>importFile("revolut",csvRows(RH+rows),fxDays,market),nev=rows=>importFile("neverless",csvRows(NH+rows),fxDays,market);
const D='"May 8, 2026, 1:02:03 PM"',price=(c,d)=>market[c][d]?.c||0;
const all=(file,p=price)=>esLots([file],"2026-12-31T23:59:59","2026",p);
"""


def node(checks: str) -> None:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    done = subprocess.run(["node", "-"], input=LOGIC + SETUP + checks, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]


def test_the_brackets_are_progressive():
    node(r"""
near(esTax(0),0);near(esTax(-5),0);near(esTax(6000),1140);near(esTax(20000),4080);near(esTax(100000),21880);near(esTax(400000),101880);""")


def test_a_loss_takes_at_most_a_quarter_of_the_income():
    node(r"""
near(esSavings(-1000,2000).tax,esTax(1500));near(esSavings(-1000,2000).carry,500);near(esSavings(-100,2000).carry,0);""")


def test_the_oldest_coins_are_sold_first_over_both_apps():
    node(r"""
const x=lots(file("revolut",row("2026-05-01","BTC",1,200),row("2026-06-01","BTC",-1.5,null)),file("neverless",row("2026-04-20","BTC",1,100)));
near(x.lots.BTC.length,1);near(x.lots.BTC[0].q,.5);near(x.lots.BTC[0].cost,100);
near(esTake(x.lots.BTC,.25).cost,50);near(x.lots.BTC[0].q,.5);""")


def test_a_move_between_the_apps_is_not_a_sale():
    node(r"""
const x=lots(file("revolut",row("2026-05-01","ETH",2,200),row("2027-01-02","ETH",-2,null,"out")),file("neverless",row("2027-01-02","ETH",1.9,3800,"in")));
near(x.sales,0);near(x.lots.ETH.length,1);near(x.lots.ETH[0].q,1.9);near(x.lots.ETH[0].cost,190);""")


def test_sales_of_the_year_and_missing_purchases_are_named():
    node(r"""
const x=lots(file("revolut",row("2026-05-01","SOL",1,100),row("2027-02-01","SOL",-2,null)));
near(x.sales,1);assert.equal(x.missing.SOL,true);near(x.lots.SOL.length,0);""")


def test_a_money_number_that_can_mean_two_things_is_refused():
    node(r"""
near(taxNumber("60000",true),60000);near(taxNumber("0,125",false),.125);near(taxNumber("0.125",true),.125);near(taxNumber("12,5",true),12.5);
assert(Number.isNaN(taxNumber("60.000",true)));assert(Number.isNaN(taxNumber("1,908.30",true)));assert(Number.isNaN(taxNumber("abc",false)));assert.equal(taxNumber("",true),null);""")


def test_the_page_shows_the_tax_of_a_sale():
    node(r"""
const now=Date.parse("2027-01-04T12:00:00Z"),rates={"2026-05-01":{USD:1},"2027-01-04":{USD:1}};
const ui={pf:{neverless:file("neverless",["2026-05-01T10:00:00","BTC",1,10000,"","","a"])},px:{at:now,fx:rates,live:{BTC:[30000,1]}}};
const h=taxPage(null,ui,now);["€30,000.00","€10,000.00","€20,000.00","+€4,080.00","€25,920.00"].forEach(v=>assert(h.includes(v),v));
assert(taxPage(null,{pf:{}},now).includes("Add your Revolut"));""")


def test_a_revolut_reward_costs_its_value_of_the_day():
    node(r"""
const f=rev("LINK,Buy,2,€10.00,€20.00,€0.00,"+D+"\nLINK,Staking reward,1,,,,"+D);
const x=all(f);near(x.rewards,10);near(x.lots.LINK.reduce((a,l)=>a+l.cost,0),30);
// A part of the oldest lots: the whole purchase and half of the reward.
near(esTake(x.lots.LINK,2.5).cost,25);""")


def test_a_neverless_interest_deposit_is_a_reward():
    node(r"""
const x=all(nev("a,Deposit,2026-05-08T10:00:00Z,Daily interest,0.5,ETH,,,,,2000\n"));near(x.rewards,1000);near(x.lots.ETH[0].cost,1000);assert(!x.lots.ETH[0].est);""")


def test_a_deposit_from_outside_is_marked_as_a_market_price():
    node(r"""
const x=all(nev("a,Deposit,2026-05-08T10:00:00Z,Crypto deposit,1,ETH,,,,,2000\n"));near(x.rewards,0);
const r=esTake(x.lots.ETH,.25);near(r.cost,500);near(r.est,500);""")


def test_a_reward_without_a_price_is_never_valued_at_zero():
    node(r"""
const x=all(rev("LINK,Staking reward,1,,,,"+D),()=>0);assert.equal(x.unpriced.LINK,true);near(x.rewards,0);""")


def test_the_page_gives_no_number_when_a_reward_has_no_price():
    node(r"""
const now=Date.parse("2027-01-04T12:00:00Z"),fx={"2026-05-08":{USD:1},"2027-01-04":{USD:1}};
const f=rev("LINK,Buy,2,€10.00,€20.00,€0.00,"+D+"\nLINK,Staking reward,1,,,,"+D);
const ui={pf:{revolut:f},px:{at:now,fx,candles:{},live:{LINK:[20,1]}}};
const h=taxPage(null,ui,now);assert(h.includes("No estimate"));assert(!h.includes("Money left after that tax"));
ui.px.candles=market;const ok=taxPage(null,ui,now);assert(ok.includes("Money left after that tax")&&!ok.includes("Not reliable"));""")


def test_this_years_rewards_are_shown_and_not_added_to_the_tax_by_the_page():
    node(r"""
const now=Date.parse("2026-12-30T12:00:00Z"),fx={"2026-05-08":{USD:1},"2026-12-30":{USD:1}};
const f=rev("LINK,Buy,2,€10.00,€20.00,€0.00,"+D+"\nLINK,Staking reward,1000,,,,"+D);
const h=taxPage(null,{pf:{revolut:f},px:{at:now,fx,candles:market,live:{LINK:[20,1]}}},now);
assert(h.includes("Your rewards in 2026 are worth €10,000.00"));
// Sale of all 1002 coins for 20,040 euros, cost 10,020: the tax of the gain of 10,020 alone.
assert(h.includes("+€1,984.20"));""")


def test_the_page_says_when_coins_came_from_outside():
    node(r"""
const now=Date.parse("2027-01-04T12:00:00Z"),fx={"2026-05-08":{USD:1},"2027-01-04":{USD:1}};
const ui={pf:{neverless:nev("a,Deposit,2026-05-08T10:00:00Z,Crypto deposit,1,ETH,,,,,2000\n")},px:{at:now,fx,candles:market,live:{ETH:[3000,1]}}};
assert(taxPage(null,ui,now).includes("Not reliable: some of these coins came from outside"));""")


def test_the_page_loads_the_script():
    assert '<script src="tax.js" defer></script>' in HTML
