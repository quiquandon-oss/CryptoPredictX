"""The Buy plan: the weekly routine, the alerts, the message encryption and who may write the list of phones."""
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SETUP = """
import assert from "node:assert";
await import("%(root)s/site/rules.js");
const push=await import("%(root)s/alerts/push.js"),app=await import("%(root)s/site/_worker.js"),worker=await import("%(root)s/alerts/worker.js");
// The storage of the timer. failAt: the number of the write that fails.
const mem=(failAt=0)=>{const d={};let n=0;return{d,failAt,get:async k=>k in d?JSON.parse(d[k]):undefined,put:async function(k,v){if(++n===this.failAt)throw new Error("write");d[k]=JSON.stringify(v);},getAlarm:async()=>d.alarm??null,setAlarm:async t=>{d.alarm=t;}};};
const C=globalThis.CPX,DAY=C.DAY,MON=Date.parse("2026-12-28T10:00:00Z"),at=n=>MON+n*DAY;
const SUN=Date.parse("2027-01-03T18:00:00Z");
const flat=(price,now,n=300)=>Object.fromEntries(Array.from({length:n},(_,i)=>[C.dayKey(now-(n-i)*DAY),{h:price,l:price,c:price}]));
const S=(price=100,now=MON,days=flat(100,now))=>C.stats(days,price,now);
const adv=(o={})=>C.advice({s:S(),now:MON,done:"",bad:false,event:null,change24:0,...o});
"""


def node(checks: str) -> None:
    if not shutil.which("node"):
        raise unittest.SkipTest("node is not installed")
    done = subprocess.run(["node", "--input-type=module", "-"], input=SETUP % {"root": ROOT.as_uri()} + checks,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-2000:]


def test_one_buy_a_week_never_skipped_and_never_two():
    node(r"""
assert.equal(adv().act,"wait");
assert.equal(adv({s:S(95)}).code,"dip");
assert.equal(adv({s:S(95.1)}).act,"wait");
assert.equal(adv({now:at(4)}).act,"wait"); // Friday is no longer the deadline
assert.equal(adv({now:SUN-60000}).act,"wait");assert.equal(adv({now:SUN}).code,"deadline");
assert.equal(adv({now:SUN,deadline:"none"}).act,"wait");assert.equal(adv({s:S(95),now:SUN,deadline:"none"}).code,"dip");
assert.equal(adv({now:SUN,event:{name:"x"},change24:9}).act,"buy"); // the deadline beats every wait
assert.equal(adv({event:{name:"Rates"}}).code,"event");
assert.equal(adv({change24:3}).code,"jump");
assert.equal(adv({bad:true,change24:-3}).code,"news");
assert.equal(adv({bad:true,change24:-1}).act,"wait");
assert.equal(adv({s:S(50),done:C.weekId(MON)}).act,"done");
assert.equal(adv({done:C.weekId(MON-7*DAY)}).act,"wait");
assert.equal(C.weekId(at(6)),"2026-12-28");assert.equal(C.weekId(at(7)),"2027-01-04");
assert.equal(C.stats(flat(100,MON,150),100,MON),null);
""")


def test_news_needs_two_ais_and_only_the_most_important_event_counts():
    node(r"""
const r=(BTC,events=[],status="ok")=>({status,recap:{totals:{BTC},events}});
assert(!C.badNews([r(-2),r(0)]));assert(C.badNews([r(-1),r(-1.5),r(1)]));assert(!C.badNews([r(-2),r(-2,[],"stale")]));assert(!C.badNews(null));
const e=(importance,h)=>({importance,name:"E",time_utc:new Date(MON+h*3600000).toISOString()});
assert.equal(C.bigEvent([r(0,[e(2,3)])],[],MON),null);assert.equal(C.bigEvent([r(0,[e(3,25),e(3,-1)])],undefined,MON),null);
assert.equal(C.bigEvent([],[e(3,5)],MON).name,"E");
assert.equal(C.bigEvent([],[{...e(3,-10),all_day:true}],MON).name,"E"); // today, all day
""")


def test_the_events_of_muse_are_read_from_their_rows():
    # The shape of summary.json and of the app's own door: {"posted_at": ..., "rows": [...]} (site/index.html, museEvents).
    for path in ("site/plan.js", "alerts/worker.js"):
        assert "muse?.events?.rows" in (ROOT / path).read_text()


def test_alerts_come_once_and_follow_the_settings():
    node(r"""
const set=C.settings({}),go=(o={})=>C.alerts({state:{},set,s:S(),now:MON,done:"",adv:{act:"wait",why:"w"},hour:null,bottom:6,...o});
let a=go();assert.equal(a.out.length,1);assert(a.out[0].body.includes("$95"));assert.equal(go({state:a.state}).out.length,0);
assert.equal(go({state:a.state,set:C.settings({week:false}),adv:{act:"buy",why:"w"}}).out.length,0);
assert.equal(go({state:a.state,adv:{act:"buy",why:"Dip."}}).out[0].title,"Buy now: $15 of Bitcoin");
assert.equal(go({state:a.state,now:at(6)}).out[0].title,"Last day: $15 of Bitcoin");
assert.equal(go({state:a.state,now:at(6),set:C.settings({deadline:"none"})}).out.length,0);
assert.equal(go({state:{buy:C.weekId(MON),plan:C.weekId(MON)},now:at(6)}).out[0].title,"This week's buy is missing");
assert.equal(go({state:go({state:a.state,now:at(6)}).state,now:SUN,adv:{act:"buy",code:"deadline",why:"Sunday."}}).out[0].title,"Buy now: $15 of Bitcoin");
assert.equal(go({state:a.state,now:at(6),done:C.weekId(MON)}).out.length,0);
const due={act:"buy",why:"Friday."},titles=o=>go(o).out.map(m=>m.title);
assert.deepStrictEqual(titles({state:{},now:at(6),adv:due}),["Buy now: $15 of Bitcoin"]); // one message on Sunday, not two
assert.deepStrictEqual(titles({state:{},adv:due}),["Buy now: $15 of Bitcoin"]); // not also "place a limit"
assert.equal(go({state:go({state:{},adv:due}).state,adv:due}).out.length,0);
const move={price:103.5,before:100};a=go({state:a.state,hour:move});assert(a.out[0].title.startsWith("Bitcoin +3.5%"));
assert.equal(go({state:a.state,hour:move,now:MON+3600000}).out.length,0);assert.equal(go({state:a.state,hour:move,now:MON+7*3600000}).out.length,1);
assert.equal(go({state:a.state,bottom:7}).out[0].title,"Bottom signal is now strong");assert.equal(go({bottom:7,state:{plan:C.weekId(MON)}}).out.length,0);
assert(go({state:a.state,s:S(40)}).out.some(m=>m.title.includes("Deep crash")===false&&m.title.includes("Crash")));
// At night nothing is sent and nothing is marked.
const night=go({set:C.settings({quiet:true}),now:Date.parse("2026-12-28T23:30:00Z")});assert.deepStrictEqual(night,{out:[],state:{}});
const m={kind:"week",week:C.weekId(MON),until:MON+DAY};
assert.equal(C.waiting([m],set,MON,"").length,1);
assert.equal(C.waiting([m],set,MON,"",[{kind:"week"}]).length,0);assert.equal(C.waiting([m],set,MON,"",[{kind:"big"}]).length,1);
for(const[s2,now,done]of[[set,MON+2*DAY,""],[set,MON,C.weekId(MON)],[C.settings({week:false}),MON,""],[set,at(7),""]])assert.equal(C.waiting([m],s2,now,done).length,0);
assert.deepStrictEqual(C.settings({budget:1000,move:0,tz:"Nowhere/x",quiet:"yes"}),C.DEFAULTS);
""")


