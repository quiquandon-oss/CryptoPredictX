"""The private door of Muse: closed without its own login, six actions only, and the same checks as the hourly reader. All values are invented."""
import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from models import move_alerts as ma
from models import muse_cards as mc
from tests.test_move_alerts import ALERT, OK, body, ledger
from tests.test_muse_cards import EVENT, POSTED, VOICE

ROOT = Path(__file__).resolve().parents[1]
DOOR = ROOT / "door/muse_door.js"
SETUP = r"""
import assert from "node:assert";
import door,{check,loggedIn,readMove,readResults} from "%s";
const TEAM="team.cloudflareaccess.com",AUD="d".repeat(64),RSA={name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"};
const make=()=>crypto.subtle.generateKey({...RSA,modulusLength:2048,publicExponent:new Uint8Array([1,0,1])},true,["sign","verify"]);
const NOW=Date.parse("2026-12-24T14:00:00Z"),S=NOW/1000,good=await make(),other=await make(),b64=x=>Buffer.from(x).toString("base64url");
const pass=async(p={},h={},key=good)=>{const t=b64(JSON.stringify({alg:"RS256",kid:"k1",...h}))+"."+b64(JSON.stringify({iss:"https://"+TEAM,aud:[AUD],exp:S+600,...p}));return t+"."+b64(await crypto.subtle.sign(RSA.name,key.privateKey,Buffer.from(t)));};
const jwk={...await crypto.subtle.exportKey("jwk",good.publicKey),kid:"k1"},outside=[];
globalThis.fetch=async u=>{outside.push(String(u));return Response.json({keys:[jwk]});};
const kv=(m=new Map())=>({m,writes:[],async get(k){return m.has(k)?JSON.parse(m.get(k)):null;},async put(k,v){this.writes.push(k);m.set(k,v);},async list({prefix,limit}){return{keys:[...m.keys()].filter(k=>k.startsWith(prefix)).slice(0,limit).map(name=>({name}))};}});
const env=(o={})=>({ACCESS_TEAM:TEAM,ACCESS_AUD:AUD,DOOR_OPEN:"yes",MUSE:kv(),...o}),TOKEN=await pass();
const send=(body,e,o={})=>door.fetch(new Request("https://door.example"+(o.path||"/mcp"),{method:o.method||"POST",headers:{"content-type":"application/json",...(o.token===null?{}:{"cf-access-jwt-assertion":o.token||TOKEN}),...o.headers},...(o.method==="GET"?{}:{body:typeof body==="string"?body:JSON.stringify(body)})}),e,{},o.now||NOW);
const rpc=async(method,params,e,o)=>(await send({jsonrpc:"2.0",id:7,method,params},e,o)).json(),tool=async(name,args,e,o)=>(await rpc("tools/call",{name,arguments:args},e,o)).result;
const EVENT=%s,VOICE=%s;
"""


def node(checks: str) -> str:
    if not shutil.which("node"):
        pytest.skip("node is not installed")
    setup = SETUP % (DOOR.as_uri(), json.dumps(EVENT), json.dumps(VOICE))
    done = subprocess.run(["node", "--input-type=module", "-"], input=setup + checks, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1500:]
    return done.stdout


def test_the_door_and_the_app_check_the_login_in_the_same_way():
    def part(path):
        s = path.read_text()
        return s[s.index("export async function loggedIn"):s.index("}catch(e){return false;}\n}")]
    assert part(DOOR) == part(ROOT / "site/_worker.js")


def test_the_door_and_the_app_read_the_cards_in_the_same_way():
    def part(path):
        s = path.read_text()
        return s[s.index("async function shown"):s.index("\n}\n", s.index("async function shown"))]
    assert part(DOOR) == part(ROOT / "site/_worker.js")


def test_the_lists_are_the_same_as_in_the_hourly_reader():
    s = DOOR.read_text()
    for name, want in (("TOPICS", mc.TOPICS), ("OFFICIAL", mc.OFFICIAL), ("NEWS", mc.NEWS)):
        assert tuple(json.loads(re.search(rf"const {name}=(\[.*?\])[,;]", s)[1])) == want
    assert "MOST={events:10,voices:5}" in s and mc.MOST == {"events": 10, "voices": 5}


