"""The private part of the app: closed without a valid login, and it never gives more than the last 8 trading days."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1] / "site"
SETUP = r"""
import assert from "node:assert";
import worker,{lastDays,loggedIn} from "%s";
const TEAM="team.cloudflareaccess.com",AUD="a".repeat(64),RSA={name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},make=()=>crypto.subtle.generateKey({...RSA,modulusLength:2048,publicExponent:new Uint8Array([1,0,1])},true,["sign","verify"]);
const good=await make(),other=await make(),b64=x=>Buffer.from(x).toString("base64url"),S=Math.floor(Date.now()/1000);
const pass=async(p={},h={},key=good)=>{const t=b64(JSON.stringify({alg:"RS256",kid:"k1",...h}))+"."+b64(JSON.stringify({iss:"https://"+TEAM,aud:[AUD],exp:S+600,...p}));return t+"."+b64(await crypto.subtle.sign(RSA.name,key.privateKey,Buffer.from(t)));};
const env={ACCESS_TEAM:TEAM,ACCESS_AUD:AUD},jwk={...await crypto.subtle.exportKey("jwk",good.publicKey),kid:"k1"},calls=[];
const D=n=>new Date(Date.now()-n*864e5).toISOString().slice(0,10);const say=(symbol,days,o={})=>new Response("event: message\ndata: "+JSON.stringify({result:{content:[{type:"text",text:JSON.stringify({symbol,windowDays:30,days})}],...o},jsonrpc:"2.0",id:1})+"\n\n",{headers:{"content-type":"text/event-stream"}});let provider=a=>say(a.toUpperCase(),Array.from({length:30},(_,i)=>({date:D(29-i),netFlowUsdM:i+1})));
globalThis.fetch=async(u,o)=>{calls.push([String(u),o]);return String(u).includes("/access/certs")?Response.json({keys:[jwk]}):provider(JSON.parse(o.body).params.arguments.asset);};
const ask=(token,path="/private/etf-days",e=env,method="GET")=>worker.fetch(new Request("https://app.example"+path,{method,headers:token?{"cf-access-jwt-assertion":token}:{}}),e);
"""


def node(checks: str) -> None:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    done = subprocess.run(["node", "--input-type=module", "-"], input=SETUP % (SITE / "_worker.js").as_uri() + checks,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]


def test_only_the_private_address_runs_the_program():
    assert json.loads((SITE / "_routes.json").read_text()) == {"version": 1, "include": ["/private/*"], "exclude": []}


def test_without_a_valid_login_nothing_opens():
    node(r"""
const [a,b,c]=(await pass()).split("."),bad={none:"",text:"x",two:a+"."+b,four:a+"."+b+"."+c+".x",changed:a+"."+b64(JSON.stringify({iss:"https://"+TEAM,aud:[AUD],exp:S+9999}))+"."+c,
 signer:await pass({},{},other),old:await pass({exp:S-1}),noend:await pass({exp:undefined}),early:await pass({nbf:S+900}),app:await pass({aud:["b".repeat(64)]}),team:await pass({iss:"https://evil.cloudflareaccess.com"}),alg:await pass({},{alg:"none"}),kid:await pass({},{kid:"k2"})};
for(const[k,t]of Object.entries(bad)){const r=await ask(t);assert.equal(r.status,403,k);assert(!calls.some(x=>x[0].includes("cryptoetf")),k);}
const ok=await pass();
for(const e of [{},{...env,ACCESS_AUD:""},{...env,ACCESS_TEAM:"evil.com"},{...env,ACCESS_TEAM:undefined}])assert.equal((await ask(ok,"/private/etf-days",e)).status,403);
assert.equal(await loggedIn(new Request("https://x",{headers:{"cf-access-jwt-assertion":ok}}),env),true);
""")


def test_the_owner_gets_eight_days_and_nothing_about_the_owner_leaves():
    node(r"""
