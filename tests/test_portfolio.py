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
fails(()=>rev('ETH,Sell,1,"$2,000.00","$2,000.00",$0.00,'+D),/sell more ETH/);""")


def test_neverless_counts_swaps_fees_and_withdrawals():
    node(r"""
const T="2026-05-08T10:00:0",f=nev(["a,Deposit,"+T+"0Z,,1000,EUR,,,,,1.2","b,Trade,"+T+"1Z,,10,SOL,1000,EURC,,,100","c,Trade,"+T+"2Z,,20,LINK,2,SOL,,,10","d,Withdrawal,"+T+"3Z,,,,3,SOL,1,SOL,","e,Deposit,"+T+"4Z,Prime interest,0.5,SOL,,,,,100"].join("\n")),h=holdings(f);
near(h.SOL.q,4.5);near(h.SOL.cost,400);near(h.LINK.q,20);near(h.LINK.cost,200);assert.deepEqual(f.other,{});
fails(()=>nev("a,Deposit,"+T+"0Z,,1,SOL,,,,,100\na,Deposit,"+T+"0Z,,1,SOL,,,,,100"),/two times/);
fails(()=>nev("a,Deposit,"+T+"0Z,,1,SOL,,,,,1"),/far from the market/);""")


def test_a_new_file_adds_only_its_new_lines():
    node(r"""
