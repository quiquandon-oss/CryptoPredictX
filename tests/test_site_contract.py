"""The app page: what it reads, its menu, and that it never shows old, broken or unsafe data as good."""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from models.raw_sources import FREE_SIGNALS, SIGNALS

HTML = (Path(__file__).resolve().parents[1] / "site/index.html").read_text()
SCRIPT = HTML.split("<script>")[1].split("</script>")[0]
SITE = Path(__file__).resolve().parents[1] / "site"
# rules.js, plan.js and social.js load before the page draws (the Buy plan and Social tabs). They do nothing by themselves without a browser.
LOGIC = (SITE / "rules.js").read_text() + (SITE / "plan.js").read_text() + (SITE / "social.js").read_text() + (SITE / "tax.js").read_text() + SCRIPT.split("/* The browser part */")[0]
V1_NEW = ("vix", "credit_stress", "dollar_liquidity", "usdc_supply", "econ_calendar")

SETUP = r"""
const assert=require("assert"),now=Date.parse("2026-12-24T15:40:00Z"),O=Date.parse("2026-12-24T15:00:00Z");
const F=(call,m=-.6)=>({call,probs:call==="UP"?[.5,.3,.2]:call==="DOWN"?[.3,.47,.23]:[.2,.2,.6],move_pct:m,prices:[46,47,47.5,48,48.7,49.3,50,51,52].map(x=>x*1000)});
const all=(call,m)=>({"1h":F(call,m),"4h":F(call,m),"24h":F(call,m)});
const recap=(source,o={})=>{const s={score:.5,weight:25,confidence:.5,links:["https://example.com/a"],facts:["A long fact."]};
 return{source,status:"ok",reason:"",recap:{status:"ok",posted_at:"2026-12-24T09:06:00Z",totals:{BTC:.3,ETH:0,LINK:0,HYPE:0},sections:{crypto:{...s,...o},macro:s,micro:s,geopolitics:s},coins:{ETH:s,SOL:s,LINK:s,HYPE:s},events:[{time_utc:"2026-12-25T08:00:00Z",name:"Options end",importance:2}]}};};
const day=(t,ok)=>({origin_utc:t,real:"UP",real_pct:2,chronos:{call:ok?"UP":"DOWN",move_pct:.1,right:ok},timesfm:{call:"UP",move_pct:.1,right:true}});
const res={checks:100,right:{chronos:60,timesfm:50,simple:40},in_range:90,days_checked:2,days:[day("2026-12-22T15:00:00Z",true),day("2026-12-23T15:00:00Z",false)]};
const src=(id,o={})=>({id,provider:"P",group:"G",status:"ok",reason:"",last_data_utc:null,weight:0,...o});
const make=()=>({generated_at:"2026-12-24T15:11:00Z",last_bar:{end_utc:"2026-12-24T15:00:00Z",close:"49000"},
 sources:{checked_at:"2026-12-24T15:11:00Z",rows:[src("btc"),src("oil")]},news:{rows:[recap("chatgpt"),recap("grok")]},
 page:{prices:Array.from({length:97},(_,i)=>[O-(96-i)*900000,48000+i*10]),coins:{ETH:{price:1500,change_24h_pct:-1}},updates:Array(24).fill(true),
  forecasts:{latest:{origin_utc:"2026-12-24T15:00:00Z",price:48960,models:{chronos:all("DOWN"),timesfm:all("DOWN")}},yesterday:{origin_utc:"2026-12-23T15:00:00Z",price:48000,models:{chronos:all("UP",.2),timesfm:all("DOWN"),m1:{"24h":{...F("UP",.2),prices:[47000,47500,48000,48200,48400,48700,49000,49200,49500]}}},real:{result:"UP",move_pct:2}}},
  results:{"1h":res,"4h":res,"24h":res}}});
const UI={backup:Date.parse("2026-12-20T03:43:00Z"),h:"24h",coin:"BTC",period:"days",open:[]};
const show=(hash,d=make(),ui={},t=now)=>view(d,route(hash),{...UI,...ui},t);
const has=(h,...x)=>x.forEach(y=>assert(h.includes(y),"missing: "+y)),not=(h,...x)=>x.forEach(y=>assert(!h.includes(y),"unexpected: "+y));
"""


def node(checks: str) -> None:
    if not shutil.which("node"):
        raise unittest.SkipTest("node is not installed")
    done = subprocess.run(["node", "-"], input=LOGIC + SETUP + checks, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]


def test_the_page_reads_only_the_public_ledger():
    assert set(re.findall(r'https://[^"\'\s<]+', HTML)) == {
        "https://raw.githubusercontent.com/quiquandon-oss/CryptoPredictX/ledger/summary.json", "https://cryptoetf.today",
        "https://api.github.com/repos/quiquandon-oss/CryptoPredictX/actions/workflows/private-backup.yml/runs?status=success&per_page=1",
        "https://api.hyperliquid.xyz/info", "https://api.frankfurter.dev/v1/",
        # the Social video reads the public ledger as it was some days ago
        "https://api.github.com/repos/quiquandon-oss/CryptoPredictX/commits?sha=ledger&path=summary.json&per_page=1&until=",
        "https://raw.githubusercontent.com/quiquandon-oss/CryptoPredictX/",
        "https://www.youtube.com/watch?v="}  # only a link to the video that the owner taps, never a read
    assert HTML.count("fetch(") == 9 and 'fetch("private/hugo"' in HTML and 'fetch("private/rotation"' in HTML and 'fetch("private/foufi"' in HTML and 'fetch("private/muse"' in HTML and 'fetch("private/etf-days"' in HTML and "await fetch(url,body?" in HTML and "fetch(HL_URL" in HTML and "fetch(DATA_URL" in HTML and "fetch(BACKUP_URL" in HTML and 'name="viewport"' in HTML


def test_the_icons_of_the_page_and_the_phone_app_exist_in_the_right_size():
    site = Path(__file__).resolve().parents[1] / "site"
    manifest = json.loads((site / "manifest.webmanifest").read_text())
    icons = [(i["src"], i["sizes"]) for i in manifest["icons"]] + re.findall(r'sizes="(\d+x\d+)" href="([^"]+)"', HTML)
    icons = [(a, b) if a.startswith("icons/") else (b, a) for a, b in icons] + [("icons/apple-touch-icon.png", "180x180")]
    assert len(icons) == 7 and 'rel="manifest" href="manifest.webmanifest" crossorigin="use-credentials"' in HTML and 'href="icons/apple-touch-icon.png"' in HTML
    ico = (site / "favicon.ico").read_bytes()
    assert ico[:4] == b"\0\0\1\0" and ico[4] == 3 and 'rel="icon" href="favicon.ico"' in HTML and 'src="icons/icon-96.png"' in HTML
    for path, size in icons:
        data = (site / path).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n" and f"{int.from_bytes(data[16:20])}x{int.from_bytes(data[20:24])}" == size


def test_the_buy_plan_opens_without_the_data():
    node(r"""
const open=h=>view(null,route(h),{open:[]},Date.parse("2026-12-31T06:00:00Z"));
assert(open("#plan").includes("Buy plan")&&open("#plan").includes("Money leak check"));
assert(!open("#plan").includes("No data now"));assert(open("#overview").includes("No data now"));
""")


def test_every_page_and_sub_page_opens_and_an_unknown_address_gives_the_overview():
    node(r"""
for(const[p,subs]of Object.entries(SUB))for(const s of Object.keys(subs)){const h=show(p+"/"+s);assert(h.length>200,p+s);not(h,"undefined","NaN","has a problem</h2>");}
assert.deepStrictEqual(Object.keys(MENU),["overview","analysis","news","invest","social","status"]);
// Results sits under Overview; Buy plan and Tax sit under Invest. Their addresses did not change.
assert.deepStrictEqual(HOME,{results:"overview",plan:"invest",tax:"invest"});
has(show("overview"),'data-go="results"');has(show("results"),'data-go="overview/forecast"','data-go="overview/dca"','data-go="results" aria-pressed="true"','data-sub="week"');
for(const p of["plan","tax"]){const h=show(p);has(h,'data-go="plan"','data-go="tax"','data-go="'+p+'" aria-pressed="true"');}
for(const x of ["","#x/y","#constructor","#overview/toString"])assert.deepStrictEqual(route(x),{page:"overview",sub:"forecast"});
""")


def test_the_overview_shows_direction_percent_signal_and_both_models():
    node(r"""
const h=show("overview");has(h,"−0.6%","Slightly down","Weak","Down 47%","Main AI: Chronos","TimesFM agrees","$46,000","$52,000","not proven yet","8 chances in 10");not(h,"TimesFM disagrees");
const d=make();d.page.forecasts.latest.models.timesfm=all("UP",.3);{const x=show("overview",d);has(x,"TimesFM disagrees");not(x,"but the second AI","Be more careful");} // one line below the graph, no own tile (owner decision 205)
const e=make();e.page.forecasts.latest.models.chronos=all("UP",-.1);has(show("overview",e),'<div class="wd">Direction not clear</div>',"Medium");
{const m=make();for(const f of Object.values(m.page.forecasts))f.models.maths=f.models.timesfm;
 const on=show("overview",m),off=show("overview"),line=/<polyline [^>]*stroke="#ffc05c"[^>]*>/g,name=/<span><i style="background:repeating[^>]*><\/i>Maths \(test\)<\/span>/;
 assert(on.match(line).length===1&&!line.test(off)&&name.test(on));
 assert(on.replace(line,"").replace(name,"")===off);} // the orange line and its name are the only difference
{const m=make();for(const f of Object.values(m.page.forecasts))f.models.m1={"24h":f.models.timesfm["24h"]};
 const on=show("overview",m,{h:"24h"}),off=show("overview",make(),{h:"24h"}),line=/<polyline [^>]*stroke="#ff8ad8"[^>]*>/g,name=/<span><i style="background:repeating[^>]*><\/i>Model 1 range \(test\)<\/span>/;
 assert(on.match(line).length===2&&!line.test(off)&&name.test(on));
 assert(on.replace(line,"").replace(name,"")===off); // the two lines and their name are the only difference
 for(const h of["1h","4h"])assert.equal(show("overview",m,{h}),show("overview",make(),{h}));
 not(on,"learned from Bitcoin");
 // Another coin says that the test lines were never tested there, and names only the lines that are on the graph.
 m.page.more={ETH:JSON.parse(JSON.stringify({prices:m.page.prices,forecasts:m.page.forecasts,results:m.page.results}))};
 has(show("overview",m,{h:"24h",coin:"ETH"}),"Model 1 learned from Bitcoin only. Not tested for Ethereum.");not(show("overview",m,{h:"4h",coin:"ETH"}),"learned from Bitcoin");
 for(const f of Object.values(m.page.more.ETH.forecasts))f.models.maths=f.models.timesfm;
 has(show("overview",m,{h:"24h",coin:"ETH"}),"Maths and Model 1 learned from Bitcoin only. Not tested for Ethereum.");has(show("overview",m,{h:"4h",coin:"ETH"}),"Maths learned from Bitcoin only.");}
const n=make();n.page.forecasts.latest.models.timesfm={};has(show("overview",n),"No TimesFM now");
""")