const t=await pass(),r=await ask(t),x=await r.json();assert.equal(r.status,200);assert.equal(r.headers.get("cache-control"),"private, no-store");
assert.deepEqual(Object.keys(x).sort(),["BTC","ETH","HYPE","LINK","SOL"]);assert(Object.values(x).every(v=>v.length===8&&v.at(-1)[0]===D(1)));
const p=calls.filter(c=>c[0].includes("cryptoetf"));assert.equal(p.length,5);assert(p.every(c=>c[0]==="https://mcp.cryptoetf.today/mcp"));assert.deepEqual(p.map(c=>JSON.parse(c[1].body).params.arguments.asset).sort(),["btc","eth","hyp","link","sol"]);
assert(p.every(c=>!JSON.stringify(c[1]).includes(t)&&Object.keys(c[1].headers).sort().join()==="accept,content-type")); // no login pass and no key goes to the provider
await ask(t);assert.equal(calls.filter(c=>c[0].includes("cryptoetf")).length,5); // used for 30 minutes
assert.equal((await ask(t,"/private/other")).status,404);assert.equal((await ask(t,"/private/etf-days",env,"POST")).status,405);
""")


def test_the_owner_reads_the_muse_cards_and_nobody_can_write_them_here():
    node(r"""
const t=await pass(),kv={get:async k=>({events:{posted_at:"2026-12-24T10:00:00Z",rows:[1]},voices:null})[k]},e={...env,MUSE:kv};
assert.equal((await ask(null,"/private/muse",e)).status,403);assert.equal((await ask(await pass({aud:["b".repeat(64)]}),"/private/muse",e)).status,403);
const r=await ask(t,"/private/muse",e);assert.equal(r.status,200);assert.equal(r.headers.get("cache-control"),"private, no-store");assert.deepEqual(await r.json(),{events:{posted_at:"2026-12-24T10:00:00Z",rows:[1]},voices:null,move:null,results:null,readings:null});
const L=(h,x)=>({posted_at:"2026-12-24T"+h+":00:00Z",rows:[x]}),all={both:{events:L("11","both"),voices:L("11","both")},events:L("10","old"),voices:L("12","new")};
assert.deepEqual(await (await ask(t,"/private/muse",{...env,MUSE:{get:async k=>all[k]??null}})).json(),{events:L("11","both"),voices:L("12","new"),move:null,results:null,readings:null});
assert.deepEqual((await (await ask(t,"/private/muse",{...env,MUSE:{get:async k=>k==="results"?L("13","r"):null}})).json()).results,L("13","r"));
assert.equal((await ask(t,"/private/muse",e,"POST")).status,405);assert.equal((await ask(t,"/private/muse")).status,404);
assert.equal((await ask(t,"/private/muse",{...env,MUSE:{get:async()=>{throw new Error("inside text")}}})).status,502);
""")


def test_a_provider_fault_never_shows_old_or_wrong_numbers():
    node(r"""
const t=await pass();const one=[{date:D(2),netFlowUsdM:5}];provider=a=>({btc:()=>new Response("inside text",{status:429}),eth:()=>Response.json({wrong:1}),link:()=>say("BTC",one),hyp:()=>say("HYP",one,{isError:true})})[a]();
const r=await ask(t);assert.equal(r.status,502);assert.equal(await r.text(),'{"error":"no numbers now"}');
provider=a=>a==="eth"?Response.json({result:{content:[{type:"text",text:JSON.stringify({symbol:"ETH",days:one})}]}}):new Response("",{status:500});
""" + r"""
const y=await (await ask(t)).json();assert.deepEqual(y,{ETH:[[D(2),5]]});
const now=Date.parse("2026-12-22T09:00:00Z"),f=(date,netFlowUsdM)=>({date,netFlowUsdM});
assert.deepEqual(lastDays([f("2026-12-22",9),f("2026-12-21",0),f("2026-12-20",0),f("2026-12-19",4),f("2026-12-18",3),f("2026-12-17",0),f("2026-12-16",null),f("2026-12-15","7"),f("bad",1),f("2026-12-14",-2)],now),[["2026-12-14",-2],["2026-12-17",0],["2026-12-18",3],["2026-12-19",4]]);
""")


def test_the_owner_reads_the_newest_hugo_summary_and_nothing_wrong_is_shown():
    node(r"""