def test_without_the_pass_of_the_door_nothing_opens():
    node(r"""
const e=env(),[a,b,c]=TOKEN.split(".");
const bad={none:null,text:"x",changed:a+"."+b64(JSON.stringify({iss:"https://"+TEAM,aud:[AUD],exp:S+9999}))+"."+c,signer:await pass({},{},other),old:await pass({exp:S-1}),app:await pass({aud:["a".repeat(64)]}),team:await pass({iss:"https://evil.cloudflareaccess.com"}),alg:await pass({},{alg:"none"})};
for(const[k,token]of Object.entries(bad))for(const name of["read_cards","update_cards","send_move","send_results","read_technical","send_readings"]){const r=await send({jsonrpc:"2.0",id:1,method:"tools/call",params:{name,arguments:{voices:[]}}},e,{token});assert.equal(r.status,403,k);}
for(const o of[{ACCESS_AUD:""},{ACCESS_TEAM:"evil.com"}])assert.equal((await send({jsonrpc:"2.0",id:1,method:"tools/list"},env(o))).status,403);
assert.equal(e.MUSE.writes.length,0);
""")


def test_muse_sees_six_actions_and_can_do_nothing_else():
    node(r"""
const e=env(),i=(await rpc("initialize",{protocolVersion:"2025-06-18",capabilities:{},clientInfo:{name:"x",version:"1"}},e)).result;
assert.equal(i.protocolVersion,"2025-06-18");assert.deepEqual(i.capabilities,{tools:{}});assert.equal((await rpc("initialize",{protocolVersion:"1999-01-01"},e)).result.protocolVersion,"2025-11-25");
const {tools}=(await rpc("tools/list",{},e)).result;assert.deepEqual(tools.map(t=>t.name),["read_cards","update_cards","send_move","send_results","read_technical","send_readings"]);assert.equal(tools[4].annotations.readOnlyHint,true);assert.equal(tools[5].annotations.readOnlyHint,false);assert.equal(tools[2].annotations.readOnlyHint,false);assert.equal(tools[0].annotations.readOnlyHint,true);assert.equal(tools[1].annotations.readOnlyHint,false);
assert(tools.every(t=>t.inputSchema.type==="object"&&t.inputSchema.additionalProperties===false));assert.deepEqual((await rpc("ping",undefined,e)).result,{});
assert.equal((await send({jsonrpc:"2.0",method:"notifications/initialized"},e)).status,202);
for(const name of["delete_cards","constructor","",undefined])assert.equal((await rpc("tools/call",{name},e)).error.code,-32602);
for(const m of["resources/list","toString"])assert.equal((await rpc(m,{},e)).error.code,-32601);
const status=async(b,o)=>(await send(b,e,o)).status,ok={jsonrpc:"2.0",id:1,method:"ping"};
assert.equal(await status(ok,{path:"/"}),404);assert.equal(await status(ok,{path:"/private/etf-days"}),404);assert.equal(await status(ok,{method:"GET"}),405);
// A form of another website in the owner's browser cannot send this type.
for(const t of["text/plain","application/x-www-form-urlencoded","application/jsonx"])assert.equal(await status(ok,{headers:{"content-type":t}}),415);
for(const b of["{",[ok],"null",{id:1,method:"ping"},{jsonrpc:"2.0",id:{},method:"ping"},{jsonrpc:"2.0",id:1}])assert.equal(await status(b),400);
assert.equal(await status(JSON.stringify({...ok,params:{x:"y".repeat(40000)}})),413);
assert.equal(e.MUSE.writes.length,0);assert(outside.every(u=>u==="https://"+TEAM+"/cdn-cgi/access/certs"));
""")


def test_an_update_is_kept_forever_and_changes_only_the_lists_that_were_sent():
    node(r"""
const e=env();assert.deepEqual((await tool("read_cards",{},e)).structuredContent,{events:null,voices:null,move:null,results:null,readings:null});
const r=await tool("update_cards",{events:[EVENT],voices:[VOICE]},e);assert(!r.isError);assert.deepEqual(r.structuredContent.saved,["events","voices"]);assert.deepEqual(JSON.parse(r.content[0].text),r.structuredContent);
const at="2026-12-24T14:00:00.000Z",now=(await tool("read_cards",{},e)).structuredContent;assert.deepEqual(now,{events:{posted_at:at,rows:[EVENT]},voices:{posted_at:at,rows:[VOICE]},move:null,results:null,readings:null});
const later=NOW+36e5;await tool("update_cards",{voices:[]},e,{now:later,token:await pass({exp:later/1000+60})});
assert.deepEqual((await tool("read_cards",{},e)).structuredContent,{events:now.events,voices:{posted_at:"2026-12-24T15:00:00.000Z",rows:[]},move:null,results:null,readings:null});
const old=[...e.MUSE.m.keys()].filter(k=>k.startsWith("v/"));assert.equal(old.length,2);assert.deepEqual(JSON.parse(e.MUSE.m.get(old[0])),{posted_at:at,events:[EVENT],voices:[VOICE]});
assert(e.MUSE.writes[0].startsWith("v/2026-12-24T14:00:00.000Z-")); // the copy first
""")


