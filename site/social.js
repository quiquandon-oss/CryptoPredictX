"use strict";
// The Social page: the kit for a 30-second TikTok video about Bitcoin and Chainlink over the last 24 hours.
// It writes the script, the captions, one prompt for Google's video generator and the post text from fixed rules and the
// public data that the app already has. It calls no AI service and sends nothing: the owner copies the texts.
// It never uses forecasts, the Foufi summaries, ETF numbers or the portfolio.

const SOCIAL_PARTS=[[0,8,"Bitcoin price"],[8,15,"Main news"],[15,22,"Bitcoin chart"],[22,30,"Chainlink"]],SOCIAL_WORDS=80;
const SOCIAL_SKIP=new Set("a an and are as at be bitcoin btc but by chainlink crypto day for from has hours important in is it its link major market markets more new news no of on or price prices than the this to with".split(" "));
const socialWords=t=>new Set(String(t).toLowerCase().replace(/[^a-z0-9 ]+/g," ").split(" ").map(w=>w.length>3?w.replace(/s$/,""):w).filter(w=>w&&!SOCIAL_SKIP.has(w)));
const socialNothing=t=>/^no\b|\bno (important|material|major|significant)\b/i.test(t);
const socialEnd=t=>t.replace(/[\s.;:,]+$/,"")+".";

// The last 24 hours of a price list [[time, price]]. Without fresh and complete prices there is nothing to say.
function socialDay(list,now){
 const p=(Array.isArray(list)?list:[]).filter(x=>finite(x?.[0])&&finite(x?.[1])&&x[1]>0),last=p.at(-1);
 if(!last||now-last[0]>2*3600000||last[0]-now>SKEW_MS)return null;
 const day=p.filter(x=>x[0]>=last[0]-86400000),all=day.map(x=>x[1]);
 if(day.length<90)return null;
 return{at:last[0],price:last[1],pct:(last[1]/day[0][1]-1)*100,high:Math.max(...all),low:Math.min(...all)};
}
const socialMove=v=>Math.abs(v)<.05?"flat":(v>0?"up ":"down ")+Math.abs(v).toFixed(1)+"%";

// The averages and levels, read from the words of the quick reading (site/index.html, inWords).
function socialChart(d,coin,now){
 if(!fresh(d?.readings?.made_at,now))return{};
 const lines=Object.fromEntries(d.readings.coins?.[coin]?.lines??[]);
 const long=/(\d+)% (above|below) its 200-day/.exec(lines["Long trend"]??""),short=/^(Above|Below) the 20-day/.exec(lines["Short move"]??"");
 const up=/above (\$[\d,]+(?:\.\d+)?)/.exec(lines.Watch??""),down=/below (\$[\d,]+(?:\.\d+)?)/.exec(lines.Watch??"");
 return{short:short?.[1].toLowerCase(),long:long?long[1]+"% "+long[2]:"",up:up?.[1],down:down?.[1]};
}

// A story counts only if two news writers report it, each with a link. Two headlines are the same story
// when they share at least three words that say something. The link itself is not opened here.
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
 const sure=stories.filter(s=>s.all.length>1).sort((a,b)=>rank(b)-rank(a)).map(s=>({coin:s.coin,title:shortest(s),all:s.all}));
 return{writers:rows.length,sure,alone:[...stories.filter(s=>s.all.length<2).flatMap(s=>s.all),...links]};
}