def test_a_us_decision_adds_a_wider_test_range_and_changes_nothing_else():
    node(r"""
const m=make(),dots=/<polyline [^>]*stroke="#fff06a"[^>]*>/g,p=h=>graphPart(asset(m,"BTC"),h,now);
const put=(h,min,r)=>{const f=p(h);f.decision={at:new Date(utcMs(f.origin_utc)+min*60000).toISOString().replace(".000",""),ranges:{[h]:r}};return show("overview",m,{h});};
for(const h of["1h","4h"]){const c=p(h).models.chronos[h].prices,mid=c[4],r=[mid-1.5*(mid-c[0]),mid+1.5*(c[8]-mid)],on=put(h,0,r);
 assert.equal(on.match(dots).length,2);has(on,"US decision range (test)","The US central bank decided at","US decision ");
 // The lines start at the cone and end at the stored prices.
 const f=p(h),end=utcMs(f.origin_utc)+parseInt(h)*HOUR,L=[0,2,4,6,8].map(i=>rangeLine(f,h,"chronos",i)),us=decisionLines(f,h,L,end);
 us.forEach((a,k)=>{assert(Math.abs(a.at(-1)[1]-r[k])<1e-6);assert(Math.abs(a[0][1]-valueAt(L[k*4],a[0][0]))<1e-6);});
 for(const x of[null,{},{at:"x",ranges:{[h]:r}},{at:f.origin_utc,ranges:{[h]:[1]}},{at:f.origin_utc,ranges:{[h]:["a",2]}},{at:new Date(end).toISOString(),ranges:{[h]:r}}]){
  f.decision=x;assert(!dots.test(show("overview",m,{h})));}
 delete f.decision;not(show("overview",m,{h}),"US decision");assert.equal(show("overview",m,{h}),show("overview",make(),{h}));}
""")


def test_an_old_ended_or_broken_forecast_is_never_shown():
    node(r"""
has(show("overview",make(),{},O+3*HOUR),"No forecast now");not(show("overview",make(),{},O+3*HOUR),"Slightly down");
{const live=v=>({h:"1h",live:{BTC:[[O+30*60000,v],[O+HOUR,v]]}}),p=make().page.forecasts.latest.models.chronos["1h"].prices,at=O+HOUR+7*60000;
 for(const[v,t]of[[p[4],"The price was inside the range."],[p[8]*1.01,"It was above the range."],[p[0]*.99,"It was below the range."]]){const h=show("overview",make(),live(v),at);has(h,"How did the last hour end?",t,"The new forecast comes at about","<svg viewBox=\"0 0 372");not(h,"next hour<","Signal","undefined","NaN");}
 const none=show("overview",make(),{h:"1h"},at);has(none,"The last forecast has ended");not(none,"How did","range.");
 has(show("overview",make(),live(p[4]),O+HOUR+25*60000),"The new forecast is late.");}
for(const t of ["2026-12-24T17:00:00Z","2026-02-30T00:00:00Z","bad",null]){const d=make();d.page.forecasts.latest.origin_utc=t;has(show("overview",d),"No forecast now");}
for(const f of [{probs:[.9,.9,.9]},{prices:[1]},{move_pct:null},{call:"<img>"}]){const d=make();Object.assign(d.page.forecasts.latest.models.chronos["24h"],f);has(show("overview",d),"No forecast for 24 hours");}
for(const d of [{},{page:null},{page:{}}]){for(const p of ["overview/forecast","overview/yesterday","news/today","news/etf","results/week","results/all","status/summary","status/sources"]){const h=show(p,d);assert(h.length>50);not(h,"undefined","NaN","all good");}}
has(show("overview",null),"No data now");
""")


def test_the_24_hour_change_never_uses_an_older_price():
    node(r"""
const d=make(),end=Date.parse("2026-12-24T15:00:00Z"),H=3600000;
// No price from 23 to 24 hours back, but one from 29 hours back: no change is shown.
d.page.prices=[[end-29*H,40000],[end-2*H,48000],[end,48960]];
const h=show("overview/yesterday",d).split('data-coin="ETH"')[0];not(h,"+22.4%","+2.0%");has(h,"$48,960","— <small>24h</small>");
d.page.prices.splice(1,0,[end-24*H,48000]);has(show("overview/yesterday",d).split('data-coin="ETH"')[0],"+2.0% <small>24h</small>");
""")


def test_yesterday_says_yes_when_the_real_price_ended_inside_the_range():
    node(r"""
const h=show("overview/yesterday");has(h,"Did Bitcoin stay in yesterday's expected range?",">Yes<","The price ended inside the range",'<div class="fr">Model 1 range: <b>$47,000</b> to <b>$49,500</b>',"+0.2%","+2.0%","$48,960","inside that range");
// The direction does not count: a flat result inside the range is still Yes.
const d=make();d.page.forecasts.yesterday.real={result:"NEUTRAL",move_pct:.9};has(show("overview/yesterday",d),">Yes<");
const[lo,hi]=[0,8].map(i=>make().page.forecasts.yesterday.models.m1["24h"].prices[i]),start=make().page.forecasts.yesterday.price;
for(const[price,yes,side]of[[lo,1,"inside"],[hi,1,"inside"],[lo-1,0,"below"],[hi+1,0,"above"]]){
 const x=make();x.page.prices=[];x.page.forecasts.yesterday.real={result:"UP",move_pct:(price/start-1)*100};
 has(show("overview/yesterday",x),yes?">Yes<":">No<","The price ended "+side+" the range");
}
const e=make();delete e.page.forecasts.yesterday.real;has(show("overview/yesterday",e),"No check today");
// Only the range of Model 1 counts, also when the price is inside the wider Chronos range.
const n=make();delete n.page.forecasts.yesterday.models.m1;has(show("overview/yesterday",n),"No check today");
""")


def test_gemini_is_the_third_ai_on_news_and_status():
    node(r"""
const d=make(),none=reason=>({source:"gemini",status:"stale",reason,recap:null}),title=h=>h.match(/<h2>.*?<\/h2>/)[0];
// Before its first recap nothing changes, on both pages; a first recap that is not valid is visible.
const two=show("news"),calm=show("status");
for(const why of ["No recap in the last 26 hours","HTTP 502"]){d.news.rows[2]=none(why);assert.equal(show("news",d),two);assert.equal(show("status",d),calm);}
d.news.rows[2]=none("Recap not accepted: bad status");has(show("status",d),"Look at: Gemini news recap.");assert.equal(show("news",d),two);
// Its recap counts as one of three.
d.news.rows[2]=recap("gemini",{simple:"Gemini text."});let h=show("news",d);
has(h,"Three AIs read the news",'class="who Gemini"',"Gemini text.","· Gemini ");has(show("status",d),"Gemini news recap","Yes, all good");
for(const x of d.news.rows)x.recap.totals.BTC=0;d.news.rows[2].recap.totals.BTC=1.5;has(title(show("news",d)),"Good for Bitcoin");
d.news.rows[2].status="stale";h=show("news",d);has(h,"Two AIs read the news");not(h,"who Gemini");has(show("status",d),"Look at: Gemini news recap.");
d.news.rows[2]=recap("other");not(show("news",d),"undefined","Three AIs"); // an unknown writer is never shown under another name
""")


def test_the_title_of_a_type_fits_its_arrow_and_one_website_has_one_name():
    node(r"""
const d=make(),quiet=recap("chatgpt",{title:"Nothing new",score:0}),bad=recap("grok",{title:"Bad news",score:-2}),fine=recap("gemini",{title:"Good news",score:1});
const coins=()=>show("news",d).split('data-grp="news-crypto"')[1].split("</summary>")[0];
d.news.rows=[quiet,fine,bad];has(coins(),"Bad news");not(coins(),"Nothing new","Good news");
bad.recap.sections.crypto.score=1;fine.recap.sections.crypto.score=2;has(coins(),"Good news");
for(const r of d.news.rows)r.recap.sections.crypto.score=0;has(coins(),"Nothing new"); // no push: the first title, as before
quiet.recap.sections.crypto.links=["https://www.a.example/1","https://b.example/x","https://a.example/2"];
const h=show("news",d);has(h,'href="https://www.a.example/1"','>a.example ›</a>','href="https://a.example/2"','aria-label="a.example, page 2">2 ›</a>','>b.example ›</a>');
""")


def test_news_uses_simple_text_and_falls_back_to_the_facts():
    node(r"""
const h=show("news");has(h,"Two AIs read the news","What moves Bitcoin today?","A long fact.","does <b>not</b> change the forecast");
const d=make();d.news.rows=[recap("chatgpt"),recap("grok",{title:"Easy title",simple:"Easy text."})];has(show("news",d),"Easy title","Easy text.");
d.news.rows[0].status="stale";has(show("news",d),"Only Grok sent a recap today");d.news.rows[1].status="stale";has(show("news",d),"No news recap now");
has(show("news",make(),{coin:"ETH"}),"News mood for Ethereum today","Ethereum only");
has(show("news/calendar"),"In 16 hours","Options end","Medium","US interest rate decision");
""")


