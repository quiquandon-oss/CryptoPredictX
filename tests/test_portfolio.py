"""The portfolio of the app page. All rows here are invented: a real statement never enters this public repository."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

HTML = (Path(__file__).resolve().parents[1] / "site/index.html").read_text(encoding="utf-8")
SCRIPT = HTML.split("<script>")[1].split("</script>")[0]
LOGIC = SCRIPT.split("/* The browser part */")[0]

SETUP = r"""
const assert=require("assert/strict"),near=(a,b)=>assert(Math.abs(a-b)<1e-9*Math.max(1,Math.abs(b)),a+" is not "+b);
const rates={"2026-05-08":{USD:1.2,IDR:20000},"2026-05-11":{USD:1.25,IDR:21000}};
const days=(l,h,c)=>Object.fromEntries(Array.from({length:40},(_,i)=>[dayOf(Date.parse("2026-04-25T00:00:00Z")+i*DAY),{l,h,c}]));
const market={BTC:days(79000,81000,80000),ETH:days(1990,2010,2000),LINK:days(9.9,10.1,10),HYPE:days(39,41,40),SOL:days(99,101,100)};
const RH="Symbol,Type,Quantity,Price,Value,Fees,Date\n",NH="ID,Type,Date,Description,Amount received,Asset received,Amount sent,Asset sent,Fee,Asset of the fee,USD price of asset received\n";
const rev=(rows,r=rates,old)=>importFile("revolut",csvRows(RH+rows),r,market,old),nev=(rows,old)=>importFile("neverless",csvRows(NH+rows),rates,market,old);
const D='"May 8, 2026, 1:02:03 PM"',fails=(f,re)=>assert.throws(f,e=>re.test(e.message)||(console.error(e.message),false));
"""


def node(checks: str) -> None:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    done = subprocess.run(["node", "-"], input=LOGIC + SETUP + checks, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]


def test_each_currency_uses_the_official_rate_of_its_day():
    node(r"""
// 10 dollars, 8.33 euros and 166,667 rupiah are the same money on this day.
near(holdings(rev("LINK,Buy - Revolut X,2,$10.00,$20.00,$0.00,"+D)).LINK.cost,20);
near(holdings(rev("LINK,Buy,2,€8.40,€16.80,€0.00,"+D)).LINK.cost,16.8*1.2);
const i=rev('LINK,Buy,0.01,"165,000.00 IDR","1,650.00 IDR",0.00 IDR,'+D);near(holdings(i).LINK.q,.01);near(holdings(i).LINK.cost,1650*1.2/20000);
// Saturday uses Friday, and Monday uses its own rate.
near(rateOf(rates,"2026-05-09","EUR"),1.2);near(rateOf(rates,"2026-05-11","EUR"),1.25);near(rateOf(rates,"2026-05-11","IDR"),1.25/21000);
fails(()=>rateOf(rates,"2026-05-30","EUR"),/no EUR exchange rate/);fails(()=>rateOf({"2026-05-08":{USD:1.2}},"2026-05-08","IDR"),/no IDR/);""")


def test_a_fee_is_taken_out_of_the_coins_and_not_added_to_the_cost():
    node(r"""
const e=holdings(rev("LINK,Buy,2,€8.40,€16.80,€0.84,"+D)).LINK;near(e.q,1.9);near(e.cost,16.8*1.2);
const d=holdings(rev("LINK,Buy,2,€8.40,€16.80,$1.008,"+D)).LINK;near(d.q,1.9);near(d.cost,16.8*1.2);
fails(()=>rev("LINK,Buy,2,€8.40,€16.80,€17.00,"+D),/fee is more/);""")


def test_a_small_rupiah_purchase_is_used_as_written():
    node(r"""