function socialKit(d,now){
 const btc=socialDay(d?.page?.prices,now),link=socialDay(d?.page?.more?.LINK?.prices,now);
 if(!btc||!link)return null;
 const news=socialStories(d),b=socialChart(d,"BTC",now),l=socialChart(d,"LINK",now),main=news.sure.filter(s=>!s.coin),own=news.sure.find(s=>s.coin),checked=news.writers>1;
 const first="Bitcoin and Chainlink, the last 24 hours. Bitcoin is at "+usd(btc.price)+", "+socialMove(btc.pct)+". High "+usd(btc.high)+", low "+usd(btc.low)+".";
 const second=!checked?"News could not be checked today.":main.length?"Main news: "+socialEnd(main[0].title):"No big news confirmed by two sources.";
 const chart=[];
 if(b.short&&b.long)chart.push("Bitcoin is "+b.short+" its 20-day average and "+b.long+" its 200-day average.");
 if(b.up&&b.down)chart.push("Watch "+b.up+" above and "+b.down+" below.");
 const linkNews=!checked?"":own?"LINK news: "+socialEnd(own.title):news.alone.some(x=>x.coin)?"No LINK news confirmed by two sources.":"No major LINK news.";
 const fourth=["Chainlink is at "+usd(link.price,2)+", "+socialMove(link.pct)+".",linkNews,l.up&&l.down?"Watch "+l.up+" above and "+l.down+" below.":"","Not financial advice."].filter(Boolean).join(" ");
 const big=(name,v,digits)=>name+" "+usd(v.price,digits)+" "+(Math.abs(v.pct)<.05?"":v.pct>0?"▲ ":"▼ ")+Math.abs(v.pct).toFixed(1)+"%";
 return{at:btc.at,news,old:!b.up||!l.up,
  script:[first,second,chart.join(" ")||"No chart reading today.",fourth],
  big:{btc:big("BTC",btc,0),link:big("LINK",link,2)},mood:btc.pct>.5?"rising":btc.pct<-.5?"falling":"flat",
  post:"Bitcoin and Chainlink in 30 seconds, "+date(btc.at)+". BTC "+socialMove(btc.pct)+", LINK "+socialMove(link.pct)+". Information only, not financial advice. #bitcoin #btc #chainlink #crypto #cryptonews"};
}