def test_the_real_price_moves_inside_the_forecast_of_the_start_of_the_day():
    node(r"""
const made=(t,p)=>({origin_utc:t,price:p,models:{chronos:all("DOWN"),timesfm:all("DOWN")}}),d=make();
d.page.forecasts.today=made("2026-12-24T00:00:00Z",48400);d.page.forecasts.recent=made("2026-12-24T13:00:00Z",48800);
const h=show("overview",d);has(h,"today's forecast on track?","As expected.","Real price");
const xs=h.match(/points="([^"]+)" fill="none" stroke="#22d9f5"/)[1].split(" ").map(x=>+x.split(",")[0]);
assert(xs[0]===6&&xs.length===61&&xs.at(-1)<306&&xs.at(-1)>180); // it starts with the cone and ends at the last price
has(show("overview",d,{h:"4h"}),"the last forecast on track?");has(show("overview",d,{h:"1h"}),"Forecast for the next hour");
d.page.prices.at(-1)[1]=60000;has(show("overview",d),"Higher than expected.");d.page.prices.at(-1)[1]=40000;has(show("overview",d),"Lower than expected.");
// A broken or ended forecast of the day is replaced by the latest one.
d.page.forecasts.today.models.chronos["24h"].prices=[1];has(show("overview",d),"Forecast for the next 24 hours");
const e=make();e.page.forecasts.today=made("2026-12-23T00:00:00Z",48400);has(show("overview",e),"Forecast for the next 24 hours");
""")


def test_each_coin_shows_only_its_own_forecast():
    node(r"""
const d=make();d.page.more={ETH:{prices:d.page.prices.map(([t,v])=>[t,v/30]),forecasts:{latest:{origin_utc:"2026-12-24T15:00:00Z",price:1600,models:{chronos:{"24h":{...F("UP",1.5),prices:[1500,1520,1540,1560,1624,1650,1660,1680,1700]}}}}},results:{"1h":{...res,checks:0},"4h":res,"24h":{...res,right:{chronos:77,timesfm:50,simple:40}}}}};
const h=show("overview",d,{coin:"ETH"});has(h,"Ethereum in the next 24 hours","+1.5%","$1,600","$1,624","$1,700","in the next 24 hours <span class=\"pill a\">Test</span>",">Test</span> 24h");not(h,"$48,960 at");not(show("overview",make()),">Test</span>");
has(show("overview",d,{coin:"LINK"}),"No Chainlink forecast yet");has(show("overview/yesterday",d,{coin:"ETH"}),"The first check for Ethereum");
has(show("overview",d),'data-coin="SOL"');has(show("results",d,{coin:"SOL"}),"No Solana results yet");has(show("results/all",d,{coin:"ETH"}),"77%");has(show("results",d,{coin:"ETH",h:"1h"}),"No results yet");has(show("results",d,{coin:"HYPE"}),"No Hyperliquid results yet");
d.page.more.ETH.forecasts.latest.origin_utc="2026-12-24T09:00:00Z";has(show("overview",d,{coin:"ETH"}),"No forecast now");
""")


def test_the_push_of_each_type_adds_up_to_the_mood_of_each_ai():
    node(r"""
const d=make(),r=recap("grok",{score:-2,weight:40}).recap;r.sections={crypto:{score:-2,weight:40},macro:{score:1,weight:30},micro:{score:0,weight:20},geopolitics:{score:2,weight:10}};r.coins.ETH={score:1,own_weight:50};
const sum=(c,ks)=>ks.reduce((a,k)=>a+push(r,k,c),0),K=Object.keys(TYPES);
assert(Math.abs(sum("BTC",K)+.3)<1e-9&&Math.abs(sum("ETH",[...K,"own"])-(-.15+.5))<1e-9);
for(const k of K)Object.assign(d.news.rows[0].recap.sections[k],{});
d.news.rows[0].recap.sections={...d.news.rows[0].recap.sections,macro:{score:-2,weight:80,links:[],facts:["Rates rise."]}};
const h=show("news",d,{open:["news-macro"]});has(h,"Macro pushes the price down","Strong push down","the AIs disagree","Rates rise.",'data-grp="news-macro" open','class="who ChatGPT"','class="who Grok"');
for(const n of ["Macro","Geopolitics","Coins","Micro"])has(h,"<b>"+n+"</b>");
""")


def test_etf_day_view_needs_the_private_numbers():
    node(r"""
const d=make();d.page.etf={BTC:{weeks:[["2026-12-14",-905.4]],months:[]}};
const w=show("news/etf",d,{period:"days"});has(w,"during the week of 14 Dec","Each day, and the source");not(w,">Day<");
const h=show("news/etf",d,{period:"days",etf:{BTC:[["2026-12-22",-174],["2026-12-23",146]]}});has(h,">Day<",">Week<","+$146M","Money came in on Wed","23 Dec","1 of the last 2 days","Only days with trading","next morning",'href="https://cryptoetf.today"');not(h,"undefined","NaN");
has(show("news/etf",d,{coin:"ETH",period:"days",etf:{BTC:[["2026-12-23",146]]}}),"No ETH ETF numbers yet");
d.page.etf={};has(show("news/etf",d,{period:"weeks",etf:{BTC:[["2026-12-23",146]]}}),"+$146M");
""")


def test_etf_numbers_for_each_coin_and_period():
    node(r"""
has(show("news/etf"),"No BTC ETF numbers yet");
const d=make();d.page.etf={ETH:{weeks:[["2026-12-07",77.4],["2026-12-14",-274.3]],months:[["2026-11-01",-1500]]}};
has(show("news/etf",d,{coin:"ETH",period:"weeks"}),"Money left during the week of 14 Dec","1 of the last 2 weeks","−$274M","−$1.5B",'href="https://cryptoetf.today"');
has(show("news/etf",d,{coin:"ETH",period:"months"}),"Money left during November");has(show("news/etf",d,{period:"weeks"}),"No BTC ETF numbers yet");
d.page.etf.ETH.months=[["2026-11-01",95.5]];has(show("news/etf",d,{coin:"ETH",period:"months"}),"Money came in during November");
for(const v of [0,0.04,-0.04]){d.page.etf.LINK={weeks:[["2026-12-07",-0.5],["2026-12-14",v]],months:[]};const z=show("news/etf",d,{coin:"LINK",period:"weeks"});has(z,"Almost no money in or out during the week of 14 Dec",'class="ar NEUTRAL"','class="big ">$0.0M');assert.equal(/[+−]\$0\.0M|Money came in during|Money left during/.test(z),false);}
d.page.etf.ETH.months=[];has(show("news/etf",d,{coin:"ETH",period:"months"}),"the week of 14 Dec");const h=show("news/etf",d,{coin:"ETH",period:"weeks"});assert.equal(/NaN|undefined|—/.test(h),false);
""")


def test_results_never_claim_that_the_forecast_works():
    node(r"""
has(show("results"),"days with at least","within 3% of the forecast price","<b>2/2</b>","<b>2<small> of 2</small></b>");not(show("results"),"test model","Maths","Model 1","✓","✕");
const m=make(),far={call:"UP",move_pct:-2,right:true},near={call:"DOWN",move_pct:-.9,right:false},miss={call:"DOWN",right:false};
m.page.results["24h"]={...res,days:[{...res.days[0],chronos:near,timesfm:far,maths:miss,m1:{call:"DOWN",right:true}},{...res.days[1],chronos:far,timesfm:far,maths:miss}]};
const w=show("results",m);has(w,"<b>1<small> of 2</small></b>",'class="o g" role="img" aria-label="Chronos, 22','class="o r" role="img" aria-label="TimesFM, 22','aria-label="Model 1, 23 Dec: no forecast"',"Maths and Model 1");not(w,"undefined","NaN","✓","✕");
for(const[h,margin,n]of[["1h",".5",0],["4h","1",0],["24h","3",2]]){const z=show("results",make(),{h});has(z,"within "+margin.replace(/^\./,"0.")+"% of the forecast price","<b>"+n+"<small> of 2</small></b>");}const h=show("results/all");has(h,"Too early to say","only 2 days","60%","40%","ahead","90 of 100 times");
const d=make();d.page.results["24h"].days_checked=40;d.page.results["1h"]={...res,right:{chronos:30,timesfm:1,simple:40}};
has(show("results/all",d),"the forecast is not proven","behind");not(show("results/all",d),"Too early");
""")


def test_status_shows_every_problem():
    node(r"""
has(show("status"),"Yes, all good","24 of 24");
const c=(f,t=now)=>{const d=make();f(d);return show("status",d,{},t);};
has(c(()=>{},O+3*HOUR),"No, something stopped","Bitcoin price, Chronos forecast");
has(c(d=>{d.page.forecasts.latest.models.chronos={};}),"No, something stopped","Look at: Chronos forecast.");
has(c(d=>{d.news.rows[1].status="stale";}),"with a small problem","Look at: Grok news recap.");
has(c(d=>{d.sources.rows.push(src("gold",{status:"stale",reason:"Too old"}));}),"with a small problem","1 with a problem");
has(c(d=>{d.sources.rows.push(src("vix",{status:"stale",reason:"No data yet"}));}),"Yes, all good","1 wait for first data");
has(c(d=>{d.page.updates[3]=false;}),"23 of 24");
""")


def test_a_missing_or_unknown_backup_is_never_good():
    node(r"""
const b=at=>show("status",make(),{backup:at}),D=Date.parse("2026-12-24T07:14:00Z");
const fine=b(D);has(fine,"Yes, all good","Weekly backup","Last good backup: 24 Dec");not(fine,"Missing");
has(b(now-8*DAY),"Yes, all good");
for(const at of [now-8*DAY-1,now-30*DAY])has(b(at),"with a small problem","Look at: Weekly backup.","Last good backup:","Missing");
has(b(null),"with a small problem","No good backup found","Missing");
for(const at of [undefined,NaN,now+DAY])has(b(at),"with a small problem","We cannot check it now","Not known");
""")