const h=holdings(rev('LINK,Buy,0.00003,"165,000.00 IDR",4.95 IDR,0.00 IDR,'+D)).LINK;near(h.q,.00003);near(h.cost,4.95*1.2/20000);""")


def test_a_wrong_currency_or_number_is_an_error_and_never_a_wrong_total():
    node(r"""
fails(()=>rev('LINK,Buy,0.01,"$165,000.00","$1,650.00",$0.00,'+D),/far from the market price/);
fails(()=>rev("LINK,Buy,2,10.00,20.00,0.00,"+D),/currency is missing/);
fails(()=>rev("LINK,Buy,2,€8.40,$16.80,€0.00,"+D),/currency is missing or not the same/);
fails(()=>rev('ETH,Buy,1,"€1.666,00","€1.666,00",€0.00,'+D),/cannot read/);
fails(()=>rev("LINK,Buy,2,£8.40,£16.80,£0.00,"+D),/cannot read/);
fails(()=>rev("LINK,Buy,3,€8.40,€16.80,€0.00,"+D),/quantity × price/);
fails(()=>rev("LINK,Swap,2,€8.40,€16.80,€0.00,"+D),/new type/);
fails(()=>rev('LINK,Buy,2,€8.40,€16.80,€0.00,"8 mai 2026, 13:02:03"'),/cannot read the date/);
fails(()=>rev("LINK,Buy,2,€8.40"),/not complete/);
fails(()=>fileType(csvRows("a,b\n1,2")),/not a Revolut/);
near(localTime("May 8, 2026, 12:02:03 AM",2)==="2026-05-08T00:02:03"?1:0,1);""")


def test_a_file_with_broken_letters_gives_the_same_result():
    node(r"""
const row='LINK,Buy,2,€8.40,€16.80,€0.00,"May 8, 2026, 1:02:03\u202fPM"',broken=Buffer.from(row,"utf8").toString("latin1");
assert.notEqual(row,broken);assert.deepEqual(rev(broken).rows,rev(row).rows);""")


def test_moves_rewards_sales_and_money_are_not_purchases():
    node(r"""
const f=rev(['ETH,Buy,1,"$2,000.00","$2,000.00",$0.00,'+D,'ETH,Stake,1,"$2,000.00","$2,000.00",$0.00,'+D,'ETH,Staking reward,0.5,,,,'+D,'EUR,Buy,50,,,€0.00,'+D,'MON,Learn reward,7,,,,'+D,'ETH,Sell,0.75,"$2,000.00","$1,500.00",$0.00,"May 9, 2026, 1:02:03 PM"'].join("\n"));
near(holdings(f).ETH.q,.75);near(holdings(f).ETH.cost,1000);assert.deepEqual(f.other,{MON:7});
fails(()=>rev('ETH,Sell,1,"$2,000.00","$2,000.00",$0.00,'+D),/sells more ETH/);""")


def test_neverless_counts_swaps_fees_and_withdrawals():
    node(r"""
const T="2026-05-08T10:00:0",f=nev(["a,Deposit,"+T+"0Z,,1000,EUR,,,,,1.2","b,Trade,"+T+"1Z,,10,SOL,1000,EURC,,,100","c,Trade,"+T+"2Z,,20,LINK,2,SOL,,,10","d,Withdrawal,"+T+"3Z,,,,3,SOL,1,SOL,","e,Deposit,"+T+"4Z,Prime interest,0.5,SOL,,,,,100"].join("\n")),h=holdings(f);
near(h.SOL.q,4.5);near(h.SOL.cost,400);near(h.LINK.q,20);near(h.LINK.cost,200);assert.deepEqual(f.other,{});
fails(()=>nev("a,Deposit,"+T+"0Z,,1,SOL,,,,,100\na,Deposit,"+T+"0Z,,1,SOL,,,,,100"),/two times/);
fails(()=>nev("a,Deposit,"+T+"0Z,,1,SOL,,,,,1"),/far from the market/);""")


def test_a_new_file_replaces_the_old_one_and_cannot_lose_days():
    node(r"""
