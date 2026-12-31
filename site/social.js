"use strict";
// The Social page: the kit for a 20-second TikTok video about Bitcoin and Chainlink over the last 24 hours.
// It writes the script, the captions, one prompt for Google's video generator and the post text from fixed rules and the
// public data that the app already has. It calls no AI service and sends nothing: the owner copies the texts.
// It never uses forecasts, the Foufi summaries, ETF numbers or the portfolio.

const SOCIAL_PARTS=[[0,5,"Bitcoin price"],[5,9,"Main news"],[9,14,"Bitcoin chart"],[14,20,"Chainlink"]],SOCIAL_SECONDS=20,SOCIAL_WORDS=50;
const SOCIAL_SKIP=new Set("a an and are as at be bitcoin btc but by chainlink crypto day for from has hours important in is it its link major market markets more new news no of on or price prices than the this to with".split(" "));
const socialWords=t=>new Set(String(t).toLowerCase().replace(/[^a-z0-9 ]+/g," ").split(" ").map(w=>w.length>3?w.replace(/s$/,""):w).filter(w=>w&&!SOCIAL_SKIP.has(w)));
const socialNothing=t=>/^no\b|\bno (important|material|major|significant)\b/i.test(t);
const socialEnd=t=>t.replace(/[\s.;:,]+$/,"")+".";

// The last 24 hours of a price list [[time, price]]. Without fresh and complete prices there is nothing to say.
function socialDay(list,now){
 const p=(Array.isArray(list)?list:[]).filter(x=>finite(x?.[0])&&finite(x?.[1])&&x[1]>0),last=p.at(-1);
 if(!last||now-last[0]>2*3600000||last[0]-now>SKEW_MS)return null;
 const day=p.filter(x=>x[0]>=last[0]-86400000);
 // The first price is about 24 hours old and no hole is longer than an hour: many prices of a few hours are not a day.
 if(day.length<90||last[0]-day[0][0]<23.5*3600000||day.some((x,i)=>i&&!(x[0]>day[i-1][0]&&x[0]-day[i-1][0]<=3600000)))return null;
 return{at:last[0],price:last[1],pct:(last[1]/day[0][1]-1)*100};
}
const socialMove=v=>Math.abs(v)<.05?"flat":(v>0?"up ":"down ")+Math.abs(v).toFixed(1)+"%";

// The averages and levels, read from the words of the quick reading (site/index.html, inWords).
function socialChart(d,coin,now){
 if(!fresh(d?.readings?.made_at,now))return{};
 const lines=Object.fromEntries(d.readings.coins?.[coin]?.lines??[]);
 const long=/(\d+)% (above|below) its 200-day/.exec(lines["Long trend"]??"");
 const up=/above (\$[\d,]+(?:\.\d+)?)/.exec(lines.Watch??""),down=/below (\$[\d,]+(?:\.\d+)?)/.exec(lines.Watch??"");
 return{long:long?long[1]+"% "+long[2]:"",up:up?.[1],down:down?.[1]};
}