def test_sources_are_grouped_by_type_and_a_broken_check_is_never_good():
    node(r"""
const d=make();d.sources.rows=[src("oil"),src("gold",{status:"stale",reason:"Too old"}),src("geopolitics"),src("brand_new"),src("sosovalue",{status:"stale"}),src("cryptoslate",{status:"stale",reason:"Too old"})];
const h=show("status/sources",d,{open:["Macroeconomy"]});has(h,"3 of 4 work","Macroeconomy","1 of 2","P · Too old","Geopolitics","Other","brand_new",'data-grp="Macroeconomy" open');not(h,"sosovalue","cryptoslate",'data-grp="Geopolitics" open');
for(const f of [d=>{d.sources.checked_at="2026-12-24T12:00:00Z";},d=>{d.sources.checked_at="bad";},d=>{d.sources.error="HTTP 503";},d=>d.sources.rows.forEach(r=>{r.status="fine";})]){const d=make();f(d);const h=show("status/sources",d);has(h,"0 of 2 work");not(h,">Works<");}
""")


def test_the_overview_menu_is_first_on_each_of_its_pages():
    node(r"""
const menu='<div class="tabs "><button data-sub="forecast"';
for(const k of Object.keys(SUB.overview))for(const c of["BTC","LINK"]){const h=show("overview/"+k,make(),{coin:c});assert(h.startsWith(menu),k);assert.equal(h.split(menu).length,2,k);has(h,'data-sub="'+k+'" aria-pressed="true"');}
const f=show("overview");has(f,"My portfolio");not(f,"average price");not(show("overview/yesterday"),"My portfolio");not(show("overview/montecarlo"),"My portfolio");
has(show("overview/dca"),"My average price (DCA)","Add my files",'data-go="settings"');
const file={revolut:{type:"revolut",n:1,rows:[["2026-05-01T00:00:00","LINK",2,20]]}};
has(dcaPage({pf:file,px:null},now),"Loading prices");has(dcaPage({pf:file,px:null,pxError:true},now),"cannot get the prices");
has(dcaPage({pf:{revolut:{...file.revolut,rows:[]}},px:null},now),"no coins in your files");
""")


def test_the_tiles_of_the_overview_are_open_at_the_start():
    assert 'open:["pf","move"]' in HTML and HTML.count('data-grp="pf"') == HTML.count('data-grp="move"') == 1


def test_text_from_outside_cannot_add_html_or_unsafe_links():
    node(r"""
const x='<img src=x onerror=alert(1)>',d=make();d.news.rows=[recap("chatgpt",{title:x,simple:x,links:["javascript:alert(1)","https://ok.example/\"><img>","http://a.example"]})];
d.news.rows[0].recap.events[0].name=x;d.sources.rows=[src(x,{provider:x,status:"stale",reason:x})];
for(const p of ["news/today","news/calendar","status/summary","status/sources"]){const h=show(p,d);not(h,"<img","javascript:","http://");}
has(show("news",d),"https://ok.example/");
""")


def test_every_source_has_a_name_and_exactly_one_type():
    if not shutil.which("node"):
        raise unittest.SkipTest("node is not installed")
    out = subprocess.run(["node", "-"], input=LOGIC + "console.log(JSON.stringify([Object.keys(SOURCE_NAMES),Object.values(SOURCE_TYPES).flat(),RETIRED]))",
                         capture_output=True, text=True, timeout=60).stdout
    names, typed, retired = json.loads(out)
    assert sorted(names) == sorted(typed) and len(typed) == len(set(typed)) and not set(retired) & set(typed)
    assert {*SIGNALS, *FREE_SIGNALS, *V1_NEW} - set(retired) <= set(typed)


def load_tests(loader, tests, pattern):
    """CI also runs this file with unittest, before pytest is installed."""
    return unittest.TestSuite(unittest.FunctionTestCase(f) for n, f in sorted(globals().items()) if n.startswith("test_"))


def test_the_live_price_continues_the_line_inside_the_forecast():
    node(r"""
const d=make(),live={BTC:Array.from({length:60},(_,i)=>[O-20*60000+i*60000,49000+i])},blue=h=>h.match(/<polyline points="([^"]+)"[^>]*stroke="#22d9f5"/)?.[1].split(" ")||[];
d.page.forecasts.latest.models.chronos["1h"].prices=[48000,48300,48500,48700,48900,49100,49200,49300,49500];
const a=show("overview/forecast",d,{h:"1h"}),b=show("overview/forecast",d,{h:"1h",live});
// Without the live price there is one point. With it there is one for each of the 39 minutes until now, and none in the future.
assert.equal(blue(a).length,0);assert.equal(blue(b).length,40);has(b,"As expected","$49,059");
const X=blue(b).map(p=>Number(p.split(",")[0]));assert(X.every((x,i)=>!i||x>X[i-1])&&X.at(-1)<306);
// The minutes take the place of few points, and a newer hourly point after them stays.
assert.deepEqual(withLive([[1,5],[3,6],[9,7]],[[2,1],[3,2],[4,3]],20),[[1,5],[2,1],[3,2],[4,3],[9,7]]);
// Broken live data changes nothing.
for(const x of[[["a",1]],[[O+60000,NaN]],[[O+60000,-5]],[null],[[now+60000,5]]])assert.equal(show("overview/forecast",d,{h:"1h",live:{BTC:x}}),a);""")


def test_the_backup_time_is_the_end_of_a_good_run():
    node(r"""
const R=(o={})=>({status:"completed",conclusion:"success",run_started_at:"2026-12-20T03:43:00Z",updated_at:"2026-12-20T03:51:00Z",...o}),T=x=>Date.parse(x);
assert.equal(backupEnd([R()]),T("2026-12-20T03:51:00Z"));
assert.equal(backupEnd([R({conclusion:"failure"}),R({status:"in_progress"}),null]),null);assert.equal(backupEnd([]),null);
// A run that GitHub changed days later does not make the backup look new.
assert.equal(backupEnd([R({updated_at:"2026-12-24T03:51:00Z"})]),T("2026-12-20T03:43:00Z"));assert(Number.isNaN(backupEnd([R({run_started_at:"x"})])));""")


def test_the_page_data_is_downloaded_one_at_a_time_and_each_minute_only_when_a_forecast_is_due():
    read = SCRIPT[SCRIPT.index("let reading=null;"):SCRIPT.index('document.addEventListener("click"')]
    timers = SCRIPT[SCRIPT.index('document.addEventListener("visibilitychange"'):SCRIPT.rindex("load();")]
    node(r"""
let data=null,loaded=false,clock_=0,side=0,shown;const open=[],each={},document={visibilityState:"visible",addEventListener:(_,f)=>shown=f};
const draw=()=>{},loadLive=()=>{},loadBackup=()=>side++,loadEtf=()=>{},loadMuse=()=>{},loadFoufi=()=>{},loadHugo=()=>{},loadLevels=()=>{},loadTech=()=>{},loadZoom=()=>{},loadMc=()=>{},loadStocks=()=>{},loadRotation=()=>{},loadSocial=()=>{},loadPrices=async()=>side++,setInterval=(f,ms)=>each[ms]=f;
Date.now=()=>clock_;const fetch=(u,o)=>{assert(o.signal instanceof AbortSignal);return new Promise((ok,no)=>open.push({ok:v=>ok({ok:true,json:async()=>v}),no}));};
const rest=()=>new Promise(r=>setImmediate(r));
""" + read + timers + r"""
(async()=>{
 const old=make(),fresh_=make();old.n=1;fresh_.n=2;
 load();clock_=O+HOUR+12*60000;each[60000]();each[300000]();shown();await rest();
 assert.strictEqual(open.length,1);            // the first answer is slow: no second download starts
 data=make();each[60000]();assert.strictEqual(open.length,1);
 open[0].ok(old);await rest();await rest();assert.strictEqual(data.n,1);
 const s=side;each[60000]();assert(open.length===2&&side===s); // a new download, without the backup and the portfolio
 open[1].no(new Error("slow"));await rest();await rest();assert.strictEqual(data.n,1); // the last good data stays
 each[60000]();assert.strictEqual(open.length,3);open[2].ok(fresh_);await rest();await rest();assert.strictEqual(data.n,2);
 for(const[m,n]of[[11,3],[30,3],[45,3],[29,4]]){clock_=O+HOUR+m*60000;each[60000]();assert.strictEqual(open.length,n,"minute "+m);}
})();""")


def test_the_3_month_trend_says_that_it_is_not_proven_and_uses_the_numbers_of_the_protocol():
    from research import trend_3m
    weights = {k: int(w) for k, w in re.findall(r"(\w+):\[(\d+),", HTML.split("const PUSH={")[1].split("};")[0])}
    assert weights == {k: round(100 * v[0]) for k, v in trend_3m.SOURCES.items()}
    text = (Path(__file__).resolve().parents[1] / "docs/trend-3m-protocol-v1.md").read_text()
    up, flat, down = (tuple(int(x.replace(",", "")) for x in re.search(rf"\| {n} \| ([\d,]+) \| (\d+)% \|", text).groups()) for n in ("Probably up", "Not clear", "Probably down"))
    normal = 61  # the script gives 61.3% (1,920 of 3,133 days); from the rounded shares of the text it is 61.6%
    assert abs(sum(n * p for n, p in (up, flat, down)) / sum(n for n, _ in (up, flat, down)) - normal) < 1
    for want in (f'"higher",{up[1]},{normal},', f'"lower",{100 - down[1]},{100 - normal},', f'"higher",{flat[1]},{normal},'):
        assert want in HTML
    node(r"""
const T=(call,score,push={},day="2026-12-23")=>{const d=make();d.page.trend={day,score,call,push:{dollar:0,rate2y:0,tension:0,usdt:0,btc:0,...push}};return d;},P="overview/trend";
const down=T("DOWN",-.45,{dollar:-1,btc:-1}),h=show(P,down);
has(h,"Probably down","Signal: 45 of 100 points","lower</b> 3 months later in <b>70%","Normal is 39%","Goes up strongly","Goes down strongly","not proven yet","18 separate cases","Coin Metrics","Data up to 23 Dec");
assert(h.match(/<i><\/i>/g).length===7&&h.match(/<i class="o">/g).length===3);
not(h,">Test<");const m=show("overview",down);has(m,'data-sub="trend"');not(m,"next 3 months","Probably down"); // only on its own tab
const up=show(P,T("UP",.7,{dollar:1,rate2y:1,tension:1}));has(up,"Probably up","Signal: 70 of 100 points","79%","Normal is 61%","Much lower than usual");
const flat=show(P,T("NONE",0));has(flat,"Not clear","55%");not(flat,"Signal:",'class="dn"');
not(show("overview",down,{coin:"ETH"}),"next 3 months");
// Missing, too old, from the future or broken: no trend on both pages.
for(const d of [make(),T("DOWN",-.45,{},"2026-12-19"),T("DOWN",-.45,{},"2026-12-25"),T("DOWN",-.45,{},"bad"),T("<img>",-.45),T("DOWN","x"),T("DOWN",-2),T("DOWN",-.45,{usdt:"<img>"})]){has(show(P,d),"No 3-month trend now","not proven yet");not(show(P,d),"<img>");not(show("overview",d),"next 3 months","This page has a problem");}
has(show(P,T("DOWN",-.45,{},"2026-12-21")),"Probably down");
""")