def test_a_failed_update_leaves_both_cards_as_they_were():
    node(r"""
const old={...EVENT,name:"Old event"},was={...VOICE,text:"Old voice."},seen=async e=>(await tool("read_cards",{},e)).structuredContent;
const later=NOW+36e5,o={now:later,token:await pass({exp:later/1000+60})};
for(const start of[[{events:[old],voices:[was]}],[{events:[old]},{voices:[was]}],[]])for(const args of[{events:[EVENT],voices:[VOICE]},{events:[EVENT]},{voices:[VOICE]}]){
 // Every save of the update fails once: the first, then the second, until no save is left to fail.
 for(let fail=1,done=false;!done;fail++){
  const e=env();for(const a of start)assert(!(await tool("update_cards",a,e)).isError);
  const before=await seen(e),put=e.MUSE.put;let n=0;e.MUSE.put=async function(k,v){if(++n===fail)throw new Error("inside text");return put.call(this,k,v);};
  const r=await tool("update_cards",args,e,o),after=await seen(e);
  if(r.isError)assert.deepEqual(after,before);
  else{done=true;assert.equal(n,2);for(const k of["events","voices"])assert.deepEqual(after[k],args[k]?{posted_at:"2026-12-24T15:00:00.000Z",rows:args[k]}:before[k]);}
 }}
""")


def test_updates_in_the_same_moment_keep_their_order():
    node(r"""
// The clock stands still for all updates, or goes back a little between them.
const seen=async e=>(await tool("read_cards",{},e)).structuredContent,E=n=>({...EVENT,name:"Event "+n}),V=n=>({...VOICE,text:"Voice "+n+"."});
for(const back of[0,1,400]){
 const e=env(),want={events:null,voices:null};let n=0;
 for(const kinds of[["events","voices"],["events"],["events","voices"],["voices"],["voices"],["events"],["events","voices"],["events","voices"]]){
  n++;const args={};if(kinds.includes("events"))want.events=(args.events=[E(n)]);if(kinds.includes("voices"))want.voices=(args.voices=[V(n)]);
  assert(!(await tool("update_cards",args,e,{now:NOW+5000-back*n})).isError);const x=await seen(e);assert.deepEqual({events:x.events?.rows??null,voices:x.voices?.rows??null},want,back+" "+n);
 }
 assert.equal([...e.MUSE.m.keys()].filter(k=>k.startsWith("v/")).length,8);
}
""")


def test_a_check_a_mistake_or_a_closed_switch_changes_nothing():
    node(r"""
const e=env(),t=(await tool("update_cards",{test:true,events:[EVENT,{...EVENT,importance:9}]},e)).structuredContent;assert.deepEqual(t,{accepted:true,test:true,saved:[],problems:["events 2: bad importance"]});
const none=(await tool("update_cards",{voices:[{...VOICE,url:"https://example.com/a"}]},e)).structuredContent;assert.deepEqual(none,{accepted:false,test:false,saved:[],problems:["voices 1: not an official or well-known source"]});
for(const a of[{},{events:{}},{events:Array(11).fill(EVENT)},{voices:Array(6).fill(VOICE)},{test:"no",events:[EVENT]},{other:[]}])assert.equal((await tool("update_cards",a,e)).isError,true);
assert.equal((await tool("update_cards",[],e)).isError,true);
for(const DOOR_OPEN of[undefined,"no","true",""]){const x=env({DOOR_OPEN,MUSE:e.MUSE}),r=await tool("update_cards",{events:[EVENT]},x);assert.equal(r.isError,true);assert.match(r.content[0].text,/switched off/);assert(!(await tool("read_cards",{},x)).isError);}
assert.equal(e.MUSE.writes.length,0);
const broken=env({MUSE:{list:async()=>({keys:[]}),put:async()=>{throw new Error("inside text")},get:async()=>{throw new Error("inside text")}}});
for(const n of["read_cards","update_cards"]){const r=await tool(n,{events:[EVENT]},broken);assert.equal(r.isError,true);assert(!JSON.stringify(r).includes("inside text"));}
""")