const L=(q,day,time="1:02:03 PM",type="Buy")=>`LINK,${type},${q},€8.40,€${(q*8.4).toFixed(2)},€0.00,"May ${day}, 2026, ${time}"`,reward=(q,day)=>`ETH,Staking reward,${q},,,,"May ${day}, 2026, 2:00:00 AM"`,cash='USD,Sell,,,$10.00,€0.00,"May 13, 2026, 1:00:00 PM"';
const text=(...x)=>x.join("\n"),put=(old,...x)=>rev(text(...x),rates,old),Q=f=>holdings(f).LINK.q,say=(old,...x)=>{const f=put(old,...x);return added("revolut",old,f,csvRows(RH+text(...x)));};
const one=put(undefined,L(2,8),L(1,9),reward(.001,9)),kept=JSON.stringify(one.rows);
// A short file: the known lines stay as they are, only the new ones come in. The start date is not asked again.
const two=put(one,L(1,9),cash,L(4,12),reward(.001,10));near(Q(two),7);near(holdings(two).ETH.q,.002);assert.equal(JSON.stringify(two.rows.slice(0,3)),kept);assert.deepEqual([two.from,two.to,two.n],["2026-05-08","2026-05-13",5]);
// The same result as one full file, in any order of the files. The same file again changes nothing.
const all=[L(2,8),L(1,9),reward(.001,9),cash,L(4,12),reward(.001,10)],sum=f=>JSON.stringify([...f.rows].sort((a,b)=>a[0]<b[0]?-1:1));
assert.equal(sum(two),sum(put(undefined,...all)));assert.equal(sum(put(put(undefined,...all.slice(3)),...all.slice(0,3))),sum(two));for(const x of[all,[L(1,9)],all.slice(3)])assert.equal(JSON.stringify(put(two,...x).rows),JSON.stringify(two.rows));
// Two equal purchases of one second are two purchases, also if only one was saved. A sale is not a purchase.
near(Q(put(undefined,L(1,8),L(1,8))),2);near(Q(put(put(undefined,L(1,8)),L(1,8),L(1,8))),2);near(Q(put(put(undefined,L(1,8),L(1,8)),L(1,8),L(1,8))),2);near(Q(put(one,L(1,9),L(1,9,"1:02:03 PM","Sell"))),2);
// The same quantity at another time or on another day is new.
near(Q(put(one,L(1,9,"1:02:04 PM"))),4);near(Q(put(one,L(1,10))),4);
// A rate that has changed since then: the line is known, and the saved one stays.
{const x='LINK,Buy,2,$10.00,$20.00,€0.10,'+D,a=rev(x),b=rev(x,{"2026-05-08":{USD:1.21}},a);assert.deepEqual(b.rows,a.rows);}
// A real purchase at another time is always new, also with the same quantity and price: 15 minutes, one hour or 14 hours later. If the file does not have the saved line too, the owner is asked to check it.
for(const at of["1:17:03 PM","2:02:03 PM","11:02:03 PM"])for(const[lines,ask]of[[[L(1,9),L(1,9,at),reward(.001,9)],0],[[L(1,9,at)],1]]){const unsure=[],f=importFile("revolut",csvRows(RH+text(...lines)),rates,market,one,Date.now(),unsure),w=added("revolut",one,f,csvRows(RH+text(...lines)),unsure);near(Q(f),4);assert.equal(unsure.length,ask);assert.equal(w.includes("LINK on 9 May 2026 looks like a saved line"),!!ask,w);}
// Also the same purchase each day, one hour later: the saved times are in the file too, so this is not another clock.
{const am=[8,9,10,11].map(d=>L(1,d)),pm=[8,9,10,11].map(d=>L(1,d,"2:02:03 PM")),f=put(undefined,...am);near(Q(put(f,...am,...pm)),8);near(Q(put(put(f,...am,...pm),...am,...pm)),8);}
// Two moved lines, or three of one day, are no proof: they are added.
{const f=put(undefined,L(1,8),L(2,9),L(3,9,"3:02:03 PM"),L(4,9,"4:02:03 PM"));near(Q(put(f,L(1,8,"2:02:03 PM"),L(2,9,"2:02:03 PM"))),13);near(Q(put(f,L(2,9,"2:02:03 PM"),L(3,9,"4:02:03 PM"),L(4,9,"5:02:03 PM"))),19);}
// Three purchases at another hour, without the saved ones in the file: real purchases or another clock? The app never drops them without a word: it changes nothing and says what to do.
{const am=[8,9,10].map(d=>L(1,d)),pm=[8,9,10].map(d=>L(1,d,"2:02:03 PM")),f=put(undefined,...am),was=JSON.stringify(f);fails(()=>put(f,...pm),/^Nothing was changed\. 3 lines .* all days from 2026-05-07/);assert.equal(JSON.stringify(f),was);near(Q(put(f,...am,...pm)),6);}
// The file of one place, read in another place: it is stopped, nothing is counted two times. The new export of the new place is fine.
{const was=process.env.TZ,more=[...all,L(1,13)],utc=x=>x.map(r=>r.slice(0,5));for(const[a,b]of[["Europe/Madrid","Asia/Tokyo"],["Asia/Kolkata","Europe/Madrid"],["America/New_York","Europe/Madrid"]]){process.env.TZ=a;const f=put(undefined,...all),right=put(f,...more);process.env.TZ=b;const kept=JSON.stringify(f);fails(()=>put(f,...more),/clock of another country/);assert.equal(JSON.stringify(f),kept);
const here=x=>x.replace(/"(May \d+, 2026, [\d:]+ [AP]M)"/,(_,t)=>{process.env.TZ=a;const at=new Date(t.replace(/, (?=\d+:)/," "));process.env.TZ=b;return'"'+at.toLocaleString("en-US",{month:"short",day:"numeric",year:"numeric",hour:"numeric",minute:"2-digit",second:"2-digit"}).replace(/\u202f/g," ")+'"';});
assert.deepEqual(utc(put(f,...more.map(here)).rows),utc(right.rows));}
// Two places with the same clock only in one half of the year.
process.env.TZ="Europe/Madrid";const Y=(q,m,d)=>`ETH,Staking reward,${q},,,,"${m} ${d}, 2025, 2:00:00 AM"`,y=[["Oct",20],["Oct",21],["Oct",22],["Nov",3],["Nov",4],["Nov",5]].map(([m,d],i)=>Y(.001*(i+1),m,d)),f=put(undefined,...y);process.env.TZ="Africa/Johannesburg";fails(()=>put(f,...y),/clock of another country/);assert.equal(put(f,...y.slice(0,3)).rows.length,6);
if(was)process.env.TZ=was;else delete process.env.TZ;}
// The words after a file. Days without a file are named, but the purchases are added.
assert.equal(say(undefined,L(2,8)),"Revolut: 1 line read.");assert(say(one,L(1,9),L(4,10)).startsWith("Revolut: 1 new line added."));assert(!say(one,L(4,10)).includes("No file"));assert(say(one,L(2,8)).startsWith("Revolut: nothing new."));
{const w=say(one,L(4,12));assert(w.includes("1 new line added")&&w.includes("10 May 2026 to 11 May 2026"),w);const late=put(undefined,L(4,12));assert(say(late,L(2,8)).includes("9 May 2026 to 11 May 2026"));}
// A wrong file changes nothing: the error comes before the save. A sale without its purchase says what to do.
fails(()=>put(one,L(1,9),"LINK,Gift,1,,,,"+D),/new type/);fails(()=>put(one,L(9,12,"1:02:03 PM","Sell")),/older purchase is missing/);assert.equal(JSON.stringify(one.rows),kept);
// Two transactions of one second with the same quantity: another ID is another transaction, also in a file that has only the new one.
{const N=id=>id+",Trade,2026-05-08T10:00:00Z,,1,SOL,1,EUR,,,100",a=nev(N("a")),b=nev(N("b"),a);near(holdings(b).SOL.q,2);for(const x of[N("a"),N("b"),text(N("b"),N("a"))])assert.deepEqual(nev(x,b).rows,b.rows);
// Saved by the app of before, without IDs: known by its content one time, then by its ID.
const was={...a,rows:a.rows.map(x=>x.slice(0,4))},c=nev(N("a"),was);assert.equal(c.rows.length,1);assert.deepEqual(c.rows[0].slice(0,4),was.rows[0]);near(holdings(nev(N("b"),c)).SOL.q,2);near(holdings(nev(text(N("a"),N("b")),was)).SOL.q,2);
// A trade that pays its fee in the coin that it sells has two lines of one coin with one ID.
const F="f,Trade,2026-05-09T10:00:00Z,,50,EUR,0.5,SOL,0.5,SOL,1",g=nev(text(N("a"),N("b"),F));near(holdings(g).SOL?.q||0,1);assert.deepEqual(nev(F,g).rows,g.rows);}
// Revolut: a purchase, an arrival, a reward and another price are different lines, also in the same second. In both orders, and also from another clock.
{const P=(type,price="€8.40",q=1,time="1:02:03 PM")=>`LINK,${type},${q},${price},€${(q*Number(price.slice(1))).toFixed(2)},,"May 8, 2026, ${time}"`,W=`LINK,Staking reward,1,,,,${D}`,K=[P("Buy"),P("Receive"),W,P("Buy","€8.00")];
for(const a of K)for(const b of K)if(a!==b){const f=put(undefined,a),g=put(f,b);assert.equal(g.rows.length,2,a+b);assert.equal(put(g,a,b).rows.length,2);assert.equal(put(g,b).rows.length,2);}
assert.equal(put(put(undefined,P("Buy")),P("Receive","€8.40",1,"2:02:03 PM")).rows.length,2);near(Q(put(put(undefined,P("Buy","€8.40",3)),P("Sell"),P("Send"))),1);
const old=put(undefined,P("Receive"));old.rows=old.rows.map(x=>x.slice(0,4));assert.equal(put(old,P("Receive")).rows.length,1);} // saved before the app knew moves
// A newer export writes more decimals: it is still the same line.
{const N=q=>"a,Trade,2026-05-08T10:00:00Z,,"+q+",SOL,1,EUR,,,100",x=nev(N("1.274349822"));assert.deepEqual(nev(N("1.27434982151963284"),x).rows,x.rows);x.rows=x.rows.map(r=>r.slice(0,4));near(nev(N("1.27434982151963284"),x).rows[0][2],1.274349822);}
// Neverless: interest of the same size at the same hour of each day is new each day. A coin without a place in the app stays named.
const I=(id,day,coin="SOL")=>id+",Deposit,2026-05-"+day+"T10:00:00Z,Prime interest,0.5,"+coin+",,,,,100",n1=nev(text(I("a","08"),I("b","09"),I("m","08","ARB")).replace(/^/,"")),n2=nev(text(I("b","09"),I("c","10"),I("d","11")),n1);
near(holdings(n2).SOL.q,2);assert.deepEqual(n2.other,{ARB:.5});assert.equal(nev(text(I("b","09"),I("c","10")),n2).rows.length,4);""")


def test_the_graph_and_the_card_use_the_same_totals():
    node(r"""