def test_the_unusual_move_shows_its_reason_for_24_hours_and_never_unsafe_or_wrong_data():
    from models.move_alerts import DURATIONS, TYPES, WORDS
    node("const KINDS=" + json.dumps(TYPES) + ",TAGS=" + json.dumps([*WORDS, *DURATIONS]) + r""";
assert.deepEqual(Object.keys(MOVE_TYPE),KINDS.filter(t=>t!=="none"));assert.deepEqual(Object.keys(MOVE_TAG).sort(),[...new Set(TAGS)].filter(t=>t!=="unknown").sort());
const M=(o={})=>{const d=make();d.move={alert_utc:"2026-12-24T14:20:00Z",stage:"update",price_before:50000,price_alert:48300,move_pct:-3.4,move_start_utc:"2026-12-24T13:30:00Z",reason:"New tariffs.",news_type:"political_threat",words_or_decision:"words",duration:"short",event_utc:"2026-12-24T12:00:00Z",sources:[{name:"Example News",url:"https://example.com/a",published_utc:"2026-12-24T12:10:00Z"}],...o};return d;};
const h=show("overview",M());
has(h,"Unusual move","−3.4% in 1 hour","$50,000 → $48,300","Probable reason","New tariffs.","Only words","Short term: 1 to 24 hours","Political threat","1 hour 30 minutes after the news",'href="https://example.com/a" target="_blank" rel="noopener noreferrer"',"1 source","It can be wrong","of the move stayed",">Test<");
assert(h.indexOf('class="four"')<h.indexOf("Unusual move")&&h.indexOf("Unusual move")<h.indexOf("Bitcoin in the next 24 hours"));
// The forecast itself is the same with and without the card.
assert.equal(h.replace(/<details class="card mv .*?<\/details>/s,""),show("overview",make()));
has(show("overview",M(),{open:["move"]}),'data-grp="move" open');
const none={reason:null,news_type:undefined,sources:undefined,event_utc:undefined};
has(show("overview",M(none)),"No clear reason found");has(show("overview",M({...none,stage:"first"})),"Looking for the reason");has(show("overview",M({...none,stage:"first"}),{},now+3*HOUR),"No clear reason yet");
has(show("overview",M({event_utc:null})),"The move starts","Political threat");not(show("overview",M({event_utc:null})),"after the news");
has(show("overview",M({words_or_decision:"unknown",duration:"unknown"})),"New tariffs.");
// Other pages, other coins, old, future or wrong data: no card.
not(show("overview",M(),{coin:"ETH"}),"Unusual move");not(show("overview/yesterday",M()),"Unusual move");
// The same card from Muse's own door: the newer alert counts, then its final answer. A bad one never hides a good one.
const V=M().move,late={...V,alert_utc:"2026-12-24T14:40:00Z",reason:"From the door."},via=(move,d=make())=>show("overview",d,{muse:{move}});
has(via(V),"New tariffs.");has(via(late,M()),"From the door.");has(via({...late,alert_utc:"2026-12-24T14:10:00Z"},M()),"New tariffs.");
has(via({...V,stage:"first",reason:null},M()),"New tariffs.");has(via({...V,reason:"From the door."},M({stage:"first",reason:null})),"From the door.");
for(const bad of[null,"x",{},{alert_utc:"x"}])assert.equal(via(bad,M()),show("overview",M()));not(via({...V,reason:"<img src=x>"}),"<img");
for(const o of[{alert_utc:"2026-12-23T15:39:00Z",move_start_utc:"2026-12-23T15:00:00Z"},{alert_utc:"2026-12-24T16:20:00Z"},{alert_utc:"x"},{move_start_utc:"2026-12-24T14:30:00Z"},{price_before:0},{price_alert:"<img>"},{move_pct:3.4},{move_pct:-1},{move_pct:null}])not(show("overview",M(o)),"Unusual move","<img>","This page has a problem");
// Unsafe text is only text, and an unsafe link is no source.
const x='<img src=x onerror=alert(1)>',b=show("overview",M({reason:x,sources:[{name:x,url:"https://ok.example/a",published_utc:"2026-12-24T12:10:00Z"},{name:"b",url:"javascript:alert(1)",published_utc:"2026-12-24T12:10:00Z"}]}));not(b,"<img","javascript:");has(b,"&lt;img","1 source");
has(show("overview",M({sources:[{name:"b",url:"javascript:alert(1)",published_utc:"2026-12-24T12:10:00Z"}]})),"No clear reason found");
has(show("help"),"What is an unusual move?");
""")


def test_the_private_etf_days_disappear_when_the_login_is_no_longer_valid():
    part = SCRIPT[SCRIPT.index("let etfAsk=0;"):SCRIPT.index("// The price of each minute since")]
    start = SCRIPT[SCRIPT.index('window.addEventListener("hashchange"'):].split("\n")[0]
    node(r"""
(async()=>{
const d=make();d.page.etf={BTC:{weeks:[["2026-12-14",-905.4]],months:[]}};
const ui={...UI,period:"days"},asked=[],on={},window={addEventListener:(k,f)=>{on[k]=f;}},loadLive=()=>{},loadLevels=()=>{},loadTech=()=>{},loadZoom=()=>{},loadMc=()=>{},loadStocks=()=>{},loadRotation=()=>{},loadSocial=()=>{};let location={hash:"#news/etf"},screen="";
const draw=()=>{screen=view(d,route(location.hash),ui,now);},fetch=u=>new Promise((ok,no)=>asked.push({u,ok,no})),rest=()=>new Promise(r=>setTimeout(r,0));
const good={ok:true,json:async()=>({BTC:[["2026-12-23",146]]})};
""" + part + start + r"""
const see=async()=>{const p=loadEtf();asked.at(-1).ok(good);await p;has(screen,"+$146M",">Day<");};
await see();assert.equal(asked[0].u,"private/etf-days");
for(const end of [a=>a.ok({ok:false,status:403}),a=>a.no(new TypeError("login page")),a=>a.ok({ok:true,json:async()=>{throw new SyntaxError("html");}}),a=>a.ok({ok:true,json:async()=>({error:"x"})})]){
 await see();const n=asked.length,p=loadEtf();assert.equal(asked.length,n+1);end(asked.at(-1));await p;assert.equal(ui.etf,null);not(screen,"146",">Day<");has(screen,"during the week of 14 Dec");}
await see();const slow=loadEtf(),a=asked.at(-1),next=loadEtf();asked.at(-1).ok({ok:false,status:403});await next;a.ok(good);await slow;not(screen,"146"); // an old answer never comes back
await see();location={hash:"#overview"};on.hashchange();assert.equal(ui.etf,null);location={hash:"#news/etf"};on.hashchange();not(screen,"146"); // the page opens without them until the new check
asked.at(-1).ok(good);await rest();await rest();has(screen,"+$146M");
})().catch(e=>{console.error(e);process.exit(1);});
""")