def test_thirty_updates_a_day_at_most():
    node(r"""
const e=env();for(let i=0;i<30;i++)assert(!(await tool("update_cards",{voices:[]},e)).isError);
const n=e.MUSE.writes.length,r=await tool("update_cards",{voices:[]},e);assert.equal(r.isError,true);assert.match(r.content[0].text,/too many updates today/);assert.equal(e.MUSE.writes.length,n);
const next=NOW+864e5;assert(!(await tool("update_cards",{voices:[]},e,{now:next,token:await pass({exp:next/1000+60})})).isError);
""")


E, V = (lambda **k: {**EVENT, **k}), (lambda **k: {**VOICE, **k})
SAME = [
    {"events": [EVENT], "voices": [VOICE]}, {"events": []}, {"voices": []}, {}, {"events": {}}, {"events": None}, {"events": [EVENT] * 11}, {"events": [3, EVENT]}, {"events": [None]},
    {"events": [E(time_utc="2026-12-31T13:30:00Z"), EVENT], "voices": [V(said_utc="2026-12-24T07:00:00Z"), VOICE]},
    *({"events": [E(**c), EVENT]} for c in (
        {"time_utc": "2026-12-24T13:59:59Z"}, {"time_utc": "2026-12-24T14:00:00Z"}, {"time_utc": "2026-12-31T14:00:00Z"}, {"time_utc": "2026-12-31T14:00:01Z"}, {"time_utc": "2026-12-31T00:00:00Z", "all_day": True}, {"time_utc": "2027-01-01T00:00:00Z", "all_day": True}, {"time_utc": "Friday"}, {"time_utc": None},
        {"time_utc": "2026-12-32T00:00:00Z"}, {"time_utc": "2026-02-30T00:00:00Z"}, {"time_utc": "2026-12-30T19:00:00.5Z"}, {"time_utc": "2026-12-30T19:00:00+01:00"}, {"time_utc": "2026-12-30T24:00:00Z"},
        {"time_utc": "2026-12-24T00:00:00Z", "all_day": True}, {"time_utc": "2026-12-23T00:00:00Z", "all_day": True}, {"all_day": True}, {"all_day": 1}, {"all_day": None},
        {"importance": 4}, {"importance": 0}, {"importance": True}, {"importance": "2"}, {"importance": None},
        {"name": ""}, {"name": " "}, {"name": "x" * 60}, {"name": "x" * 61}, {"name": "é" * 60}, {"name": "😀" * 60}, {"name": "😀" * 61}, {"name": 3}, {"name": "**Fed** `notes` [a](https://b.example) ."},
        {"name": "a\u202eb"}, {"name": "a\u00a0b"}, {"name": "a\nb"}, {"name": "a\u200bb"}, {"name": "\\*a"}, {"name": "a <b>"}, {"why": "See www.example.com"}, {"why": "HTTP://a.example"}, {"why": "a@b.example"}, {"why": "a@b"},
        {"url": None}, {"url": "http://www.federalreserve.gov/a"}, {"url": "https://FederalReserve.gov/a"}, {"url": "https://federalreserve.gov.example.com/a"}, {"url": "https://myfederalreserve.gov/a"},
        {"url": "https://www.federalreserve.gov"}, {"url": "https://federalreserve.gov:443/a"}, {"url": "https://a@federalreserve.gov/"}, {"url": "https://example.com\\.federalreserve.gov/"}, {"url": "https://www.reuters.com/a"},
        {"url": "https://federalreserve.gov/" + "a" * 381}, {"url": "https://federalreserve.gov/" + "a" * 382}, {"url": "https://federalreserve.gov/a\n"})),
    *({"voices": [V(**c), VOICE]} for c in (
        {"said_utc": "2026-12-23T14:00:00Z"}, {"said_utc": "2026-12-23T13:59:59Z"}, {"said_utc": "2026-12-24T14:00:01Z"}, {"published_utc": "2026-12-24T08:09:59Z"}, {"published_utc": "2026-12-24T14:00:01Z"},
        {"who": "x" * 41}, {"text": "x" * 161}, {"words_or_decision": "x"}, {"words_or_decision": None}, {"topic": []}, {"topic": "constructor"}, {"source": None}, {"url": "javascript:alert(1)"},
        {"url": "https://x.com/a"}, {"url": "https://www.gov.uk/a"}, {"url": "https://asia.nikkei.com/a"}, {"url": "https://reuters.com.example.com/"}))]