const now=Date.parse("2026-05-12T15:40:00Z"),f=rev('LINK,Buy,2,€8.40,€16.80,€0.00,'+D+'\nHYPE,Buy,1,$40.00,$40.00,$0.00,"May 11, 2026, 1:02:03 PM"');
const candles=Object.fromEntries(HELD.map(c=>[c,days(market[c]["2026-05-08"].l,market[c]["2026-05-08"].h,market[c]["2026-05-08"].c)])),live={LINK:[12,10],HYPE:[50,40]},E=evolution([f],candles,live,now),at=d=>E.find(x=>dayOf(x[0])===d).slice(1);
assert.deepEqual(at("2026-05-07"),[0,0]);near(at("2026-05-08")[0],20);near(at("2026-05-11")[0],60);near(at("2026-05-12")[0],74);near(at("2026-05-12")[1],20.16+40);
const F={call:"UP",probs:[.6,.2,.2],move_pct:10,prices:[90,95,98,99,110,112,115,118,120]},d={page:{more:{LINK:{forecasts:{latest:{origin_utc:"2026-05-12T15:00:00Z",price:100,models:{chronos:{"24h":F}}}}}}}};
const ui={h:"24h",range:"all",open:[],pf:{revolut:f},px:{at:now,live,candles}},h=portfolio(d,ui,now);
for(const x of["$74","+$14 in 24h","+$2</b>","$72 to $79","You paid <b>$60","+$14 (+23.0%)"])assert(h.includes(x),x);
assert(!/NaN|undefined/.test(h));
// Old prices or an old forecast are never shown as current.
assert(portfolio(d,ui,now+3*HOUR).includes("cannot get the prices"));assert(portfolio(d,{...ui,px:{...ui.px,at:now+3*HOUR}},now+3*HOUR).includes("No forecast now"));
assert(portfolio(d,{...ui,pf:{}},now).includes("+ Add"));""")


def test_the_short_views_use_hourly_prices():
    node(r"""