const a='LINK,Buy,2,€8.40,€16.80,€0.00,'+D,b='\nLINK,Buy,1,€8.40,€8.40,€0.00,"May 9, 2026, 1:02:03 PM"',one=rev(a),two=rev(a+b,rates,one);
near(holdings(two).LINK.q,3);fails(()=>rev(a,rates,two),/Export all dates/);""")


def test_the_graph_and_the_card_use_the_same_totals():
    node(r"""
const now=Date.parse("2026-05-12T15:40:00Z"),f=rev('LINK,Buy,2,€8.40,€16.80,€0.00,'+D+'\nHYPE,Buy,1,$40.00,$40.00,$0.00,"May 11, 2026, 1:02:03 PM"');
const candles=Object.fromEntries(HELD.map(c=>[c,days(market[c]["2026-05-08"].l,market[c]["2026-05-08"].h,market[c]["2026-05-08"].c)])),live={LINK:[12,10],HYPE:[50,40]},E=evolution([f],candles,live,now),at=d=>E.find(x=>dayOf(x[0])===d).slice(1);
assert.deepEqual(at("2026-05-07"),[0,0]);near(at("2026-05-08")[0],20);near(at("2026-05-11")[0],60);near(at("2026-05-12")[0],74);near(at("2026-05-12")[1],20.16+40);
const F={call:"UP",probs:[.6,.2,.2],move_pct:10,prices:[90,95,98,99,110,112,115,118,120]},d={page:{more:{LINK:{forecasts:{latest:{origin_utc:"2026-05-12T15:00:00Z",price:100,models:{chronos:{"24h":F}}}}}}}};
const ui={h:"24h",range:"all",open:[],pf:{revolut:f},px:{at:now,live,candles}},h=portfolio(d,ui,now);
for(const x of["$74","+$14 in 24h","+$2</b>","$72 to $79","You paid <b>$60","+$14 (+23.0%)","not proven yet"])assert(h.includes(x),x);
assert(!/NaN|undefined/.test(h));
// Old prices or an old forecast are never shown as current.
assert(portfolio(d,ui,now+3*HOUR).includes("cannot get the prices"));assert(portfolio(d,{...ui,px:{...ui.px,at:now+3*HOUR}},now+3*HOUR).includes("No forecast now"));
assert(portfolio(d,{...ui,pf:{}},now).includes("+ Add"));""")


def test_the_portfolio_never_leaves_the_browser():
    browser = SCRIPT.split("/* The browser part */")[1]
    calls = re.findall(r"getJson\((.*?)\)", browser)
    assert len(calls) == 5 and not any("pf" in c or "file" in c or "rows" in c for c in calls)
    assert not re.search(r"sendBeacon|XMLHttpRequest|WebSocket|new Image|innerHTML\s*=\s*f\b", SCRIPT)
    assert browser.count("localStorage.setItem") == 1
    assert json.dumps("cpx_portfolio_v3") in browser


def test_a_later_or_future_purchase_is_not_counted_before_its_time():
    node(r"""
const now=Date.parse("2026-05-12T15:40:00Z"),R=(q,d)=>`LINK,Buy,${q},$10.00,$${q}0.00,$0.00,"${d}"`,rows=[R(1,"May 11, 2026, 1:00:00 PM"),R(2,"May 12, 2026, 3:39:00 PM"),R(4,"May 12, 2026, 3:41:00 PM")].join("\n");
const f=importFile("revolut",csvRows(RH+rows),rates,market,undefined,now),live={LINK:[10,10]},C={LINK:days(9.9,10.1,10),BTC:{},ETH:{},HYPE:{},SOL:{}},ui={h:"24h",range:"all",open:[],pf:{revolut:f},px:{at:now,live,candles:C}};
near(evolution([f],C,live,now).at(-1)[1],30);assert(portfolio({page:{}},ui,now).includes("$30"));assert(settings({},"",ui,now).includes("<b>3</b>"));
near(evolution([f],C,live,now+2*60000).at(-1)[1],70);
fails(()=>importFile("revolut",csvRows(RH+R(1,"May 14, 2026, 1:00:00 PM")),rates,market,undefined,now),/in the future/);""")


def test_coins_moved_between_the_two_apps_keep_their_cost():
    node(r"""