def test_the_server_file_has_the_same_rules_as_the_shared_ones():
    node(r"""
for(const x of[null,{},{deadline:"none",order:40000,orderAt:1798761600000},{deadline:"x",order:-1},{order:"40000",orderAt:-1},{coins:false,orders:{ETH:{price:1500,at:5},SOL:{price:-1},DOGE:{price:1},LINK:{price:9,at:"x"}}},{budget:20,move:5,quiet:true,week:false,tz:"Europe/Madrid"},{budget:11,move:"3",tz:"x"}])assert.deepStrictEqual(app.choices(x),C.settings(x));
for(const u of["https://fcm.googleapis.com/a","https://web.push.apple.com/a","https://updates.push.services.mozilla.com/a","http://fcm.googleapis.com/a","https://fcm.googleapis.com.evil.example/a","https://evilfcm.googleapis.com/a","https://u@fcm.googleapis.com/a","https://fcm.googleapis.com:444/a","x"])assert.equal(app.pushAddress(u),push.pushAddress(u),u);
assert(push.pushAddress("https://fcm.googleapis.com/a"));assert(!push.pushAddress("https://evilfcm.googleapis.com/a"));
""")


def test_the_message_is_encrypted_as_in_the_example_of_rfc_8291():
    node(r"""
const sub={keys:{p256dh:"BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",auth:"BTBZMqHH6r4Tts7J_aSIgg"}};
const out=await push.encrypt(sub,"When I grow up, I want to be a watermelon",{salt:"DGv6ra1nlYgDCS1FRnbzlw",public:"BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8",private:"yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"});
assert.equal(push.b64(out),"DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN");
const keys=await push.newKeys(),auth=await push.authorization("https://fcm.googleapis.com/x/y",keys,"mailto:a@example.com",MON);
const[,jwt,k]=auth.match(/^vapid t=([^,]+), k=(.+)$/),[h,p,sig]=jwt.split(".");assert.equal(k,keys.publicKey);
const pub=await crypto.subtle.importKey("raw",push.bytes(k),{name:"ECDSA",namedCurve:"P-256"},false,["verify"]);
assert(await crypto.subtle.verify({name:"ECDSA",hash:"SHA-256"},pub,push.bytes(sig),new TextEncoder().encode(h+"."+p)));
assert.equal(JSON.parse(new TextDecoder().decode(push.bytes(p))).aud,"https://fcm.googleapis.com");
""")


def test_only_the_logged_in_app_writes_the_phones():
    node(r"""
const kv=data=>({data,get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}});
// Without a login nothing opens.
const req=(o={})=>new Request("https://app.example/private/alerts",o);
let poked=0;const TIMER={idFromName:n=>n,get:()=>({fetch:async()=>{poked++;return new Response("ok");}})};
assert.equal((await app.default.fetch(req(),{ALERTS:kv({}),TIMER})).status,403);assert.equal(poked,0);
// A full login, with a test key in place of the one of Cloudflare.
const pair=await crypto.subtle.generateKey({name:"RSASSA-PKCS1-v1_5",modulusLength:2048,publicExponent:new Uint8Array([1,0,1]),hash:"SHA-256"},true,["sign","verify"]),jwk=await crypto.subtle.exportKey("jwk",pair.publicKey);
globalThis.fetch=async()=>new Response(JSON.stringify({keys:[{...jwk,kid:"k"}]}));
const enc=x=>push.b64(new TextEncoder().encode(JSON.stringify(x))),body=enc({alg:"RS256",kid:"k"})+"."+enc({iss:"https://t.cloudflareaccess.com",aud:"a".repeat(64),exp:4e9});
const token=body+"."+push.b64(await crypto.subtle.sign("RSASSA-PKCS1-v1_5",pair.privateKey,new TextEncoder().encode(body)));
const store=kv({}),env={TIMER,ALERTS:store,ACCESS_TEAM:"t.cloudflareaccess.com",ACCESS_AUD:"a".repeat(64)},head={"cf-access-jwt-assertion":token};
const post=(x,origin="https://app.example",type="application/json")=>app.default.fetch(req({method:"POST",headers:{...head,origin,"content-type":type},body:JSON.stringify(x)}),env);
assert.equal((await app.default.fetch(req({headers:head}),env)).status,503);assert.equal(poked,1); // the login starts the timer, even before the first run
store.data.vapid=JSON.stringify({publicKey:"P",privateKey:"SECRET"});
const got=await(await app.default.fetch(req({headers:head}),env)).text();assert(got.includes('"publicKey":"P"')&&!got.includes("SECRET"));
const sub={endpoint:"https://fcm.googleapis.com/abc",keys:{p256dh:"a".repeat(87),auth:"b".repeat(22)}};
assert.equal((await post({subscription:sub},"https://evil.example")).status,403);
assert.equal((await post({subscription:sub},"https://app.example","text/plain")).status,403);
assert.equal((await post({subscription:{...sub,endpoint:"https://evil.example/x"}})).status,400);
assert.equal((await post({subscription:sub,settings:{budget:20},done:"2026-12-28"})).status,200);
assert.equal(JSON.parse(store.data.phones)[0].settings.budget,20);
assert.equal((await post({subscription:sub,remove:true})).status,200);assert.equal(store.data.phones,"[]");
""")