const now=Date.parse("2026-05-12T15:40:00Z"),f=rev('LINK,Buy,2,€8.40,€16.80,€0.00,'+D),end=Date.parse("2026-05-12T15:00:00Z");
const prices={LINK:Object.fromEntries(Array.from({length:200},(_,i)=>[end-i*HOUR,14+i%3]))},live={LINK:[15,10]};
const one=recent([f],prices,live,now,1),week=recent([f],prices,live,now,7);
assert.equal(one.length,26);assert.equal(week.length,170);assert.equal(one[0][0],end-DAY);assert.equal(one.at(-1)[0],now);near(one.at(-1)[1],30);near(one.at(-1)[2],20.16);
assert.equal(recent([f],{},live,now,1).length,1); // no hourly price: no point is made up
{const gap={LINK:{...prices.LINK}};delete gap.LINK[end-5*HOUR];const x=recent([f],gap,live,now,1); // a missing hour in the middle
assert.equal(x.length,25);assert(!x.some(p=>p[0]===end-5*HOUR));
const two=rev('LINK,Buy,2,€8.40,€16.80,€0.00,'+D+'\nHYPE,Buy,1,$40.00,$40.00,$0.00,'+D);assert.equal(recent([two],prices,{...live,HYPE:[50,40]},now,1).length,1);} // one coin without prices: only now
const ui={h:"24h",range:"1",open:[],pf:{revolut:f},px:{at:now,live,candles:{}},hours:{at:now,prices}},h=portfolio({page:{}},ui,now);
for(const x of['data-range="1" aria-pressed="true"',"24h","1 week",">Now<","$30"])assert(h.includes(x),x);
assert(!/NaN|undefined/.test(h));assert(!h.includes("stroke-dasharray")); // what was paid is outside this graph
assert(portfolio({page:{}},{...ui,hours:undefined},now).includes("Loading prices"));
assert(portfolio({page:{}},{...ui,hours:null},now).includes("cannot get the hourly prices"));
assert(portfolio({page:{}},{...ui,hours:{at:now-3*HOUR,prices}},now).includes("cannot get the hourly prices"));""")


def test_the_hourly_prices_are_read_only_when_seen_and_not_again_for_10_minutes():
    read = SCRIPT[SCRIPT.index("let hoursTried=0;"):SCRIPT.index("// The official euro and rupiah rates")]
    assert 'if(g==="pf")loadHours();' in SCRIPT              # opening the card reads them
    node(r"""
