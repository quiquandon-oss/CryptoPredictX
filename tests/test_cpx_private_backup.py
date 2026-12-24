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
