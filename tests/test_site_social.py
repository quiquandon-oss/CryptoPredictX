"""The Social page: the texts of the daily video. It never says old numbers, and news needs two writers."""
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
const k=socialKit(daily(),now);
has(k.script[0],"$49,120","up 0.9%","High $49,120, low $48,689");
assert.equal(k.script[1],"Main news: Fed minutes hint at rate hikes.");
has(k.script[2],"above its 20-day average and 27% below its 200-day average","$50,665","$42,489");
has(k.script[3],"$7.34","down 1.2%","No major LINK news.","$7.92","$6.87","Not financial advice.");
assert.equal(k.news.sure[0].all.length,3);
has(k.news.alone.map(x=>x.title).join(),"Strikes");not(k.script.join(" "),"Strikes","forecast","Foufi");
assert(socialCount(k.script)<=SOCIAL_WORDS+10,socialCount(k.script));
const q=socialPrompt(k,k.script);has(q,"9:16","30-second","HOW IT MUST LOOK","Scene 4, 22 to 30 seconds",'"BTC $49,120 ▲ 0.9%"','"LINK $7.34 ▼ 1.2%"',...k.script);not(q,"undefined","NaN");
""")


def test_one_writer_alone_or_a_story_without_a_link_is_not_confirmed():
    node(DATA + r"""
const d=daily();d.news.rows[0].recap.sections.macro.links=[];d.news.rows[1].status="stale";
const k=socialKit(d,now);assert.equal(k.script[1],"No big news confirmed by two sources.");
d.news.rows=[d.news.rows[2]];assert.equal(socialKit(d,now).script[1],"News could not be checked today.");
""")


def test_old_prices_give_no_video_and_an_old_reading_gives_no_levels():
    node(DATA + r"""
assert.equal(socialKit(daily(),now+3*3600000),null);has(socialPage(daily(),{},now+3*3600000),"No video today");
const d=daily();delete d.page.more;has(show("#social",d),"No video today");
const e=daily();e.readings.made_at="2026-12-24T09:00:00Z";const k=socialKit(e,now);assert(k.old);not(k.script.join(" "),"$50,665","$7.92");
""")


def test_the_captions_cover_30_seconds_and_an_edit_of_the_owner_is_kept():
    node(DATA + r"""
const k=socialKit(daily(),now),srt=socialSrt(k.script);
has(srt,"00:00:00,000 -->","--> 00:00:30,000","00:00:08,000","00:00:22,000");not(srt,"NaN","undefined");
const ui={social:{1:{from:k.script[1],text:"My <words>."}}};
let t=socialTexts(k,ui);has(socialPrompt(k,t.map(x=>x.text)),"My <words>.");assert.equal(t[1].text,"My <words>.");assert(!t[1].changed);has(socialPage(daily(),ui,now),"My &lt;words&gt;.");not(socialPage(daily(),ui,now),"My <words>");
ui.social[1].from="older";has(socialPage(daily(),ui,now),"The data changed after your edit");
""")


def test_the_page_is_in_the_menu_and_calls_no_service():
    js = (SITE / "social.js").read_text()
    assert '<script src="social.js" defer></script>' in HTML
    assert not any(x in js for x in ("fetch(", "XMLHttpRequest", "sendBeacon", "localStorage", "private/"))