let clock_=Date.parse("2026-05-12T15:40:00Z"),asked=0,broken=true,location={hash:""};Date.now=()=>clock_;
const HL_URL="",draw=()=>{},getJson=async()=>{asked++;if(broken)throw new Error("busy");return[];};
const ui={range:"1",open:[],pf:{revolut:rev('LINK,Buy,2,€8.40,€16.80,€0.00,'+D)}};
""" + read + r"""
(async()=>{
 await loadHours();assert.equal(asked,0);                          // the card is closed
 ui.open=["pf"];location.hash="#news";await loadHours();assert.equal(asked,0); // another page
 location.hash="";ui.range="30";await loadHours();assert.equal(asked,0);       // a long view
 ui.range="7";await loadHours();assert.equal(asked,HELD.length);assert.strictEqual(ui.hours,null);
 broken=false;clock_+=10*60000-1;await loadHours();assert.equal(asked,HELD.length); // a fault also waits
 clock_+=1;await loadHours();assert.equal(asked,2*HELD.length);assert.equal(ui.hours.at,clock_);
 await loadHours();assert.equal(asked,2*HELD.length);
})();""")


def test_the_portfolio_never_leaves_the_browser():
    browser = SCRIPT.split("/* The browser part */")[1]
    calls = re.findall(r"getJson\((.*?)\)", browser)
    week = 'HL_URL,{type:"candleSnapshot",req:{coin:"BTC",interval:"15m",startTime:now-7*DAY-HOUR,endTime:now}}'
    price = 'HL_URL,{type:"candleSnapshot",req:{coin:"BTC",interval:"1m",startTime:now-HOUR/4,endTime:now}}'
    assert price in calls                                   # the Bitcoin price of the levels page: fixed text too
    assert week in calls                                    # the prices around past events: fixed text, no data of the owner
    bars = 'HL_URL,{type:"candleSnapshot",req:{coin,interval:tf,startTime:now-TECH_BARS*v[1],endTime:now}}'
    stocks = 'HL_URL,{type:"candleSnapshot",req:{coin,interval,startTime:now-n*step-4*step,endTime:now}}'
    assert bars in calls and stocks in calls                # technical and stocks page: every coin and every company, the same for everybody
    daily = 'HL_URL,{type:"candleSnapshot",req:{coin,interval:"1d",startTime:now-2500*DAY,endTime:now}}'
    assert daily in calls                                   # the Monte Carlo screen: the daily prices of the coin on the screen
    hourly = 'HL_URL,{type:"candleSnapshot",req:{coin,interval:"1h",startTime:now-4*DAY,endTime:now}}'
    assert hourly in calls                                  # its view of the last 3 days: the hourly prices of the same coin
    held = 'HL_URL,{type:"candleSnapshot",req:{coin,interval:"1h",startTime:now-8*DAY,endTime:now}}'
    assert held in calls                                    # the 24h and 1 week views of the portfolio: all five coins, the same for everybody
    rotation = 'HL_URL,{type:"candleSnapshot",req:{coin:k==="BTC"?k:"xyz:"+k,interval:"1d",startTime:now-100*DAY,endTime:now}}'
    assert rotation in calls                                # AI impact: Bitcoin and six fixed companies, the same for everybody
    # the Social video: the public ledger as it was, and the daily prices of Bitcoin and Chainlink; fixed text, no data of the owner
    social = ['HISTORY_URL+new Date(now-back*DAY).toISOString(),null,0', 'FILE_URL+sha+"/summary.json",null,0', daily]
    assert social[0].split(").")[0] in " ".join(calls) and social[1] in calls and calls.count(daily) == 2
    period = 'HL_URL,{type:"candleSnapshot",req:{coin,interval:iv,startTime:from,endTime:now}}'
    assert period in calls                                  # the periods of the price graph: the coin on the screen, fixed lengths
    assert len(calls) == 17 and not any("pf" in c or "file" in c or "rows" in c for c in calls)
    assert not re.search(r"sendBeacon|XMLHttpRequest|WebSocket|new Image|innerHTML\s*=\s*f\b", SCRIPT)
    assert browser.count("localStorage.setItem") == 1
    assert json.dumps("cpx_portfolio_v3") in browser


def test_the_average_price_in_dollars_and_euros():
    node(r"""