def test_the_alert_program_sends_once_and_forgets_a_dead_phone():
    node(r"""
const store=mem(),data={},env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}};
assert.deepStrictEqual(await worker.run(env,store,MON),{phones:0,sent:0});assert(data.vapid);
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
globalThis.fetch=async(url,init)=>{
 if(String(url).includes("summary.json"))return new Response("{}",{status:500}); // the price rules work without it
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-4000000,c:"100"},{t:MON,c:"100"}]));};
data.phones=JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{},done:""}]);
const sent=[];assert.equal((await worker.run(env,store,MON,async(s,m)=>{sent.push(m);return 201;})).sent,1);
assert.equal((await worker.run(env,store,MON+300000,async()=>201)).sent,0);
assert.deepStrictEqual(JSON.parse(data.trial2)["2026-12-28"],{monday:100,price:null,why:null,base:null});
delete store.d.state;await worker.run(env,store,MON,async()=>410);assert.equal(data.phones,"[]");
""")


def test_a_refused_message_is_sent_again_and_only_once_after_success():
    node(r"""
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-4000000,c:"100"},{t:MON,c:"100"}]));};
for(const fail of[async()=>429,async()=>403]){
 const store=mem(),data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{},done:""}])};
 const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},got=[],ok=async(s,m)=>{got.push(m.title);return 201;};
 assert.equal((await worker.run(env,store,MON,fail)).sent,0);
 assert.equal((await worker.run(env,store,MON+300000,fail)).sent,0);
 assert.equal((await worker.run(env,store,MON+600000,ok)).sent,1);
 assert.equal((await worker.run(env,store,MON+900000,ok)).sent,0);
 assert.deepStrictEqual(got,["This week: $15 of Bitcoin"]);
}
""")


def test_a_sent_message_is_never_sent_twice_even_when_a_save_fails():
    # Alarms of a Durable Object run at least once (review of PR 137).
    node(r"""
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-4000000,c:"100"},{t:MON,c:"100"}]));};
// Two messages are due (the plan of the week and a big move). Each write fails in turn: before, between and after the sends.
for(const failAt of[0,1,2,3]){
 const data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{},done:""}])};
 const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},store=mem(failAt),got=[];
 globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
  const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-4000000,c:"100"},{t:MON,c:"104"}]));};
 const push=async(s,m)=>{got.push(m.title);return 201;};
 await worker.run(env,store,MON,push).catch(()=>{});store.failAt=0;
 for(let i=1;i<4;i++)await worker.run(env,store,MON+i*300000,push);
 assert.equal(got.length,new Set(got).size,failAt+": "+got);
 if(failAt<2)assert.equal(got.length,2,failAt+": "+got); // nothing was sent before the failed write: nothing is lost
}
""")


def test_an_unknown_outcome_is_never_sent_again():
    # The push service can accept a message and the answer can be lost (review of PR 137).
    node(r"""
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-4000000,c:"100"},{t:MON,c:"100"}]));};
for(const answer of[()=>{throw new Error("timeout");},()=>500,()=>502,()=>503,()=>0]){
 const data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{},done:""}])};
 const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},store=mem(),got=[];
 await worker.run(env,store,MON,async(s,m)=>{got.push(m);return answer();});
 await worker.run(env,store,MON+300000,async(s,m)=>{got.push(m);return 201;});
 assert.equal(got.length,1);assert(got[0].tag.startsWith("week:"));
}
// A refusal whose own save fails is still kept: the next write saves it.
const data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{},done:""}])};
const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},store=mem(2),got=[];console.error=()=>{};
await worker.run(env,store,MON,async()=>429);
assert.equal((await worker.run(env,store,MON+300000,async(s,m)=>{got.push(m.tag);return 201;})).sent,1);
assert.equal((await worker.run(env,store,MON+600000,async()=>201)).sent,0);assert.equal(got.length,1);
""")


def test_each_alert_has_its_own_tag_and_the_phone_uses_it():
    node(r"""
const set=C.settings({}),out=C.alerts({state:{},set,s:S(),now:MON,done:"",adv:{act:"wait",why:"w"},hour:{price:104,before:100},bottom:6}).out;
assert.equal(out.length,2);assert.equal(new Set(out.map(m=>m.tag)).size,2);
""")
    assert "tag:" in (ROOT / "site/sw.js").read_text()


def test_the_news_trial_differs_only_by_the_news_rule():
    node(r"""
// A dip and a Sunday are the same buy with and without the news.
for(const[s,now,bad]of[[S(94),MON,false],[S(94),MON,true],[S(100,SUN,flat(100,MON)),SUN,false],[S(100,SUN,flat(100,MON)),SUN,true]]){
 const w=C.trialWeek(undefined,s,now,bad,-4);assert.equal(w.price,w.base);assert(w.price>0);}
assert.equal(C.trialWeek(undefined,S(94),MON,false,0).price,95); // a limit order buys at the line
// Bad news buys early; without the news the same week buys on Sunday.
let w=C.trialWeek(undefined,S(96),MON,true,-4);assert.deepStrictEqual([w.price,w.why,w.base],[96,"news",null]);
w=C.trialWeek(w,S(99,SUN,flat(100,MON)),SUN,false,0);assert.deepStrictEqual([w.price,w.why,w.base],[96,"news",99]);
""")


def test_the_timer_keeps_going_and_the_trial_stops_after_26_weeks():
    node(r"""
const storage=mem(),state={storage};
const data={},kv={get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}};
const timer=new worker.Timer(state,{ALERTS:kv});
await timer.fetch();const first=storage.d.alarm;assert(first>0);await timer.fetch();assert.equal(storage.d.alarm,first); // started once
delete storage.d.alarm;await timer.alarm();const next=storage.d.alarm;assert(next>Date.now()&&next%300000===0&&next-Date.now()<=300000);assert(data.vapid);
// A fault in a run keeps the next alarm and does not throw.
delete storage.d.alarm;console.error=()=>{};await new worker.Timer(state,{ALERTS:{get:async()=>{throw new Error("x");}}}).alarm();assert(storage.d.alarm>0);
// 26 weeks, then no more.
const days=Array.from({length:700},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")+(200-i)*DAY,h:"100",l:"100",c:"100"})).reverse();
let now=MON;globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days.filter(d=>d.t<=now):[{t:now,c:"100"}]));};
data.phones=JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{week:false},done:""}]);
for(let i=0;i<28;i++){now=at(7*i);await worker.run({ALERTS:kv},storage,now,async()=>201);}
const weeks=Object.keys(JSON.parse(data.trial2));assert.equal(weeks.length,26);assert.equal(weeks.at(-1),C.weekId(at(7*25)));
// The week 26 itself is still completed on its Sunday.
now=SUN+7*25*DAY;await worker.run({ALERTS:kv},storage,now,async()=>201);assert(JSON.parse(data.trial2)[weeks.at(-1)].base>0);
""")