def test_the_door_decides_exactly_like_the_hourly_reader():
    out = node("for(const x of " + json.dumps(SAME) + "){let r;try{const{lists,problems}=check(x,NOW);r=[lists,problems];}catch(e){r=e.message;}console.log(JSON.stringify(r));}").splitlines()
    assert len(out) == len(SAME)
    for data, got in zip(SAME, out):
        try:
            want = list(mc.parse("```json\n" + json.dumps({"schema": mc.SCHEMA, "test": False, **data}) + "\n```", POSTED))
        except mc.Rejected as e:
            want = str(e)
        assert json.loads(got) == want, data
    assert POSTED == dt.datetime(2026, 12, 24, 14, tzinfo=dt.timezone.utc)


# Fast moves. The invented prices are those of tests/test_move_alerts.py: 50,000 until 13:30, then 48,300.
MOVE = {k: v for k, v in OK.items() if k not in ("schema", "alert_utc")} | {"sources": [{**OK["sources"][0], "url": "https://www.reuters.com/a"}]}
MOVES = "const MOVE=" + json.dumps(MOVE) + r""";
const BAR=9e5,T=Date.parse("2026-12-24T14:24:00Z"),asked=[];let until=Date.parse("2026-12-24T14:15:00Z"),answer=null;
const certs=globalThis.fetch;globalThis.fetch=async(u,o)=>{
 if(u!=="https://api.hyperliquid.xyz/info")return certs(u,o);
 const{type,req}=JSON.parse(o.body);asked.push(req);assert.equal(type,"candleSnapshot");assert.equal(req.coin,"BTC");if(answer)return answer();
 const out=[];for(let t=Math.ceil(req.startTime/BAR)*BAR;t<=Math.min(req.endTime,until);t+=BAR){const p=t<Date.parse("2026-12-24T13:30:00Z")?50000:48300;out.push({t,l:String(p-40),h:String(p+40)});}
 return Response.json(out);};
const at=async t=>({now:t,token:await pass({exp:t/1000+60})}),card=async(e,o)=>(await tool("read_cards",{},e,o)).structuredContent.move;
"""


def test_a_fast_move_is_shown_and_its_final_answer_replaces_only_the_reason():
    node(MOVES + r"""
const e=env(),o=await at(T);await tool("update_cards",{events:[EVENT]},e,o);
const r=(await tool("send_move",{...MOVE,test:false,reason:"no clear reason",news_type:"none",sources:[]},e,o)).structuredContent;assert.deepEqual([r.accepted,r.saved,r.reason_shown,r.problems],[true,["move"],false,[]]);
let c=await card(e,o);assert.deepEqual([c.stage,c.reason,c.price_before,c.price_alert,c.move_pct,c.alert_utc],["first",null,50000,48300,-3.4,"2026-12-24T14:20:00Z"]);
const again=await tool("send_move",{...MOVE,test:false},e,o);assert.equal(again.isError,true);assert.match(again.content[0].text,/already saved/);
until=T+2*36e5;const p=await at(until);assert(!(await tool("send_move",{...MOVE,test:false,stage:"update",price_now:48310,move_pct:-3.38},e,p)).isError);
c=await card(e,p);assert.deepEqual([c.stage,c.reason,c.price_alert,c.move_pct,c.sources.length],["update","New tariffs on imports.",48300,-3.4,1]);
assert.equal((await tool("read_cards",{},e,p)).structuredContent.events.rows.length,1);
const copies=[...e.MUSE.m.keys()].filter(k=>k.startsWith("v/"));assert.equal(copies.length,3);assert.equal(JSON.parse(e.MUSE.m.get(copies[2])).move.stage,"update");
const w=e.MUSE.writes.slice(-2);assert(w[0].startsWith("v/")&&w[1]==="moves"); // the copy first
assert(outside.every(u=>u==="https://"+TEAM+"/cdn-cgi/access/certs"));
""")