def test_the_two_muse_cards_show_only_checked_and_fresh_entries_and_change_no_forecast():
    from models.muse_cards import TOPICS
    node("const KINDS=" + json.dumps(TOPICS) + r""";
assert.deepEqual(Object.keys(TOPIC),KINDS);
const E=(o={})=>({time_utc:"2026-12-30T19:00:00Z",all_day:false,importance:2,name:"Notes of the US central bank",why:"Shows what it thinks.",url:"https://www.federalreserve.gov/a",...o});
const V=(o={})=>({said_utc:"2026-12-24T08:10:00Z",who:"US government",text:"New taxes could start.",words_or_decision:"words",topic:"trade",source:"Example News",url:"https://example.com/a",published_utc:"2026-12-24T08:20:00Z",...o});
const D=(events,voices,posted="2026-12-24T09:00:00Z")=>{const d=make();d.muse={events:{posted_at:posted,rows:events},voices:{posted_at:posted,rows:voices},last:null};return d;};
const C="news/calendar",N="news/today";
let h=show(C,D([E(),E({time_utc:"2026-12-31T00:00:00Z",all_day:true,importance:1,name:"US markets are closed"})],[]));
has(h,"Next 7 days","Notes of the US central bank","Thu, all day","31<em>Dec</em>","Medium","Low",'href="https://www.federalreserve.gov/a" target="_blank" rel="noopener noreferrer"',"Also found by ChatGPT and Grok","Options end","It does not change the forecast","US interest rate decision");
// The card ends exactly 7 days after the list was posted, for an hour and for a whole day.
for(const[time_utc,all_day,ok]of[["2026-12-31T09:00:00Z",false,1],["2026-12-31T09:00:01Z",false,0],["2026-12-31T00:00:00Z",true,1],["2027-01-01T00:00:00Z",true,0]])(ok?has:not)(show(C,D([E({time_utc,all_day,name:"At the limit"})],[])),"At the limit");
// The same event is not shown twice, and the first event can be some days away.
{const label=g=>{const x=D([E()],[]);x.news.rows[2]=g;return show(C,x).match(/Also found by [^<]*/)[0];}; // the text changes only with a valid Gemini recap
for(const g of [{source:"gemini",status:"stale",reason:"HTTP 502",recap:null},{...recap("gemini"),status:"stale"}])assert.equal(label(g),"Also found by ChatGPT and Grok");
assert.equal(label(recap("gemini")),"Also found by the news AIs");}
const own=D([E({time_utc:"2026-12-25T08:00:00Z",name:"Bitcoin options end"})],[]);h=show(C,own);has(h,"Bitcoin options end","In 16 hours");not(h,"Also found by");
const far=D([E()],[]);far.news={rows:[]};has(show(C,far),"In 6 days");
h=show(N,D([],[V(),V({said_utc:"2026-12-23T16:30:00Z",who:"European Central Bank",words_or_decision:"decision",topic:"interest_rates"})]));
has(h,"Important voices","New taxes could start.","Only words","Real decision","Trade","Interest rates","Bitcoin since then:","Example News ↗","not proof that the news moved it");
assert(h.indexOf("US government")<h.indexOf("European Central Bank"));
// The price since then is our own: 48,000 plus 10 for each quarter of an hour.
const a=48000+68*10,b=48960;has(show(N,D([],[V({said_utc:"2026-12-24T08:00:00Z"})])),pct((b/a-1)*100));
const none=D([],[V()]);none.news={rows:[]};has(show(N,none),"No news recap now","Important voices");
const noPrice=D([],[V()]);noPrice.page.prices=[];has(show(N,noPrice),"New taxes could start.");not(show(N,noPrice),"Bitcoin since then","NaN");
const old=D([],[V()]);old.page.prices=old.page.prices.slice(0,80);not(show(N,old),"Bitcoin since then");
// Old, future, broken or unsafe entries: no card, and the page works.
for(const v of[{said_utc:"2026-12-23T15:00:00Z"},{said_utc:"2026-12-24T16:00:00Z"},{said_utc:"x"},{who:1},{text:null},{topic:"constructor"},{url:"javascript:alert(1)"}])not(show(N,D([],[V(v)])),"Important voices","This page has a problem");
for(const e of[{time_utc:"2026-12-24T15:00:00Z"},{time_utc:"2027-01-20T15:00:00Z"},{time_utc:"x"},{importance:9},{name:null},{why:1},{url:"http://a.example"}])not(show(C,D([E(e)],[])),"Next 7 days","This page has a problem");
for(const m of[null,{},{events:null,voices:3},{events:{posted_at:"x",rows:[E()]},voices:{rows:"x"}},{events:{posted_at:"2026-12-24T09:00:00Z",rows:[null]},voices:{rows:[null]}}]){const d=make();d.muse=m;for(const p of[C,N])assert.equal(show(p,d),show(p,make()));}
// Muse can also write through its own door: for each card, the newer list counts.
const both=D([E()],[V()]),door={events:{posted_at:"2026-12-24T10:00:00Z",rows:[E({name:"From the door"})]},voices:{posted_at:"2026-12-24T08:59:00Z",rows:[V({text:"Older text."})]}};
has(show(C,both,{muse:door}),"From the door");not(show(C,both,{muse:door}),"Notes of the US");has(show(N,both,{muse:door}),"New taxes could start.");not(show(N,both,{muse:door}),"Older text.");
has(show(N,make(),{muse:door}),"Older text.");has(show(C,both,{muse:{events:{posted_at:"2026-12-24T10:00:00Z",rows:[]}}}),"Options end");not(show(C,both,{muse:{events:{posted_at:"2026-12-24T10:00:00Z",rows:[]}}}),"Next 7 days");
for(const bad of[null,"x",{events:null},{events:{posted_at:"x",rows:[]}},{events:{posted_at:"2026-12-24T10:00:00Z",rows:3}}])assert.equal(show(C,both,{muse:bad}),show(C,both));
const x="<img src=x onerror=alert(1)>";not(show(N,D([],[V({who:x,text:x,source:x})])),"<img");not(show(C,D([E({name:x,why:x})],[])),"<img");
for(const p of["overview","overview/yesterday","results/week"])assert.equal(show(p,D([E()],[V()])),show(p,make()));
""")


def test_the_results_of_events_compare_the_numbers_and_use_our_own_price():
    node(r"""
const R=(o={})=>({time_utc:"2026-12-22T13:30:00Z",name:"US economic growth",real:3.1,expected:2.6,unit:"percent",url:"https://www.bea.gov/a",expected_url:"https://www.reuters.com/a",expected_utc:"2026-12-21T08:00:00Z",...o}),C="news/calendar";
const T=Date.parse("2026-12-22T13:30:00Z"),bars=[];for(let i=-4;i<120;i++)bars.push([T+i*9e5,i<1?50000:i<=96?51000:60000]);
const U=(rows,b=bars)=>({muse:{results:{posted_at:"2026-12-24T10:00:00Z",rows}},btc:{at:0,bars:b}});
let h=show(C,make(),U([R()]));has(h,"What happened","US economic growth","3.1%","2.6%","Higher","Bitcoin 24 hours later:","+2.0%",'href="https://www.bea.gov/a" target="_blank" rel="noopener noreferrer"',"not proof that the event caused it","Expected number and its date: given by Muse, not checked by the app",'<a href="https://www.reuters.com/a" target="_blank" rel="noopener noreferrer">2.6% ↗</a>',"<small>said on ","21 Dec");
for(const expected_utc of[undefined,null,"x","2026-02-30T00:00:00Z"]){const u=show(C,make(),U([R({expected_utc})]));has(u,"2.6%");not(u,"said on","NaN","Invalid");}
{const u=show(C,make(),U([R({expected_url:"javascript:alert(1)"})]));has(u,"2.6%");not(u,"javascript:");}
has(show(C,make(),U([R({real:2.4})])),"Lower");has(show(C,make(),U([R({real:2.6})])),"As expected");has(show(C,make(),U([R({real:-0.4,expected:231.5,unit:"thousand"})])),"−0.4 K","231.5 K");
h=show(C,make(),U([R({expected:null})]));has(h,"not found");not(h,"not checked by the app","Higher","Lower","As expected");
// Less than 24 hours ago, or no price near the time: no number is invented.
has(show(C,make(),U([R({time_utc:"2026-12-24T13:30:00Z"})])),"24 hours later: not yet");
for(const b of[[],undefined,bars.slice(0,60),bars.slice(10)]){h=show(C,make(),{...U([R()]),btc:b&&{at:0,bars:b}});has(h,"US economic growth");not(h,"24 hours later","NaN");}
// Newest first. Old, future, broken or unsafe entries: no card.
h=show(C,make(),U([R({name:"Older one"}),R({time_utc:"2026-12-23T15:00:00Z",name:"Newer one"})]));assert(h.indexOf("Newer one")<h.indexOf("Older one"));
for(const x of[{time_utc:"2026-12-10T13:30:00Z"},{time_utc:"2026-12-29T13:30:00Z"},{time_utc:"x"},{name:1},{real:"3"},{unit:"constructor"},{url:"javascript:alert(1)"}])not(show(C,make(),U([R(x)])),"What happened","This page has a problem");
for(const x of[null,{},{results:null},{results:{rows:"x"}},{results:{rows:[null]}}])assert.equal(show(C,make(),{muse:x}),show(C,make()));
not(show(C,make(),U([R({name:"<img src=x onerror=alert(1)>"})])),"<img");for(const p of["overview","news/today","results/week"])assert.equal(show(p,make(),U([R()])),show(p,make()));
""")


def test_an_arrow_is_shown_only_for_a_clear_direction():
    """Decision 185: up and down 5 points apart, and a middle forecast that goes the same way."""
    node(r"""
const f=(call,up,down,m)=>({...F(call,m),probs:[up,down,1-up-down]});
for(const[x,want]of[[f("DOWN",.3,.47,-.6),"DOWN"],[f("DOWN",.33,.38,-.05),"DOWN"],[f("DOWN",.3301,.38,-.6),"UNCLEAR"],[f("DOWN",.3,.47,.1),"UNCLEAR"],[f("DOWN",.3,.47,-.04),"UNCLEAR"],
 [f("UP",.43,.38,.05),"UP"],[f("UP",.4299,.38,.6),"UNCLEAR"],[f("UP",.5,.3,-.1),"UNCLEAR"],[f("NEUTRAL",.2,.2,0),"NEUTRAL"]])assert.equal(shownCall(x),want,JSON.stringify(x));
for(const[gap,ok]of[[.0499,0],[.04996,0],[.049999,0],[.05,1],[.050001,1],[.0501,1]])for(const low of[.2,.3,.33,.37])for(const c of["UP","DOWN"]){
 const x=c==="UP"?f(c,low+gap,low,.6):f(c,low,low+gap,-.6);assert.equal(shownCall(x),ok?c:"UNCLEAR",c+gap+" "+low);}
assert(!good({...F("UP",1),call:"UNCLEAR"})); // never a call in the data
const both=(c,t)=>{const d=make(),m=d.page.forecasts.latest.models;m.chronos={"24h":c};m.timesfm={"24h":t};return d;},tie=f("DOWN",.366,.369,-.05);
let h=show("overview",both(tie,F("NEUTRAL",-.1)));
has(h,"Direction not clear","↕ −0.1%",'class="ar NEUTRAL"',"Down 37%","Up 37%","TimesFM disagrees");not(h,"Slightly down",'class="ar DOWN"',"▼ −0.1%");
h=show("overview",both(tie,tie));has(h,"TimesFM agrees");not(h,"TimesFM disagrees");
h=show("overview",both(F("DOWN",-.6),tie));has(h,"Slightly down","▼ −0.6%","TimesFM disagrees");
h=show("overview",both(F("DOWN",-2),F("DOWN",-2)));has(h,">Down</div>");
// The check of yesterday is about the range, so it shows no direction call.
const y=make();y.page.forecasts.yesterday.models.chronos["24h"]=tie;const k=show("overview/yesterday",y);has(k,"The price ended inside the range");not(k,"Forecast: Down","Direction not clear");
""")