def test_the_program_uses_no_schedule_of_the_account():
    toml = (ROOT / "alerts/wrangler.toml").read_text()
    assert "crons" not in toml and 'new_sqlite_classes = ["Timer"]' in toml


def test_the_buy_plan_reads_only_prices_and_its_own_private_address():
    import re
    src = (ROOT / "site/plan.js").read_text()
    assert set(re.findall(r'fetch\("([^"]+)"', src)) == {"private/alerts"}
    assert "http://" not in src and "https://" not in src


def test_the_24_hour_change_compares_with_the_price_24_hours_before_at_every_hour():
    node(r"""
const M=300000,H=C.HOUR,bar=(end,c)=>({t:end-M,c:String(c)});
assert.equal(C.change24([bar(MON-DAY-M,80),bar(MON-DAY,100),bar(MON-DAY+M,90)],103,MON).toFixed(1),"3.0");
for(const bars of [[],[bar(MON-DAY-H,100)],[bar(MON-DAY+M,100)],[bar(MON-DAY,0)]])assert.equal(C.change24(bars,103,MON),0);
// Just after midnight UTC: a fall of the day before still counts. The last daily close is already low and would show nothing.
for(const now of [Date.parse("2026-12-29T00:05:00Z"),MON,Date.parse("2026-12-28T23:55:00Z")]){
 const days=flat(95,now),asked=[];
 globalThis.fetch=async(url,init)=>{const{req}=JSON.parse(init.body);if(req.interval==="1d")return new Response(JSON.stringify(Object.entries(days).map(([d,x])=>({t:Date.parse(d),...x}))));
  asked.push(req.startTime);const from=Math.ceil(req.startTime/M)*M;
  return new Response(JSON.stringify(Array.from({length:Math.floor((now-from)/M)+1},(_,i)=>({t:from+i*M,c:from+i*M<now-DAY+H?"100":"95"}))));};
 assert.equal((await worker.market(now)).change24.toFixed(1),"-5.0");assert(asked[0]<=now-DAY-10*60000);
}
""")


def test_weeks_recorded_with_the_old_24_hour_change_are_kept_and_never_mixed_in():
    node(r"""
const old=JSON.stringify({"2026-12-21":{monday:100,price:95,why:"dip",base:95},"2026-12-28":{monday:100,price:99,why:"news",base:null}});
const data={trial:old,phones:JSON.stringify([{subscription:{endpoint:"https://push.example/1"},settings:{},done:""}])};
const env={ALERTS:{get:async(k,t)=>data[k]===undefined?null:t==="json"?JSON.parse(data[k]):data[k],put:async(k,v)=>{data[k]=v;}}};
const days=Object.entries(flat(100,MON)).map(([d,x])=>({t:Date.parse(d),...x}));
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-DAY-600000,c:"100"},{t:MON-4000000,c:"100"},{t:MON,c:"100"}]));};
await worker.run(env,mem(),MON,async()=>201);
assert.equal(data.trial,old);assert.deepStrictEqual(Object.keys(JSON.parse(data.trial2)),["2026-12-28"]);
assert.equal(JSON.parse(data.trial2)["2026-12-28"].price,null); // the old price of this week is not carried over
""")
    door = (ROOT / "site/_worker.js").read_text()
    assert 'read("trial2")' in door and 'read("trial")' not in door  # the app shows the new weeks only


def test_the_open_limit_order_gets_one_clear_step():
    node(r"""
const days=flat(100,MON),step=(price,o={})=>{const s=o.s||S();return C.orderStep({order:{price},s,adv:o.adv||adv({s,now:o.now||MON}),low:o.low});};
assert.deepStrictEqual([step(95).act,step(95.3).act,step(90).act,step(97).act],["keep","keep","up","down"]);
assert.deepStrictEqual([step(90).target,step(78).far,step(90).far],[95,true,false]);
assert.equal(step(90,{adv:{act:"buy"}}).act,"now");assert.equal(step(90,{adv:{act:"done"}}).act,"extra");
assert.equal(step(96,{s:S(96)}).act,"check");
assert.equal(step(90,{low:89}).act,"check");assert.equal(step(90,{low:91}).act,"up");
// The lowest price since the order was typed in: candles after that moment, also of the same day, and the daily lows of later days.
const bars=[{t:MON-600000,l:"80"},{t:MON+600000,l:"89"}],since=(o={})=>C.lowSince({bars,days,price:100,from:MON,now:MON+3600000,...o});
assert.equal(since(),89);assert.equal(since({from:MON+900000}),100);assert.equal(since({from:0}),100);
const later={...days,[C.dayKey(MON)]:{h:100,l:70,c:100},[C.dayKey(at(1))]:{h:100,l:85,c:100}};
assert.equal(since({bars:[],days:later,now:at(2)}),85); // not the low of the day of entry: it may be older than the order
// Past weeks: 300 flat days with one deep week.
const fell={...days,[C.dayKey(at(-12))]:{h:100,l:70,c:100}},a=C.fallWeeks(fell,-.2,MON);
assert(a.all>30);assert.equal(a.hit,1);assert.equal(C.fallWeeks(fell,-.5,MON).hit,0);
""")


def test_the_alerts_name_the_open_order():
    node(r"""
const go=(order,o={})=>C.alerts({state:{},set:C.settings({order}),s:S(),now:MON,done:"",adv:{act:"wait",why:"w"},hour:null,bottom:6,...o}).out;
assert(go(90)[0].body.startsWith("Move your limit buy from $90 to $95"));assert(go(95)[0].body.startsWith("Keep your limit buy at $95"));
assert(go(90,{adv:{act:"buy",why:"Dip."}})[0].body.includes("Cancel your $90 order first."));
const hit=go(100);assert.equal(hit[1].title,"The price reached your limit");
assert.equal(go(100,{state:{plan:C.weekId(MON),hit:"0:100"}}).length,0);
// A short fall under the limit that rebounded before the check still counts, once.
assert.equal(go(90,{low:89})[1].title,"The price reached your limit");assert.equal(go(90,{low:91}).length,1);
""")


