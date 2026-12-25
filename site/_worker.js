// The private part of the app (owner decisions 140 and 153): the last 8 trading days of ETF money and the Muse cards, for the logged-in owner only.
// Cloudflare runs this only for /private/* (see _routes.json); the page itself never passes here. Nothing is stored.
// It reads the public service of CryptoETF.today that needs no key (last 30 days, 60 requests per minute).
// Settings in Cloudflare Pages: ACCESS_TEAM and ACCESS_AUD. There is no secret.
const COINS={BTC:"btc",ETH:"eth",LINK:"link",HYPE:"hyp"},SHOWN=8,KEEP=30*60000,WAIT=10000;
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
 const [both,events,voices,moves,results]=await Promise.all(["both","events","voices","moves","results"].map(k=>store.get(k,"json"))),newer=(a,b)=>!a||(b&&b.posted_at>a.posted_at)?b??null:a;
 // The newest move, as in models/move_alerts.py: the prices of its first message, the reason of its last one.
 const last=(moves||[]).reduce((a,b)=>!a||b.alert_utc>a.alert_utc?b:a,null),same=(moves||[]).filter(x=>x.alert_utc===last.alert_utc),of=s=>same.find(x=>x.stage===s);
 const{price_before,price_alert,move_pct}=of("first")??last??{};
 return{events:newer(both?.events,events),voices:newer(both?.voices,voices),move:last&&{...(of("update")??last),price_before,price_alert,move_pct},results:results??null};
}
export default{async fetch(request,env){
 if(!await loggedIn(request,env))return answer(403,{error:"not logged in"});
 const path=new URL(request.url).pathname,cards=path==="/private/muse"&&env.MUSE;
 if(path!=="/private/etf-days"&&!cards)return answer(404,{error:"not found"});
 if(request.method!=="GET")return answer(405,{error:"only GET"});
 // The cards that Muse updated through its own door (door/muse_door.js). This only reads them.
 if(cards)try{return answer(200,await shown(cards));}catch(e){return answer(502,{error:"no cards now"});}
 const now=Date.now(),out={};
 await Promise.all(Object.entries(COINS).map(async([coin,path])=>{try{const d=await coinDays(coin,path,now);if(d.length)out[coin]=d;}catch(e){/* one coin without numbers never stops the others */}}));
 return Object.keys(out).length?answer(200,out):answer(502,{error:"no numbers now"});
}};
