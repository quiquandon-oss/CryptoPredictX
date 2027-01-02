// The alert program: a Cloudflare Worker that runs every 5 minutes. It has no web address of its own.
// The free plan has 5 schedules for the whole account, all in use: the program sets its own timer (a Durable Object alarm).
// It reads public prices and our public summary, and sends due messages to the phones that the owner added in the app.
// Store ALERTS (shared with the app's /private/alerts): "phones" is written by the app, "vapid" and "trial2" by this program.
// "trial2": the news trial with a true 24-hour change. Weeks in "trial" used the old measure: they are kept, never mixed in.
// What was sent is kept in the timer's own storage, which is exact at once. Alarms can run twice (at least once), so a message
// is taken out of the queue and saved BEFORE it is sent. It goes back only after a clear refusal (a 4xx answer). When nobody
// can know if it arrived (no answer, a time-out, a 5xx, or the program stops), it is not sent again: lost rather than twice.
import "../site/rules.js";
import{newKeys,send}from"./push.js";
const{stats,change24,advice,alerts,badNews,bigEvent,settings,weekId,quiet,waiting,trialWeek,lowSince,entryDay,ordersOf,orderKey,DIPS,HOUR,DAY}=globalThis.CPX;
// The free plan limits the requests of one run. So each entry day is read once and its low is kept; what is left is read on the next runs.
const TRIAL_WEEKS=26,EVERY=5*60000,ENTRY_READS=15;
const HL="https://api.hyperliquid.xyz/info",DATA="https://raw.githubusercontent.com/quiquandon-oss/CryptoPredictX/ledger/summary.json";
async function get(url,init){const res=await fetch(url,{...init,signal:AbortSignal.timeout(20000)});if(!res.ok)throw new Error("HTTP "+res.status);return res.json();}
const candles=(interval,start,now,coin="BTC")=>get(HL,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({type:"candleSnapshot",req:{coin,interval,startTime:start,endTime:now}})});
export async function market(now){
 const[daily,five]=await Promise.all([candles("1d",Date.parse("2020-08-01T00:00:00Z"),now),candles("5m",now-DAY-30*60000,now)]);
 const days=byDay(daily);
 const price=Number(five.at(-1).c),then=five.filter(x=>x.t<=now-HOUR).at(-1);
 return{days,price,bars:five,hour:then?{price,before:Number(then.c)}:null,change24:change24(five,price,now)};
}
const byDay=daily=>Object.fromEntries(daily.map(x=>[new Date(x.t).toISOString().slice(0,10),{h:Number(x.h),l:Number(x.l),c:Number(x.c)}]));
// The prices of another coin, only when a phone has an order for it.
async function coinMarket(coin,now){
 const[daily,five]=await Promise.all([candles("1d",Date.parse("2020-08-01T00:00:00Z"),now,coin),candles("5m",now-DAY-30*60000,now,coin)]);
 const days=byDay(daily),price=Number(five.at(-1).c),s=stats(days,price,now,DIPS[coin]);
 return s&&{days,bars:five,price,line:s.line};
}
export async function run(env,store,now=Date.now(),push=send){
 const read=k=>env.ALERTS.get(k,"json");
 let keys=await read("vapid");
 if(!keys){keys=await newKeys();await env.ALERTS.put("vapid",JSON.stringify(keys));}
 const phones=(await read("phones"))||[];
 if(!phones.length)return{phones:0,sent:0};
 const m=await market(now),s=stats(m.days,m.price,now);if(!s)throw new Error("not enough prices");
 // Without our summary the price rules still work; the news rules stay off.
 const d=await get(DATA+"?t="+Math.floor(now/60000)).catch(()=>null),fresh=d&&now-Date.parse(d.generated_at)<=2*HOUR;
 const bad=fresh&&badNews(d.news?.rows),event=fresh?bigEvent(d.news?.rows,d.muse?.events?.rows,now):null,bottom=fresh&&Number.isFinite(d.page?.bottom?.points)?d.page.bottom.points:null;
 const state=(await store.get("state"))||{},week=weekId(now);
 let saved=JSON.stringify(state);
 // Written only when something changed.
 const save=async()=>{const next=JSON.stringify(state);if(next!==saved){await store.put("state",JSON.parse(next));saved=next;}};
 const trial=(await read("trial2"))||{},tried=JSON.stringify(trial);
 // The trial is 26 weeks. After the last one, nothing is added: the result to judge stays the same.
 if(trial[week]||Object.keys(trial).length<TRIAL_WEEKS)trial[week]=trialWeek(trial[week],s,now,bad,m.change24);
 let sent=0;const gone=[],others={};
 // The lowest price of the rest of the day of entry of each order. That day is over, so it never changes: {"ETH:time": low or null}.
 // An order that is not read yet (the limit, or no answer) is watched without it for now: nothing is marked, and a later run reads it.
 const kept=(await store.get("entry"))||{},lows1={};let reads=0;
 const open=new Set(phones.slice(0,3).flatMap(p=>{const set=settings(p.settings);return Object.keys(DIPS).flatMap(c=>ordersOf(set,c).map(o=>c+":"+o.at));}));
 for(const k of open)if(k in kept)lows1[k]=kept[k];
 const entry=async(from,coin)=>{
  const d=entryDay(from,now),k=coin+":"+from;if(!d)return[];
  if(!(k in lows1)&&reads<ENTRY_READS){
   reads++;
   const bars=await candles(d.interval,d.startTime,d.endTime,coin).catch(()=>null);
   if(Array.isArray(bars)){const low=lowSince({bars,days:{},price:Infinity,from,now});lows1[k]=Number.isFinite(low)?low:null;}
  }
  return lows1[k]?[{t:from,T:from,l:lows1[k]}]:[];
 };
 // The lowest price since each order was typed in.
 const lowsOf=async(list,coin,c)=>{const out={};for(const o of list)out[orderKey(o)]=lowSince({bars:[...await entry(o.at,coin),...c.bars],days:c.days,price:c.price,from:o.at,now});return out;};
 for(const p of phones.slice(0,3)){
  const set=settings(p.settings),id=p.subscription.endpoint,adv=advice({s,now,done:p.done,bad,event,change24:m.change24,deadline:set.deadline});
  const lows=await lowsOf(ordersOf(set,"BTC"),"BTC",m);
  // A coin whose prices cannot be read is left out this time.
  const coins=[];
  for(const coin of Object.keys(DIPS)){
   const list=coin==="BTC"?[]:ordersOf(set,coin);if(!list.length)continue;
   const c=await(others[coin]??=coinMarket(coin,now).catch(()=>null));
   if(c)coins.push({coin,price:c.price,line:c.line,days:c.days,lows:await lowsOf(list,coin,c)});
  }
  const old=state[id]||{},r=alerts({state:old,set,s,now,done:p.done,adv,hour:m.hour,bottom,coins,lows,days:m.days});
  // A message stays in the queue until its delivery succeeds. At night nothing goes out.
  const queue=[...waiting(old.queue,set,now,p.done,r.out),...r.out],failed=[];
  const keep=list=>{state[id]={...r.state};if(list.length)state[id].queue=list;else delete state[id].queue;};
  if(quiet(set,now)){keep(queue);continue;}
  keep(queue);
  for(let i=0;i<queue.length;i++){
   // If this cannot be saved, the message is not sent now.
   keep([...failed,...queue.slice(i+1)]);await save();
   const status=await push(p.subscription,{title:queue[i].title,body:queue[i].body,tag:queue[i].tag},keys,env.VAPID_SUBJECT||"https://github.com/quiquandon-oss/CryptoPredictX").catch(()=>0);
   if(status===404||status===410){gone.push(id);break;}
   if(status>=200&&status<300)sent++;
   else if(status>=400&&status<500){
    // A refusal is certain: put it back and save at once. If that write fails, the next write tries again.
    failed.push(queue[i]);keep([...failed,...queue.slice(i+1)]);await save().catch(e=>console.error("state not saved:",e.message));
   }
  }
 }
 for(const id of gone)delete state[id];
 await save();
 // Only the open orders are kept. A failed write only means that they are read again.
 if(JSON.stringify(lows1)!==JSON.stringify(kept))await store.put("entry",lows1).catch(e=>console.error("entry lows not saved:",e.message));
 // The free plan has a small number of writes a day: write only what changed.
 if(JSON.stringify(trial)!==tried)await env.ALERTS.put("trial2",JSON.stringify(trial));
 if(gone.length)await env.ALERTS.put("phones",JSON.stringify(phones.filter(p=>!gone.includes(p.subscription.endpoint))));
 return{phones:phones.length,sent};
}
// One timer. Each alarm sets the next one first, so a fault in a run never stops the chain.
export class Timer{
 constructor(state,env){this.state=state;this.env=env;}
 async alarm(){
  await this.state.storage.setAlarm((Math.floor(Date.now()/EVERY)+1)*EVERY);
  try{await run(this.env,this.state.storage);}catch(e){console.error("alert run failed:",e.message);}
 }
 // Called by the app after the login (site/_worker.js). It only starts a timer that is not running.
 async fetch(){
  if(await this.state.storage.getAlarm()===null)await this.state.storage.setAlarm(Date.now()+1000);
  return new Response("ok");
 }
}
export default{async fetch(){return new Response("not found",{status:404});}};