def test_a_move_that_our_prices_do_not_show_is_refused():
    node(MOVES + r"""
const e=env(),o=await at(T),bad=async(x,why)=>{const r=await tool("send_move",{...MOVE,test:false,...x},e,o);assert.equal(r.isError,true,JSON.stringify(x));assert.match(r.content[0].text,why);assert(!r.content[0].text.includes("inside text"));};
await bad({price_1h_ago:51000,price_now:49266},/do not fit/);await bad({price_now:47500,move_pct:-5},/do not fit/);
until=Date.parse("2026-12-24T14:00:00Z");await bad({},/do not reach/);until=T;
for(const a of[()=>new Response("",{status:500}),()=>{throw new Error("inside text")},()=>Response.json([]),()=>Response.json({}),()=>Response.json([{t:T,l:"x",h:"1"}]),()=>Response.json([{t:T,l:"0",h:"1"}]),()=>Response.json([null])]){answer=a;await bad({},/not saved, try again/);}
answer=null;const n=asked.length;for(const x of[{alert_id:"x"},{move_pct:3.4},{price_now:49000,move_pct:-2},{stage:"last"},{sources:null},{test:"no"}])await bad(x,/./);assert.equal(asked.length,n);
for(const DOOR_OPEN of["no",undefined]){const r=await tool("send_move",MOVE,env({DOOR_OPEN,MUSE:e.MUSE}),o);assert.match(r.content[0].text,/switched off/);}
assert.equal(e.MUSE.writes.length,0);
const full=env();for(let i=0;i<30;i++)await tool("update_cards",{voices:[]},full,o);const w=full.MUSE.writes.length;assert.match((await tool("send_move",{...MOVE,test:false},full,o)).content[0].text,/too many updates/);assert.equal(full.MUSE.writes.length,w);
""")


def test_a_test_of_a_small_move_checks_the_prices_and_saves_nothing():
    node(MOVES + r"""
const e=env(),o=await at(T),small={...MOVE,test:true,price_1h_ago:50000,price_now:48300*1.004,move_pct:-3.01};
for(const x of[{test:true,price_1h_ago:47000,price_now:47000,move_pct:0},{test:true,price_now:47000,move_pct:-6}]){const r=await tool("send_move",{...MOVE,...x},e,o);assert.equal(r.isError,true);assert.match(r.content[0].text,/do not fit/);}
let r=(await tool("send_move",small,e,o)).structuredContent;assert.deepEqual([r.accepted,r.test,r.saved],[true,true,[]]);
answer=()=>Response.json([0,1,2,3,4,5,6,7].map(i=>({t:Date.parse("2026-12-24T12:45:00Z")+i*BAR,l:"48000",h:"48400"})));
const calm={...MOVE,price_1h_ago:48310,price_now:48300,move_pct:-.02};r=(await tool("send_move",{...calm,test:true},e,o)).structuredContent;assert.equal(r.accepted,true);
assert.equal((await tool("send_move",{...calm,test:false},e,o)).isError,true);assert.equal(e.MUSE.writes.length,0);
""")


def test_only_good_sources_can_give_a_reason_because_nobody_approves_the_message():
    node(MOVES + r"""
const s=MOVE.sources[0],bad={...s,url:"https://reuters.com.example.com/a"};
let x=readMove({...MOVE,test:false,sources:[bad]},T);assert.equal(x.row.reason,null);assert(!("sources" in x.row));assert.equal(x.problems.length,2);assert.match(x.problems[0],/^sources 1: not an official/);
x=readMove({...MOVE,test:false,sources:[bad,s]},T);assert.deepEqual(x.row.sources,[s]);assert.equal(x.row.reason,MOVE.reason);
x=readMove({...MOVE,test:false,event_utc:null,sources:[{...s,published_utc:"2026-12-24T14:00:00Z"},bad]},T);assert.equal(x.row.reason,null); // the only early source is not a good one
""")


def test_the_newest_move_counts_and_old_ones_leave_the_list():
    node(MOVES + r"""
const e=env(),row=(alert_utc,stage,x={})=>({alert_utc,stage,price_before:1,price_alert:2,move_pct:3,...x}),A="2026-12-23T14:00:00Z",B="2026-12-24T09:00:00Z";
e.MUSE.m.set("moves",JSON.stringify([row(B,"update",{reason:"b"}),row(A,"first")]));assert.equal((await card(e)).reason,"b");
const o=await at(T);assert(!(await tool("send_move",{...MOVE,test:false},e,o)).isError);assert.deepEqual(JSON.parse(e.MUSE.m.get("moves")).map(x=>x.alert_utc),[B,"2026-12-24T14:20:00Z"]);assert.equal((await card(e,o)).alert_utc,"2026-12-24T14:20:00Z");
""")


