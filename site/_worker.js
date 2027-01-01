// The private part of the app (owner decisions 140, 153 and 204): the last 8 trading days of ETF money, the Muse cards, the summaries of the Foufi and Hugo videos and two series for News > AI impact, for the logged-in owner only.
// Cloudflare runs this only for /private/* (see _routes.json); the page itself never passes here. Nothing is stored.
// It reads the public service of CryptoETF.today that needs no key (last 30 days, 60 requests per minute).
// Settings in Cloudflare Pages: ACCESS_TEAM and ACCESS_AUD. There is no secret. /private/alerts also needs the store ALERTS (docs/alerts.md).
const COINS={BTC:"btc",ETH:"eth",LINK:"link",HYPE:"hyp",SOL:"sol"},SHOWN=8,KEEP=30*60000,WAIT=10000;
const answer=(status,body)=>new Response(JSON.stringify(body),{status,headers:{"content-type":"application/json","cache-control":"private, no-store","x-content-type-options":"nosniff"}});
const bytes=s=>Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")),c=>c.charCodeAt(0)),part=s=>JSON.parse(new TextDecoder().decode(bytes(s)));

// The login page of Cloudflare stands in front of the app. This checks its signed pass again, so a wrong setting there opens nothing.
export async function loggedIn(request,env,now=Date.now()){
 try{
  if(!/^[a-z0-9-]+\.cloudflareaccess\.com$/.test(env.ACCESS_TEAM||"")||!/^[0-9a-f]{64}$/.test(env.ACCESS_AUD||""))return false;
  const [head,body,sign,more]=(request.headers.get("cf-access-jwt-assertion")||"").split(".");if(!sign||more!==undefined)return false;
  const h=part(head),p=part(body),team="https://"+env.ACCESS_TEAM;
  if(h.alg!=="RS256"||p.iss!==team||![].concat(p.aud).includes(env.ACCESS_AUD)||!(p.exp*1000>now)||(p.nbf!==undefined&&!(p.nbf*1000<=now+60000)))return false;
  const res=await fetch(team+"/cdn-cgi/access/certs",{signal:AbortSignal.timeout(WAIT)});if(!res.ok)return false;
  const jwk=(await res.json()).keys.find(k=>k.kid===h.kid);if(!jwk)return false;
  const rsa={name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},key=await crypto.subtle.importKey("jwk",{kty:jwk.kty,n:jwk.n,e:jwk.e},rsa,false,["verify"]);
  return await crypto.subtle.verify(rsa,key,bytes(sign),new TextEncoder().encode(head+"."+body));
 }catch(e){return false;}
}
// The same rules as models/etf_features.py: a zero on a weekend, or at the end, is a day without a number.
export function lastDays(days,now=Date.now()){
 const today=new Date(now).toISOString().slice(0,10),out=days.map(x=>[x.date,x.netFlowUsdM]).filter(([d,v])=>/^\d{4}-\d\d-\d\d$/.test(d)&&d<today&&Number.isFinite(v)&&!(v===0&&[0,6].includes(new Date(d+"T00:00:00Z").getUTCDay()))).sort((a,b)=>a[0]<b[0]?-1:1);
 while(out.length&&out.at(-1)[1]===0)out.pop();
 return out.slice(-SHOWN);
}
const kept={};
async function coinDays(coin,path,now){
 if(kept[path]&&now-kept[path].at<KEEP)return kept[path].days;
 const res=await fetch("https://mcp.cryptoetf.today/mcp",{method:"POST",headers:{"content-type":"application/json",accept:"application/json, text/event-stream"},body:JSON.stringify({jsonrpc:"2.0",id:1,method:"tools/call",params:{name:"get_asset_flows",arguments:{asset:path}}}),signal:AbortSignal.timeout(WAIT)});if(!res.ok)throw new Error("HTTP "+res.status);
 // The answer is one JSON message, alone or in a "data:" line. Its text is JSON again.
 const text=await res.text(),line=text.split(/\r?\n/).find(x=>x.startsWith("data:")),{result}=JSON.parse(line?line.slice(5):text);if(result.isError)throw new Error("refused");
 const x=JSON.parse(result.content[0].text);if(x.symbol!==coin&&x.symbol!==path.toUpperCase())throw new Error("another coin");
 const days=lastDays(x.days,now);kept[path]={at:now,days};return days;
}
// Each update is one single save: one card in its own place, two cards together in "both". So nothing can change halfway.
// For each card, the newer list counts.
async function shown(store){
 const [both,events,voices,moves,results,readings]=await Promise.all(["both","events","voices","moves","results","readings"].map(k=>store.get(k,"json"))),newer=(a,b)=>!a||(b&&b.posted_at>a.posted_at)?b??null:a;
 // The newest move, as in models/move_alerts.py: the prices of its first message, the reason of its last one.
 const last=(moves||[]).reduce((a,b)=>!a||b.alert_utc>a.alert_utc?b:a,null),same=(moves||[]).filter(x=>x.alert_utc===last.alert_utc),of=s=>same.find(x=>x.stage===s);
 const{price_before,price_alert,move_pct}=of("first")??last??{};
 return{events:newer(both?.events,events),voices:newer(both?.voices,voices),move:last&&{...(of("update")??last),price_before,price_alert,move_pct},results:results??null,readings:readings??null};
}
// The Foufi videos. V1 watches each new video with Gemini and keeps a summary in its database (table foufi_digest). This only reads the newest
// summary of each type. It is the opinion of one person: it stays behind the login and never goes to the public repository or into a forecast.
const FOUFI="SELECT f.video_id,f.published_ts,f.title,f.video_type,f.special_edition,f.summary_json,(SELECT b.mark_px FROM hl_oi_snapshots b WHERE b.coin='BTC' AND b.ts<=f.published_ts AND b.ts>f.published_ts-7200000 ORDER BY b.ts DESC LIMIT 1) AS price FROM foufi_digest f WHERE f.transcript_status='ok' AND f.published_ts>?1 ORDER BY f.published_ts DESC LIMIT 90";
const MONTH=/\b(cloture|fini\w*|bilan|fin)( du mois)?( de| d)?[ ']+(monthly|mensuel|mensuelle|janvier|fevrier|mars|avril|mai|juin|juillet|aout|septembre|octobre|novembre|decembre)\b/;
const say=(x,n=700)=>typeof x==="string"&&x.trim()&&!/^not addressed/i.test(x.trim())?x.trim().slice(0,n):null,lean=x=>["bullish","bearish","neutral"].includes(x)?x:null,score=x=>Number.isInteger(x)&&Math.abs(x)<=2?x:null;
const seconds=t=>/^(\d{1,2}:)?\d{1,2}:\d\d$/.test(t||"")?t.split(":").reduce((a,x)=>a*60+Number(x),0):null;
// The summary of a month comes in the last or the first days of a month. The date alone is not enough, so the title must say it.
export function videoType(r){
 const day=new Date(r.published_ts).getUTCDate(),title=String(r.title||"").normalize("NFD").replace(/[\u0300-\u036f]/g,"").replace(/[\u2018\u2019\u02bc]/g,"'").toLowerCase();
 return r.special_edition==="weekly_close"?"week":(day>=28||day<=3)&&MONTH.test(title)?"month":r.video_type==="morning"?"morning":"evening";
}
export function video(r){
 const x=JSON.parse(r.summary_json),btc=x.coins?.BTC,price=r.price>0?r.price:null,part=p=>say(p?.text)&&{lean:lean(p.lean),text:say(p.text)};
 // A price that "should hold" is below the price of that moment, and one that is "hard to pass" is above it. If not, Gemini probably made a mistake.
 const levels=(Array.isArray(x.evidence?.price_levels)?x.evidence.price_levels:[]).map(l=>({price:l?.level,kind:l?.kind,t:seconds(l?.t),coin:l?.coin})).filter(l=>l.coin==="BTC"&&l.price>0&&l.t!==null&&price&&(l.kind==="support"?l.price<price:l.kind==="resistance"?l.price>price:l.kind==="target")).map(({price,kind,t})=>({price,kind,t}));
 return{id:r.video_id,at:r.published_ts,score:score(btc?.score),reason:say(btc?.note,300),frame:["hours","days","weeks","months"].includes(x.evidence?.horizon)?x.evidence.horizon:null,summary:say(x.market_summary),levels,price,
  coins:Object.fromEntries(["ETH","SOL","LINK","HYPE"].map(c=>[c,x.coins?.[c]]).filter(([,v])=>score(v?.score)!==null).map(([c,v])=>[c,{score:v.score,note:say(v.note,300)}])),
  macro:part(x.macro),stocks:part(x.tradfi),companies:part(x.micro),waits:say(x.major_catalyst?.name,120)&&{name:say(x.major_catalyst.name,120),status:say(x.major_catalyst.status,200)}};
}
// The second, detailed reading of the same video (table foufi_detail of V1, owner decision 240). Only the parts that the page shows, each one checked again.
const list=(x,n,make)=>(Array.isArray(x)?x:[]).map(make).filter(Boolean).slice(0,n),pick=(x,...of)=>of.includes(x)?x:null,NAME=/^[A-Z0-9][A-Z0-9 .&\/-]{0,23}$/;
export function detail(text,price){
 const x=JSON.parse(text),views=list(x.views,3,v=>pick(v?.frame,"days","weeks","months")&&score(v.score)!==null&&{frame:v.frame,score:v.score});
 if(!views.length)return null;
 // "price_then" is the real price in the hour of the video. V1 already used it to decide support or resistance. Without it, the side must fit the other price of that hour.
 // A price at most 0.5% away is the price that he only reads from the screen, not one of his levels.
 const levels=list(x.levels,11,l=>{const then=l?.price_then>0?l.price_then:price,t=seconds(l?.t),kind=pick(l?.kind,"support","resistance","target","invalidation");
  return l?.coin==="BTC"&&l.price>0&&then&&t!==null&&kind&&Math.abs(l.price/then-1)>.005&&(l.price_then>0||(kind==="support"?l.price<then:kind==="resistance"?l.price>then:true))&&{price:l.price,kind,t,frame:pick(l.frame,"days","weeks","months")};});
 const plan=list(x.conditions,1,c=>c?.coin==="BTC"&&say(c.if,300)&&say(c.then,300)&&{if:say(c.if,300),then:say(c.then,300),wrong:say(c.wrong_if,300)})[0]||null,quote=list(x.quotes,3,q=>say(q?.fr,300)&&seconds(q.t)!==null&&{text:say(q.fr,300),t:seconds(q.t)}).at(-1)||null;
 return{views,own:say(x.own_action?.text,300),levels,plan,quote,
  coins:list(x.coins,24,c=>NAME.test(c?.coin||"")&&c.coin!=="BTC"&&seconds(c.t)!==null&&{coin:c.coin,score:score(c.score),reason:say(c.reason,300),t:seconds(c.t)}),
  drivers:list(x.drivers,5,d=>say(d?.text,300)&&{type:pick(d.type,"macro","company","geopolitics","stocks","crypto","chart"),effect:pick(d.effect,"up","down","mixed"),lasts:pick(d.lasts,"hours","days","weeks","months"),text:say(d.text,300)}),
  markets:list(x.markets,9,m=>say(m?.name,40)&&pick(m.for_crypto,"up","down","none")&&{name:say(m.name,40),effect:m.for_crypto}),
  events:list(x.events,5,e=>/^\d{4}-\d\d-\d\d$/.test(e?.date||"")&&Number.isFinite(Date.parse(e.date))&&say(e.text,300)&&{date:e.date,text:say(e.text,300)})};
}
async function foufi(db,now){
 const{results}=await db.prepare(FOUFI).bind(now-45*864e5).all(),out={morning:null,evening:null,week:null,month:null};
 for(const r of results)try{const k=videoType(r);if(!out[k]&&/^[\w-]{11}$/.test(r.video_id)&&r.published_ts<=now){const v=video(r);if(v.score!==null)out[k]=v;}}catch(e){/* one broken summary never stops the others: the one before it counts */}
 // A fault in the second reading never hides the first one.
 const shown=Object.values(out).filter(Boolean);
 if(shown.length)try{
  const more=await db.prepare("SELECT video_id,detail_json FROM foufi_detail WHERE status='ok' AND video_id IN (?1,?2,?3,?4)").bind(...[0,1,2,3].map(i=>shown[i]?.id??"")).all();
  for(const r of more.results){const v=shown.find(v=>v.id===r.video_id);if(v)try{v.detail=detail(r.detail_json,v.price);}catch(e){/* this video keeps the first reading only */}}
 }catch(e){/* the same */}
 for(const v of shown)delete v.price;
 return out;
}
// Hugo's videos (@hugobossai), news > Hugo. V1 keeps one Gemini reading per long video (table hugo_digest). This only reads the newest one
// with an opinion on Bitcoin. Same rules as for Foufi: one person's opinion, behind the login, never in the public repository or a forecast.
const HUGO="SELECT f.video_id,f.published_ts,f.title,f.summary_json,(SELECT b.mark_px FROM hl_oi_snapshots b WHERE b.coin='BTC' AND b.ts<=f.published_ts AND b.ts>f.published_ts-7200000 ORDER BY b.ts DESC LIMIT 1) AS price FROM hugo_digest f WHERE f.transcript_status='ok' AND f.published_ts>?1 ORDER BY f.published_ts DESC";
// His track record (owner decision, 1 January 2027), counted here from his stored videos and real prices; nothing is stored and no forecast
// uses it. A call is a video with a Bitcoin view above or below 0. Only the direction is graded, after fixed times. It starts when V1 had read
// the video, so no price is used that was already known. A video read after a newer one is not a call: he had already replaced it. "independent" counts only calls whose times do not overlap.
const CALLS="SELECT published_ts,fetched_ts,summary_json FROM hugo_digest WHERE transcript_status='ok' AND published_ts>?1 ORDER BY fetched_ts";
const HOUR_MS=36e5,DAY_MS=864e5,GRADED=[1,7,30,90];
// Hyperliquid keeps only the newest 5,000 candles of each size. Candles of 4 hours reach 833 days: enough for the calls of two years, and the
// 90 days before the oldest one that "the same as before" needs. So no old call drops out of a result without a word.
const STEP_MS=4*HOUR_MS,CALL_AGE=730*DAY_MS,PRICE_AGE=CALL_AGE+90*DAY_MS;
export function grade(calls,candles,now){
 // The close of the first finished candle that ends at or after t.
 const price=t=>{const c=candles.find(x=>x.T>=t);return c&&c.T<=now&&c.T-t<=STEP_MS&&Number(c.c)>0?Number(c.c):null;};
 const count=rows=>({calls:rows.length,right:rows.filter(r=>r.right).length,up:rows.filter(r=>r.up).length,trend:rows.filter(r=>r.trend).length});
 return Object.fromEntries(GRADED.map(days=>{const span=days*DAY_MS,all=[],apart=[];let free=0;
  for(const c of calls){const entry=price(c.start),exit=price(c.start+span),before=price(c.start-span);if(entry===null||exit===null||before===null)continue;
   const went=Math.sign(exit-entry),row={right:went===c.way,up:went===1,trend:went!==0&&went===Math.sign(entry-before)};all.push(row);if(c.start>=free){apart.push(row);free=c.start+span;}}
  return[days,{all:count(all),independent:count(apart)}];}));
}
async function record(db,now){
 const{results}=await db.prepare(CALLS).bind(now-CALL_AGE).all();
 const calls=results.filter(r=>!results.some(o=>o.published_ts>r.published_ts&&o.fetched_ts<=r.fetched_ts)).map(r=>{let s=null;try{s=score(JSON.parse(r.summary_json).coins?.BTC?.score);}catch(e){/* one broken row never stops the others */}
  return s&&r.fetched_ts>0&&r.fetched_ts<=now?{start:Math.max(r.published_ts||0,r.fetched_ts),way:Math.sign(s)}:null;}).filter(Boolean).sort((a,b)=>a.start-b.start);
 if(!calls.length)return{calls:0,days:grade([],[],now)};
 const from=Math.max(calls[0].start-90*DAY_MS,now-PRICE_AGE);
 // One list in memory, used again for half an hour if it reaches back far enough.
 if(!kept.hugo||now-kept.hugo.at>=KEEP||kept.hugo.from>from+STEP_MS){
  const res=await fetch("https://api.hyperliquid.xyz/info",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({type:"candleSnapshot",req:{coin:"BTC",interval:"4h",startTime:from,endTime:now}}),signal:AbortSignal.timeout(WAIT)});if(!res.ok)throw new Error("HTTP "+res.status);
  const candles=await res.json();if(!Array.isArray(candles)||!candles.length)throw new Error("no prices");kept.hugo={at:now,from,candles};
 }
 return{calls:calls.length,days:grade(calls,kept.hugo.candles,now)};
}
async function hugo(db,now){
 // A fault in the track record never hides the video.
 const track=await record(db,now).catch(()=>null);
 const{results}=await db.prepare(HUGO).bind(now-45*864e5).all();
 for(const r of results)try{if(!/^[\w-]{11}$/.test(r.video_id)||!(r.published_ts<=now))continue;const v=video(r);if(v.score===null)continue;
  delete v.price;
  // Unlike the Foufi page, this one shows his exact words, each with its time, so that the summary can be checked.
  return{record:track,video:{...v,title:say(r.title,200),quotes:list(JSON.parse(r.summary_json).evidence?.quotes,3,q=>say(q?.fr,300)&&seconds(q.t)!==null&&{text:say(q.fr,300),t:seconds(q.t)})}};
 }catch(e){/* one broken summary never stops the others: the one before it counts */}
 return{record:track,video:null};
}
// News > AI impact: two public series, for the logged-in owner. Nothing is stored; kept in memory for half an hour.
const TREASURY=y=>"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"+y+"/all?type=daily_treasury_real_yield_curve&field_tdr_date_value="+y+"&_format=csv";
const STABLES="https://stablecoins.llama.fi/stablecoincharts/all";
// The 10-year column of the US Treasury file as [day, percent], oldest first. The file has the newest day first.
export function realYields(csv){
 const lines=String(csv).trim().split(/\r?\n/).map(l=>l.split(",").map(x=>x.replace(/"/g,"").trim())),at=lines[0].indexOf("10 YR");if(at<0)throw new Error("another file");
 return lines.slice(1).map(l=>{const d=/^(\d\d)\/(\d\d)\/(\d{4})$/.exec(l[0]);return d&&l[at]!==""&&Number.isFinite(Number(l[at]))?[d[3]+"-"+d[1]+"-"+d[2],Number(l[at])]:null;}).filter(Boolean).sort((a,b)=>a[0]<b[0]?-1:1);
}
// The dollar value of all stablecoins per day, finished days only, in billions.
export function stableDays(rows,now=Date.now()){
 const today=new Date(now).toISOString().slice(0,10),first=new Date(now-100*864e5).toISOString().slice(0,10);
 return rows.map(x=>{const t=Number(x?.date)*1000,v=x?.totalCirculatingUSD?.peggedUSD;return t>0&&v>0?[new Date(t).toISOString().slice(0,10),Math.round(v/1e7)/100]:null;}).filter(x=>x&&x[0]>=first&&x[0]<today);
}
async function series(url,read,now){
 if(kept[url]&&now-kept[url].at<KEEP)return kept[url].days;
 const res=await fetch(url,{signal:AbortSignal.timeout(WAIT)});if(!res.ok)throw new Error("HTTP "+res.status);
 const days=await read(res);if(!days.length)throw new Error("empty");kept[url]={at:now,days};return days;
}
async function rotation(now){
 const year=new Date(now).getUTCFullYear(),rates=y=>series(TREASURY(y),async r=>realYields(await r.text()),now);
 // The weeks on the page reach back into last year for the first months of a year.
 const[real10y,stables]=await Promise.all([
  Promise.all([rates(year-1),rates(year).catch(e=>{if(new Date(now).getUTCMonth())throw e;return[];})]).then(([a,b])=>[...a,...b].slice(-90)).catch(()=>null),
  series(STABLES,async r=>stableDays(await r.json(),now),now).catch(()=>null)]);
 return{real10y,stables};
}
// The same rules as settings() in rules.js and pushAddress() in alerts/push.js; tests/test_plan.py compares them. This file imports nothing.
// Only the push services of the big browsers. So the program can never be made to call another address.
const pushAddress=u=>{try{const x=new URL(u);return x.protocol==="https:"&&!x.port&&!x.username&&/(^|\.)(fcm\.googleapis\.com|push\.services\.mozilla\.com|push\.apple\.com|notify\.windows\.com)$/.test(x.hostname);}catch(e){return false;}};
function choices(x){
 const o={more:{},orders:{},coins:true,order:0,orderAt:0,deadline:"sunday",budget:15,move:3,quiet:false,week:true,zone:true,level:true,trend:true,big:true,bottom:true,tz:"UTC"};
 for(const k of["quiet","week","zone","level","trend","big","bottom","coins"])if(typeof x?.[k]==="boolean")o[k]=x[k];
 if([10,15,20].includes(x?.budget))o.budget=x.budget;
 if([2,3,4,5].includes(x?.move))o.move=x.move;
 if(["sunday","none"].includes(x?.deadline))o.deadline=x.deadline;
 if(typeof x?.order==="number"&&Number.isFinite(x.order)&&x.order>0&&x.order<1e7)o.order=x.order;
 if(typeof x?.orderAt==="number"&&Number.isFinite(x.orderAt)&&x.orderAt>0)o.orderAt=x.orderAt;
 for(const c of["ETH","LINK","HYPE","SOL"]){const v=x?.orders?.[c],ok=n=>typeof n==="number"&&Number.isFinite(n)&&n>0;if(ok(v?.price)&&v.price<1e7)o.orders[c]={price:v.price,at:ok(v.at)?v.at:0};}
 for(const c of["BTC","ETH","LINK","HYPE","SOL"]){const ok=n=>typeof n==="number"&&Number.isFinite(n)&&n>0,list=(Array.isArray(x?.more?.[c])?x.more[c]:[]).filter(v=>ok(v?.price)&&v.price<1e7).slice(0,4).map(v=>({price:v.price,at:ok(v.at)?v.at:0}));if(list.length)o.more[c]=list;}
 if(typeof x?.tz==="string"){try{new Intl.DateTimeFormat("en-GB",{timeZone:x.tz});o.tz=x.tz;}catch(e){/* stays UTC */}}
 return o;
}
// The phones that get alerts, and their settings (alerts/worker.js sends them). Only this app, after the login, writes here.
async function alertsPage(request,env){
 // Starts the timer of the alert program if it is not running. A fault here never blocks the page.
 if(env.TIMER)try{await env.TIMER.get(env.TIMER.idFromName("timer")).fetch("https://timer/");}catch(e){console.error("timer:",e.message);}
 const read=async k=>await env.ALERTS.get(k,"json"),keys=await read("vapid");
 if(!keys)return answer(503,{error:"alerts are not set up"});
 const phones=(await read("phones"))||[];
 if(request.method==="GET")return answer(200,{publicKey:keys.publicKey,trial:(await read("trial2"))||{},phones:phones.length});
 // A write must come from our own page.
 if(request.headers.get("origin")!==new URL(request.url).origin||!(request.headers.get("content-type")||"").startsWith("application/json"))return answer(403,{error:"not from the app"});
 let x;try{const t=await request.text();if(t.length>4000)throw 0;x=JSON.parse(t);}catch(e){return answer(400,{error:"bad request"});}
 const sub=x?.subscription,key=v=>typeof v==="string"&&/^[\w-]{16,120}$/.test(v);
 if(!sub||!pushAddress(sub.endpoint)||sub.endpoint.length>600||!key(sub.keys?.p256dh)||!key(sub.keys?.auth))return answer(400,{error:"bad subscription"});
 const rest=phones.filter(p=>p.subscription.endpoint!==sub.endpoint);
 if(x.remove!==true)rest.unshift({subscription:{endpoint:sub.endpoint,keys:{p256dh:sub.keys.p256dh,auth:sub.keys.auth}},settings:choices(x.settings),done:/^\d{4}-\d\d-\d\d$/.test(x.done)?x.done:""});
 await env.ALERTS.put("phones",JSON.stringify(rest.slice(0,3)));
 return answer(200,{saved:true,phones:Math.min(rest.length,3)});
}
export{choices,pushAddress};
export default{async fetch(request,env){
 if(!await loggedIn(request,env))return answer(403,{error:"not logged in"});
 const path=new URL(request.url).pathname,cards=path==="/private/muse"&&env.MUSE,videos=path==="/private/foufi"&&env.FOUFI,hugos=path==="/private/hugo"&&env.FOUFI;
 if(path==="/private/alerts"&&env.ALERTS&&["GET","POST"].includes(request.method))try{return await alertsPage(request,env);}catch(e){return answer(502,{error:"no alerts now"});}
 const signs=path==="/private/rotation";
 if(path!=="/private/etf-days"&&!cards&&!videos&&!hugos&&!signs)return answer(404,{error:"not found"});
 if(request.method!=="GET")return answer(405,{error:"only GET"});
 if(signs){const x=await rotation(Date.now());return x.real10y||x.stables?answer(200,x):answer(502,{error:"no numbers now"});}
 // The cards that Muse updated through its own door (door/muse_door.js). This only reads them.
 if(cards)try{return answer(200,await shown(cards));}catch(e){return answer(502,{error:"no cards now"});}
 if(videos)try{return answer(200,await foufi(videos,Date.now()));}catch(e){return answer(502,{error:"no videos now"});}
 if(hugos)try{return answer(200,await hugo(hugos,Date.now()));}catch(e){return answer(502,{error:"no videos now"});}
 const now=Date.now(),out={};
 await Promise.all(Object.entries(COINS).map(async([coin,path])=>{try{const d=await coinDays(coin,path,now);if(d.length)out[coin]=d;}catch(e){/* one coin without numbers never stops the others */}}));
 return Object.keys(out).length?answer(200,out):answer(502,{error:"no numbers now"});
}};