const t=await pass(),N=Date.now(),H=36e5;
const row=(id,ago,o={},s={})=>({video_id:id.padEnd(11,"_"),published_ts:N-ago*H,title:"Titre",price:49000,summary_json:JSON.stringify({market_summary:"Green.",coins:{BTC:{score:-1,note:"Down."}},evidence:{quotes:[{t:"01:02",fr:"mots exacts"},{t:"x",fr:"sans heure"}],price_levels:[{coin:"BTC",level:47000,kind:"support",t:"09:18"}]},...s}),...o});
let sql;const db=rows=>({prepare:q=>{sql=q;return{bind:()=>({all:async()=>{if(rows)return{results:rows.slice(0,Number(/LIMIT (\d+)$/.exec(q)?.[1]??rows.length))};throw new Error("no such table");}})};}}),e=rows=>({...env,FOUFI:db(rows)}),get=async rows=>(await ask(t,"/private/hugo",e(rows))).json();
assert.equal((await ask(null,"/private/hugo",e([]))).status,403);assert.equal(sql,undefined);
const b=await get([row("new",1,{summary_json:"{broken"}),row("noview",2,{},{coins:{}}),row("good",3),row("old",30)]);
assert.equal(b.video.id,"good_______");assert.deepEqual([b.video.score,b.video.title,b.video.quotes,b.video.levels],[-1,"Titre",[{text:"mots exacts",t:62}],[{price:47000,kind:"support",t:558}]]);assert(!("price" in b.video));
assert(/^SELECT /.test(sql)&&sql.includes("FROM hugo_digest")&&!/insert|update|delete|drop/i.test(sql));
// The newest video with a Bitcoin opinion counts, however many newer ones have none.
assert.equal((await get([...Array.from({length:20},(_,i)=>i%2?row("n"+i,i+1,{},{coins:{}}):row("b"+i,i+1,{summary_json:"{broken"})),row("late",30)])).video.id,"late_______");
for(const rows of[[],[row("<script>",1,{video_id:"<script>"})]]){const x=await get(rows);assert.equal(x.video,null);assert.equal(x.record.calls,0);}
assert.equal((await ask(t,"/private/hugo",e(null))).status,502);assert.equal((await ask(t,"/private/hugo",e([]),"POST")).status,405);assert.equal((await ask(t,"/private/hugo")).status,404);
""")


def test_hugo_track_record_starts_when_the_video_was_read_and_never_hides_the_video():
    node(r"""
import {grade} from "WORKER";
const H=36e5,DAY=24*H,N=Math.floor(Date.now()/H)*H,T0=N-5*DAY;
// Hourly prices: 100 until T0, then up 1 a day.
const candles=Array.from({length:24*15},(_,i)=>{const t=T0-10*DAY+i*H;return{t,T:t+H-1,c:String(100+Math.max(0,t-T0)/DAY)};}).filter(c=>c.t<N);
const g=grade([{start:T0+DAY,way:1},{start:T0+DAY+H,way:-1},{start:T0+3*DAY,way:1}],candles,N);
assert.deepEqual(g[1],{all:{calls:3,right:2,up:3,trend:3},independent:{calls:2,right:2,up:2,trend:2}});assert.equal(g[7].all.calls,0);
let prices=()=>Response.json(candles);const base=globalThis.fetch,asked=[];globalThis.fetch=async(u,o)=>{if(String(u).includes("hyperliquid")){asked.push(JSON.parse(o.body).req);return prices();}return base(u,o);};
const t=await pass(),row=(score,fetched)=>({video_id:"abcdefghij1",published_ts:fetched-H,fetched_ts:fetched,title:"t",price:100,summary_json:JSON.stringify({coins:{BTC:{score}}})});
const e=rows=>({...env,FOUFI:{prepare:()=>({bind:()=>({all:async()=>({results:rows})})})}}),get=async rows=>(await ask(t,"/private/hugo",e(rows))).json();
{const x=await get([row(0,T0),row(1,T0+DAY)]);assert.equal(x.record.calls,1);assert.equal(x.record.days[1].all.right,1);assert.equal(asked[0].coin,"BTC");assert.equal(asked[0].interval,"4h");}
prices=()=>new Response("inside text",{status:500});const x=await get([row(1,T0-DAY)]);assert.equal(x.record,null);assert.equal(x.video.score,1); // older than the prices in memory: a new read, which fails
""".replace("WORKER", (SITE / "_worker.js").as_uri()))


def test_hugo_track_record_keeps_an_old_call_in_the_90_day_result():
    node(r"""
