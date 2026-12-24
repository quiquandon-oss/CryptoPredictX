import tempfile
import hashlib, json, subprocess, time
from pathlib import Path
import pytest
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cpx_private_backup as b

def g(cwd, *a): subprocess.run(["git","-c","user.name=t","-c","user.email=t@t",*a], cwd=cwd, check=True, capture_output=True)

def row(good=True):
    d=[{"date":"2026-12-01","netFlowUsdM":1.5}]
    h=hashlib.sha256(json.dumps(d,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return json.dumps({"raw_response":{"days":d},"days_sha256":h if good else "0"*64})+"\n"

def source(tmp, content=None, name="s.jsonl", branch="main"):
    s=tmp/"src"; s.mkdir(); g(s,"init","-q","-b",branch)
    (s/name).write_text(content or row()); g(s,"add","."); g(s,"commit","-qm","x")
    d=tmp/"disk"; d.mkdir(); (d/b.MARKER).touch()
    return s,d

def clean(d): assert not list(d.glob("work-*")) and not list(d.glob("*.bundle"))

def test_pass_with_branch_and_tag(tmp_path):
    s,d=source(tmp_path); g(s,"branch","other"); g(s,"tag","-a","v1","-m","v1")
    out=b.backup(d,str(s))
    assert "PASS" in out and "Refs restored and matching: 3" in out
    assert len(list(d.glob("*.bundle")))==1 and not list(d.glob("work-*"))

@pytest.mark.parametrize("kw,msg",[
    ({"content":row(False)},"wrong day hashes"), ({"content":'{"a":1}\n'},"no row with a day hash"),
    ({"content":"not json\n"},"unreadable"), ({"name":"foufi.jsonl"},"Foufi"), ({"branch":"dev"},"no main")])
def test_refused(tmp_path,kw,msg):
    s,d=source(tmp_path,**kw)
    with pytest.raises(b.Fail,match=msg): b.backup(d,str(s))
    clean(d)
    if "Foufi" in msg: assert not (d/"mirror.git").exists()

def test_foufi_only_in_history(tmp_path):
    s,d=source(tmp_path,name="foufi.jsonl"); g(s,"rm","-q","foufi.jsonl")
    (s/"s.jsonl").write_text(row()); g(s,"add","."); g(s,"commit","-qm","y")
    with pytest.raises(b.Fail,match="Foufi"): b.backup(d,str(s))

@pytest.mark.parametrize("takedown",[False,True])
@pytest.mark.parametrize("name,text,msg",[
    ("foufi.jsonl",None,"Foufi path"), ("doc.md","https://www.youtube.com/feeds/videos.xml","Foufi content"),
    ("other.jsonl",'{"a":1}\n',"cannot check")])
def test_rejected_source_leaves_earlier_copies_unchanged(tmp_path,name,text,msg,takedown):
    s,d=source(tmp_path); b.backup(d,str(s)); old_copy(d,40); before=snapshot(d)
    (s/name).write_text(text or row()); g(s,"add","."); g(s,"commit","-qm","bad"); time.sleep(1.1)
    with pytest.raises(b.Fail,match=msg): b.backup(d,str(s),takedown=takedown)
    assert snapshot(d)==before

def test_normal_run_updates_the_mirror(tmp_path):
    s,d=source(tmp_path); (s/"doc.md").write_text("text"); g(s,"add","."); g(s,"commit","-qm","doc"); b.backup(d,str(s))
    old=b.local_refs(d/"mirror.git"); g(s,"commit","-qm","new","--allow-empty"); time.sleep(1.1)
    out=b.backup(d,str(s)); new=b.local_refs(d/"mirror.git")
    assert new!=old and new==b.remote_refs(str(s)) and "Foufi marks only: 1" in out
    assert not (d/"mirror.previous").exists() and not list(d.glob("work-*"))

def test_no_marker(tmp_path):
    s,d=source(tmp_path); (d/b.MARKER).unlink()
    with pytest.raises(b.Fail,match=b.MARKER): b.backup(d,str(s))
    assert not (d/"mirror.git").exists()

def test_missing_folder(tmp_path):
    with pytest.raises(b.Fail,match="does not exist"): b.backup(tmp_path/"nope","x")

def test_wrong_remote(tmp_path):
    s,d=source(tmp_path); g(tmp_path,"clone","-q","--mirror",str(s),str(d/"mirror.git"))
    with pytest.raises(b.Fail,match="another repository"): b.backup(d,str(s)+"-other")

def test_source_moves(tmp_path,monkeypatch):
    s,d=source(tmp_path); real=b.remote_refs
    def moving(url):
        g(s,"commit","-qm","z","--allow-empty"); return real(url)  # after the clone
    monkeypatch.setattr(b,"remote_refs",moving)
    with pytest.raises(b.Fail,match="changed during the run"): b.backup(d,str(s))
    clean(d)

def test_second_run_keeps_first(tmp_path):
    import time
    s,d=source(tmp_path); b.backup(d,str(s)); first=list(d.glob("*.bundle"))[0].read_bytes(); time.sleep(1.1)
    b.backup(d,str(s)); assert len(list(d.glob("*.bundle")))==1  # same week: the newer copy replaces it

def test_corrupt_bundle(tmp_path,monkeypatch):
    s,d=source(tmp_path); real=b.git
    def corrupting(*a,**k):
        out=real(*a,**k)
        if a[:2]==("bundle","verify"):
            p=Path(a[2]); data=p.read_bytes(); p.write_bytes(data[:len(data)//2])
        return out
    monkeypatch.setattr(b,"git",corrupting)
    with pytest.raises(b.Fail): b.backup(d,str(s))
    clean(d)

def test_low_disk(tmp_path,monkeypatch):
    s,d=source(tmp_path)
    monkeypatch.setattr(b.shutil,"disk_usage",lambda p: type("U",(),{"free":1})())
    with pytest.raises(b.Fail,match="2 GB"): b.backup(d,str(s))
    assert not (d/"mirror.git").exists()

def test_interrupted_write_keeps_previous(tmp_path,monkeypatch):
    import time
    s,d=source(tmp_path); b.backup(d,str(s)); good=list(d.glob("*.bundle"))[0]; data=good.read_bytes(); time.sleep(1.1)
    real=b.os.replace
    def stop(src,dst):
        if str(dst).endswith(".bundle"): raise KeyboardInterrupt
        return real(src,dst)
    monkeypatch.setattr(b.os,"replace",stop)
    with pytest.raises(KeyboardInterrupt): b.backup(d,str(s))
    assert list(d.glob("*.bundle"))==[good] and good.read_bytes()==data and not list(d.glob("work-*"))
    assert list(d.glob("*.manifest"))==[good.with_suffix(".manifest")]

def test_failed_first_clone_leaves_no_mirror(tmp_path):
    s,d=source(tmp_path)
    with pytest.raises(b.Fail): b.backup(d,str(s)+"-absent")
    assert not (d/"mirror.git").exists() and not list(d.glob("work-*"))

from datetime import datetime, timedelta, timezone

def old_copy(d, days):
    p=d/f"cpx-{datetime.now(timezone.utc)-timedelta(days=days):%Y%m%dT%H%M%SZ}.bundle"
    p.write_bytes(b"old"); p.with_suffix(".manifest").write_text("m"); return p

def test_retention(tmp_path):
    names=[old_copy(tmp_path,n) for n in range(0,400,3)]
    now=datetime.now(timezone.utc); keep=b.kept(names,now)
    assert names[0] in keep and len(keep)<=10 and all((now-b.stamp(p)).days<180 for p in keep)

def test_expired_copy_deleted_after_pass(tmp_path):
    s,d=source(tmp_path); old=old_copy(d,181); b.backup(d,str(s))
    assert not old.exists() and not old.with_suffix(".manifest").exists() and len(list(d.glob("*.bundle")))==1

def test_nothing_deleted_on_fail(tmp_path):
    s,d=source(tmp_path,content=row(False)); old=old_copy(d,181)
    with pytest.raises(b.Fail): b.backup(d,str(s))
    assert old.exists()

def test_takedown_deletes_all_earlier(tmp_path):
    s,d=source(tmp_path); recent=old_copy(d,40); b.backup(d,str(s),takedown=True)
    assert not recent.exists() and len(list(d.glob("*.bundle")))==1

def test_unchecked_row_fails(tmp_path):
    s,d=source(tmp_path,content=row()+'{"a":1}\n')
    with pytest.raises(b.Fail,match="cannot check 1 rows"): b.backup(d,str(s))
    clean(d)

@pytest.mark.parametrize("name,data,shown",[
    ("private.csv",b"a\0b","csv, 3 bytes, not plain text"), ("private.GZ",b"\xff\xfe","gz, 2 bytes, not plain text"),
    ("private.secretname",b"about Foufi","other, 11 bytes, names Foufi"), ("private",b"a\0","other, 2 bytes, not plain text"),
    ("private.d/json",b"\0","other, 1 bytes, not plain text"),
    ("private.json",b"a"*(b.MAX_TEXT+1),"json, 10485761 bytes, larger than 10 MB"),
    ("private.bin",b"\0foufi","bin, 6 bytes, not plain text and names Foufi")],
    ids=["nul","not-utf8","names-foufi","no-type","folder-with-dot","too-large","two-reasons"])
def test_unchecked_data_file_fails(tmp_path,name,data,shown):
    s,d=source(tmp_path); (s/name).parent.mkdir(exist_ok=True); (s/name).write_bytes(data); g(s,"add","."); g(s,"commit","-qm","c")
    with pytest.raises(b.Fail) as e: b.backup(d,str(s))
    # The whole message: type, size and reason only, never the name or the content.
    assert str(e.value)=="cannot check 0 rows and 1 other files: "+shown
    clean(d)

def compiled(tmp_path,text):
    import py_compile
    (tmp_path/"m.py").write_text(text,encoding="utf-8")
    return Path(py_compile.compile(str(tmp_path/"m.py"),cfile=str(tmp_path/"m.pyc"),doraise=True)).read_bytes()

def put_cache(s,name,data):
    (s/name).parent.mkdir(parents=True,exist_ok=True); (s/name).write_bytes(data); g(s,"add","-f","."); g(s,"commit","-qm","c")

def test_python_cache_file_is_copied_and_named_in_the_report(tmp_path):
    s,d=source(tmp_path); put_cache(s,"scripts/__pycache__/m.cpython-312.pyc",compiled(tmp_path,"X='é' # Foufi in a comment is not kept"))
    assert "Other checked files: 1 (scripts/__pycache__/m.cpython-312.pyc)" in b.backup(d,str(s))

CACHE="__pycache__/m.pyc"
@pytest.mark.parametrize("name,text,reason",[
    (CACHE,"X='about FOUFI é'","names Foufi"), ("scripts/m.pyc","X=1","Python cache file outside __pycache__"),
    ("not__pycache__/m.pyc","X=1","Python cache file outside __pycache__"), ("__pycache__/a/m.pyc","X=1","Python cache file outside __pycache__"),
    ("__pycache__/m.bin","X=1","not plain text"), (CACHE,"X='"+"a"*b.MAX_CACHE+"'","Python cache file larger than 1 MB")],
    ids=["names-foufi","other-folder","similar-folder","folder-below","other-type","too-large"])
def test_other_python_cache_file_fails(tmp_path,name,text,reason):
    s,d=source(tmp_path); put_cache(s,name,compiled(tmp_path,text))
    with pytest.raises(b.Fail) as e: b.backup(d,str(s))
    assert str(e.value).startswith("cannot check 0 rows and 1 other files: pyc, " if name.endswith("pyc") else "cannot check 0 rows and 1 other files: bin, ")
    assert str(e.value).endswith("bytes, "+reason); clean(d)

@pytest.mark.parametrize("name,data,reason",[
    (CACHE,b"plain text","unknown header or structure"), (CACHE,b"","unknown header or structure"), (CACHE,b"o\r\r\n"+b"c"*100,"unknown header or structure"),
    (CACHE,b"o\r\r\n"+b"c"*b.MAX_CACHE,"larger than 1 MB"), ("m.pyc",b"plain text","outside __pycache__"),
    ("__pycache__/m.PYC",b"plain text","outside __pycache__")],
    ids=["no-header","empty","bad-flags","text-too-large","text-other-folder","upper-case"])
def test_cache_file_that_is_plain_text_never_passes_as_text(tmp_path,name,data,reason):
    assert b.refusal("x.txt",data) is None  # the same bytes are accepted as a text file
    s,d=source(tmp_path); put_cache(s,name,data)
    with pytest.raises(b.Fail) as e: b.backup(d,str(s))
    assert str(e.value).endswith(reason); clean(d)

BAD_CACHE="Python cache file with an unknown header or structure"
CODE="""class A:
    'é text'
    def f(self,*a,k=(1,2.5,3j,None,...,b'x',10**30,-5,True),**w):
        return [x for x in a if x in {1,2,'long text é'*1}] or (lambda: self)
"""+"LONG='"+"b"*300+"'\n"

@pytest.mark.parametrize("at,value",[(0,b"\0\0"),(0,b"\xff\xff"),(0,(3500).to_bytes(2,"little")),(2,b"\n\n"),(4,b"\x02"),(7,b"\1"),(16,b"s")])
def test_each_part_of_the_cache_header_is_checked(tmp_path,at,value):
    good=compiled(tmp_path,CODE); assert b.refusal(CACHE,good) is None
    assert b.refusal(CACHE,good[:at]+value+good[at+len(value):])==BAD_CACHE

def test_cache_file_must_be_exactly_one_code_object(tmp_path):
    good=compiled(tmp_path,CODE)
    # Every shorter file, extra data at the end, and a real header with other data after it.
    for bad in [*(good[:n] for n in range(len(good))), good+b"x", good+good[16:], good[:16]+b"c"+b"private rows"*50,
                good[:16]+b"\xe3"+b"\0"*500, good[:16]+b"c"+b"\0"*20+b"("*5000, good[:16]+b"c"+b"\0"*20+b"(\xff\xff\xff\xff"]:
        assert b.refusal(CACHE,bad)==BAD_CACHE

# A small module compiled by each supported Python (compressed): a class, a nested function,
# reused names and each kind of constant.
REAL_CACHE={
    "3.8": "eNp1UL9v00AUfu98SUwgUFEhKgbEgIS8WEgMXaIolZA64aXAYAmdjJ9ToZ7r1E5EGoWpkejYqis75K9g4L+4lSkTQzcYwj3btFDgpPedde99P55fdDptBIDTby9PioefPn+FK8ex1bdV3LawDQSEc1tHIgQSO+A58X8Z9y0kECJBKAhDhwQ5H5AkNeYilNS07JbBrXHLzn1ZPBglk5F3bclpdisl2T/8U9rtB/45D0x0q35abH58Ip+dJY+c5Y/VavXcQ4N7MdZdvmWd6RZnumeBkMQcZuIpHOFw4z0MkBySc9fmaQQXVD6ipu8wdaMMNoNXa+9wZpfaa+ZyhqfiQFoi9tgiZ8KSwUid7e8uwBNG+I8NTnKX+wzfZeoPD027q98UozhLhz22KJoWmtbRhendLX/gd3UWR7ro+Zdzf/1qzrrOZFY4Bs4RXBot0Mgi0YPq5Tqncrs6Sl9TVFqes8T0zhWzql9yPJnfZGqDqRgZfFtJdS70cMBrF6IMM3WsVOA1jKvUfpQmSpm2UmlGY83fN5Q6GEe67rSUoixWKl//Ffc3YO0c6wXL5VyUWL4EXnX/i2LXq9x65cSahZ/WX4aV",
    "3.9": "eNp1UM9r1EAUfm8y68alq1KxlgriTQIShB68LMsWBE/mUk+BMqR52SJOmt1kt27LeuqCXsWrd9m/w/9ietTLgrfe2sN2XpK2WnXgfRPevO/HS9RutxAANp/9PBmuPfr1A24cx1bPVrFq4RUQEM5sHYsQSGyD58T/ZTy2kECIBKEgDB0S5HxFktSYiVDSLctuGtwaN+3c9/mTUTIZebcXnGavUpK9wz+l3V7gn/LARDfr1vzFt035+kvy1FmcL5fLNx4afBdj/cq3rDPd5UwbFghJzGAqXsIxDtY/Qh/JITlzbZ5GcEXlI2r6NlPXy2BT2Ln3Aad2qQPI5RQ/i6G0ROyyRc6EBUModba/NwdPGOE/NzjJOXAJZzL1B4em1dFvi1GcpYMuW5yy39HDLb/vd3QWR7ro+tcTf/1kTnmfUzH3E3CC4NpijkYWie5XnZYF43Z0lO5SVJrlK2z24IZZ9V5yPJnf4bkGUzEy+L6Sal/pYZ8XLkQZ5sixUoHXMK5S+1GaKGVaSqUZjTV/ryg1HEe6fmkqRVmsVL56Gfc3YO0c6wXL5VyUWHYCr7r/RbHrVW5dvFzvArr/hU0=",
    "3.10": "eNp1kbFv00AUxt87XxoTJUKkQlQdEBvyYiExsERRIiGY8FImS+hq/JwKca5TOylpFKZGKitCbOwo4h9gY+C/uJUpMxsM4V7sNFDgpPvOunu/7313zlqtBgLA58NPX94f9h99gyvDsbNnZ9G28hgICOd2nosQSByA58T/JW5bSSBEglAQhg4Jcj4gSarNRShpx9J1g/1x3dZ9XdwZJZORd23JaY5KJ9k7+9Pa7QX+dy6Y6Hq1tXjw8b588i656yx/rlarpx4afBljdcqrrDJd50z7VghJzGEmHsI5DpsXMEBySM5dm6cWXKI8RIUfMLq3DjaDZ+5rnNlLnUIuZvhWnPAzYJdb5AwsWUKps+OjBXjCCP+ewUnOgdfyQ6b+8Mw0OvpFMYqzdNjlFgVTezC91fcHfkdncaSLrr+t+euZOecug0y/Ac4QbJss0Mgi0YNyp2HFuB0dpc8p2raTML15pV1ZsaY8mbcYrjGMkcFXpVnz0hEHzsZqH6eOtQq8mnGVOo7SRCnTUCrNaKz5u6nUyTjS1UldKcpipfIbm8C/CXvnWF2x2OH/DhLbuN4LvHL9F2SvWPbr4iZXG34BY6OFXg==",
    "3.11": "eNqNUc9rE1EQnnm7abahIYjVghRZPCi5LEoLXkJoQFs8mIueAvpc85Igbpq4m2gaIuQQUMFDRaQiPRQPLbGHngSPgv9ABMGwV0+5ReJB4iG+2R9tIwq+9/jezpuZb76Z3YvHYwgAX98evJ9/t/3mGxxbanCPdAlbwGANBHRA4C4D2GdhWA4EuwFJJX88N/SOznq5BcihgBwTmFMEE8o2CrXDcqqIyMwZFzP1qIz71NVrhUYtOTsgTaVAxcoGTC1tJWuMKKBhRYOn7uW9JfX6y8IFZfBrMpncTKKL9/MYeDHQkyA95yU8kYoEdqDFrsCutPcPuavqUyiiYB2NOsoeUoTjOEkUZ7yWStCCW9pjbMnGHsLBTAtfsOezMg3TigxwVauyXrIpaUDFu5BkLjMuuthwyNb1sVo2qhvjWMq659TylXI13VzIGEUjZVXypuWkjSMHsTjnJLShl1j2z6a5gzu3e/qSPJvo3/KMSOrUr8BQtybhFW7BMyCVWXtO2nJSqlOwig5FtW0a0VhLWWb5rjDTzVN/6PGfPTU0+p9t+DjfBvuE/PbZVJsq2eR00XTxkUPBd3Rd96hdLDYVyamE/UiGvtfN60sSPieWv5C1+mHR3z1t1SPPJiOuxvm6WS5w7sY4L1dE3aLvOc4f1E0r8EQ5F5U85/ZCqMjXRrVtJQRq1Ul50wx3X423r/VPXx0CRtbwf9AnVjxx6HNP15Nj9FWm7cWwaEbCUEHEIVOQmP6O3z388Q+vV+I3GV/Ixg==",
    "3.12": "eNpVUM9rE1EQnnnvrdnExihWUQwl4EH2kksLHiyhBU1O5lJPC/pc9yU5uGna3cQmJYUcgj+gYFWkFw+9SfBP8CJ49KDkIHWP6iU3MYhaD/FNNoFm4H1vmPlm5pv5kEwmEADq3xP1j9e+bn6DYyYm//CChn1gUAAFXVD4hkUJG1rM4u7xGjatSY9rSmCjApsptLliir9CJbrMFi3DOhHiaiOmWe97mXqpWbfiA1JSmcxeacGMmSvF7JAITS82CfWuvl4UN1+UrvDBv9FodMvCEO+7OMnSb+iXIjV5DY+0nja7Dk+FyyrgsttxgB3RFgofQIC7Zls8Y7snhc7siCYGBsJjKKNiXXNNx3Ac3wKLF3NcdwuFV1uv+HSjAS09cwWafZbmmhpe4j48gTWwsNjTEIqg5JUDonSORDW70Toylz2nek85ue1zq9lydtmruY4X5LLTMA0JaOs/HXg334EhzfDnNFiGnySfkiE6IW6F2Axo7bsZbf6pcby8zXVfUh1cjrocXkp/Ti3tOQd4cKefWXyO/dRSP5V/m/5k5v9qPyDhD+MLYk8siKJlhKaU6061JGWYkLJaUw2P/DkpNxuON8nEpFQ1V0p/firPP01AInw+BVo8oFAXvojk4fkbvwCNAkZUIhQtjNizHfSVork5/+K0zRkNPzgi/mYcC/gTCMcl/wF+tpZ6",
    "3.13": "eNpVUb9v00AUfs8+J25oakEbVJUiIlR+eDGqGsRAiVoJWpZESG6Yql7dxIkCTgJ3jki3TgxMSFWFYGJD+R+6IP4BCgP0VqZsFRkKYgh3tiO1J/m70/ve9973nofZbAYBgF67dGiE7M0vOHNIcg9nJRzALFwHF+bAxbtaTDBoaLZePavRxpqbkWYTGLrANBeZ7mqMuLpLHHSNOXimMcNNsVQjbZsCVwfKRTct4Us/H/q90J5gqn8jsbKyC+eOuVJ2hkrTC9JJqH/v0xIp7fu39MG/0Wi0YaPA51VMWHUb8rOUuU0JW9JeRZuGp4Rrd4DL1+NJgM5DF+9LtiYHKWUAKuSJVpoCuAB5mdMmD/B2UrCWAhmrQAFdTY5jLkg+zqmDrZeLuswRJOi0G9EgA7WZc6tSjqaVG1NCEQ9gAxbAxnJfgiDcD+pcpewJ0nJe7ApzOfBaOzWvKHKrTt1ZDjpVL+BFZxxWTbia8M8efJ4ZRv9HDgS2wbLqrdYk0BP4SmAvStzOy8Omonhd6LKq8sxvxDWOr8x/twofFt96H7eO8kvv8P3ikVX4Ya0dzn811/5+swpcGX89YZP9lE2iXmU7LUxK217Lp1RkKG11at1AvScpfdn1goSxKK03GQ+DZttvd2QgTWmtU6WU5ZSbHKU89MJmlXphyJo73dDnklMd2EUFyjPTx6C2xGeUFzgm2Z+XH50CGut4EmEs0CNzGGvO15GLjV0W2dVxMUWe6Ih4qum4jr9BYST5D18wpdc=",
    "3.14": "eNpVUs9rE0EY/b7ZSbKpxrVoW9BqKy2URInUBEQMIQVND8UcVs2tHbabTQhOknZ3guktJz0JhR6kt96kd4+CiH+ArR6kc/XUWzGHKh7qzGYD7cC+Gd689/3auXslNYYA0Pic/7b67uPeLzi3aLQPbijowwTcARumwMY8GV4IsMkcpA33vIuMXA8UOMq3CgJtEGQNhTEJHeUX1CZ2/D7adAo4ETE7JuJVEAnbUNESEpe6CeX9uj8rvJ6Q+KriYhRU7zH1WQDmYC1KUCVX4SXtkix0STkFsPnEJo90UwbANKxcAqjSCllRniTcVpoN+hgXooCNhNbMQBVyaKMqx5xTiplQ1VStHeuMF/rTxDXdn6mggH14DqpqrOwrkDTweD3Qkr6krezGljQL3Gmt15yinFjK1rMF3nEdHhSzI1oPOdAt/enDl+sDnaGo6gZJeafd8OPqeKxH6ut06Zif1GdtkuhIfC2xF7rr85l7s/5YyNeloVLpIEFmGPjo5vQPK7+7uO3srR3O5t7jNu4uHlr5n1b5wCp/mj4wy3+/W/lA53hjZuhOPEOHCZNhBY3oQZS24MIyS5XsQHfb44mI2n/4IUef7XgLxvG/s7OzF2lTmoy1nZbHmBxjrNWpdbk+X2Zss+vw6MZirN70A8Gbba/dUUSCsVrHZczXs5YTjAXCEU2XOUL4zfWu8AIlGmfM5U4Q1JqucD3OGVP/IHWOVDZdXimcjG+MQHPBLT2bt+r9HNHUCcHYMh5MPj0Fffgdop8a6StpHJr1TIZ0OGqzMGyn6M+Moo4rODEQ8ZQYuIwD0Bha/gPssLot",
}
@pytest.mark.parametrize("version",REAL_CACHE)
def test_real_cache_file_of_each_python_version(version):
    import base64, zlib
    good=zlib.decompress(base64.b64decode(REAL_CACHE[version]))
    assert b.refusal(CACHE,good) is None
    assert all(b.refusal(CACHE,bad)==BAD_CACHE for bad in [*(good[:n] for n in range(len(good))), good+b"x"])
    # Each reference changed to an object that does not exist.
    places=[at for at in range(16,len(good)-4) if good[at]==ord("r") and good[at+2:at+5]==b"\0\0\0"
            and b.refusal(CACHE,good[:at+1]+b"\xff\xff\xff\x7f"+good[at+5:])==BAD_CACHE]
    assert places

def cache(version=3495,**change):
    """A cache file built by hand; change replaces fields."""
    i=lambda n: n.to_bytes(4,"little",signed=True)
    text=lambda t: b"z"+bytes([len(t)])+t
    octets=lambda t: b"s"+i(len(t))+t
    fields=dict(args=i(1),posonly=i(0),kwonly=i(0),stack=i(1),flags=i(0),code=octets(b"\x97\0"),consts=b")\1N",names=b")\0",
        variables=b")\1"+text(b"a"),kinds=octets(b"\x20"),file=text(b"m.py"),name=text(b"f"),qualname=text(b"f"),line=i(1),
        lines=octets(b""),exceptions=octets(b""))
    if version<3495:
        fields=dict(args=i(1),posonly=i(0),kwonly=i(0),nlocals=i(1),stack=i(1),flags=i(0),code=fields["code"],consts=fields["consts"],
            names=fields["names"],variables=fields["variables"],free=b")\0",cell=b")\0",file=fields["file"],name=fields["name"],line=i(1),lines=octets(b""))
    assert set(change)<=set(fields)
    return version.to_bytes(2,"little")+b"\r\n"+b"\0"*12+b"c"+b"".join({**fields,**change}.values())

NO_OBJECT=b"r\xff\xff\xff\x7f"  # a reference to an object that does not exist
@pytest.mark.parametrize("version",[3425,3495])
def test_code_object_fields_are_checked(version):
    ok=lambda **change: b.is_cached_code(cache(version,**change))
    n=lambda v: v.to_bytes(4,"little",signed=True)
    assert ok()
    objects=["code","consts","names","variables","file","name","lines"]+(["free","cell"] if version<3495 else ["kinds","qualname","exceptions"])
    assert not ok(**dict.fromkeys(objects,NO_OBJECT))  # each object field refers to nothing
    for field in objects:
        for wrong in (NO_OBJECT,b"N",b"i\0\0\0\0",b"[\0\0\0\0",b"{0"): assert not ok(**{field:wrong}),(field,wrong)
    for field in ("names","variables"): assert not ok(**{field:b")\1N"})  # names are text
    for field in ("file","name"): assert not ok(**{field:b"s"+n(1)+b"f"})
    for field in ("code","lines"): assert not ok(**{field:b"z\2ab"})
    for change in (dict(code=b"s"+n(0)),dict(code=b"s"+n(1)+b"a"),dict(args=n(2)),dict(args=n(-1)),dict(posonly=n(2)),dict(kwonly=n(1)),
                   dict(flags=n(4)),dict(flags=n(8)),dict(stack=n(-1))): assert not ok(**change),change
    if version>=3495: assert not ok(kinds=b"s"+n(2)+b"\x20\x20") and not ok(kinds=b"s"+n(1)+b"\x40")

def test_references_and_values_in_a_cache_file_are_checked():
    n=lambda v: v.to_bytes(4,"little",signed=True)
    ok=lambda consts: b.is_cached_code(cache(consts=consts))
    assert ok(b")\2\xe9"+n(5)+b"r"+n(0)) and ok(b")\2\xda\1ar"+n(0)) and ok(b"\xa9\1N")
    for bad in (b")\1r"+n(0),              # nothing to refer to
                b")\2r"+n(0)+b"\xe9"+n(5),  # refers forward
                b")\2\xe9"+n(5)+b"r"+n(1),  # number too high
                b"\xa9\1r"+n(0),           # refers to the tuple that contains it
                b")\2i"+n(5)+b"r"+n(0),    # refers to an object that is not marked
                b")\1\xce", b")\1\xf2"+n(0), b")\1z\1\xff", b")\1u"+n(1)+b"\xff", b")\1l"+n(1)+b"\0\0", b")\1l"+n(1)+b"\xff\xff",
                b")\1l"+n(0), b")\1<"+n(0), b")\1["+n(0), b")\1{0", b")\0011", b")\1"+b"c"*3):
        assert not ok(bad),bad
    # A reference must also have the right type for its field.
    assert b.is_cached_code(cache(consts=b")\1\xda\1a",name=b"r"+n(0)))
    assert not b.is_cached_code(cache(consts=b")\1\xe9"+n(5),name=b"r"+n(0)))
    # The root code object cannot refer to itself.
    root=cache(consts=b")\1r"+n(0)); assert not b.is_cached_code(root[:16]+b"\xe3"+root[17:])

def test_every_library_cache_file_of_this_python_is_recognised():
    import py_compile, importlib.util, json as j_, email.message, argparse as a_, typing, decimal
    for module in (j_.decoder, email.message, a_, typing, decimal, subprocess, pytest):
        source_file=Path(importlib.util.find_spec(module.__name__).origin)
        data=Path(py_compile.compile(str(source_file),cfile=str(Path(tempfile.mkdtemp())/"m.pyc"),doraise=True)).read_bytes()
        assert b.is_cached_code(data), module.__name__

def test_very_large_file_is_refused_before_it_is_read_as_text():
    class Large(bytes):
        def __len__(self): return b.MAX_TEXT+1
        def decode(self,*a): raise AssertionError("decoded")
        def lower(self): raise AssertionError("searched")
    assert b.refusal("x.txt",Large())=="larger than 10 MB"

def test_at_most_20_refused_files_are_listed(tmp_path):
    s,d=source(tmp_path)
    for i in range(25): (s/f"{i}.bin").write_bytes(b"\0"*(i+1))
    g(s,"add","."); g(s,"commit","-qm","c")
    with pytest.raises(b.Fail,match="25 other files: ") as e: b.backup(d,str(s))
    assert str(e.value).count("bytes")==20

def test_text_file_is_copied_and_named_in_the_report(tmp_path):
    s,d=source(tmp_path); (s/"x.csv").write_bytes(b"a"*b.MAX_TEXT); (s/"y.toml").write_text(""); g(s,"add","."); g(s,"commit","-qm","c")
    assert "Other checked files: 2 (x.csv, y.toml)" in b.backup(d,str(s))

@pytest.mark.parametrize("step",["clone","fsck","publish"])
def test_failed_takedown_keeps_mirror_and_copies(tmp_path,monkeypatch,step):
    s,d=source(tmp_path); b.backup(d,str(s)); old=old_copy(d,40)
    before={p.name for p in d.iterdir()}; head=b.local_refs(d/"mirror.git")
    real_git,real_replace=b.git,b.os.replace
    def failing(*a,**k):
        if a[0]==step: raise b.Fail("injected")
        return real_git(*a,**k)
    def stop(src,dst):
        if str(dst).endswith(".bundle"): raise b.Fail("injected")
        return real_replace(src,dst)
    monkeypatch.setattr(b,"git",failing)
    if step=="publish": monkeypatch.setattr(b.os,"replace",stop)
    time.sleep(1.1)
    with pytest.raises(b.Fail,match="injected"): b.backup(d,str(s),takedown=True)
    monkeypatch.setattr(b,"git",real_git)
    assert {p.name for p in d.iterdir()}==before and old.exists() and b.local_refs(d/"mirror.git")==head

def test_takedown_drops_removed_objects(tmp_path):
    s,d=source(tmp_path); b.backup(d,str(s))
    gone=b.git("rev-parse","HEAD",cwd=s)
    (s/"s.jsonl").write_text(row()+row()); g(s,"add","."); g(s,"commit","-qm","y","--amend")
    time.sleep(1.1); b.backup(d,str(s),takedown=True)
    with pytest.raises(b.Fail): b.git("cat-file","-e",gone,cwd=d/"mirror.git")

@pytest.mark.parametrize("name,text,msg",[
    ("x.bin","a\0","1 other files"), ("notes.txt","foufi","1 other files"),
    ("g.jsonl",'{"channel":"UCfCMwYqt_OEBvOT4cKq42LQ"}\n',"Foufi content"),
    ("g.jsonl",'{"source":"Foufi"}\n',"Foufi content"),
    ("doc.md","https://www.youtube.com/feeds/videos.xml","Foufi content")])
@pytest.mark.parametrize("where",["branch","history","tag"])
def test_every_ref_and_version_is_checked(tmp_path,name,text,msg,where):
    s,d=source(tmp_path); g(s,"checkout","-qb","side")
    (s/name).write_text(text); g(s,"add","."); g(s,"commit","-qm","c")
    if where=="history": g(s,"rm","-q",name); g(s,"commit","-qm","r")
    if where=="tag": g(s,"tag","t"); g(s,"checkout","-q","main"); g(s,"branch","-qD","side")
    with pytest.raises(b.Fail,match=msg): b.backup(d,str(s))
    clean(d)

def test_ref_to_a_blob_is_checked(tmp_path):
    s,d=source(tmp_path); (tmp_path/"blob").write_text("a")
    sha=b.git("hash-object","-w",str(tmp_path/"blob"),cwd=s); g(s,"tag","raw",sha)
    with pytest.raises(b.Fail,match="1 other files"): b.backup(d,str(s))

def test_retention_edges():
    def at(t): return Path(f"cpx-{t:%Y%m%dT%H%M%SZ}.bundle")
    now=datetime(2027,1,4,12,tzinfo=timezone.utc)
    last_year=at(datetime(2026,12,31,tzinfo=timezone.utc)); same_week=at(datetime(2026,12,29,tzinfo=timezone.utc))
    day_180=at(now-timedelta(days=180)); day_179=at(now-timedelta(days=179)); future=at(now+timedelta(days=30))
    keep=b.kept([last_year,same_week,day_180,day_179,future],now)
    assert keep=={last_year,day_179,future}  # ISO week 53 and December: one copy

def snapshot(d):
    return {p.name for p in d.iterdir()}, b.local_refs(d/"mirror.git")

@pytest.mark.parametrize("fail_at",["aside","install","verify","interrupt"])
def test_failed_mirror_swap_rolls_back(tmp_path,monkeypatch,fail_at):
    s,d=source(tmp_path); b.backup(d,str(s)); old_copy(d,40); before=snapshot(d)
    g(s,"commit","-qm","new","--allow-empty"); time.sleep(1.1)
    real_replace,real_refs=b.os.replace,b.local_refs
    def replace(src,dst):
        src,dst=Path(src),Path(dst)
        if fail_at=="aside" and dst.name=="mirror.previous": raise OSError("injected")
        if fail_at in ("install","interrupt") and dst==d/"mirror.git" and src.parent.name.startswith("work-"):
            raise KeyboardInterrupt if fail_at=="interrupt" else OSError("injected")
        return real_replace(src,dst)
    def refs(repo):
        if fail_at=="verify" and Path(repo)==d/"mirror.git": return {}
        return real_refs(repo)
    monkeypatch.setattr(b.os,"replace",replace); monkeypatch.setattr(b,"local_refs",refs)
    with pytest.raises((OSError,b.Fail,KeyboardInterrupt)): b.backup(d,str(s),takedown=True)
    monkeypatch.undo()
    assert snapshot(d)==before

def test_stop_between_renames_is_repaired(tmp_path):
    s,d=source(tmp_path); b.backup(d,str(s)); (d/"mirror.git").rename(d/"mirror.previous")
    time.sleep(1.1); b.backup(d,str(s))
    assert (d/"mirror.git").exists() and not (d/"mirror.previous").exists()

class Stop(BaseException):
    pass

@pytest.mark.parametrize("next_run_takedown",[False,True])
def test_stop_after_install_before_verify_restores_old(tmp_path,monkeypatch,next_run_takedown):
    s,d=source(tmp_path); b.backup(d,str(s)); old=b.local_refs(d/"mirror.git")
    g(s,"commit","-qm","new","--allow-empty"); time.sleep(1.1)
    # the process stops after the new mirror is installed: nothing in swap_mirror may clean up
    def stop(new,dst,previous,wanted):
        b.os.replace(dst,previous); b.os.replace(new,dst); raise Stop
    monkeypatch.setattr(b,"swap_mirror",stop)
    with pytest.raises(Stop): b.backup(d,str(s),takedown=True)
    monkeypatch.undo()
    assert (d/"mirror.previous").exists() and b.local_refs(d/"mirror.previous")==old
    seen=[]
    def capture(dest,url,mirror,takedown):
        seen.append(b.local_refs(dest/"mirror.git")); raise Stop
    monkeypatch.setattr(b,"run",capture); time.sleep(1.1)
    with pytest.raises(Stop): b.backup(d,str(s),takedown=next_run_takedown)
    assert seen==[old] and not (d/"mirror.previous").exists()

def test_stop_while_discarding_keeps_verified_mirror(tmp_path,monkeypatch):
    s,d=source(tmp_path); b.backup(d,str(s)); g(s,"commit","-qm","new","--allow-empty"); time.sleep(1.1)
    real=b.remove
    def remove(path):
        if Path(path).name=="mirror.discard" and Path(path).exists(): raise Stop
        real(path)
    monkeypatch.setattr(b,"remove",remove)
    with pytest.raises(Stop): b.backup(d,str(s),takedown=True)
    monkeypatch.undo()
    new=b.local_refs(d/"mirror.git"); assert not (d/"mirror.previous").exists()
    time.sleep(1.1); b.backup(d,str(s))
    assert b.local_refs(d/"mirror.git")==new and not (d/"mirror.discard").exists()

LEGAL,RUNBOOK="docs/foufi-legal-review.md","docs/foufi-takedown-runbook.md"

def put(s,name,text):
    (s/name).parent.mkdir(parents=True,exist_ok=True); (s/name).write_text(text); g(s,"add","."); g(s,"commit","-qm","p")

@pytest.fixture
def permitted(monkeypatch):
    """Permit the synthetic text "ok" for both documents."""
    sha=hashlib.sha1(b"blob 2\0ok").hexdigest()
    monkeypatch.setattr(b,"ALLOWED_DOCS",{LEGAL:(sha,),RUNBOOK:(sha,)})

def test_permitted_list_is_the_reviewed_one():
    assert b.ALLOWED_DOCS=={
        LEGAL:("61d9f87c2a89356ecc48b8d8a3e1c37efd766d92","720c673265f8aec05c4df390ecc867ed72d3c86d",
            "420e8febc693eefc916e87b1fe3362cdd74757e3","4e2d1aee855e8e1261bd1da1bcaec2692fec7af2",
            "9fc709891e92904a87c1e995a8430ce440e5b78a"),
        RUNBOOK:("b27537bd0e2c4158ac4ba3674a9b6d2b1aa577dc","2ccb67b3c0d0ce500d0afaeb97ef772b36478fca",
            "4db69ae6c67aa335f67bd34410765a8b4329750b")}

def test_the_two_permitted_documents_pass(tmp_path,permitted):
    s,d=source(tmp_path); put(s,LEGAL,"ok"); put(s,RUNBOOK,"ok")
    g(s,"rm","-q",LEGAL); g(s,"commit","-qm","history only")
    assert "PASS" in b.backup(d,str(s))

@pytest.mark.parametrize("where",["main","history","branch"])
def test_other_version_of_a_permitted_document_is_refused(tmp_path,permitted,where):
    s,d=source(tmp_path)
    if where=="branch": g(s,"checkout","-qb","side")
    put(s,LEGAL,"secret title")
    if where=="history": put(s,LEGAL,"ok")
    with pytest.raises(b.Fail,match="version not reviewed: "+LEGAL+" [0-9a-f]{40}$") as e: b.backup(d,str(s))
    assert "secret" not in str(e.value); clean(d)

def test_marks_are_still_searched_in_a_permitted_document(tmp_path,monkeypatch):
    s,d=source(tmp_path); put(s,LEGAL,"https://www.youtube.com/feeds/videos.xml")
    monkeypatch.setattr(b,"ALLOWED_DOCS",{LEGAL:(b.git("rev-parse","HEAD:"+LEGAL,cwd=s),)})
    with pytest.raises(b.Fail,match="Foufi content found in 1"): b.backup(d,str(s))
    clean(d)

@pytest.mark.parametrize("name",["docs/foufi-other.md","foufi-legal-review.md","docs/Foufi-legal-review.md",
    "docs/foufi-legal-review.md.jsonl","x/docs/foufi-legal-review.md"])
def test_similar_foufi_names_are_refused_and_not_printed(tmp_path,permitted,name):
    s,d=source(tmp_path); put(s,RUNBOOK,"ok"); put(s,name,"ok")
    with pytest.raises(b.Fail,match=r"\(1 files, 0 branches or tags\)") as e: b.backup(d,str(s))
    assert name not in str(e.value); clean(d)

def test_foufi_branch_is_refused(tmp_path,permitted):
    s,d=source(tmp_path); put(s,LEGAL,"ok"); g(s,"branch","foufi-x")
    with pytest.raises(b.Fail,match=r"\(0 files, 1 branches or tags\)"): b.backup(d,str(s))
    clean(d)

def test_foufi_file_added_only_in_a_merge_is_refused(tmp_path):
    s,d=source(tmp_path); g(s,"checkout","-qb","side"); put(s,"a.md","a"); g(s,"checkout","-q","main"); put(s,"b.md","b")
    g(s,"merge","-q","--no-commit","--no-ff","side"); (s/"foufi.md").write_text("x"); g(s,"add","."); g(s,"commit","-qm","m")
    with pytest.raises(b.Fail,match="Foufi"): b.backup(d,str(s))
    clean(d)

@pytest.mark.parametrize("foufi_path",[False,True])
def test_all_problems_are_reported_together_as_counts(tmp_path,permitted,foufi_path):
    s,d=source(tmp_path,content=row()+row(False)+"private-text\n"+'{"a":"private-text"}\n')
    put(s,LEGAL,"private-text"); put(s,"private-name.csv","private-text\0"); put(s,"doc.md","https://www.youtube.com/feeds/private-text")
    if foufi_path: put(s,"foufi-private-name.md","private-text")
    with pytest.raises(b.Fail) as e: b.backup(d,str(s))
    out=str(e.value)
    for part in ("version not reviewed: "+LEGAL,"1 unreadable rows and 1 wrong day hashes","cannot check 1 rows and 1 other files",
                 f"Foufi content found in {1+foufi_path} file versions"): assert part in out
    assert ("Foufi path or ref found (1 files" in out)==foufi_path
    assert "private" not in out; clean(d); assert not (d/"mirror.git").exists()

def test_wrong_hash_only(tmp_path):
    s,d=source(tmp_path,content=row(False))
    with pytest.raises(b.Fail,match="^0 unreadable rows and 1 wrong day hashes$"): b.backup(d,str(s))

def changed_row(**change):
    return json.dumps({**json.loads(row()),**change})+"\n"

def test_older_row_without_a_stored_hash_is_accepted_and_counted(tmp_path):
    old=json.loads(row()); del old["days_sha256"]
    s,d=source(tmp_path,content=json.dumps(old)+"\n"+changed_row(days_sha256=None)+row())
    assert "rows: 3; with a correct day hash: 1; older rows with no stored day hash: 2" in b.backup(d,str(s))

@pytest.mark.parametrize("value",["","x","0"*64,0,False,[]])
def test_a_stored_hash_that_is_not_correct_still_fails(tmp_path,value):
    s,d=source(tmp_path,content=row()+changed_row(days_sha256=value))
    with pytest.raises(b.Fail,match="^0 unreadable rows and 1 wrong day hashes$"): b.backup(d,str(s))
    clean(d)

def test_only_older_rows_is_refused(tmp_path):
    s,d=source(tmp_path,content=changed_row(days_sha256=None))
    with pytest.raises(b.Fail,match="no row with a day hash"): b.backup(d,str(s))
    clean(d)