def test_the_order_card_shows_the_step_and_keeps_what_is_typed():
    node(r"""
globalThis.localStorage={getItem:()=>null};
const fs=await import("node:fs"),vm=await import("node:vm");
vm.runInThisContext(fs.readFileSync(new URL("%(x)s"),"utf8"));
""".replace("%(x)s", (ROOT / "site/plan.js").as_uri()) + r"""
Object.assign(globalThis,{card:h=>h,esc:s=>String(s),usd:v=>"$"+Math.round(v),pct:v=>v.toFixed(1)+"%",LATE_MS:1e12,utcMs:Date.parse,COINS:["BTC"],TEST:""});
const days=flat(100,MON),m={s:S(),change24:0,days},show=plan=>planOrder(null,{plan},MON,m);
assert(show({}).includes("Save my order"));assert(show({drafts:{BTC:{price:"88"}}}).includes('value="88"'));
const h=show({order:{price:78,amount:21.3,at:MON},edit:{coin:"BTC",id:MON}});
for(const x of["Move up to $95","-22.0%","past weeks","treat it as a separate order","Filled","Remove the order","I moved it","Weeks reached","Add another order","No deadline","about the same Bitcoin"])assert(h.includes(x),x);
assert(show({settings:{deadline:"none"}}).includes("1.4% less"));
const order={price:98,amount:20,at:MON-3*DAY},entries={["BTC:"+order.at]:[{t:order.at+600000,l:"97"}]};
assert(show({order,entries}).includes("Check Revolut X"));assert(!show({order}).includes("Check Revolut X"));
assert(!show({order,entries:{"BTC:1":entries["BTC:"+order.at]}}).includes("Check Revolut X")); // candles of an older order do not count
""")


def test_the_fall_levels_show_a_chance_and_the_graph_shows_the_middle_price():
    from tests.test_site_contract import node as page
    page(r"""
const days=Object.fromEntries(Array.from({length:500},(_,i)=>[CPX.dayKey(now-(500-i)*CPX.DAY),{h:100,l:90,c:100*Math.exp(.05*Math.sin(i*1.7))}]));
const odds=planChances(days,100,[99,80,50,1],now);
for(const[q,y]of odds)assert(q>=0&&q<=y&&y<=1); // a longer time never lowers the chance
for(let i=1;i<odds.length;i++)assert(odds[i][1]<=odds[i-1][1]); // a lower level is never more likely
assert(odds[0][1]>.9);assert.deepStrictEqual(odds[3],[0,0]);
assert.equal(planChances(Object.fromEntries(Object.entries(days).slice(-300)),100,[80],now),null);
assert.equal(planOdds(0),"under 1%");assert.equal(planOdds(.254),"25%");
const h=planLevels({s:CPX.stats(days,100,now),days,at:now},now);
not(planLevels({s:CPX.stats(days,100,now),days,at:now-CPX.DAY},now),"Chance of a daily close");
has(h,"Chance of a daily close that low","within 1 year");not(h,"NaN","undefined");
const g=planGraph(make(),now);has(g,"Middle of the range",'style="fill:#fff;font-size:11px');not(g,"NaN","undefined");
not(g,"Your buy limit");
const mid=Number(make().page.prices.at(-1)[1]),low=planGraph(make(),now,[{price:mid*.9},{price:mid*.1}]);
has(low,"Your buy limit",'stroke-dasharray="7 4"',"Limit "+CPX.money(mid*.9));not(low,"Limit "+CPX.money(mid*.1),"NaN"); // a far second order does not stretch the graph
const labels=h=>[...h.matchAll(/<text x="6" y="([\d.]+)" style="fill:#ffc05c[^>]*>(Limit [^<]+)</g)].map(x=>[Number(x[1]),x[2]]);
const top=labels(planGraph(make(),now,[{price:mid*1.5}]));assert.deepStrictEqual(top.map(x=>x[1]),["Limit "+CPX.money(mid*1.5)]);
// Above all prices: its line is at the top, and the 11px label needs the extra room above it.
const box=h=>Number(h.match(/viewBox="0 (-?\d+) /)[1]);
assert(top[0][0]-11>=box(planGraph(make(),now,[{price:mid*1.5}])));assert.equal(box(planGraph(make(),now)),0);
// Lines 0, 8 and 16 units under the top one: the second label is hidden, the third is compared with the last one shown.
const ys=h=>[...h.matchAll(/<line x1="6" y1="([\d.]+)"/g)].map(x=>Number(x[1]));
const unit=mid*.5/(ys(planGraph(make(),now,[{price:mid*1.5},{price:mid}]))[1]-10); // dollars for one unit of the graph
const close=planGraph(make(),now,[0,8,16].map(n=>({price:mid*1.5-n*unit}))),seen=labels(close);
assert.equal((close.match(/stroke-dasharray="7 4"/g)||[]).length,3);assert.equal(seen.length,2);assert(seen[1][0]-seen[0][0]>=13);
""")


def test_the_daily_prices_of_the_day_before_are_read_again_after_midnight():
    from tests.test_site_contract import HTML, node as page
    cache = HTML[HTML.index("const PF_OLD="):HTML.index("// The official euro and rupiah rates")]
    # The real cache code, with its own names and a counted read in place of the exchange.
    page(r"""
let reads=0;(async(HELD,HL_URL,getJson)=>{
""" + cache + r"""
const late=Date.parse("2026-12-30T23:50:00Z"),min=60000;
await dailyPrices(late,late);await dailyPrices(late,late+5*min);assert.equal(reads,1);
await dailyPrices(late,late+15*min);assert.equal(reads,2);})(["BTC"],"x",async()=>{reads++;return[];});
""")


def test_the_alert_program_sees_a_fall_and_rebound_between_two_checks():
    node(r"""
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-4000000,l:"100",c:"100"},{t:MON-600000,l:"97",c:"100"},{t:MON-300000,l:"100",c:"100"}]));};
const data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{order:98,orderAt:MON-900000},done:""}])};
const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},got=[];
await worker.run(env,mem(),MON,async(s,m)=>{got.push(m.title);return 201;});
assert(got.includes("The price reached your limit"),String(got));
""")


def test_a_fall_later_on_the_day_of_entry_is_still_seen_days_later():
    # The 24 hours of candles no longer reach it, for example after the program was stopped (review of PR 141).
    node(r"""
const from=MON-3*DAY,end=Date.parse(C.dayKey(from))+DAY-1;
assert.equal(C.entryDay(MON-DAY+1,MON),null);assert.equal(C.entryDay(0,MON),null);
assert.deepStrictEqual(C.entryDay(from,MON),{interval:"5m",startTime:from,endTime:end});assert.equal(C.entryDay(MON-20*DAY,MON).interval,"1h");
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
const asked=[];
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);if(req.interval==="1d")return new Response(JSON.stringify(days));
 if(req.startTime===from){asked.push(req.endTime);return new Response(JSON.stringify([{t:from+600000,l:"97",c:"100"}]));}
 return new Response(JSON.stringify([{t:MON-4000000,l:"100",c:"100"},{t:MON,l:"100",c:"100"}]));};
const data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{order:98,orderAt:from},done:""}])};
const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},got=[];
await worker.run(env,mem(),MON,async(s,m)=>{got.push(m.title);return 201;});
assert.deepStrictEqual(asked,[end]);assert(got.includes("The price reached your limit"),String(got));
""")