SRC = MOVE["sources"][0]
CHANGES = [{}, {"test": True}, {"stage": "last"}, {"stage": "update"}, {"alert_id": "2026-12-24"}, {"alert_id": "2026-12-24T14:20:00Z"}, {"alert_id": "2026-12-24T14:27Z"}, {"alert_id": "2026-12-20T14:20Z"}, {"alert_id": "2026-13-24T14:20Z"}, {"alert_id": None},
           {"move_start_utc": "2026-12-24T12:20:00Z"}, {"move_start_utc": "2026-12-24T12:19:59Z"}, {"move_start_utc": "2026-12-24T14:20:00Z"}, {"move_start_utc": "2026-12-24T14:20:01Z"}, {"move_start_utc": None},
           {"move_pct": 3.4}, {"move_pct": -5}, {"move_pct": -3.31}, {"move_pct": -3.29}, {"move_pct": "3"}, {"price_now": 49000, "move_pct": -2.0}, {"price_now": True}, {"price_now": 0}, {"price_now": 48540, "move_pct": -2.92}, {"price_now": 48490, "move_pct": -3.02},
           {"price_1h_ago": 51000, "price_now": 49266}, {"price_1h_ago": 50289, "price_now": 48300, "move_pct": -3.96}, {"price_1h_ago": 50291, "price_now": 48300, "move_pct": -3.96}, {"price_now": 47500, "move_pct": -5.0},
           {"news_type": "x"}, {"news_type": "none"}, {"words_or_decision": []}, {"duration": None}, {"reason": ""}, {"reason": "No clear reason."}, {"reason": "NO CLEAR REASON"}, {"reason": "x" * 300}, {"reason": "x" * 301}, {"reason": "See https://a.example"}, {"reason": "Write to a@b.example"}, {"reason": 3},
           {"event_utc": "yesterday"}, {"event_utc": None}, {"event_utc": "2026-12-24T13:30:00Z"}, {"event_utc": "2026-12-24T13:30:01Z"}, {"sources": None}, {"sources": []}, {"sources": [3]}, {"sources": [SRC] * 2}, {"sources": [SRC] * 3},
           *({"sources": [{**SRC, **c}]} for c in ({"url": "http://reuters.com/a"}, {"url": "javascript:alert(1)"}, {"url": None}, {"name": ""}, {"name": "x" * 61}, {"published_utc": "2026-12-24T14:24:00Z"}, {"published_utc": "2026-12-24T14:24:01Z"}, {"published_utc": None})),
           {"event_utc": None, "sources": [{**SRC, "published_utc": "2026-12-24T13:30:00Z"}]}, {"event_utc": None, "sources": [{**SRC, "published_utc": "2026-12-24T13:30:01Z"}]}]


def test_the_door_judges_a_move_exactly_like_the_hourly_reader(tmp_path):
    bars, posted = ma.read_bars(ledger(tmp_path)), ALERT + dt.timedelta(minutes=4)
    out = node(MOVES + "until=Date.parse('2026-12-24T14:45:00Z');import{realPrices}from'" + DOOR.as_uri() + "';for(const x of " + json.dumps(CHANGES) +
               "){let r;try{const{row}=readMove({...MOVE,test:false,...x},T);await realPrices(row);r=row;}catch(e){assert.equal(e.constructor.name,'Refused',String(e.stack));r=null;}console.log(JSON.stringify(r));}").splitlines()
    assert len(out) == len(CHANGES) and sum(x != "null" for x in out) > 15
    for change, got in zip(CHANGES, out):
        try:
            want = ma.parse(body(**{**MOVE, **change, "test": False}), posted, bars)
            want = {k: v for k, v in want.items() if k not in ("posted_at", "refused")}
        except ma.Rejected:
            want = None
        if change == {"test": True}:
            continue
        assert json.loads(got) == want, change


def test_the_move_types_and_limits_are_those_of_the_hourly_reader():
    s = DOOR.read_text()
    assert tuple(json.loads(re.search(r"const MOVE_TYPES=(\[.*?\]);", s)[1])) == ma.TYPES and tuple(json.loads(re.search(r"DURATIONS=(\[.*?\]),", s)[1])) == ma.DURATIONS
    assert f"MIN_MOVE={ma.MIN_MOVE:g}," in s and "PRICE_GAP=.005," in s and ma.PRICE_GAP == 0.005 and "BAR=15*60000," in s and ma.AROUND_MS == 15 * 60000