const now=Date.parse("2026-05-11T18:00:00Z"),fx={...rates},C=Object.fromEntries(HELD.map(c=>[c,market[c]]));
// 2 LINK for €20 at 1.2 = $24, then 1 LINK for €8 at 1.25 = $10.
const f=rev(`LINK,Buy,2,€8.33,€16.66,,${D}\nLINK,Buy,1,€8.00,€8.00,,"May 11, 2026, 9:00:00 AM"`),usdPaid=16.66*1.2+8*1.25,eurPaid=24.66;
const ui={open:["dca"],cur:"USD",buy:"100",dca:"",pf:{revolut:f},px:{at:now,live:{LINK:[5,5]},candles:C,fx}};
near(allApps([f],second(now)).LINK.cost,usdPaid);near(allApps(inEuros([f],fx),second(now)).LINK.cost,eurPaid);
const u=dca(ui,now),e=dca({...ui,cur:"EUR"},now);
assert(u.includes("$"+(usdPaid/3).toFixed(2)));assert(e.includes("€"+(eurPaid/3).toFixed(2)));assert(e.includes("<b>€4.00</b>")); // 5 / 1.25
near(afterBuy(3,30,5,60),6);assert(u.includes("$"+((usdPaid+125)/(3+125/5)).toFixed(2)));assert(e.includes("€"+((eurPaid+100)/(3+100/4)).toFixed(2)));
// The average rate is dollars paid over euros paid. The dollar is weaker now, so it takes euros away.
assert(u.includes("$"+(usdPaid/eurPaid).toFixed(3)));assert(u.includes("$1.250"));assert(/weaker now|almost the same/.test(u));
assert.equal(u.includes("NaN")||e.includes("NaN")||u.includes("Infinity"),false);""")


def test_the_average_price_card_when_something_is_missing():
    node(r"""
const now=Date.parse("2026-05-11T18:00:00Z"),C=Object.fromEntries(HELD.map(c=>[c,market[c]])),f=rev(`LINK,Buy,2,$10.00,$20.00,,${D}\nSOL,Staking reward,1,,,,${D}`);
const ui={open:[],cur:"EUR",buy:"250",dca:"LINK",pf:{revolut:f},px:{at:now,live:{LINK:[20,20],SOL:[100,100]},candles:C,fx:null}};
const h=dca(ui,now);assert(h.includes("dollars only"));assert(h.includes("$10.00"));assert.equal(h.includes("€"),false);           // no euro rate: dollars, never a wrong euro
assert(dca({...ui,px:{...ui.px,fx:rates}},now).includes("makes your average higher"));                                          // the price is above the average
const s=dca({...ui,dca:"SOL",px:{...ui.px,fx:rates}},now);assert(s.includes("€0.00"));assert.equal(/NaN|Infinity|undefined/.test(s),false); // a gift costs nothing
assert.equal(dca({...ui,pf:{}},now),"");assert.equal(dca({...ui,px:null},now),"");assert.equal(dca(ui,now+3*HOUR),"");assert.equal(dca({...ui,px:{...ui.px,live:{LINK:[20,20]}}},now),"");
// All sold: no row, no average. A purchase of tomorrow is not in the average of today.
assert.equal(dca({...ui,pf:{revolut:rev(`LINK,Buy,2,$10.00,$20.00,,${D}\nLINK,Sell,2,$10.00,$20.00,,"May 9, 2026, 1:02:03 PM"`)}},now),"");""")


def test_the_euro_cost_stays_the_same_when_coins_move_between_the_apps():
    node(r"""
const a=rev(`SOL,Buy,1,€80.00,€80.00,,${D}\nSOL,Send,1,$100.00,$100.00,,"May 11, 2026, 9:00:00 AM"`),b=nev("a,Deposit,2026-05-11T12:00:00Z,,1,SOL,,,,,100"),E=allApps(inEuros([a,b],rates),"2026-05-12");
near(E.SOL.q,1);near(E.SOL.cost,80);""")


def test_the_euro_cost_uses_the_day_of_the_file_in_every_time_zone():
    node(r"""