def test_each_coin_has_its_own_line_and_its_alerts():
    node(r"""
assert.deepStrictEqual(Object.keys(C.DIPS),["BTC","ETH","LINK","HYPE","SOL"]);
assert.equal(C.stats(flat(100,MON),100,MON,C.DIPS.SOL).line,91);assert.equal(C.stats(flat(100,MON),100,MON).line,95);
assert.deepStrictEqual([C.money(46797.4),C.money(15.256),C.money(0.95123),C.money(95)],["$46,797","$15.26","$0.9512","$95"]);
assert(C.isClose(91.8,undefined,90));assert(!C.isClose(92,undefined,90));assert(!C.isClose(91,89,90)); // reached is not close
const go=(o={},price=100,low)=>C.alerts({state:{},set:C.settings({week:false,orders:{ETH:{price:90,at:1}}}),s:S(),now:MON,done:"",adv:{act:"wait",why:"w"},hour:null,bottom:6,coins:[{coin:"ETH",price,line:94,low}],...o});
assert.equal(go().out[0].title,"Ethereum: move your limit"); // Monday
assert.equal(go({now:at(1)}).out.length,0);
const near=go({now:at(1)},91);assert.equal(near.out[0].title,"Ethereum is getting close to your limit");
assert.equal(go({now:at(1),state:near.state},91).out.length,0);
const hit=go({now:at(1),state:near.state},95,89);assert.equal(hit.out[0].title,"Ethereum: the price reached your limit");
assert.equal(go({now:at(1),state:hit.state},95,89).out.length,0);
assert.equal(go({set:C.settings({coins:false,week:false,orders:{ETH:{price:90,at:1}}})},91).out.length,0);
// The buy of Bitcoin does not remove a waiting message of another coin.
assert.equal(C.waiting([{kind:"coins",week:C.weekId(MON),until:MON+DAY}],C.settings({}),MON,C.weekId(MON),[{kind:"week"}]).length,1);
// Bitcoin also says when the price gets close.
const b=C.alerts({state:{plan:C.weekId(MON)},set:C.settings({order:99}),s:S(),now:MON,done:"",adv:{act:"wait",why:"w"},hour:null,bottom:6}).out;
assert.deepStrictEqual(b.map(m=>m.title),["Bitcoin is getting close to your limit"]);
""")


def test_the_alert_program_reads_the_coins_with_an_order_only():
    node(r"""
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
const coins=[];
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);coins.push(req.coin);if(req.coin==="SOL")return new Response("x",{status:500});
 return new Response(JSON.stringify(req.interval==="1d"?days:[{t:MON-4000000,l:"100",c:"100"},{t:MON,l:"100",c:"91"}]));};
const data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{week:false,orders:{ETH:{price:90,at:MON-600000},SOL:{price:50,at:MON}}},done:""}])};
const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},got=[];
await worker.run(env,mem(),MON,async(s,m)=>{got.push(m.title);return 201;});
assert.deepStrictEqual([...new Set(coins)].sort(),["BTC","ETH","SOL"]);assert(got.includes("Ethereum is getting close to your limit"),String(got));
""")


def test_the_order_card_has_a_tab_for_each_coin():
    node(r"""
globalThis.localStorage={getItem:()=>null};
const fs=await import("node:fs"),vm=await import("node:vm");
vm.runInThisContext(fs.readFileSync(new URL("%(x)s"),"utf8"));
""".replace("%(x)s", (ROOT / "site/plan.js").as_uri()) + r"""
Object.assign(globalThis,{card:h=>h,esc:s=>String(s),pct:v=>v.toFixed(1)+"%",LATE_MS:1e12,utcMs:Date.parse});
const days=flat(100,MON),m={s:S(),change24:0,days},base={market:{prices:{ETH:days}},coinBars:{ETH:{at:MON,bars:[{t:MON,l:"91",c:"91"}]}}};
const show=plan=>planOrder(null,{plan:{...base,...plan}},MON,m);
assert(show({pick:"SOL"}).includes("Reading the prices of Solana"));
const empty=show({pick:"ETH"});for(const x of["Save my order","6% under Monday","No forced buy","$94"])assert(empty.includes(x),x);assert(!empty.includes("Deadline</span>"));
const h=show({pick:"ETH",orders:{ETH:{price:90,amount:20,at:MON}}});
for(const x of["Getting close","ETH •","Move up to $94","I moved it"])assert(h.includes(x),x);
assert(show({pick:"ETH",orders:{ETH:{id:7,price:90,amount:20,at:MON}},edit:{coin:"ETH",id:7}}).includes("Filled"));
""")


def test_an_old_order_typed_inside_an_hour_keeps_a_touch_of_that_hour():
    # After 16 days only 1-hour candles are left, and the one of the entry time started before it (review of PR 142).
    node(r"""
const H=C.HOUR,from=MON-20*DAY+H/2,hour={t:from-H/2,T:from+H/2-1,l:"89",c:"100"};
assert.equal(C.entryDay(from,MON).interval,"1h");
assert.equal(C.lowSince({bars:[hour],days:{},price:100,from,now:MON}),89);
assert.equal(C.lowSince({bars:[{...hour,t:hour.t-H,T:hour.T-H}],days:{},price:100,from,now:MON}),100); // the hour before does not count
// The alert program.
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);return new Response(JSON.stringify(req.interval==="1d"?days:req.interval==="1h"?[hour]:[{t:MON-4000000,l:"100",c:"100"},{t:MON,l:"100",c:"100"}]));};
const data={phones:JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{week:false,order:90,orderAt:from,orders:{ETH:{price:90,at:from}}},done:""}])};
data.phones=data.phones.replace('"week":false','"week":true');
const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},got=[];
await worker.run(env,mem(),MON,async(s,m)=>{got.push(m.title);return 201;});
assert(got.includes("The price reached your limit"),String(got));assert(got.includes("Ethereum: the price reached your limit"),String(got));
// The card.
globalThis.localStorage={getItem:()=>null};
const fs=await import("node:fs"),vm=await import("node:vm");
vm.runInThisContext(fs.readFileSync(new URL("%(x)s"),"utf8"));
Object.assign(globalThis,{card:h=>h,esc:s=>String(s),pct:v=>v.toFixed(1)+"%",LATE_MS:1e12,utcMs:Date.parse});
const order={price:90,amount:20,at:from},m={s:S(),change24:0,days:flat(100,MON)};
assert(planOrder(null,{plan:{order,entries:{["BTC:"+from]:[hour]}}},MON,m).includes("Check Revolut X"));
assert(planOrder(null,{plan:{pick:"ETH",orders:{ETH:order},entries:{["ETH:"+from]:[hour]},market:{prices:{ETH:flat(100,MON)}},coinBars:{ETH:{at:MON,bars:[{t:MON,l:"100",c:"100"}]}}}},MON,m).includes("Check Revolut X"));
""".replace("%(x)s", (ROOT / "site/plan.js").as_uri()))