const H=36e5,DAY=24*H,N=Date.now();
// Like Hyperliquid: for each size of candle, only the newest 5,000 are there.
const base=globalThis.fetch;globalThis.fetch=async(u,o)=>{if(!String(u).includes("hyperliquid"))return base(u,o);const{interval,startTime,endTime}=JSON.parse(o.body).req,step={"1h":H,"4h":4*H}[interval],first=Math.max(Math.floor(startTime/step),Math.floor(endTime/step)-4999),out=[];
 for(let i=first;i*step<=endTime;i++)out.push({t:i*step,T:(i+1)*step-1,c:String(i*step/DAY)});return Response.json(out);};
const t=await pass(),row={video_id:"abcdefghij1",published_ts:N-150*DAY,fetched_ts:N-150*DAY,title:"t",price:100,summary_json:JSON.stringify({coins:{BTC:{score:1}}})};
const x=await (await ask(t,"/private/hugo",{...env,FOUFI:{prepare:()=>({bind:()=>({all:async()=>({results:[row]})})})}})).json();
for(const days of[1,7,30,90])assert.equal(x.record.days[days].all.calls,1,days+" days");assert.equal(x.record.days[90].all.right,1);
""")


def test_hugo_track_record_skips_a_video_that_a_newer_one_had_already_replaced():
    node(r"""
const H=36e5,DAY=24*H,N=Date.now();
const base=globalThis.fetch;globalThis.fetch=async(u,o)=>{if(!String(u).includes("hyperliquid"))return base(u,o);const{startTime,endTime}=JSON.parse(o.body).req,out=[];
 for(let i=Math.floor(startTime/(4*H));i*4*H<=endTime;i++)out.push({t:i*4*H,T:(i+1)*4*H-1,c:String(i)});return Response.json(out);};
const t=await pass(),row=(published,fetched,score)=>({video_id:"abcdefghij1",published_ts:N-published,fetched_ts:N-fetched,title:"t",price:100,summary_json:JSON.stringify({coins:{BTC:{score}}})});
const counted=async rows=>(await (await ask(t,"/private/hugo",{...env,FOUFI:{prepare:()=>({bind:()=>({all:async()=>({results:rows})})})}})).json()).record.calls;
assert.equal(await counted([row(3*DAY,3*DAY,1),row(6*DAY,2*DAY,-1)]),1); // the older video was read after a newer one
assert.equal(await counted([row(3*DAY,3*DAY,0),row(6*DAY,2*DAY,-1)]),0); // also when the newer one has no direction
assert.equal(await counted([row(6*DAY,6*DAY,-1),row(3*DAY,3*DAY,1)]),2); // each was the newest when it was read
""")


def test_the_owner_reads_the_foufi_summaries_and_nothing_wrong_is_shown():
    node(r"""
import {video,videoType,detail} from "WORKER";
const t=await pass(),N=Date.now(),H=36e5,x=(o={})=>({market_summary:"Green.",macro:{lean:"up",text:"Rates."},micro:{lean:"bullish",text:"not addressed in this video"},tradfi:{lean:"bullish",text:"Stocks."},coins:{BTC:{score:1,note:"Up."},ETH:{score:-1,note:"Weak."},SOL:{score:null,note:"not addressed in this video"},LINK:{score:7}},major_catalyst:{name:null,status:null},
 evidence:{horizon:"days",quotes:[{fr:"mots exacts"}],price_levels:[["BTC",47000,"support","09:18"],["BTC",50715,"support","14:05"],["BTC",48000,"resistance","1:02:03"],["BTC",60000,"resistance","1:02:03"],["BTC",68000,"target","x"],["BTC",39000,"target","00:10"],["ETH",1400,"support","00:10"]].map(([coin,level,kind,t])=>({coin,level,kind,t}))},...o});
