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
const lots=(...files)=>esLots(files,"2027-12-31T23:59:59","2027");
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


def test_the_page_loads_the_script():
    assert '<script src="tax.js" defer></script>' in HTML