def test_a_coin_can_have_several_limit_orders():
    node(r"""
const set=C.settings({week:false,order:90,orderAt:1,orders:{ETH:{price:90,at:1}},more:{BTC:[{price:80,at:2}],ETH:[{price:85,at:2},{price:-1},...Array(9).fill({price:70,at:3})],DOGE:[{price:1}]}});
assert.deepStrictEqual(C.ordersOf(set,"BTC").map(o=>o.price),[90,80]);assert.equal(C.ordersOf(set,"ETH").length,C.MAX_ORDERS);
assert.deepStrictEqual(app.choices(set),C.settings(set));
// Each order is told once when reached, and a lower one later on its own.
const go=(price,state={})=>C.alerts({state,set,s:S(),now:at(1),done:"",adv:{act:"wait",why:"w"},hour:null,bottom:6,coins:[{coin:"ETH",price,line:94}]});
const one=go(88),hits=r=>r.out.filter(m=>m.title.endsWith("reached your limit")).map(m=>m.body.split(":")[0]);
assert.deepStrictEqual(hits(one),["$90"]);assert.deepStrictEqual(hits(go(88,one.state)),[]);
assert.deepStrictEqual(hits(go(84,one.state)),["$85"]);assert.deepStrictEqual(hits(go(60)),["$90 and $85 and $70 and $70 and $70"]);
""")


def test_the_order_card_lists_every_order_of_the_coin():
    node(r"""
globalThis.localStorage={getItem:()=>null};
const fs=await import("node:fs"),vm=await import("node:vm");
vm.runInThisContext(fs.readFileSync(new URL("%(x)s"),"utf8"));
""".replace("%(x)s", (ROOT / "site/plan.js").as_uri()) + r"""
Object.assign(globalThis,{card:h=>h,esc:s=>String(s),pct:v=>v.toFixed(1)+"%",LATE_MS:1e12,utcMs:Date.parse});
const days=flat(100,MON),m={s:S(),change24:0,days},show=plan=>planOrder(null,{plan},MON,m);
const old={order:{price:90,amount:20,at:MON}};assert.equal(planOrdersOf(old,"BTC")[0].id,MON); // the order typed before is kept
const orders={BTC:[{id:1,price:80,amount:10,at:MON},{id:2,price:90,amount:20,at:MON}]};
const h=show({orders});for(const x of["BTC 2","Move up to $95","$80","Average after","+ Add another order"])assert(h.includes(x),x);
// Each position has its own button; there is no global one while orders are open.
assert.equal(h.split("data-planorderdone=\"1\"").length-1,2);assert(!h.includes("data-plandone"));
assert(show({}).includes("Done, I bought without an order"));
assert(h.indexOf('data-planorderedit="2"')<h.indexOf('data-planorderedit="1"'));assert(!h.includes("data-planorder="));
assert(h.includes('data-planordermove="2" data-price="95"'));assert(h.includes("Add your files to see the effect on your BTC average"));
assert(show({orders,edit:{coin:"BTC",id:"new"}}).includes("New order"));
assert(!show({orders:{BTC:Array.from({length:5},(_,i)=>({id:i+1,price:80,amount:1,at:MON}))}}).includes("Add another order"));
""")


def test_more_orders_than_one_run_can_read_are_all_watched():
    # 3 phones, 5 coins, 5 orders each: 75 entry days, each reached only on its day of entry (review of PR 150).
    node(r"""
const days=Array.from({length:400},(_,i)=>({t:Date.parse("2026-12-28T00:00:00Z")-(399-i)*DAY,h:"100",l:"100",c:"100"}));
let reads=0,n=0;
globalThis.fetch=async(url,init)=>{if(String(url).includes("summary.json"))return new Response("{}",{status:500});
 const{req}=JSON.parse(init.body);if(req.interval==="1d")return new Response(JSON.stringify(days));
 if(req.startTime<MON-2*DAY){reads++;return new Response(JSON.stringify([{t:req.startTime+600000,l:"80",c:"100"}]));}
 return new Response(JSON.stringify([{t:MON-4000000,l:"100",c:"100"},{t:MON,l:"100",c:"100"}]));};
const phone=p=>{const at=()=>MON-3*DAY-(++n)*1000,list=()=>[94,93,92,91].map(price=>({price,at:at()})),one=()=>({price:95,at:at()});
 const btc=one();return{subscription:{endpoint:"https://fcm.googleapis.com/"+p},done:"",settings:{order:btc.price,orderAt:btc.at,orders:Object.fromEntries(C.ALTS.map(c=>[c,one()])),more:Object.fromEntries(Object.keys(C.DIPS).map(c=>[c,list()]))}};};
const data={phones:JSON.stringify(["a","b","c"].map(phone))};
const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}},store=mem(),told=[];
const catchAll=async(s,m)=>{if(m.title.endsWith("reached your limit"))told.push(...m.body.split(":")[0].split(" and ").map(x=>s.endpoint+" "+m.title+" "+x));return 201;};
for(let i=0;i<7;i++){const before=reads;await worker.run(env,store,MON+i*300000,catchAll);assert(reads-before<=15);}
assert.equal(reads,75); // each day is read once
assert.equal(told.length,75);
assert.equal(Object.keys(JSON.parse(store.d.entry)).length,75);
// Removed orders are dropped from what is kept.
data.phones=JSON.stringify([{subscription:{endpoint:"https://fcm.googleapis.com/a"},settings:{},done:""}]);
await worker.run(env,store,MON+7*300000,catchAll);assert.deepStrictEqual(JSON.parse(store.d.entry),{});
""")


