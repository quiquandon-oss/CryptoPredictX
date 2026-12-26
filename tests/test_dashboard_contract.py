"""The browser part of the app page: an open page never keeps an old forecast, and a failed download keeps the last good data."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parents[1] / "site/index.html").read_text(encoding="utf-8").split("<script>")[1].split("</script>")[0]

HARNESS = r"""
const vm=require("node:vm"),assert=require("node:assert/strict");
let muse=null,live=null,asked=[],door=0,videos=0,film=null,now=Date.parse("2026-12-24T15:40:00Z"),fetches=0,answer=null,reads=0,backup={workflow_runs:[]};
class TestDate extends Date{constructor(...a){super(...(a.length?a:[now]));}static now(){return now;}}
const els=new Map(),listeners={},timers={};
const el=id=>{if(!els.has(id)){const e={_h:"",writes:0,dataset:{},textContent:""};Object.defineProperty(e,"innerHTML",{get(){return this._h;},set(v){this._h=v;this.writes++;}});els.set(id,e);}return els.get(id);};
const f=()=>({call:"DOWN",probs:[.3,.5,.2],move_pct:-.6,prices:[1,2,3,4,5,6,7,8,9].map(x=>48000+x)});
const models=()=>({"1h":f(),"4h":f(),"24h":f()});
const good={generated_at:"2026-12-24T15:11:00Z",page:{prices:[],forecasts:{latest:{origin_utc:"2026-12-24T15:00:00Z",price:48000,models:{chronos:models(),timesfm:models()}}}}};
const box={Date:TestDate,URL,Intl,console,location:{hash:""},scrollTo(){},document:{visibilityState:"visible",getElementById:el,addEventListener:(n,c)=>{listeners[n]=c;}},window:{addEventListener:(n,c)=>{listeners[n]=c;}},setInterval:(c,ms)=>{timers[ms]=c;},
 fetch:async(url,o)=>{if(url.includes("hyperliquid")){asked.push(JSON.parse(o.body));if(!live)throw new Error("offline");return{ok:true,json:async()=>live};}if(url==="private/muse"){door++;return{ok:!!muse,status:404,json:async()=>muse};}if(url==="private/foufi"){videos++;if(film?.fail)throw new Error("offline");return film||{ok:false,status:404};}if(url.includes("private-backup")){reads++;return{ok:backup!==500,status:403,json:async()=>backup};}fetches++;if(answer===null)throw new Error("offline");return{ok:answer!==500,status:answer===500?500:200,json:async()=>answer};}};