// One prompt for the whole video: the look, then each scene with its picture, its text on screen and its voice.
const SOCIAL_LIGHT={rising:"green light and a line that climbs",falling:"red light and a line that falls",flat:"calm blue light and a flat line"};
function socialPrompt(kit,texts){
 const scenes=[
  ["A golden coin with the Bitcoin symbol turns slowly above a dark trading desk, with "+SOCIAL_LIGHT[kit.mood]+" behind it.",'Big number in the middle: "'+kit.big.btc+'"'],
  ["A digital globe with streams of light turns, like a modern news studio.",'Label at the top: "MAIN NEWS"'],
  ["A glowing price chart made of light draws itself from left to right, with one level line above the price and one below it.",'Label at the top: "BITCOIN CHART"'],
  ["A blue hexagon linked to a network of glowing nodes pulses gently.",'Big number in the middle: "'+kit.big.link+'". Small line at the end: "Not financial advice"']];
 return["Make one continuous 30-second vertical video (9:16, 1080x1920) for TikTok: a daily news recap about Bitcoin and Chainlink.",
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

// The owner's own words replace the made ones. They stay when the data changes, with a warning.
function socialTexts(kit,ui){
 return kit.script.map((made,i)=>{const e=ui.social?.[i];return e?{text:e.text,made,changed:e.from!==made}:{text:made,made,changed:false};});
}
const socialCount=texts=>texts.join(" ").split(/\s+/).filter(Boolean).length;
const socialButton=(what,label)=>'<button class="up2" data-social="'+what+'">'+label+'</button>';
function socialPage(d,ui,now){
 const kit=socialKit(d,now);
 if(!kit)return card('<div class="k">Social</div><h2>No video today</h2><p class="p">The Bitcoin or Chainlink prices are old or not complete. A video with old numbers must not go out. Try again after the next update.</p>',"down");
 const texts=socialTexts(kit,ui),words=socialCount(texts.map(t=>t.text)),open=href=>'<a href="'+href+'" target="_blank" rel="noopener noreferrer" class="up2" style="text-decoration:none">';
 const from=s=>esc(s.all.map(x=>x.source).join(", "));
 const story=(x,who)=>'<div class="vo"><h3><b>'+who+'</b></h3><p class="p">'+esc(x.title)+'</p>'+(x.all??[x]).filter(y=>y.link).map(y=>'<a class="s" style="color:var(--cyan);margin-right:12px" href="'+esc(y.link)+'" target="_blank" rel="noopener noreferrer">'+esc(y.source)+' link ↗</a>').join("")+'</div>';
 return card('<div class="k">30-second video, Bitcoin and Chainlink</div><h2>Today’s video kit</h2><p class="p">Prices of '+esc(date(kit.at))+', '+esc(clock(kit.at))+'.'+(kit.old?' <span class="w">The chart reading is missing or old: some lines are left out.</span>':"")+'</p>')+
  card('<div class="k"><strong>1. Script</strong></div><p class="s" id="socialn">'+words+' words. About '+SOCIAL_WORDS+' fit in 30 seconds.</p>'+
   texts.map((t,i)=>'<label class="s">'+SOCIAL_PARTS[i][0]+'–'+SOCIAL_PARTS[i][1]+' s · '+SOCIAL_PARTS[i][2]+'<textarea data-social="'+i+'" rows="4">'+esc(t.text)+'</textarea></label>'+(t.changed?'<p class="s w">The data changed after your edit. <button data-social="new'+i+'" style="color:var(--cyan)">Use the new text</button></p>':"")).join("")+
   socialButton("script","Copy the script"))+
  card('<div class="k"><strong>2. Video with Google</strong></div><p class="s">One prompt for the whole video. It uses your script above. Copy it into the video generator of your Google plan.</p>'+
   '<div class="ex" id="socialprompt" style="white-space:pre-wrap;max-height:260px;overflow:auto">'+esc(socialPrompt(kit,texts.map(t=>t.text)))+'</div>'+socialButton("prompt","Copy the video prompt")+
   open("https://gemini.google.com/app")+'Open Gemini ↗</a>')+
  card('<div class="k"><strong>3. Captions</strong></div><p class="s">Only if the video shows a wrong number or word: ask for the video again without text, and add these captions in your video editor.</p>'+socialButton("srt","Copy the captions (SRT)")+socialButton("file","Download the captions file"))+
  card('<div class="k"><strong>4. Post on TikTok</strong></div><p class="p">'+esc(kit.post)+'</p>'+socialButton("post","Copy the post text")+open("https://www.tiktok.com/upload")+'Open TikTok upload ↗</a>'+
   '<div class="qr"><b>Before posting</b><span>Turn on the “AI-generated content” label. Check the numbers on the video. No buy or sell words, no paid promotion.</span></div>')+
  card('<div class="k"><strong>News check</strong></div><p class="s">A story goes in the script only if two writers report it with a link. Open the link before you post: the app does not check it.</p>'+
   (kit.news.sure.length?kit.news.sure.map(s=>story(s,"Confirmed: "+from(s))).join(""):'<p class="p">No confirmed story.</p>')+
   (kit.news.alone.length?'<details class="info"><summary>Left out: one writer only ('+kit.news.alone.length+')</summary>'+kit.news.alone.map(x=>story(x,esc(x.source))).join("")+'</details>':""));
}

if(globalThis.document?.addEventListener){
 const put=async(button,text)=>{
  const label=button.textContent;
  try{await navigator.clipboard.writeText(text);button.textContent="Copied ✓";}catch(e){button.textContent="Copy did not work";}
  setTimeout(()=>{button.textContent=label;},2000);
 };
 document.addEventListener("input",e=>{
  const i=e.target?.dataset?.social;if(e.target?.tagName!=="TEXTAREA"||i===undefined)return;
  const kit=socialKit(data,Date.now());if(!kit)return;
  ui.social??={};ui.social[i]={from:ui.social[i]?.from??kit.script[i],text:e.target.value};
  const q=document.getElementById("socialprompt");if(q)q.textContent=socialPrompt(kit,socialTexts(kit,ui).map(t=>t.text));
  const n=document.getElementById("socialn");if(n)n.textContent=socialCount(socialTexts(kit,ui).map(t=>t.text))+" words. About "+SOCIAL_WORDS+" fit in 30 seconds.";
 });
 document.addEventListener("click",e=>{
  const button=e.target?.closest?.("button[data-social]");if(!button)return;
  const what=button.dataset.social,kit=socialKit(data,Date.now());
  if(!kit){draw();return;} // the prices became old while the page was open
  if(what.startsWith("new")){delete ui.social?.[what.slice(3)];draw();return;}
  const texts=socialTexts(kit,ui).map(t=>t.text);
  if(what==="script")put(button,texts.join("\n\n"));
  else if(what==="srt")put(button,socialSrt(texts));
  else if(what==="post")put(button,kit.post);
  else if(what==="prompt")put(button,socialPrompt(kit,texts));
  else if(what==="file"){const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([socialSrt(texts)],{type:"text/plain"}));a.download="btc-link-"+new Date(kit.at).toISOString().slice(0,10)+".srt";a.click();setTimeout(()=>URL.revokeObjectURL(a.href),10000);}
 });
}