def test_the_order_card_shows_the_effect_on_the_average_of_the_dca_page():
    from tests.test_site_contract import node as page
    page(r"""
const days=Object.fromEntries(Array.from({length:400},(_,i)=>[CPX.dayKey(now-(400-i)*CPX.DAY),{h:100,l:100,c:100}]));
const m={s:CPX.stats(days,100,now),days,change24:0};
// Two coins bought at $150 and a reward of two coins: the average of the DCA page is $75.
const pf={revolut:{type:"revolut",rows:[["2026-05-01T10:00:00","BTC",2,300],["2026-05-02T10:00:00","BTC",2,0]]}};
const h=planOrder(null,{pf,open:[],cur:"USD",plan:{order:{price:90,amount:90,at:now}}},now,m);
assert.equal(planDca({pf},"BTC",now).avg,75);
// Keep at $90: (300+90)/5 = $78. Move to $95: (300+90)/(4+90/95) = $78.83.
has(h,"Your BTC average (DCA) now","$75","$78.00","+$3.00","$78.83","+$3.83","I moved it");
assert.equal(planDca({pf},"ETH",now),null);
// A lower order counts the orders above it: (300+90+80)/(4+1+1) = $78.33. The same figure is at the top of the card.
const two=planOrder(null,{pf,open:[],cur:"USD",plan:{orders:{BTC:[{id:1,price:80,amount:80,at:now},{id:2,price:90,amount:90,at:now}]}}},now,m);
has(two,"if all 2 orders fill","$78.33","for $170");
""")


def test_an_open_order_is_watched_after_the_weekly_buy():
    node(r"""
const set=C.settings({order:96,orderAt:MON}),done=C.weekId(MON);
const run=(price,state={})=>C.alerts({state,set,s:S(price),now:MON,done,adv:adv({s:S(price),done}),hour:null,bottom:null,low:price,days:flat(100,MON)});
const near=run(97);
assert.deepEqual(near.out.map(m=>m.title),["Bitcoin is getting close to your limit"]);
assert.equal(run(97,near.state).out.length,0); // told once
// A failed delivery is sent again, although the week is done.
assert.equal(C.waiting(near.out,set,MON,done).length,1);
assert.deepEqual(run(95).out.map(m=>m.title),["The price reached your limit"]);
""")


def test_the_chance_and_the_range_of_the_next_days():
    node(r"""
// Every past day moved up and down by 1%, with a low 2% and a high 2% away from the close.
const days=Object.fromEntries(Array.from({length:300},(_,i)=>{const c=i%2?101:100;return[C.dayKey(MON-(300-i)*DAY),{h:c*1.02,l:c*.98,c}];}));
assert.equal(C.chance48(days,100,100,MON),1);
assert.equal(C.chance48(days,100,99.5,MON),1);
assert.equal(C.chance48(days,100,90,MON),0);
const r=C.range24(days,100,MON);assert.ok(r.low>95&&r.low<100&&r.high>100&&r.high<105);
// Too few past days: nothing is said.
assert.equal(C.chance48(flat(100,MON,100),100,90,MON),null);assert.equal(C.range24(flat(100,MON),100,MON),null);
""")


def test_a_close_alert_goes_from_the_program_to_the_phone():
    # The whole path: the program, the real encryption and signature, the request to the push service (caught here), the
    # phone's own decryption (RFC 8291) and sw.js. Not covered: the push service itself and a real phone.
    node(r"""
import fs from "node:fs";
const S2=crypto.subtle,text=new TextEncoder(),join=(...a)=>new Uint8Array(Buffer.concat(a.map(x=>Buffer.from(x))));
const hkdf=async(salt,ikm,info,n)=>new Uint8Array(await S2.deriveBits({name:"HKDF",hash:"SHA-256",salt,info},await S2.importKey("raw",ikm,"HKDF",false,["deriveBits"]),n*8));
const EC={name:"ECDH",namedCurve:"P-256"},phone=await S2.generateKey(EC,false,["deriveBits"]),pub=new Uint8Array(await S2.exportKey("raw",phone.publicKey)),auth=crypto.getRandomValues(new Uint8Array(16));
const sub={endpoint:"https://fcm.googleapis.com/fcm/send/test",keys:{p256dh:push.b64(pub),auth:push.b64(auth)}};
// Bitcoin at 97, an order at 96 (1% under), this week already bought.
const posts=[];
globalThis.fetch=async(url,init)=>{
 if(url===sub.endpoint){posts.push(init);return{status:201,ok:true};}
 if(!String(url).includes("hyperliquid"))return{ok:false,status:404};
 const q=JSON.parse(init.body).req,step=q.interval==="1d"?DAY:300000,n=q.interval==="1d"?300:300;
 return{ok:true,json:async()=>Array.from({length:n},(_,i)=>{const t=MON-(n-1-i)*step,c=i===n-1?97:i%2?101:100;return{t,h:c,l:c,c};})};
};
const data={phones:JSON.stringify([{subscription:sub,settings:{order:96,orderAt:MON,zone:false,big:false},done:C.weekId(MON)}])};
const env={ALERTS:{get:async k=>k in data?JSON.parse(data[k]):null,put:async(k,v)=>{data[k]=v;}}};
assert.equal((await worker.run(env,mem(),MON)).sent,1);
assert.match(posts[0].headers.authorization,/^vapid t=.+, k=.+/);assert.equal(posts[0].headers["content-encoding"],"aes128gcm");
const body=posts[0].body,salt=body.slice(0,16),len=body[20],sender=body.slice(21,21+len),sealed=body.slice(21+len);
const shared=new Uint8Array(await S2.deriveBits({name:"ECDH",public:await S2.importKey("raw",sender,EC,false,[])},phone.privateKey,256));
const ikm=await hkdf(auth,shared,join(text.encode("WebPush: info\0"),pub,sender),32);
const key=await S2.importKey("raw",await hkdf(salt,ikm,text.encode("Content-Encoding: aes128gcm\0"),16),"AES-GCM",false,["decrypt"]);
const plain=new Uint8Array(await S2.decrypt({name:"AES-GCM",iv:await hkdf(salt,ikm,text.encode("Content-Encoding: nonce\0"),12)},key,sealed));
const message=JSON.parse(new TextDecoder().decode(plain.slice(0,-1)));
// The phone shows it.
const on={},shown=[];
new Function("self","clients",fs.readFileSync("%(root)s/site/sw.js","utf8"))({addEventListener:(n,f)=>{on[n]=f;},registration:{showNotification:async(t,o)=>shown.push([t,o.body])}},{});
on.push({data:{json:()=>message},waitUntil:p=>p});
assert.equal(shown[0][0],"Bitcoin is getting close to your limit");
assert.match(shown[0][1],/your limit \$96\. Chance that the Hyperliquid price reaches it within 48 hours: (\d+%|under 1%|over 99%)\./);
""".replace("%(root)s", ROOT.as_posix()))