def test_the_two_test_models_have_their_own_results_card():
    node(r"""
not(show("results/all"),"The two test models");
const t=(n,days)=>({checks:n,days,first_utc:"2026-12-26T18:00:00Z",right:{model:Math.round(n*.41),chronos:Math.round(n*.38),simple:Math.round(n*.37)},in_range:{model:Math.round(n*.81),chronos:Math.round(n*.78)}});
const d=make();d.page.results["1h"]={...res,tests:{maths:t(100,5)}};d.page.results["24h"]={...res,tests:{maths:t(100,40),m1:t(0,0)}};
const a=show("results/all",d,{h:"1h"});has(a,"The two test models","100 checks","41%","38%","37%","81%","78%","Only for 24 hours.","Too few checks to judge.");
has(show("results/all",d,{h:"24h"}),"First result: 26 Dec, after","Too few checks to judge.");
d.page.results["24h"].tests.m1=t(100,30);const z=show("results/all",d,{h:"24h"});not(z,"Too few checks");not(z,"First result");
d.page.results["24h"].tests={maths:t(100,40)};has(show("results/all",d,{h:"24h"}),"No result yet.","Too few checks to judge.");
d.page.results["24h"]={checks:0,tests:{maths:t(100,40),m1:t(0,0)}};has(show("results/all",d,{h:"24h"}),"No results yet","The two test models","First result: 26 Dec");not(show("results/week",d,{h:"24h"}),"The two test models");
for(const h of["1h","4h"]){d.page.results[h]={...res,tests:{maths:t(100,40)}};const y=show("results/all",d,{h});has(y,"Only for 24 hours.");not(y,"Too few checks");}
assert.equal(/NaN|undefined/.test(a+z),false);
""")


def test_the_levels_come_from_finished_days_only():
    # Owner decision 197. The day of now is Thursday 24 December 2026, so last week is 14 to 20 December.
    node(r"""
const days={};for(let i=0;i<=230;i++){const t=Date.parse("2026-12-24T00:00:00Z")-i*DAY;days[dayOf(t)]={h:1000+i,l:900-i,c:i===0?9e9:i<=50?100:200};}
assert.deepEqual(levels(days,now),{a200:175,a50:100,yh:1001,yl:899,wh:1010,wl:890});
delete days["2026-12-10"];const v=levels(days,now);assert.equal(v.a50,null);assert.equal(v.a200,null);assert.equal(v.wh,1010);
delete days["2026-12-23"];assert.equal(levels(days,now).yh,null);
""")


LEVELS = r"""
const C={};for(const c of HELD)C[c]={};let p=50000;
for(let i=0;i<=260;i++){const t=Date.parse("2026-04-08T00:00:00Z")+i*DAY,m=i%2?.02:-.019;p*=1+m;for(const c of HELD){const k={BTC:1,ETH:1.5,LINK:.5,HYPE:1,SOL:1}[c],z=C[c].last||p;C[c].last=c==="BTC"?p:z*(1+k*m);C[c][dayOf(t)]={h:C[c].last*1.01,l:C[c].last*.99,c:C[c].last};}}
const lv={at:now,price:49000,candles:C},live={BTC:[50000,1],ETH:[2000,1],LINK:[10,1]},rows=[["2026-05-01T00:00:00","BTC",.1,4000],["2026-05-01T00:00:00","ETH",1,1500],["2026-05-01T00:00:00","LINK",100,900]];
const pf={revolut:{type:"revolut",rows,n:3,from:"2026-04-10",to:"2026-12-20"}},px={at:now,live,candles:C};
const crowd=(o={})=>({at:"2026-12-24T15:11:00Z",cost:0,cost_rank_pct:58,bets_change_pct:4,bets:1,level:1,calls_per_put:1.31,...o});
const page=(ui={},x=crowd())=>{const d=make();d.page.crowd=x;return show("overview/levels",d,{lv,pf:{},fall:"10",...ui});};
"""


def test_the_levels_page_shows_the_prices_in_order():
    node(LEVELS + r"""
const h=page({pf,px});has(h,"Important Bitcoin prices","This is not a forecast","200-day average","Yesterday, lowest","Last week, highest","Bitcoin now","$49,000","Your average price","$40,000");
const list=[...h.matchAll(/class="lv [^>]*><span>[^<]*<\/span><b>\$([\d,]+)/g)].map(x=>Number(x[1].replace(/,/g,"")));assert.equal(list.length,8);assert.deepEqual(list,[...list].sort((a,b)=>b-a));
not(page(),"Your average price");not(h,"NaN","undefined","null");
has(page({lv:{...lv,price:1}}),"below both averages","falling market");has(page({lv:{...lv,price:9e6}}),"above both averages","rising market");
has(page({lv:undefined}),"Loading prices");has(page({lv:null}),"No prices now");has(page({lv:{...lv,at:now-3*HOUR}}),"No prices now");
""")


def test_the_loss_uses_the_move_of_each_coin_and_never_less_than_bitcoin():
    node(LEVELS + r"""
assert.equal(pull(C,"BTC",now),1);assert(Math.abs(pull(C,"ETH",now)-1.5)<1e-6);assert.equal(pull(C,"LINK",now),1);assert.equal(pull({BTC:C.BTC,ETH:{}},"ETH",now),null);
const h=page({pf,px});has(h,"How much can I lose?","−$900","$8,000 → $7,100","−$500","−$300","−$100","In a crash it can be worse","stay on this device"); // 5,000 BTC, 2,000 ETH, 1,000 LINK
has(page({pf,px,fall:"30"}),"−$2,700");has(page(),"+ Add my portfolio");has(page({pf,px:null}),"Loading prices");
has(page({pf,px:{...px,candles:{BTC:C.BTC}}}),"not enough prices");
""")


def test_the_crowd_card_describes_and_never_gives_a_direction():
    node(LEVELS + r"""
let h=page();has(h,"Is the market crowded?","A little","More money is in open bets","+4.0% since yesterday","1.3 to 1","Higher than on 58%","It does not tell the direction");
has(page({},crowd({level:0,bets:0,bets_change_pct:0})),">No</div>","The bets look normal");
has(page({},crowd({level:4,cost:2,bets:2,bets_change_pct:12})),">Yes</div>","Buyers pay more than normal","Rising fast");
has(page({},crowd({level:2,cost:-2,bets:0,bets_change_pct:-5})),"Traders pay to bet on a fall","Very low","Falling");
h=page({},crowd({level:null,bets:null,bets_change_pct:null}));has(h,"Not enough data yet","after one day");not(h,"A little","Open bets</");
for(const x of[null,{},crowd({at:"2026-12-24T10:00:00Z"}),crowd({cost:7}),crowd({cost_rank_pct:null})])has(page({},x),"No data now");
not(page({},crowd({calls_per_put:null})),"Options, for information");
""")


FOUFI = r"""
const V=(o={})=>({id:"abcdefghij1",at:now-3*HOUR,score:1,reason:"Whales buy.",frame:"days",summary:"A green day.",levels:[{price:47000,kind:"support",t:570},{price:90000,kind:"target",t:3725}],coins:{ETH:{score:-1,note:"Weak."},LINK:{score:0,note:null}},macro:{lean:"bearish",text:"High rates."},stocks:null,companies:{lean:null,text:"A chip maker."},waits:{name:"Chip law",status:null},...o});
const Y=(o={})=>({foufi:{morning:V({at:now-9*HOUR}),evening:V(),week:null,month:null,...o}}),FILM=(film,o)=>({...Y(o),film});
"""


def test_foufi_is_a_part_of_the_news_with_each_type_of_video():
    node(FOUFI + r"""
const h=show("news/foufi",make(),FILM("evening",));assert(h.startsWith('<div class="tabs "><button data-sub="today"'));has(h,'data-film="evening" aria-pressed="true"','class="gauge"');assert.equal(show("news/foufi",make(),Y()),h);assert.equal(show("foufi/evening",make(),Y()),h); // the newest video opens first, also from an old link
has(h,"Today, ","For Bitcoin, next days","Whales buy.","A green day.","Should hold","$47,000","His target","$90,000","Bitcoin now","▶ 9:30","&t=570s","▶ 62:05","▼ Bad","Weak.","Economy and politics","High rates.","A chip maker.","What he waits for","Chip law","The opinion of one person","not</b> change the forecast");
not(h,"Stock market","undefined","null","SOL");assert(h.indexOf("$90,000")<h.indexOf("Bitcoin now")&&h.indexOf("Bitcoin now")<h.indexOf("$47,000"));
{const x=show("news/foufi",make(),FILM("evening",{evening:V({levels:[{price:47500,kind:"resistance",t:9},{price:50000,kind:"support",t:9}]})}));has(x,"Already passed","Did not hold");not(x,"Hard to pass","Should hold");} // the price has moved since the video
has(show("news/foufi",make(),FILM("week",)),"No video of the week now");has(show("news/foufi",make(),FILM("month",)),"end of a month");has(show("news/foufi",make(),{}),"Loading");has(show("news/foufi",make(),{foufi:null}),"cannot read the videos");
not(show("news/foufi",make(),FILM("evening",{evening:V({at:now+DAY})})),"Whales buy."); // a video of the future is a fault
not(show("news/foufi",make(),FILM("evening",{evening:V({reason:"<img src=x>",summary:"<b onclick=1>",waits:{name:"<i>",status:"<i>"},coins:{ETH:{score:0,note:"<img>"}},macro:{lean:"bullish",text:"<img>"}})})),"<img","<b onclick","<i>");
assert.equal(newestFoufi(Y().foufi,now),"evening");assert.equal(newestFoufi(null,now),undefined);
""")