const now=Date.parse("2026-05-20T00:00:00Z"),sum=fs=>counter(fs).until(second(now)).reduce((a,P)=>{const h=P.SOL||{q:0,cost:0,est:0};return[a[0]+h.q,a[1]+h.cost,a[2]+h.est];},[0,0,0]);
market.SOL["2026-05-08"]={l:49,h:51,c:50};market.SOL["2026-05-09"]={l:49,h:101,c:100};
const buy='SOL,Buy,4,$50.00,$200.00,$0.00,"May 8, 2026, 1:02:03 PM"\n',send=(q,d="May 10, 2026, 1:00:00 PM")=>`SOL,Send,${q},$100.00,$${q}00.00,$0.00,"${d}"`,dep=(q,t="2026-05-10T14:00:00Z",id="a")=>`${id},Deposit,${t},,${q},SOL,,,,,100`;
// Half of the coins move, and a network fee takes a small part. The cost stays 200 dollars.
let a=sum([rev(buy+send(2)),nev(dep(1.99))]);near(a[0],3.99);near(a[1],200);near(a[2],0);
// In both directions, and when the clock of one app is some hours behind.
const back=sum([rev('SOL,Receive,2,$100.00,$200.00,$0.00,"May 10, 2026, 1:00:00 PM"'),nev("a,Trade,2026-05-08T10:00:00Z,,2,SOL,100,EURC,,,50\nb,Withdrawal,2026-05-10T12:00:00Z,,,,2,SOL,,,")]);near(back[0],2);near(back[1],100);near(back[2],0);
a=sum([rev(buy+send(2,"May 10, 2026, 5:00:00 PM")),nev(dep(2))]);near(a[0],4);near(a[1],200);
// One exit is used one time only. The other coins came from an unknown place: their price of that day, and it is shown.
a=sum([rev(buy+send(2)),nev(dep(2)+"\n"+dep(2,"2026-05-10T15:00:00Z","b"))]);near(a[0],6);near(a[1],400);near(a[2],200);
// Too late, too many or another coin is not the same move.
for(const f of[nev(dep(2,"2026-05-14T14:00:00Z")),nev(dep(2.5)),nev(dep(1))])assert(sum([rev(buy+send(2)),f])[2]>0);
const n=nev(dep(2)+"\nc,Trade,2026-05-11T10:00:00Z,,50,USDC,0.5,SOL,,,1"),C=Object.fromEntries(HELD.map(c=>[c,market[c]])),h=portfolio({page:{}},{h:"24h",range:"all",open:[],pf:{neverless:n},px:{at:now,live:{SOL:[100,100]},candles:C}},now);
near(sum([n])[2],150);assert(h.includes("$150 of “You paid” is not exact"));""")


def test_a_revolut_time_is_the_time_of_the_phone():
    node(r"""
process.env.TZ="Europe/Madrid";const f=rev('LINK,Buy,1,$10.00,$10.00,$0.00,"May 9, 2026, 1:30:00 AM"');assert.equal(f.rows[0][0],"2026-05-08T23:30:00");assert.equal(f.from,"2026-05-09");""")


def test_the_file_field_is_not_thrown_away_when_the_page_is_drawn_again():
    page, body = LOGIC, HTML.split("<script>")[0]
    assert body.count('type="file"') == 1 and 'type="file"' not in SCRIPT and "accept=" not in body
    assert body.index('type="file"') > body.index("</main>") > body.index('id="app"')
    assert 'data-pick="1"' in page