// Neverless writes UTC: 23:30 on 11 May uses the rate of 11 May, also where it is already 12 May.
const fx={...rates,"2026-05-12":{USD:1.5,IDR:22000}},cost=f=>allApps(inEuros([f],fx),"2026-05-20");
process.env.TZ="Europe/Madrid";
const n=nev("a,Trade,2026-05-11T23:30:00Z,,1,SOL,100,USDC,,,100"),r=rev(`SOL,Buy,1,€66.00,€66.00,,"May 12, 2026, 12:30:00 AM"`,fx);
assert.equal(r.rows[0][0].slice(0,10),"2026-05-11");                 // the UTC day is another day
for(const zone of["Europe/Madrid","Asia/Tokyo","America/Los_Angeles","UTC"]){process.env.TZ=zone;near(cost(n).SOL.cost,80);near(cost(r).SOL.cost,66);near(cost(JSON.parse(JSON.stringify(r))).SOL.cost,66);}
""")


def test_an_old_revolut_file_without_days_gives_dollars_and_never_a_guess():
    node(r"""
const now=Date.parse("2026-05-11T18:00:00Z"),C=Object.fromEntries(HELD.map(c=>[c,market[c]])),f=rev(`LINK,Buy,2,€8.33,€16.66,,${D}`),old={...f,rows:f.rows.map(x=>x.slice(0,4))};
const see=file=>dca({open:[],cur:"EUR",buy:"100",dca:"",pf:{revolut:file},px:{at:now,live:{LINK:[5,5]},candles:C,fx:rates}},now),seen=new Set();
for(const zone of["Asia/Tokyo","America/Los_Angeles"]){process.env.TZ=zone;seen.add(see(JSON.parse(JSON.stringify(old))).replace(/<svg.*?<\/svg>/s,""));}
assert.equal(seen.size,1);const h=[...seen][0];
assert(h.includes("add your Revolut file again"));assert(h.includes("$"+(16.66*1.2/2).toFixed(2)));assert.equal(/€8|When I paid|data-cur|NaN/.test(h),false);
assert(h.includes("If I buy more LINK"));                                                       // the next purchase still works, in dollars
assert.equal(see(f).includes("add your Revolut file again"),false);assert(see(f).includes("€8.33"));
assert.equal(oldFile(nev("a,Trade,2026-05-08T10:00:00Z,,1,SOL,100,USDC,,,100")),false);""")


def test_a_sale_before_the_other_app_writes_the_transfer_does_not_stop_the_page():
    node(r"""
const a=rev(`SOL,Buy,2,€75.00,€150.00,,${D}\nSOL,Send,2,$100.00,$200.00,,"May 11, 2026, 1:00:00 PM"`),dep="a,Deposit,2026-05-11T12:00:00Z,,2,SOL,,,,,100";
const sale=nev(dep+"\nb,Trade,2026-05-11T12:30:00Z,,100,USDC,1,SOL,,,1"),plain=nev(dep),end="2026-05-12";
near(allApps([a,sale],end).SOL.q,1);near(allApps([a,sale],end).SOL.cost,100);near(allApps([a,sale],end).SOL.est,100); // the market price of the arrival, marked as not exact
near(allApps([a,plain],end).SOL.cost,180);near(allApps([a,plain],end).SOL.est,0); // without a sale the real cost moves with the coins""")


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
near(sum([n])[2],150);assert(h.includes("You paid <b>"));for(const x of["is not exact","not proven","Update my files"])assert.equal(h.includes(x),false,x); // owner decision 205""")


def test_a_revolut_time_is_the_time_of_the_phone():
    node(r"""
process.env.TZ="Europe/Madrid";const f=rev('LINK,Buy,1,$10.00,$10.00,$0.00,"May 9, 2026, 1:30:00 AM"');assert.equal(f.rows[0][0],"2026-05-08T23:30:00");assert.equal(f.from,"2026-05-09");""")


def test_the_file_field_is_not_thrown_away_when_the_page_is_drawn_again():
    page, body = LOGIC, HTML.split("<script>")[0]
    assert body.count('type="file"') == 1 and 'type="file"' not in SCRIPT and "accept=" not in body
    assert body.index('type="file"') > body.index("</main>") > body.index('id="app"')
    assert 'data-pick="1"' in page
