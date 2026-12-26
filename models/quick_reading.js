// The words of the quick reading (owner decision 232), made by the page's own code in site/index.html, so both always use the same rules.
// It prints {made_at, coins:{BTC:{head, lines}, ...}}. A coin without good prices is left out. models/quick_reading.py starts it.
const fs=require("node:fs"),path=require("node:path"),URL_="https://api.hyperliquid.xyz/info",wait=ms=>new Promise(r=>setTimeout(r,ms));
function rules(){
 const html=fs.readFileSync(path.join(__dirname,"../site/index.html"),"utf8"),code=html.slice(html.indexOf("<script>")+8).split("/* The browser part */")[0];
 return new Function(code+"\nreturn{COINS,TF,TECH_BARS,technical,inWords};")();
}
// `end`: no request and no pause lasts longer, so the coins that are ready are printed before quick_reading.py stops this program (50 seconds).
async function bars(coin,interval,startTime,endTime,pause,end){
 for(let i=0;;i++)try{
  const left=end-Date.now();if(left<=0)throw new Error("no time left");
  const res=await fetch(URL_,{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({type:"candleSnapshot",req:{coin,interval,startTime,endTime}}),signal:AbortSignal.timeout(Math.min(10000,left))});
  if(!res.ok)throw new Error("HTTP "+res.status);const x=await res.json();if(!Array.isArray(x)||!x.length)throw new Error("empty answer");
  return x.map(b=>[b.t,...[b.o,b.h,b.l,b.c,b.v].map(Number)]);
 }catch(e){if(i===2||Date.now()+pause>=end)throw e;await wait(pause);} // a busy price service refuses, or answers "null"
}
async function make(now=Date.now(),pause=3000,budget=40000){
 const{COINS,TF,TECH_BARS,technical,inWords}=rules(),coins={},end=Date.now()+budget;
 for(const coin of COINS)try{
  const T={};for(const[k,[,step]]of Object.entries(TF)){T[k]=technical(await bars(coin,k,now-TECH_BARS*step,now,pause,end),step,now);if(!T[k])throw new Error("no good bars of "+k);}
  const{head,lines}=inWords(T,T["1h"].price);coins[coin]={head,lines};
 }catch(e){console.error(coin+": "+e.message);}
 return{made_at:new Date(now).toISOString().slice(0,19)+"Z",coins};
}
module.exports={make};
if(require.main===module)make().then(x=>console.log(JSON.stringify(x)));