// Two news writers can report the same story. Shared headline words only suggest it: they cannot show that both
// mean the same event. So nothing goes into the script until the owner ticks it, after reading both headlines.
// A tick belongs to the exact headlines: when one changes, the tick is gone.
function socialStories(d){
 const rows=(d?.news?.rows??[]).filter(r=>r?.status==="ok"&&r.recap?.status==="ok"),stories=[],links=[];
 for(const r of rows){
  const parts=[...Object.entries(r.recap.sections??{}).map(([k,v])=>[k,v]),["LINK",r.recap.coins?.LINK]];
  for(const[part,v]of parts){
   const title=v?.title||v?.facts?.[0];if(!title||socialNothing(title))continue;
   const link=(v.links??[]).find(x=>/^https:\/\/[^\s<>"']+$/.test(x)),x={source:r.source,title,link,coin:part==="LINK",weight:finite(v.weight)?v.weight:0,words:socialWords(title)};
   const same=link&&stories.find(s=>s.coin===x.coin&&!s.all.some(y=>y.source===x.source)&&s.all.some(y=>[...x.words].filter(w=>y.words.has(w)).length>=3));
   if(same)same.all.push(x);else if(link)stories.push({coin:x.coin,all:[x]});else links.push(x);
  }
 }
 const rank=s=>s.all.length*1000+Math.max(...s.all.map(y=>y.weight)),shortest=s=>s.all.map(y=>y.title).sort((a,b)=>a.length-b.length)[0];
 const maybe=stories.filter(s=>s.all.length>1).sort((a,b)=>rank(b)-rank(a)).map(s=>({coin:s.coin,title:shortest(s),key:JSON.stringify(s.all.map(y=>[y.source,y.title])),all:s.all}));
 return{writers:rows.length,maybe,alone:[...stories.filter(s=>s.all.length<2).flatMap(s=>s.all),...links]};
}

function socialKit(d,now,picked={}){
 const btc=socialDay(d?.page?.prices,now),link=socialDay(d?.page?.more?.LINK?.prices,now);
 if(!btc||!link)return null;
 const news=socialStories(d),b=socialChart(d,"BTC",now),ticked=news.maybe.filter(s=>picked[s.key]),main=ticked.find(s=>!s.coin),own=ticked.find(s=>s.coin),checked=news.writers>1;
 const first="Bitcoin, last 24 hours: "+usd(btc.price)+", "+socialMove(btc.pct)+".";
 const second=!checked?"News could not be checked today.":main?"Main news: "+socialEnd(main.title):"No news confirmed today.";
 const chart=[];
 if(b.long)chart.push("Bitcoin is "+b.long+" its 200-day average.");
 if(b.up&&b.down)chart.push("Watch "+b.up+" above, "+b.down+" below.");
 const linkNews=!checked?"":own?"LINK news: "+socialEnd(own.title):[...news.alone,...news.maybe].some(x=>x.coin)?"No LINK news confirmed today.":"No major LINK news.";
 const fourth=["Chainlink: "+usd(link.price,2)+", "+socialMove(link.pct)+".",linkNews,"Not financial advice."].filter(Boolean).join(" ");
 const big=(name,v,digits)=>name+" "+usd(v.price,digits)+" "+(Math.abs(v.pct)<.05?"":v.pct>0?"▲ ":"▼ ")+Math.abs(v.pct).toFixed(1)+"%";
 return{at:btc.at,news,old:!b.up,
  script:[first,second,chart.join(" ")||"No chart reading today.",fourth],
  big:{btc:big("BTC",btc,0),link:big("LINK",link,2)},mood:btc.pct>.5?"rising":btc.pct<-.5?"falling":"flat",
  post:"Bitcoin and Chainlink in "+SOCIAL_SECONDS+" seconds, "+date(btc.at)+". BTC "+socialMove(btc.pct)+", LINK "+socialMove(link.pct)+". Information only, not financial advice. #bitcoin #btc #chainlink #crypto #cryptonews"};
}

// One prompt for the whole video: the look, then each scene with its picture, its text on screen and its voice.
const SOCIAL_LIGHT={rising:"green light and a line that climbs",falling:"red light and a line that falls",flat:"calm blue light and a flat line"};
function socialPrompt(kit,texts){
 const scenes=[
  ["A golden coin with the Bitcoin symbol turns slowly above a dark trading desk, with "+SOCIAL_LIGHT[kit.mood]+" behind it.",'Big number in the middle: "'+kit.big.btc+'"'],
  ["A digital globe with streams of light turns, like a modern news studio.",'Label at the top: "MAIN NEWS"'],
  ["A glowing price chart made of light draws itself from left to right, with one level line above the price and one below it.",'Label at the top: "BITCOIN CHART"'],
  ["A blue hexagon linked to a network of glowing nodes pulses gently.",'Big number in the middle: "'+kit.big.link+'". Small line at the end: "Not financial advice"']];
 return["Make one continuous "+SOCIAL_SECONDS+"-second vertical video (9:16, 1080x1920) for TikTok: a daily news recap about Bitcoin and Chainlink.",
  "HOW IT MUST LOOK\n- Clean, modern financial news style. Dark navy background with cyan and violet neon accents. The same style from start to end.\n- Large bold white sans-serif text with high contrast. Green for a rise, red for a fall.\n- Title and big numbers in the upper middle. Captions in the lower middle, one short sentence at a time, at most two lines.\n- Keep the top 10%, the bottom 20% and the right edge free: TikTok puts its buttons there.\n- Slow, smooth camera movement and soft transitions. No people, no real brand logos, no watermarks of news sites.",
  "SOUND\n- One calm, clear news voice in English reads the VOICE lines at a natural speed.\n- Soft electronic background music, quieter than the voice.",
  "SCENES",
  ...scenes.map(([picture,screen],i)=>"Scene "+(i+1)+", "+SOCIAL_PARTS[i][0]+" to "+SOCIAL_PARTS[i][1]+" seconds, "+SOCIAL_PARTS[i][2]+"\nPicture: "+picture+"\nOn screen: "+screen+"\nVOICE and captions: \""+String(texts[i]).trim()+"\""),
  "RULES\nWrite every number and word exactly as given above. Do not add any other number, text, price, forecast or advice."].join("\n\n");
}

// Captions: one for each sentence, inside the time of its part, longer sentences shown longer.
const socialTime=s=>"00:00:"+String(Math.floor(s)).padStart(2,"0")+","+String(Math.round(s%1*1000)).padStart(3,"0");
function socialSrt(script){
 const out=[];
 script.forEach((text,i)=>{
  const[from,to]=SOCIAL_PARTS[i],lines=String(text).split(/(?<=[.!?])\s+/).map(x=>x.trim()).filter(Boolean),total=lines.join("").length;
  let done=0;
  for(const line of lines){const a=from+(to-from)*done/total;done+=line.length;out.push((out.length+1)+"\n"+socialTime(a)+" --> "+socialTime(from+(to-from)*done/total)+"\n"+line);}
 });
 return out.join("\n\n")+"\n";
}

// The owner's own words replace the made ones. When the data changes, they are no longer used: they can hold old numbers.
// The page still shows them.
function socialTexts(kit,ui){
 return kit.script.map((made,i)=>{const e=ui.social?.[i];const old=e&&e.from!==made?e.text:null;return{text:e&&old===null?e.text:made,old};});
}
const socialCount=texts=>texts.join(" ").split(/\s+/).filter(Boolean).length;
const socialButton=(what,label)=>'<button class="up2" data-social="'+what+'">'+label+'</button>';
function socialPage(d,ui,now){
 const kit=socialKit(d,now,ui.socialPick);
 if(!kit)return card('<div class="k">Social</div><h2>No video today</h2><p class="p">The Bitcoin or Chainlink prices are old or not complete. A video with old numbers must not go out. Try again after the next update.</p>',"down");
 const texts=socialTexts(kit,ui),words=socialCount(texts.map(t=>t.text)),open=href=>'<a href="'+href+'" target="_blank" rel="noopener noreferrer" class="up2" style="text-decoration:none">';
  const links=all=>all.map(y=>'<p class="p">'+esc(y.source)+': '+esc(y.title)+(y.link?' <a class="s" style="color:var(--cyan)" href="'+esc(y.link)+'" target="_blank" rel="noopener noreferrer">link ↗</a>':"")+'</p>').join("");
 const match=(s,i)=>'<div class="vo"><label><input type="checkbox" data-social="pick'+i+'"'+(ui.socialPick?.[s.key]?" checked":"")+'> <b>Same story, use it'+(s.coin?" (LINK)":"")+'</b></label>'+links(s.all)+'</div>';
 return card('<div class="k">'+SOCIAL_SECONDS+'-second video, Bitcoin and Chainlink</div><h2>Today’s video kit</h2><p class="p">Prices of '+esc(date(kit.at))+', '+esc(clock(kit.at))+'.'+(kit.old?' <span class="w">The chart reading is missing or old: some lines are left out.</span>':"")+'</p>')+
  card('<div class="k"><strong>1. News</strong></div><p class="s">These headlines look alike. Read them, open the links, and tick only when they report the same event. The app does not check this.</p>'+
   (kit.news.maybe.length?kit.news.maybe.map(match).join(""):'<p class="p">No story from two writers.</p>')+
   (kit.news.alone.length?'<details class="info"><summary>Left out: one writer only ('+kit.news.alone.length+')</summary><div class="vo">'+links(kit.news.alone)+'</div></details>':""))+
  card('<div class="k"><strong>2. Script</strong></div><p class="s" id="socialn">'+words+' words. About '+SOCIAL_WORDS+' fit in '+SOCIAL_SECONDS+' seconds.</p>'+
   texts.map((t,i)=>'<label class="s">'+SOCIAL_PARTS[i][0]+'–'+SOCIAL_PARTS[i][1]+' s · '+SOCIAL_PARTS[i][2]+'<textarea data-social="'+i+'" rows="4">'+esc(t.text)+'</textarea></label>'+(t.old===null?"":'<p class="s w">The data changed, so your edit is not used. It was: “'+esc(t.old)+'”</p>')).join("")+
   socialButton("script","Copy the script"))+
  card('<div class="k"><strong>3. Video with Google</strong></div><p class="s">One prompt for the whole video. It uses your script above. Copy it into the video generator of your Google plan.</p>'+
   '<div class="ex" id="socialprompt" style="white-space:pre-wrap;max-height:260px;overflow:auto">'+esc(socialPrompt(kit,texts.map(t=>t.text)))+'</div>'+socialButton("prompt","Copy the video prompt")+
   open("https://gemini.google.com/app")+'Open Gemini ↗</a>')+
  card('<div class="k"><strong>4. Captions</strong></div><p class="s">Only if the video shows a wrong number or word: ask for the video again without text, and add these captions in your video editor.</p>'+socialButton("srt","Copy the captions (SRT)")+socialButton("file","Download the captions file"))+
  card('<div class="k"><strong>5. Post on TikTok</strong></div><p class="p">'+esc(kit.post)+'</p>'+socialButton("post","Copy the post text")+open("https://www.tiktok.com/upload")+'Open TikTok upload ↗</a>'+
   '<div class="qr"><b>Before posting</b><span>Turn on the “AI-generated content” label. Check the numbers on the video. No buy or sell words, no paid promotion.</span></div>');
}

if(globalThis.document?.addEventListener){
 const put=async(button,text)=>{
  const label=button.textContent;
  try{await navigator.clipboard.writeText(text);button.textContent="Copied ✓";}catch(e){button.textContent="Copy did not work";}
  setTimeout(()=>{button.textContent=label;},2000);
 };
 document.addEventListener("input",e=>{
  const i=e.target?.dataset?.social;if(e.target?.tagName!=="TEXTAREA"||i===undefined)return;
  const kit=socialKit(data,Date.now(),ui.socialPick);if(!kit)return;
  ui.social??={};ui.social[i]={from:kit.script[i],text:e.target.value};
  const q=document.getElementById("socialprompt");if(q)q.textContent=socialPrompt(kit,socialTexts(kit,ui).map(t=>t.text));
  const n=document.getElementById("socialn");if(n)n.textContent=socialCount(socialTexts(kit,ui).map(t=>t.text))+" words. About "+SOCIAL_WORDS+" fit in "+SOCIAL_SECONDS+" seconds.";
 });
 document.addEventListener("change",e=>{
  const what=e.target?.dataset?.social;if(!what?.startsWith("pick"))return;
  const story=socialStories(data).maybe[what.slice(4)];if(!story)return;
  ui.socialPick??={};ui.socialPick[story.key]=e.target.checked;draw();
 });
 document.addEventListener("click",e=>{
  const button=e.target?.closest?.("button[data-social]");if(!button)return;
  const what=button.dataset.social,kit=socialKit(data,Date.now(),ui.socialPick);
  if(!kit){draw();return;} // the prices became old while the page was open
  const texts=socialTexts(kit,ui).map(t=>t.text);
  if(what==="script")put(button,texts.join("\n\n"));
  else if(what==="srt")put(button,socialSrt(texts));
  else if(what==="post")put(button,kit.post);
  else if(what==="prompt")put(button,socialPrompt(kit,texts));
  else if(what==="file"){const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([socialSrt(texts)],{type:"text/plain"}));a.download="btc-link-"+new Date(kit.at).toISOString().slice(0,10)+".srt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);}
 });
}