R = {"time_utc": "2026-12-23T13:30:00Z", "name": "US economic growth", "real": 3.1, "expected": 2.6, "unit": "percent", "url": "https://www.bea.gov/a", "expected_url": "https://www.reuters.com/a", "expected_utc": "2026-12-23T08:00:00Z"}


def test_results_are_kept_and_only_good_numbers_with_good_sources_count():
    node("const R=" + json.dumps(R) + r""";
const e=env(),put=async a=>tool("send_results",a,e),seen=async()=>(await tool("read_cards",{},e)).structuredContent;
await tool("update_cards",{events:[EVENT]},e);
const older={...R,time_utc:"2026-12-22T15:00:00Z",name:"Home sales",real:4.05,expected:null,unit:"million"};delete older.expected_url;delete older.expected_utc;
let r=await put({results:[older,R]});assert.deepEqual(r.structuredContent.saved,["results"]);assert.deepEqual(r.structuredContent.problems,[]);
let s=await seen();assert.deepEqual(s.results,{posted_at:"2026-12-24T14:00:00.000Z",rows:[R,older]});assert.deepEqual(s.events.rows,[EVENT]);
const w=e.MUSE.writes.slice(-2);assert(w[0].startsWith("v/")&&w[1]==="results");assert.deepEqual(JSON.parse(e.MUSE.m.get(w[0])).results,[R,older]);
// A bad expected number or source: the real number stays, the expected one is left out and named.
for(const bad of[{expected_url:"https://example.com/a"},{expected_url:undefined},{expected:"2.6"},{expected:2.60001},{expected_utc:undefined},{expected_utc:"x"},{expected_utc:"2026-12-23T13:30:00Z"},{expected_utc:"2026-12-23T13:30:01Z"},{expected_utc:"2026-12-24T09:00:00Z"}]){
 r=(await put({test:true,results:[{...R,...bad}]})).structuredContent;assert.deepEqual([r.accepted,r.test,r.saved],[true,true,[]]);assert.match(r.problems[0],/^results 1: the expected number was left out: /);
 const{rows}=readResults([{...R,...bad}],NOW);assert.equal(rows[0].expected,null);assert(!("expected_url" in rows[0])&&!("expected_utc" in rows[0]));assert.equal(rows[0].real,3.1);}
const just=readResults([{...R,expected_utc:"2026-12-23T13:29:59Z"}],NOW);assert.deepEqual([just.rows[0].expected,just.rows[0].expected_utc,just.problems],[2.6,"2026-12-23T13:29:59Z",[]]);assert.match(readResults([{...R,expected_utc:R.time_utc}],NOW).problems[0],/not from before the event/);
// A bad entry is left out; if nothing is good, the old list stays.
const n=e.MUSE.writes.length,wrong=[{time_utc:"2026-12-17T13:59:59Z"},{time_utc:"2026-12-24T14:00:01Z"},{time_utc:"x"},{name:""},{name:"See https://a.example"},{real:null},{real:"3"},{real:2e6},{real:NaN},{unit:"x"},{unit:"constructor"},{url:"https://www.reuters.com/a"},{url:"javascript:alert(1)"}];
for(const x of wrong){r=(await put({results:[{...R,...x}]})).structuredContent;assert.deepEqual([r.accepted,r.saved,r.problems.length],[false,[],1],JSON.stringify(x));}
for(const x of[{},{results:null},{results:{}},{results:Array(11).fill(R)},{results:[R],test:"no"}])assert.equal((await put(x)).isError,true);
assert.equal((await tool("send_results",{results:[R]},env({DOOR_OPEN:"no",MUSE:e.MUSE}))).isError,true);
assert.equal(e.MUSE.writes.length,n);assert.equal((await seen()).results.rows.length,2);
assert.deepEqual(readResults([R,R,null],NOW).problems,["results 2: this event is in the list twice","results 3: bad entry"]);
for(const t of["2026-12-17T14:00:00Z","2026-12-24T14:00:00Z"])assert.equal(readResults([{...R,time_utc:t}],NOW).rows.length,1);
assert.deepEqual((await put({results:[]})).structuredContent.saved,["results"]);assert.deepEqual((await seen()).results.rows,[]);
assert(outside.every(u=>u==="https://"+TEAM+"/cdn-cgi/access/certs"));
""")
