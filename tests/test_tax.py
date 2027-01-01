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
const row=(day,coin,q,paid,move="",kind="",value=null)=>[day+"T10:00:00",coin,q,paid,move,"","",kind,value];
const file=(type,...rows)=>({type,rows,cash:[]});
const lots=(...files)=>esLots(files,"2027-12-31T23:59:59",()=>0,v=>v);
const days=c=>Object.fromEntries(Array.from({length:40},(_,i)=>[dayOf(Date.parse("2026-04-25T00:00:00Z")+i*DAY),{l:c,h:c,c}]));
const market={BTC:days(80000),ETH:days(2000),LINK:days(10),HYPE:days(40),SOL:days(100)},fxDays={"2026-05-08":{USD:1,IDR:17000}};
const RH="Symbol,Type,Quantity,Price,Value,Fees,Date\n",NH="ID,Type,Date,Description,Amount received,Asset received,Amount sent,Asset sent,Fee,Asset of the fee,USD price of asset received\n";
const rev=(rows,old)=>importFile("revolut",csvRows(RH+rows),fxDays,market,old),nev=(rows,old)=>importFile("neverless",csvRows(NH+rows),fxDays,market,old);
const D='"May 8, 2026, 1:02:03 PM"',price=(c,d)=>market[c][d]?.c||0;
const all=(file,p=price)=>esLots([file],"2026-12-31T23:59:59",p,v=>v);
const NOW_=Date.parse("2027-01-04T12:00:00Z"),FX={"2026-05-01":{USD:1},"2026-05-08":{USD:1},"2027-01-04":{USD:1}};
const screen=(file,live,tax,candles=market)=>{const ui={pf:{[file.type]:file},px:{at:NOW_,fx:FX,candles,live},open:[]};if(tax)ui.tax={mode:"coin",coin:"",pct:100,qty:"",price:"",eur:"",way:"same",other:"",income:"",...tax};return taxPage(null,ui,NOW_);};
const TWO=()=>file("neverless",row("2026-05-01","BTC",1,10000),row("2026-05-01","ETH",1,4000));
const LIVE={BTC:[30000,1],ETH:[2000,1]};
"""


def node(checks: str) -> None:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    done = subprocess.run(["node", "-"], input=LOGIC + SETUP + checks, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]


def test_the_brackets_are_progressive():
    node(r"""
near(esTax(0),0);near(esTax(-5),0);near(esTax(6000),1140);near(esTax(20000),4080);near(esTax(100000),21880);near(esTax(400000),101880);""")


def test_a_loss_takes_at_most_a_quarter_of_the_income_and_waits_for_a_later_year():
    node(r"""
near(esSavings(-1000,2000).tax,esTax(1500));near(esSavings(-1000,2000).carry,500);near(esSavings(-100,2000).carry,0);
near(esCarry({2025:{gain:-1000,savings:0},2026:{gain:300,savings:0}},"2027"),700);""")


def test_the_oldest_coins_are_sold_first_over_both_apps():
    node(r"""
const x=lots(file("revolut",row("2026-05-01","BTC",1,200),row("2026-06-01","BTC",-1.5,null,"","sale",450)),file("neverless",row("2026-04-20","BTC",1,100)));
near(x.lots.BTC[0].q,.5);near(x.lots.BTC[0].cost,100);near(x.years["2026"].gain,250);assert(!x.years["2026"].unknown);""")


def test_a_move_between_the_apps_is_not_a_sale():
    node(r"""
const x=lots(file("revolut",row("2026-05-01","ETH",2,200),row("2027-01-02","ETH",-2,null,"out")),file("neverless",row("2027-01-02","ETH",1.9,3800,"in")));
assert.equal(x.years["2027"],undefined);near(x.lots.ETH[0].q,1.9);near(x.lots.ETH[0].cost,190);""")


def test_a_year_is_marked_when_a_purchase_or_a_value_is_missing():
    node(r"""
const x=lots(file("revolut",row("2026-05-01","SOL",1,100),row("2027-02-01","SOL",-2,null,"","sale",300)));
assert.equal(x.missing.SOL,true);assert.equal(x.years["2027"].unknown,true);
assert.equal(lots(file("revolut",row("2026-05-01","SOL",1,100),["2026-06-01T10:00:00","SOL",-1,null])).years["2026"].unknown,true);""")


def test_a_money_number_that_can_mean_two_things_is_refused():
    node(r"""
near(taxNumber("60000",true),60000);near(taxNumber("0,125",false),.125);near(taxNumber("12,5",true),12.5);
assert(Number.isNaN(taxNumber("60.000",true)));assert(Number.isNaN(taxNumber("abc",false)));assert.equal(taxNumber("",true),null);""")


def test_a_revolut_sale_and_staking_reward_are_kept_with_their_value_and_kind():
    node(r"""
