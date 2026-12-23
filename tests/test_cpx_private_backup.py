import hashlib, json, subprocess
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
        refs=real(url); g(s,"commit","-qm","z","--allow-empty"); return refs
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

def test_unchecked_data_file_fails(tmp_path):
    s,d=source(tmp_path); (s/"x.csv").write_text("a\n"); g(s,"add","."); g(s,"commit","-qm","c")
    with pytest.raises(b.Fail,match="1 data files"): b.backup(d,str(s))

def test_over_free_allowance(tmp_path,monkeypatch):
    s,d=source(tmp_path); monkeypatch.setattr(b,"MAX_TOTAL",10)
    with pytest.raises(b.Fail,match="free allowance"): b.backup(d,str(s))
    clean(d)