const row=(id,ago,type,o={},s)=>({video_id:id.padEnd(11,"_"),published_ts:N-ago*H,title:"t",video_type:type,special_edition:null,price:49000,summary_json:JSON.stringify(x(s)),...o});
let bound,sql,sql2,bound2,more=[];const db=rows=>({prepare:q=>{const two=/FROM foufi_detail/.test(q);if(two)sql2=q;else sql=q;return{bind:(...a)=>{if(two)bound2=a;else bound=a;return{all:async()=>{if(two?more:rows)return{results:two?more:rows};throw new Error("inside text");}};}};}}),e=rows=>({...env,FOUFI:db(rows)}),get=async rows=>(await ask(t,"/private/foufi",e(rows))).json();
for(const bad of[null,await pass({aud:["b".repeat(64)]})])assert.equal((await ask(bad,"/private/foufi",e([]))).status,403);assert.equal(sql,undefined);
const r=await ask(t,"/private/foufi",e([row("ev",2,"evening",{summary_json:"{broken"}),row("ev2",3,"evening"),row("mo",12,"morning"),row("mo2",36,"morning"),row("we",60,"evening",{special_edition:"weekly_close"})])),b=await r.json();
assert.equal(r.status,200);assert.equal(r.headers.get("cache-control"),"private, no-store");assert.deepEqual([b.evening.id,b.morning.id,b.week.id,b.month],["ev2________","mo_________","we_________",null]);assert(/^SELECT /.test(sql)&&!/insert|update|delete|drop/i.test(sql)&&Math.abs(N-bound[0]-45*864e5)<6e4);
// The second reading: read only, for the shown videos, and a fault in it never hides the first one.
assert(/^SELECT /.test(sql2)&&!/insert|update|delete|drop/i.test(sql2)&&sql2.includes("status='ok'"));assert.deepEqual(bound2,["mo_________","ev2________","we_________",""]);assert(!("detail" in b.evening)&&!("price" in b.evening));
const DT=(o={})=>JSON.stringify({views:[{frame:"days",score:0,t:"01:00"},{frame:"years",score:1},{frame:"weeks",score:9}],own_action:{text:"He waits.",t:"01:00"},
 levels:[["BTC",50000,"resistance",49000],["BTC",49100,"target",49000],["BTC",48000,"support",null],["BTC",47000,"resistance",null],["BTC",51000,"floor",49000],["ETH",1500,"support",1600],["BTC",-1,"target",49000],["BTC",45000,"invalidation",49000]].map(([coin,price,kind,price_then])=>({coin,price,kind,price_then,frame:"days",t:"09:18"})),
 conditions:[{coin:"ETH",if:"a",then:"b"},{coin:"BTC",if:"c",then:"d",wrong_if:null}],coins:[{coin:"ETH",score:1,reason:"Up.",t:"12:00"},{coin:"<b>",score:1,t:"12:00"},{coin:"BTC",score:1,t:"12:00"},{coin:"SOL",score:5,reason:null,t:"1:02:03"}],
 drivers:[{type:"x",effect:"y",lasts:"days",text:"Law."},{type:"macro",effect:"up",lasts:null,text:""}],markets:[{name:"Gold",for_crypto:"none"},{name:"Oil",for_crypto:null}],events:[{date:"2027-01-01",text:"Veto."},{date:"soon",text:"x"}],quotes:[{fr:"un",t:"00:10"},{fr:"deux",t:"00:20"}],unsure:["private note"],...o});
more=[{video_id:"ev2________",detail_json:DT()},{video_id:"mo_________",detail_json:"{broken"},{video_id:"we_________",detail_json:DT({views:[]})}];
{const c=await get([row("ev2",3,"evening"),row("mo",12,"morning"),row("we",60,"evening",{special_edition:"weekly_close"})]);assert(c.morning.summary&&!c.morning.detail&&c.week.detail===null);
assert.deepEqual(c.evening.detail,{views:[{frame:"days",score:0}],own:"He waits.",levels:[{price:50000,kind:"resistance",t:558,frame:"days"},{price:48000,kind:"support",t:558,frame:"days"},{price:45000,kind:"invalidation",t:558,frame:"days"}],plan:{if:"c",then:"d",wrong:null},quote:{text:"deux",t:20},
 coins:[{coin:"ETH",score:1,reason:"Up.",t:720},{coin:"SOL",score:null,reason:null,t:3723}],drivers:[{type:null,effect:null,lasts:"days",text:"Law."}],markets:[{name:"Gold",effect:"none"}],events:[{date:"2027-01-01",text:"Veto."}]});}