const f=rev("LINK,Buy,2,€10.00,€20.00,€0.00,"+D+"\nLINK,Staking reward,1,,,,"+D+"\nLINK,Sell,1,€11.00,€11.00,€0.50,"+D);
const x=all(f);near(x.years["2026"].savings,10);near(x.years["2026"].gain,10.5-10);near(x.lots.LINK.reduce((a,l)=>a+l.cost,0),20);""")


def test_neverless_interest_other_rewards_cash_interest_and_trades():
    node(r"""
const T="2026-05-08T10:00:00Z";
const f=nev(["a,Deposit,"+T+",Daily interest,0.5,ETH,,,,,2000","b,Deposit,"+T+",Welcome reward,1,ETH,,,,,2000","c,Deposit,"+T+",Daily interest,7,EURC,,,,,1","d,Trade,"+T+",,3000,EURC,1,ETH,,,1"].join("\n")+"\n");
const y=all(f).years["2026"];near(y.savings,1007);near(y.other,2000);near(y.gain,1000);near(y.sales,1);""")


def test_adding_a_file_again_completes_the_saved_lines_and_changes_no_amount():
    node(r"""
const rows="LINK,Buy,2,€10.00,€20.00,€0.00,"+D+"\nLINK,Staking reward,1,,,,"+D,now_=rev(rows);
const was={...now_,cash:undefined,rows:now_.rows.map(x=>x.slice(0,x[3]===0?4:6))};assert(taxOld([was]));
const again=rev(rows,was);assert.equal(again.rows.length,2);assert(!taxOld([again]));assert.deepEqual(again.rows.map(x=>x.slice(0,4)),was.rows.map(x=>x.slice(0,4)));""")


def test_a_deposit_from_outside_is_marked_as_a_market_price():
    node(r"""
const x=all(nev("a,Deposit,2026-05-08T10:00:00Z,Crypto deposit,1,ETH,,,,,2000\n"));
const r=esTake(x.lots.ETH,.25);near(r.cost,500);near(r.est,500);
assert(screen(nev("a,Deposit,2026-05-08T10:00:00Z,Crypto deposit,1,ETH,,,,,2000\n"),{ETH:[3000,1]}).includes("Not reliable: part of the cost is estimated"));""")


def test_a_reward_without_a_price_is_never_valued_at_zero():
    node(r"""
const f=rev("LINK,Buy,2,€10.00,€20.00,€0.00,"+D+"\nLINK,Staking reward,1,,,,"+D);
assert.equal(all(f,()=>0).unpriced.LINK,true);
const h=screen(f,{LINK:[20,1]},null,{});assert(h.includes("No estimate")&&!h.includes("You keep"));""")


def test_a_reward_without_a_price_makes_the_year_of_its_later_sale_incomplete():
    node(r"""
const x=lots(file("neverless",row("2026-05-01","BTC",1,0,"","staking"),row("2027-02-01","BTC",-1,null,"","sale",30000)));
assert.equal(x.years["2027"].unknown,true);assert.equal(x.unpriced.BTC,true);""")


def test_no_tax_figure_when_this_year_or_an_earlier_year_is_not_complete():
    node(r"""
const blocked=h=>{assert(h.includes("No tax estimate")&&!h.includes("You keep")&&!h.includes("Tax change"),h);};
// A sale of an earlier year without its value.
blocked(screen(file("neverless",row("2026-05-01","BTC",2,20000),["2026-05-08T10:00:00","BTC",-1,null,"","","","sale",null]),{BTC:[30000,1]}));
// The same in this year.
const now_=file("neverless",row("2026-05-01","BTC",2,20000),["2027-01-04T10:00:00","BTC",-1,null,"","","","sale",null]);
blocked(screen(now_,{BTC:[30000,1]}));blocked(screen(now_,{BTC:[30000,1]},{mode:"euros",eur:"500"}));""")


def test_no_total_when_a_coin_that_is_held_has_no_price():
    node(r"""
const h=screen(TWO(),{BTC:[30000,1]});assert(h.includes("No price now for ETH")&&!h.includes("Your coins now")&&!h.includes("You keep"),h);""")


def test_two_equal_cash_rewards_stay_two_when_the_file_is_added_again():
    node(r"""
const pay="EURC,Staking reward,7,,,,"+D,rows="LINK,Buy,2,€10.00,€20.00,€0.00,"+D+"\n"+pay+"\n"+pay;
const one=rev(rows);assert.equal(one.cash.length,2);assert.equal(rev(rows,one).cash.length,2);""")


def test_a_loss_can_be_used_in_the_fourth_year_after_and_not_in_the_fifth():
    node(r"""
