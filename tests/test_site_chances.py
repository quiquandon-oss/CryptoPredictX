"""The two chance cards of the technical page (owner decision 230). All prices are invented."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from research.chart_chances import AHEAD, END, HALF, after_rule, middle, moves, numbers, rule, usual_move  # noqa: E402
from test_site_analysis import BARS, invented  # noqa: E402
from test_site_contract import node  # noqa: E402


def test_the_page_has_the_numbers_of_the_research():
    want = json.loads((ROOT / "docs/chart-chances.json").read_text())
    want = {**want["page"], "held": want["check"]["range_held_percent"]}
    node(f"assert.deepStrictEqual(CHANCE,{json.dumps(want)});")
    for side in ("up", "down"):
        assert want[side] == sorted(want[side], reverse=True) and len(want[side]) == 81  # farther is never more likely


def test_the_shown_chances_come_only_from_2018_to_2020_and_the_check_uses_these_same_numbers():
    day, first = 86_400_000, 1_514_764_800_000  # 1 Jan 2018
    bars = [[first + i * day, *b[1:]] for i, b in enumerate(invented(3, (END - first) // day))]
    before = numbers(bars)
    later = [b if b[0] < HALF else [b[0], b[1], b[2] * 1.5, b[3], b[4], b[5]] for b in bars]  # other prices from 2021 on
    after = numbers(later)
    assert all(before["page"][k] == after["page"][k] for k in ("up", "down", "range")) and before["check"] != after["check"]
    lo, hi = before["page"]["range"]
    new = [x[3] for x in moves(bars) if x[0] >= HALF]
    assert before["check"]["range_held_percent"] == round(100 * sum(lo <= x <= hi for x in new) / len(new))
    assert before["check"]["checked_days"] == len(new) and before["check"]["learned"] == "2018-2020" and before["check"]["checked"] == "2021-2023"


def test_the_page_reads_the_rule_and_the_usual_move_like_the_research():
    cases = [(b, rule(b)[-1], usual_move(b)[-1]) for b in map(invented, range(60))]
    assert all(len({c[1][k] for c in cases}) == 2 for k in range(3))
    node(f"for(const[b,on,atr]of {json.dumps(cases)}){{const x=technical(b,DAY,b.at(-1)[0]+DAY+1);assert.deepStrictEqual(ruleNow(x).on,on);assert(Math.abs(x.atr/atr-1)<1e-9);}}")


def test_the_research_looks_only_at_the_next_seven_days():
    bars = [[i * 86_400_000, 100.0, 101.0, 99.0, 100.0, 1.0] for i in range(230)]
    assert moves(bars)[0][1:] == (.5, .5, 0)  # the usual move is 2, the next days reach 1 up and 1 down
    bars[217][2] = 111.0  # day 210 + 7: the last one that counts
    assert moves(bars)[0][1] == 5.5 and moves(bars[:217] + bars[218:])[0][1] == .5
    assert middle([1, 2, 3, 4], .5) == 2.5
    up = [[i * 86_400_000, p, p, p, p, 1.0] for i, p in enumerate(100 * 1.01 ** (i + (i / 60) ** 2) for i in range(260))]
    assert after_rule(up) == (len(range(210, 260 - AHEAD, AHEAD)), 100, 100)  # one case each 7 days


def test_the_cards_show_chances_and_never_a_direction():
    node(BARS + r"""
has(chanceCards({...technical(bars(i=>40000+400*Math.sin(i/9)),DAY,now)},40000,{above:[90000],below:[]}),"under 1%");for(const a of[CHANCE.up,CHANCE.down]){assert.equal(touch(a,1),a[4]);assert.equal(touch(a,1.125),(a[4]+a[5])/2);assert.equal(touch(a,99),a.at(-1));assert.equal(touch(a,0),a[0]);}
const wave=i=>40000+4000*Math.sin(i/9),every=tech(wave);let h=show(T,make(),{tech:every,tf:"1d"});
has(h,"What is the chance? Next 7 days","about 50/50","2018 to 2020","Checked on 2021 to 2023: this range was right on 81% of the days","Range, 8 cases in 10","Chance to touch this price","Bitcoin now","The rule we follow","test, not proven","67% of 43 cases","Normal is 52%");not(h,"NaN","undefined","null","Infinity");
// Other coins and other times have no chances: they were not tested.
h=show(T,make(),{tech:every,tf:"1d",coin:"SOL"});has(h,"We did not test them on Solana");not(h,"What is the chance?","The rule we follow");
for(const tf of["1h","4h"])not(show(T,make(),{tech:every,tf}),"What is the chance?","The rule we follow","We did not test them");
// The rule is on only with all three. A price that never moves has no chances.
has(show(T,make(),{tech:tech(i=>100*1.01**(i+(i/60)**2)),tf:"1d"}),"<b>on</b>","3 of 3");has(show(T,make(),{tech:tech(i=>1e6/1.01**i),tf:"1d"}),"<b>off</b>");
const x=technical(bars(wave),DAY,now),far=chanceCards(x,40000,{above:[40000+x.atr],below:[40000-x.atr]});has(far,"55%");not(far,"should hold","hard to pass");
assert.equal(chanceCards({...x,atr:0},40000,{above:[],below:[]}),"");
""")