def test_foufi_page_of_a_video_with_the_detailed_reading():
    node(FOUFI + r"""
const X=(o={})=>({views:[{frame:"days",score:0},{frame:"months",score:2}],own:"He waits.",levels:[{price:90000,kind:"target",t:600,frame:"weeks"},{price:47500,kind:"resistance",t:9,frame:"days"},{price:47000,kind:"support",t:570,frame:"days"},{price:40000,kind:"invalidation",t:5,frame:null}],plan:{if:"It breaks.",then:"It rises.",wrong:null},quote:{text:"C'est beaucoup",t:62},coins:[{coin:"ETH",score:0,reason:"Weak.",t:12},{coin:"ZEC",score:null,reason:null,t:3725}],drivers:[{type:"geopolitics",effect:"up",lasts:"weeks",text:"A veto."},{type:null,effect:null,lasts:null,text:"Other."}],markets:[{name:"Gold",effect:"none"}],events:[{date:new Date(now+3*DAY).toISOString().slice(0,10),text:"Next law."},{date:"2020-01-01",text:"Old law."}],...o});
const P=(o,ui={})=>show("news/foufi",make(),{...FILM("evening",{evening:V({detail:X(o)})}),...ui}),h=P();
has(h,"What he thinks of Bitcoin","Next days","No clear direction","Next weeks","Not said","Next months","Very good","He waits.","His target","next weeks","$90,000","Already passed","Should hold","His idea is wrong here","▶ 9:30","&t=570s","What he waits for","It breaks.","It rises.","● Unclear","● No view","Weak.","▶ 62:05".replace("62:05","0:12"),"World politics · for weeks","▲ Helps crypto","A veto.","Gold","● No effect","Next law.","C&#39;est beaucoup","not</b> change the forecast","<svg viewBox=\"0 0 360 230\"");
not(h,"undefined","null","NaN","Wrong if","Old law.","In short","This page has a problem");
{const z=P({},{fcoin:"ZEC"});has(z,'data-fcoin="ZEC" aria-pressed="true"',"He gives no reason.","▶ 62:05");not(z,"Weak.");has(P({},{fcoin:"GONE"}),"Weak.");}
const bare=P({own:null,levels:[],plan:null,quote:null,coins:[],drivers:[],markets:[],events:[]});has(bare,"Whales buy.","Watch the video");not(bare,"His Bitcoin prices","What he waits for","Other coins","What moves the market","Dates to watch","In his words","undefined");
const bad="<img src=x>",evil=P({own:bad,plan:{if:bad,then:bad,wrong:bad},quote:{text:bad,t:1},coins:[{coin:"ETH",score:1,reason:bad,t:1}],drivers:[{type:"macro",effect:"up",lasts:"days",text:bad}],markets:[{name:bad,effect:"up"}],events:[{date:"2099-01-01",text:bad}]});not(evil,"<img src=x>");
// The labels of the graph never cover each other and stay inside it, also with twelve prices close together.
const many12=Array.from({length:12},(_,i)=>({price:47000+i*20,kind:"target"})),ty=[...foufiChart([[now-DAY,46000],[now,47000]],many12.slice(0,11),47000,now).matchAll(/<rect x="[\d.]+" y="([-\d.]+)"/g)].map(m=>Number(m[1])).sort((a,b)=>a-b);assert.equal(ty.length,12);assert(ty.every((y,i)=>y>=0&&y<=230-17&&(!i||y-ty[i-1]>=17)),ty.join());
""")


def test_hugo_is_a_part_of_the_news_and_never_of_the_mood():
    node(FOUFI + r"""
const H=o=>({hugo:{video:V({title:"BITCOIN",quotes:[{text:"C'est fini",t:62}],...o})}}),h=show("news/hugo",make(),H());
has(h,'data-sub="hugo"',"Today, ","BITCOIN","For Bitcoin, next days","Whales buy.","A green day.","Should hold","$47,000","Bitcoin now","▶ 9:30","C&#39;est fini","▶ 1:02","▼ Bad","High rates.","Chip law","The opinion of one person","not</b> change the forecast");not(h,"undefined","null","This page has a problem");
has(show("news/hugo",make(),{}),"Loading");has(show("news/hugo",make(),{hugo:null}),"cannot read the video");has(show("news/hugo",make(),{hugo:{video:null}}),"next video");
not(show("news/hugo",make(),H({at:now+DAY})),"Whales buy.");
not(show("news/hugo",make(),H({title:"<img>",reason:"<img>",summary:"<img>",quotes:[{text:"<img>",t:1}],coins:{ETH:{score:0,note:"<img>"}},macro:{lean:"bullish",text:"<img>"},waits:{name:"<img>",status:"<img>"}})),"<img");
const R=(n,calls)=>{const z={calls:0,right:0,up:0,trend:0},x={calls:n,right:1,up:2,trend:0};return{calls,days:{1:{all:{...x,calls},independent:x},7:{all:z,independent:z},30:{all:z,independent:z},90:{all:z,independent:z}}};};
const rec=r=>show("news/hugo",make(),{hugo:{video:V(),record:r}});has(rec(R(3,5)),"His track record","Right 1 of 3","every time: 2 of 3","as before”: 0 of 3","5 calls, some at the same time: counted 3","Too few to tell","No result yet");not(rec(R(40,40)),"Too few to tell","some at the same time");
not(rec(null),"His track record");has(show("news/hugo",make(),{hugo:{video:null,record:R(3,3)}}),"His track record","next video");not(rec(R(3,5)),"undefined","NaN");
for(const p of["overview","news","results"])assert.equal(show(p,make(),H()),show(p));
""")


def test_foufi_is_evaluated_beside_the_two_ais_and_never_part_of_the_mood():
    node(FOUFI + r"""
const a=show("news"),h=show("news",make(),Y()),title=x=>x.match(/<h2>.*?<\/h2>/)[0];has(h,'data-go="news/foufi"',"evening video, today","▲ Good");assert.equal(title(a),title(h));not(a,"Foufi ›");
has(show("news",make(),{...Y(),coin:"ETH"}),"▼ Bad");not(show("news",make(),{...Y(),coin:"HYPE"}),"Foufi ›","This page has a problem"); // he did not speak about this coin
const bars=x=>[...x.matchAll(/<div class="ib">.*?<\/div>/g)].join();assert.equal(bars(a),bars(h)); // the bars of the four types do not change
const type=(x,k)=>x.split('data-grp="news-'+k+'"')[1].split("</details>")[0],e=show("news",make(),{...Y(),coin:"ETH"});
has(type(h,"macro"),"who Foufi","High rates.","▼ Bad");has(type(h,"micro"),"who Foufi","A chip maker.");has(type(h,"crypto"),"who Foufi","Whales buy.","▲ Good");has(type(h,"geopolitics"),"See Macro.");has(type(e,"own"),"Weak.","▼ Bad");
has(show("news",make(),{...Y({evening:V({coins:{}})}),coin:"ETH"}),"morning video"); // the newest video that speaks about the coin
not(h,"not new");const at=t=>show("news",make(),Y({morning:null,evening:V({at:now-t})}));has(at(31*HOUR),"Foufi ›","not new");not(at(73*HOUR),"who Foufi");not(at(-DAY),"who Foufi");
not(show("news",make(),Y({evening:V({reason:"<img>",macro:{lean:"bullish",text:"<img>"},companies:{lean:null,text:"<img>"}})})),"<img");for(const p of["overview","results"])assert.equal(show(p,make(),Y()),show(p));
""")


def test_ai_impact_counts_four_weekly_signs_and_never_guesses():
    node(r"""
const t=Date.parse("2026-12-31T12:00:00Z"),D=864e5,mon=Date.parse("2026-12-21T00:00:00Z"),days=(from,to)=>Array.from({length:100},(_,i)=>{const d=t-(99-i)*D;return[d,d<mon-20*D?from:to];});
const prices={BTC:days(100,110),...Object.fromEntries(["NVDA","AVGO","MSFT","GOOGL","AMZN","META"].map(k=>[k,days(100,90)]))};
const flows=["2026-11-30","2026-12-07","2026-12-14","2026-12-21"].map(x=>[x,100]),d={page:{etf:{BTC:{weeks:flows}}}};
const page=(rot,data=d)=>show("news/ai",data,{rot},t);
const full={prices,real10y:days(2.9,2.7),stables:days(280,290)};
has(page(full),"AI impact","All four signs are there","Week of 21 Dec","Bitcoin +10.0% · AI stocks −10.0%","4 weeks +$400M","10 years: 2.70% · −0.20 in 4 weeks","do <b>not</b> change the forecast");
const none=page({prices:{},real10y:[],stables:[]},{});has(none,"No signs can be read now","Not yet 4 finished ETF weeks in a row");not(none,"NaN","undefined","✓ Yes");
has(page({...full,real10y:days(2.7,2.9)}),"3 of 4 signs");has(page({...full,stables:[]}),"3 of 4 signs · 1 not known");
// An old number is not a number of this week.
has(page({...full,real10y:days(2.9,2.7).filter(p=>p[0]<mon-9*D)}),"1 not known");
// The average is of all six companies: five or four give no sign.
for(const gone of [["META"],["META","AMZN"]]){const h=page({...full,prices:Object.fromEntries(Object.entries(prices).filter(([k])=>!gone.includes(k)))});has(h,"3 of 4 signs · 1 not known","No prices now");not(h,"AI stocks −10.0%");}
has(page(undefined),"Loading the four signs");has(page(null),"No numbers now");
""")


def test_ai_impact_asks_again_after_5_minutes_when_one_series_is_missing():
    load = SCRIPT[SCRIPT.index("async function loadRotation(){"):SCRIPT.index("async function addFiles(")]
    node(r"""
let time=now,answers={},asked=0;Date.now=()=>time;const ui={rot:undefined},location={hash:"#news/ai"},draw=()=>{},once=(k,f)=>f(),HL_URL="x";
const getJson=async()=>[{t:now-DAY,c:"1"}],fetch=async()=>{asked++;return{ok:true,status:200,json:async()=>answers};};
""" + load + r"""
const rate=[["2026-12-23",2.9]],coins=[["2026-12-23",280]];
(async()=>{for(const[x,full]of[[{real10y:rate,stables:null},false],[{real10y:null,stables:coins},false],[{real10y:rate,stables:coins},true]]){
 answers=x;ui.rot=undefined;asked=0;await loadRotation();assert.equal(ui.rot.full,full);assert.equal(ui.rot.real10y.length,x.real10y?1:0);assert.equal(ui.rot.stables.length,x.stables?1:0);
 time+=4*60000;await loadRotation();assert.equal(asked,1);time+=2*60000;await loadRotation();assert.equal(asked,full?1:2);
}})().catch(e=>{console.error(e);process.exit(1);});
""")