const settle=()=>new Promise(r=>setImmediate(()=>setImmediate(r))),app=()=>el("app").innerHTML;
(async()=>{
"""


def run(checks: str) -> None:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    code = HARNESS + checks.replace("START", "vm.runInNewContext(" + json.dumps(SCRIPT) + ",box);await settle();") + "\n})().catch(e=>{console.error(e);process.exit(1);});"
    done = subprocess.run(["node", "-"], input=code, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr[-1500:]


def test_an_open_page_drops_an_old_forecast_without_a_new_download():
    run(r"""answer=good;START
assert(app().includes("Slightly down"));assert.equal(fetches,1);
now+=3*3600000;timers[60000]();assert(app().includes("No forecast now")&&!app().includes("Slightly down"));assert.equal(fetches,1);""")


def test_the_door_of_muse_is_asked_only_where_its_cards_are():
    run(r"""answer=good;START
assert.equal(door,1);for(const[hash,n]of[["#news/today",2],["#news/calendar",3],["#news/etf",3],["#results",3],["#status",3],["#overview",4]]){box.location.hash=hash;listeners.hashchange();await settle();assert.equal(door,n,hash);}
assert.equal(fetches,2);""") # one for the data, one for the private ETF numbers


def test_the_foufi_videos_are_read_only_where_they_are_shown():
    run(r"""answer=good;START
assert.equal(videos,0);for(const[hash,n]of[["#news/today",1],["#news/etf",1],["#news/foufi",2],["#results",2],["#overview",2]]){box.location.hash=hash;listeners.hashchange();await settle();assert.equal(videos,n,hash);}
box.location.hash="#news/foufi";listeners.hashchange();await settle();assert(app().includes("We cannot read the videos"));
// Another fault keeps the last summaries. When the login has ended, they go away at once.
const good1={ok:true,status:200,json:async()=>({evening:{id:"abcdefghij1",at:now-36e5,score:1,reason:"Whales buy.",levels:[],coins:{}}})},go=async x=>{film=x;listeners.hashchange();await settle();return app().includes("Whales buy.");};
for(const end of[{ok:false,status:403},{ok:false,status:401},{ok:false,status:0,type:"opaqueredirect"}]){assert(await go(good1));assert(await go({ok:false,status:502}));assert(await go({fail:1}));assert(!await go(end));assert(!await go({fail:1}));}
// The login ends while the page is open: nothing is drawn from memory after a return to the page, and nothing older than 10 minutes.
const to=h=>{box.location.hash=h;listeners.hashchange();return app().includes("Whales buy.");};
assert(await go(good1));assert(to("#news/foufi"));film={ok:false,status:403};to("#overview");await settle();assert(!to("#news/foufi"));await settle();assert(!app().includes("Whales buy."));
assert(await go(good1));film={fail:1};now+=9*60000;assert(to("#news/foufi"));await settle();now+=2*60000;assert(!to("#news/foufi"));await settle();
// The page stays open and the download never ends: the timer, or the return to the app, removes the summary within 10 minutes.
for(const clear of[()=>timers[60000](),()=>listeners.visibilitychange()]){for(const h of["#news/foufi","#news/today"]){
 to("#news/foufi");assert(await go(good1));film=new Promise(()=>{});to(h);const seen=app();assert(h!=="#news/foufi"||seen.includes("Whales buy."));now+=8*60000;clear();if(h==="#news/foufi")assert(app().includes("Whales buy."));now+=60001;clear();assert(!app().includes("Whales buy.")&&!app().includes("who Foufi"));}}
// The menu opens the newest video.
assert(!el("nav").innerHTML.includes("foufi"));film=good1;to("#overview");await settle();to("#foufi");await settle();assert(app().includes("Whales buy."));""")


def test_the_prices_around_past_events_are_read_only_when_there_are_results():
    run(r"""answer=good;live=[{t:now-9e5,c:"48000"}];box.location.hash="#news/calendar";START
const week=()=>asked.filter(q=>q.req?.interval==="15m");assert.equal(week().length,0);
muse={results:{rows:[{time_utc:"2026-12-23T13:30:00Z",name:"Test event",real:1,expected:null,unit:"percent",url:"https://www.bea.gov/a"}]}};
for(let i=0;i<3;i++){listeners.hashchange();await settle();}
assert.equal(week().length,1);assert.equal(week()[0].req.coin,"BTC");assert.equal(week()[0].req.startTime,now-7*864e5-36e5);assert(app().includes("Test event"));
now+=16*60000;listeners.hashchange();await settle();assert.equal(week().length,2);
now+=16*60000;box.location.hash="#news/today";listeners.hashchange();await settle();assert.equal(week().length,2);""")


def test_the_page_is_not_written_again_when_nothing_changes():
    run(r"""answer=good;START
const n=el("app").writes;timers[60000]();assert.equal(el("app").writes,n);""")


def test_a_failed_download_keeps_the_last_data_and_the_next_one_repairs_it():
    run(r"""START
assert(app().includes("No data now"));
answer=good;listeners.visibilitychange();await settle();assert(app().includes("Slightly down"));
for(const bad of [null,500]){answer=bad;timers[300000]();await settle();assert(app().includes("Slightly down"));}
now+=3*3600000;timers[300000]();await settle();assert(app().includes("No forecast now"));assert.equal(fetches,5);""")


def test_the_backup_is_read_once_an_hour_and_a_failed_read_never_looks_good():
    run(r"""answer=good;backup=500;box.location.hash="#status/summary";START
assert(app().includes("Not known"));assert.equal(reads,1);
backup={workflow_runs:[{status:"completed",conclusion:"success",run_started_at:"2026-12-23T23:50:00Z",updated_at:"2026-12-24T00:10:00Z"}]};now+=300000;timers[300000]();await settle();assert(app().includes("Last good backup: 24 Dec")&&!app().includes("Not known"));assert.equal(reads,2);
timers[300000]();await settle();assert.equal(reads,2);
backup=500;now+=3600000;timers[300000]();await settle();assert.equal(reads,3);assert(app().includes("Last good backup: 24 Dec"));
backup={workflow_runs:[]};now+=3600000;timers[300000]();await settle();assert.equal(reads,4);assert(app().includes("No good backup found")&&app().includes("Missing"));""")


def test_the_price_services_are_asked_once_for_two_files_and_get_nothing_from_a_file():
    run(r"""answer=good;const store={},t0=Date.parse("2026-04-07T00:00:00Z"),day=86400000;let refuse=2;
box.localStorage={getItem:k=>store[k]??null,setItem:(k,v)=>{store[k]=v;},removeItem:k=>{delete store[k];}};box.setTimeout=c=>c();box.TextDecoder=TextDecoder;
const first=box.fetch;box.fetch=async(url,o)=>{if(!/hyperliquid|frankfurter/.test(url)||/"1m"/.test(o?.body))return first(url);asked.push(url+(o?.body||""));if(refuse-->0)return refuse?{ok:false,status:429}:{ok:true,json:async()=>null};const b=o&&o.body&&JSON.parse(o.body);
 return{ok:true,json:async()=>!b?{rates:{"2026-05-08":{USD:1.2,IDR:20000}}}:b.type==="metaAndAssetCtxs"?[{universe:["BTC","ETH","LINK","HYPE","SOL"].map(name=>({name}))},Array(5).fill({markPx:"10",prevDayPx:"9"})]:Array.from({length:262},(_,i)=>({t:t0+i*day,h:"10.1",l:"9.9",c:"10"}))};};
START
const files=[{name:"r.csv",size:9,text:async()=>'Symbol,Type,Quantity,Price,Value,Fees,Date\nLINK,Buy,2,€8.40,€16.80,€0.84,"May 8, 2026, 1:02:03 PM"'},
 {name:"n.csv",size:9,text:async()=>"ID,Type,Date,Description,Amount received,Asset received,Amount sent,Asset sent,Fee,Asset of the fee,USD price of asset received\na,Trade,2026-05-08T10:00:00Z,,3,LINK,30,EURC,,,10"}];
listeners.change({target:{id:"pf",files}});for(let i=0;i<40;i++)await settle();
const saved=JSON.parse(store.cpx_portfolio_v3);assert.equal(saved.revolut.n,1);assert.equal(saved.neverless.n,1);
// Five coins, one rate list and one price list. Two answers were bad and were asked again.
assert.equal(asked.filter(x=>typeof x==="string").length,9);assert(!/2026-05-08|16\.8|8\.4/.test(JSON.stringify(asked)));
assert(app().includes("$49"));""")


def test_the_live_price_is_read_every_minute_and_a_failure_keeps_the_last_prices():
    run(r"""answer=good;live=[{t:now-120000,c:"48100"},{t:now-30000,c:"48200"}];START
assert(app().includes("$48,200"));assert.equal(asked.length,1);assert.equal(asked[0].req.coin,"BTC");
now+=60000;live=null;timers[60000]();await settle();assert.equal(asked.length,2);assert(app().includes("$48,200"));
box.document.visibilityState="hidden";timers[60000]();await settle();assert.equal(asked.length,2);""")
