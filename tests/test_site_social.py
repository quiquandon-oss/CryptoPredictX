"""The Social page: the texts of the daily video. It never says old numbers, and no news goes in without a tick."""
from pathlib import Path

from tests.test_site_contract import HTML, node

SITE = Path(__file__).resolve().parents[1] / "site"
DATA = r"""
const series=(a,b)=>Array.from({length:97},(_,i)=>[now-(96-i)*900000,a+(b-a)*i/96]);
const reading=(up,down)=>({lines:[["Long trend","The price is 27% below its 200-day average."],["Short move","Above the 20-day average. The speed turns up."],["Watch","Better if a day closes above "+up+". Worse if a day closes below "+down+"."]]});
const newsPart=(title,links=["https://example.com/a"])=>({title,links,weight:25});
const writer=(source,macro,geo,link)=>({source,status:"ok",recap:{status:"ok",sections:{macro:newsPart(macro),geopolitics:newsPart(geo)},coins:{LINK:newsPart(link,[])}}});
const daily=()=>{const d=make();d.page.prices=series(48689,49120);d.page.more={LINK:{prices:series(7.433,7.3421)}};
 d.readings={made_at:"2026-12-24T15:30:00Z",coins:{BTC:reading("$50,665","$42,489"),LINK:reading("$7.92","$6.87")}};
 d.news={rows:[writer("chatgpt","Fed minutes signal more rate rises","No important new geopolitical news","No important LINK news"),
  writer("grok","Fed minutes show more rate hikes likely","No major geopolitics news","No major LINK news"),
  writer("gemini","Fed minutes hint at rate hikes","Strikes in one country heighten risk","No material news")]};return d;};
"""


def test_the_script_says_the_prices_the_confirmed_news_and_the_levels():
    node(DATA + r"""
const none=socialKit(daily(),now);assert.equal(none.script[1],"No news confirmed today.");
const k=socialKit(daily(),now,{[none.news.maybe[0].key]:true});
assert.equal(k.script[0],"Bitcoin, last 24 hours: $49,120, up 0.9%.");
assert.equal(k.script[1],"Main news: Fed minutes hint at rate hikes.");
has(k.script[2],"27% below its 200-day average","$50,665","$42,489");
has(k.script[3],"$7.34","down 1.2%","No major LINK news.","Not financial advice.");not(k.script[3],"$7.92");
assert.equal(k.news.maybe[0].all.length,3);
has(k.news.alone.map(x=>x.title).join(),"Strikes");not(k.script.join(" "),"Strikes","forecast","Foufi");
assert(socialCount(k.script)<=SOCIAL_WORDS,socialCount(k.script));
const q=socialPrompt(k,k.script);has(q,"9:16","20-second","HOW IT MUST LOOK","Scene 4, 14 to 20 seconds",'"BTC $49,120 ▲ 0.9%"','"LINK $7.34 ▼ 1.2%"',...k.script);not(q,"undefined","NaN");
""")


def test_one_writer_alone_or_a_story_without_a_link_is_not_suggested():
    node(DATA + r"""
const d=daily();d.news.rows[0].recap.sections.macro.links=[];d.news.rows[1].status="stale";
assert.equal(socialKit(d,now).news.maybe.length,0);
d.news.rows=[d.news.rows[2]];assert.equal(socialKit(d,now).script[1],"News could not be checked today.");
""")


def test_unrelated_stories_with_the_same_words_stay_out_until_the_owner_ticks_them():
    node(DATA + r"""
const d=daily();d.news.rows=[writer("chatgpt","Court blocks new crypto rules after exchange case","No important news","No material news"),
 writer("grok","Court blocks new pipeline rules after climate case","No important news","No material news")];
const k=socialKit(d,now);assert.equal(k.news.maybe.length,1);
assert.equal(k.script[1],"No news confirmed today.");not(socialPrompt(k,k.script),"Court");
const page=socialPage(d,{},now);has(page,"exchange case","climate case",'data-social="pick0"');not(page," checked");
const ui={socialPick:{[k.news.maybe[0].key]:true}};has(socialPage(d,ui,now)," checked","Main news: Court");
// Another headline: the tick of the old one does not count.
d.news.rows[1].recap.sections.macro.title="Court blocks new pipeline rules after water case";
assert.equal(socialKit(d,now,ui.socialPick).script[1],"No news confirmed today.");
""")


def test_prices_that_do_not_cover_24_hours_give_no_video():
    node(DATA + r"""
const dense=(n,step)=>Array.from({length:n},(_,i)=>[now-(n-1-i)*step,49000+i]);
for(const list of[dense(97,60000),[[now-86400000,48000],...dense(96,60000)],dense(97,900000).filter((x,i)=>i<30||i>36),dense(91,900000)]){
 const d=daily();d.page.prices=list;assert.equal(socialKit(d,now),null);
}
const d=daily();d.page.more.LINK.prices=dense(97,60000);assert.equal(socialKit(d,now),null);
""")


def test_old_prices_give_no_video_and_an_old_reading_gives_no_levels():
    node(DATA + r"""
assert.equal(socialKit(daily(),now+3*3600000),null);has(socialPage(daily(),{},now+3*3600000),"No video today");
const d=daily();delete d.page.more;has(show("#social",d),"No video today");
const e=daily();e.readings.made_at="2026-12-24T09:00:00Z";const k=socialKit(e,now);assert(k.old);not(k.script.join(" "),"$50,665","$7.92");
""")


def test_the_captions_cover_20_seconds_and_an_edit_for_old_data_is_not_used():
    node(DATA + r"""
const k=socialKit(daily(),now),srt=socialSrt(k.script);
has(srt,"00:00:00,000 -->","--> 00:00:20,000","00:00:05,000","00:00:14,000");not(srt,"NaN","undefined");
const ui={social:{1:{from:k.script[1],text:"My <words>."}}};
let t=socialTexts(k,ui);has(socialPrompt(k,t.map(x=>x.text)),"My <words>.");assert.equal(t[1].text,"My <words>.");assert.equal(t[1].old,null);has(socialPage(daily(),ui,now),"My &lt;words&gt;.");not(socialPage(daily(),ui,now),"My <words>");
ui.social[1].from="older";assert.equal(socialTexts(k,ui)[1].text,k.script[1]);has(socialPage(daily(),ui,now),"your edit is not used","My &lt;words&gt;.");
""")


def test_the_page_is_in_the_menu_and_calls_no_service():
    js = (SITE / "social.js").read_text()
    assert '<script src="social.js" defer></script>' in HTML
    assert not any(x in js for x in ("fetch(", "XMLHttpRequest", "sendBeacon", "localStorage", "private/"))
