// The alert program: a Cloudflare Worker that runs every 5 minutes (alerts/wrangler.toml). It has no web address of its own.
// It reads public prices and our public summary, and sends due messages to the phones that the owner added in the app.
// Store ALERTS (shared with the app's /private/alerts): "phones" is written by the app, "vapid", "state" and "trial2" by this program.
// "trial2": the news trial with a true 24-hour change. Weeks in "trial" used the old measure: they are kept, never mixed in.
import "../site/rules.js";
import{newKeys,send}from"./push.js";
const{stats,change24,advice,alerts,badNews,bigEvent,settings,weekId,quiet,waiting,trialWeek,HOUR,DAY}=globalThis.CPX;
const HL="https://api.hyperliquid.xyz/info",DATA="https://raw.githubusercontent.com/quiquandon-oss/CryptoPredictX/ledger/summary.json";
async function get(url,init){const res=await fetch(url,{...init,signal:AbortSignal.timeout(20000)});if(!res.ok)throw new Error("HTTP "+res.status);return res.json();}
const candles=(interval,start,now)=>get(HL,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({type:"candleSnapshot",req:{coin:"BTC",interval,startTime:start,endTime:now}})});
export async function market(now){
 const[daily,five]=await Promise.all([candles("1d",Date.parse("2020-08-01T00:00:00Z"),now),candles("5m",now-DAY-30*60000,now)]);
 const days=Object.fromEntries(daily.map(x=>[new Date(x.t).toISOString().slice(0,10),{h:Number(x.h),l:Number(x.l),c:Number(x.c)}]));
 const price=Number(five.at(-1).c),then=five.filter(x=>x.t<=now-HOUR).at(-1);
 return{days,price,hour:then?{price,before:Number(then.c)}:null,change24:change24(five,price,now)};
}
export async function run(env,now=Date.now(),push=send){
 const read=k=>env.ALERTS.get(k,"json");
 let keys=await read("vapid");
 if(!keys){keys=await newKeys();await env.ALERTS.put("vapid",JSON.stringify(keys));}
 const phones=(await read("phones"))||[];
 if(!phones.length)return{phones:0,sent:0};
 const m=await market(now),s=stats(m.days,m.price,now);if(!s)throw new Error("not enough prices");
 // Without our summary the price rules still work; the news rules stay off.
 const d=await get(DATA+"?t="+Math.floor(now/60000)).catch(()=>null),fresh=d&&now-Date.parse(d.generated_at)<=2*HOUR;
 const bad=fresh&&badNews(d.news?.rows),event=fresh?bigEvent(d.news?.rows,d.muse?.events?.rows,now):null,bottom=fresh&&Number.isFinite(d.page?.bottom?.points)?d.page.bottom.points:null;
 const state=(await read("state"))||{},before=JSON.stringify(state),week=weekId(now);
 const trial=(await read("trial2"))||{},tried=JSON.stringify(trial);
 trial[week]=trialWeek(trial[week],s,now,bad,m.change24);
 let sent=0;const gone=[];
 for(const p of phones.slice(0,3)){
  const set=settings(p.settings),id=p.subscription.endpoint,adv=advice({s,now,done:p.done,bad,event,change24:m.change24});
  const old=state[id]||{},r=alerts({state:old,set,s,now,done:p.done,adv,hour:m.hour,bottom});
  // A message stays in the queue until its delivery succeeds. At night nothing goes out.
  const queue=[...waiting(old.queue,set,now,p.done,r.out),...r.out],left=quiet(set,now)?queue:[];
  if(!quiet(set,now))for(const msg of queue){
   const status=await push(p.subscription,{title:msg.title,body:msg.body},keys,env.VAPID_SUBJECT||"https://github.com/quiquandon-oss/CryptoPredictX").catch(()=>0);
   if(status===404||status===410){gone.push(id);break;}
   if(status>=200&&status<300)sent++;else left.push(msg);
  }
  state[id]=r.state;
  if(left.length)state[id].queue=left;else delete state[id].queue;
 }
 for(const id of gone)delete state[id];
 // The free plan has a small number of writes a day: write only what changed.
 if(JSON.stringify(state)!==before)await env.ALERTS.put("state",JSON.stringify(state));
 if(JSON.stringify(trial)!==tried)await env.ALERTS.put("trial2",JSON.stringify(trial));
 if(gone.length)await env.ALERTS.put("phones",JSON.stringify(phones.filter(p=>!gone.includes(p.subscription.endpoint))));
 return{phones:phones.length,sent};
}
export default{async scheduled(event,env,ctx){ctx.waitUntil(run(env,event.scheduledTime));}};
