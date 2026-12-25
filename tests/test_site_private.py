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
assert.deepEqual(Object.keys(x).sort(),["BTC","ETH","HYPE","LINK"]);assert(Object.values(x).every(v=>v.length===8&&v.at(-1)[0]===D(1)));
const p=calls.filter(c=>c[0].includes("cryptoetf"));assert.equal(p.length,4);assert(p.every(c=>c[0]==="https://mcp.cryptoetf.today/mcp"));assert.deepEqual(p.map(c=>JSON.parse(c[1].body).params.arguments.asset).sort(),["btc","eth","hyp","link"]);
assert(p.every(c=>!JSON.stringify(c[1]).includes(t)&&Object.keys(c[1].headers).sort().join()==="accept,content-type")); // no login pass and no key goes to the provider
await ask(t);assert.equal(calls.filter(c=>c[0].includes("cryptoetf")).length,4); // used for 30 minutes
assert.equal((await ask(t,"/private/other")).status,404);assert.equal((await ask(t,"/private/etf-days",env,"POST")).status,405);
""")


def test_the_owner_reads_the_muse_cards_and_nobody_can_write_them_here():
    node(r"""
const t=await pass(),kv={get:async k=>({events:{posted_at:"2026-12-24T10:00:00Z",rows:[1]},voices:null})[k]},e={...env,MUSE:kv};
assert.equal((await ask(null,"/private/muse",e)).status,403);assert.equal((await ask(await pass({aud:["b".repeat(64)]}),"/private/muse",e)).status,403);
const r=await ask(t,"/private/muse",e);assert.equal(r.status,200);assert.equal(r.headers.get("cache-control"),"private, no-store");assert.deepEqual(await r.json(),{events:{posted_at:"2026-12-24T10:00:00Z",rows:[1]},voices:null,move:null,results:null});
const L=(h,x)=>({posted_at:"2026-12-24T"+h+":00:00Z",rows:[x]}),all={both:{events:L("11","both"),voices:L("11","both")},events:L("10","old"),voices:L("12","new")};
assert.deepEqual(await (await ask(t,"/private/muse",{...env,MUSE:{get:async k=>all[k]??null}})).json(),{events:L("11","both"),voices:L("12","new"),move:null,results:null});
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