more=null;assert.equal((await get([row("ev2",3,"evening")])).evening.id,"ev2________");more=[];assert.equal(detail("{}",1),null);
assert.deepEqual(JSON.parse(JSON.stringify(detail(DT(),null).levels.map(l=>l.price))),[50000,45000]); // no price of that hour: only what V1 has checked
// The wrong side of the price, another coin and a time that is not a time are left out. Exact words of the video never leave.
assert.deepEqual(b.evening.levels,[{price:47000,kind:"support",t:558},{price:60000,kind:"resistance",t:3723},{price:39000,kind:"target",t:10}]);assert(!JSON.stringify(b).includes("mots exacts"));
assert.deepEqual(b.evening.coins,{ETH:{score:-1,note:"Weak."}});assert.deepEqual([b.evening.macro,b.evening.companies,b.evening.stocks,b.evening.waits],[{lean:null,text:"Rates."},null,{lean:"bullish",text:"Stocks."},null]);
assert.deepEqual(video(row("a",1,"evening",{price:null})).levels,[]); // without the real price there is no check, so no prices
const none={morning:null,evening:null,week:null,month:null};for(const bad of[[],[row("a",-2,"evening")],[row("<script>",1,"evening",{video_id:"<script>"})],[row("a",1,"evening",{},{coins:{}})]])assert.deepEqual(await get(bad),none);
assert.equal((await ask(t,"/private/foufi",e(null))).status,502);assert.equal((await ask(t,"/private/foufi",e([]),"POST")).status,405);assert.equal((await ask(t,"/private/foufi")).status,404);
const kind=(day,title,o={})=>videoType({published_ts:Date.parse(day+"T17:08:00Z"),title,video_type:"evening",special_edition:null,...o});
assert.equal(kind("2026-11-30","⚠️CLÔTURE NOVEMBRE : Bitcoin finit à -23,67%"),"month");assert.equal(kind("2026-08-01","BITCOIN FINI JUILLET"),"month");assert.equal(kind("2026-12-01","⚠️Bitcoin à 60k$ (+1,8%)",{special_edition:"monthly_close"}),"evening");
assert.equal(kind("2026-10-31","Bilan d’octobre : Bitcoin"),"month");assert.equal(kind("2026-10-31","Bilan d'octobre"),"month");
assert.equal(kind("2026-12-31","⚠️CLÔTURE MONTHLY EXPLOSIVE"),"month");assert.equal(kind("2026-08-29","🚀CLÔTURE MENSUELLE HISTORIQUE"),"month");assert.equal(kind("2026-12-31","Avant la clôture hebdo"),"evening");
assert.equal(kind("2026-10-03","🚀Octobre sera-t-il explosif ? Septembre a brisé la tendance"),"evening");assert.equal(kind("2026-12-15","Clôture novembre"),"evening");assert.equal(kind("2026-11-29","🔴 Live Crypto",{special_edition:"weekly_close"}),"week");
""".replace("WORKER", (SITE / "_worker.js").as_uri()))


def test_the_two_series_of_ai_impact_need_a_login_and_one_fault_keeps_the_other():
    node(r"""
const {realYields,stableDays}=await import("%URL%");
assert.deepStrictEqual(realYields('Date,"5 YR","10 YR"\n12/30/2026,2.72,2.90\n12/29/2026,2.73,\n12/28/2026,2.70,2.87'),[["2026-12-28",2.87],["2026-12-30",2.9]]);
assert.throws(()=>realYields("<html>"));
const at=n=>String(Math.floor(Date.now()/864e5-n)*86400),row=(n,v)=>({date:at(n),totalCirculatingUSD:{peggedUSD:v}});
assert.deepStrictEqual(stableDays([row(1,280e9),row(0,999e9),row(200,1e9)]).map(x=>x[1]),[280]); // not today, not the old past
assert.equal((await ask(null,"/private/rotation")).status,403);
globalThis.fetch=async u=>String(u).includes("/access/certs")?Response.json({keys:[jwk]}):String(u).includes("treasury.gov")?new Response('Date,"10 YR"\n12/30/2026,2.90'):new Response("x",{status:500});
const r=await ask(await pass(),"/private/rotation"),b=await r.json();
assert.equal(r.status,200);assert.equal(b.stables,null);assert.deepStrictEqual(b.real10y.at(-1),["2026-12-30",2.9]);
""".replace("%URL%", (SITE / "_worker.js").as_uri()))