const y=(gain,savings=0)=>({gain,savings});
near(esCarry({2022:y(-1000)},"2026"),1000);near(esCarry({2021:y(-1000)},"2026"),0);
near(esCarry({2022:y(-1000),2026:y(300)},"2027"),0);near(esCarry({2023:y(-1000),2026:y(300)},"2027"),700);
// The oldest loss is used first, so the newer one is still there later.
near(esCarry({2022:y(-500),2025:y(-500),2026:y(500)},"2027"),500);
// An old loss also takes up to 25% of the interest of a year, and that part is used up.
near(esCarry({2025:y(-1000),2026:y(0,400)},"2027"),900);""")


def test_a_fee_paid_in_a_coin_is_a_disposal_at_the_price_of_the_day():
    node(r"""
const f=file("neverless",row("2026-05-01","BTC",1,10000),row("2026-06-01","BTC",-.1,null,"","fee"));
const at=p=>esLots([f],"2026-12-31T23:59:59",()=>p,v=>v).years["2026"];
near(at(30000).gain,2000);near(at(5000).gain,-500);near(at(30000).sales,0);assert.equal(at(0).unknown,true);""")


def test_a_loss_with_a_new_purchase_within_a_year_is_warned():
    node(r"""
const sell=[row("2025-05-01","BTC",1,40000),row("2026-03-01","BTC",-1,null,"","sale",30000)];
assert.equal(lots(file("neverless",...sell,row("2026-04-01","BTC",1,30000))).years["2026"].rebuy,true);
assert.equal(lots(file("neverless",...sell,row("2027-04-01","BTC",1,30000))).years["2026"].rebuy,undefined);
// On the screen, with days that have an exchange rate in this test.
const shown=file("neverless",row("2026-05-01","BTC",1,40000),row("2026-05-08","BTC",-1,null,"","sale",30000),row("2027-01-04","BTC",1,30000));
assert(screen(shown,{BTC:[30000,1]}).includes("can be too low"));""")


def test_the_page_opens_with_the_coins_and_price_of_now():
    node(r"""
const h=screen(file("neverless",row("2026-05-01","BTC",1,10000)),{BTC:[30000,1]});
["Your coins now","€30,000.00",'value="1"','value="30000.00"',"€20,000.00","+€4,080.00","€25,920.00"].forEach(v=>assert(h.includes(v),v));
assert(taxPage(null,{pf:{}},NOW_).includes("Add your Revolut"));""")


def test_a_share_of_all_coins_and_the_lowest_tax_order():
    node(r"""
const h=screen(TWO(),LIVE,{mode:"all",pct:50});assert(h.includes("0.5 BTC")&&h.includes("0.5 ETH"));
// 16,000 euros: the ETH with a loss goes first, then BTC for the rest.
const low=screen(TWO(),LIVE,{mode:"all",pct:50,way:"low"});assert(low.includes("1 ETH")&&low.includes("0.46666667 BTC"),low);
// A lot with a large gain that stands before a lot with a loss is taken together with it.
const o=esOrder({A:[{q:1,cost:0},{q:1,cost:200}],B:[{q:1,cost:50}]},{A:100,B:100});assert.deepEqual(o.map(x=>x.coin),["A","A","B"]);""")


def test_the_money_that_is_needed_after_tax():
    node(r"""
const h=screen(file("neverless",row("2026-05-01","BTC",1,10000)),{BTC:[30000,1]},{mode:"euros",eur:"13020"});
assert(h.includes("€13,020.00")&&h.includes("0.5 BTC"),h);
assert(screen(file("neverless",row("2026-05-01","BTC",1,10000)),{BTC:[30000,1]},{mode:"euros",eur:"99999"}).includes("less than you need"));""")


def test_the_summary_of_the_year_before():
    node(r"""
const f=file("neverless",row("2026-05-01","BTC",2,20000),row("2026-05-08","BTC",-1,null,"","sale",30000));
const card_=screen(f,{BTC:[30000,1]}).split("2026 summary, for your return")[1].split("</section>")[0];
assert(card_.includes("€20,000.00")&&card_.includes("€4,080.00")&&!card_.includes("Not complete"),card_);""")


def test_no_summary_tax_when_an_earlier_year_is_not_complete():
    node(r"""
const summary=h=>h.split("2026 summary, for your return")[1].split("</section>")[0];
const fine_=[row("2026-05-01","BTC",2,20000),row("2026-05-08","BTC",-1,null,"","sale",30000)];
const fx=Object.assign(FX,{"2025-03-03":{USD:1}});
// 2025 has a sale without its value; 2026 itself is complete.
const h=summary(screen(file("neverless",row("2025-03-03","ETH",1,1000),["2025-03-03T11:00:00","ETH",-1,null,"","","","sale",null],...fine_),{BTC:[30000,1]}));
assert(h.includes("No tax figure")&&!h.includes("Tax on these"),h);
assert(summary(screen(file("neverless",...fine_),{BTC:[30000,1]})).includes("Tax on these"));""")


def test_the_page_loads_the_script():
    assert '<script src="tax.js" defer></script>' in HTML
