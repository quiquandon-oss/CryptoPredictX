import json, shutil, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"scripts"),str(ROOT/"tests")]
import cpx_backup_to_github as p
import cpx_private_backup as b
from test_cpx_private_backup import g, row, source

class GitHub:
    """Release calls used by the script, kept in a folder. Unknown calls fail."""
    def __init__(self,root): self.root=root; root.mkdir(); self.rel={}; self.private=True; self.fail=None; self.damage=False; self.stuck=set()
    def add(self,tag,draft=False,files=(".bundle",".manifest"),name=None):
        self.rel[tag]={"tag_name":tag,"draft":draft,"name":name or tag,"assets":[{"name":tag+f} for f in files]}
    def __call__(self,*a):
        if self.fail and a[:len(self.fail)]==self.fail: raise b.Fail("injected")
        if a==("api",f"repos/{p.REPO}"): return json.dumps({"private":self.private})
        if a[:3]==("api","--paginate","--slurp"): return json.dumps([list(self.rel.values())])
        assert a[0]=="release" and a[a.index("--repo")+1]==p.REPO
        tag=a[2]
        if a[1]=="create":
            assert "--draft" in a; self.add(tag,True); (self.root/tag).mkdir()
            for f in a[3:5]: shutil.copy(f,self.root/tag)
        elif a[1]=="download":
            for f in (self.root/tag).iterdir(): shutil.copy(f,a[a.index("--dir")+1])
            if self.damage:
                f=Path(a[a.index("--dir")+1])/f"{tag}.bundle"; d=bytearray(f.read_bytes()); d[-30]^=1; f.write_bytes(d)
        elif a[1]=="edit": assert a[-1]=="--draft=false"; self.rel[tag]["draft"]=False
        elif a[1]=="delete":
            if tag in self.stuck: raise b.Fail("injected delete")
            assert ("--cleanup-tag" in a)!=self.rel[tag]["draft"]; del self.rel[tag]
        else: raise AssertionError(a)
        return ""

def tag(days): return f"cpx-{datetime.now(timezone.utc)-timedelta(days=days):%Y%m%dT%H%M%SZ}"

@pytest.fixture
def ready(tmp_path,monkeypatch):
    s,_=source(tmp_path); g(s,"tag","-a","v1","-m","v1"); out=tmp_path/"out"; out.mkdir(); p.make(out,str(s))
    hub=GitHub(tmp_path/"hub"); monkeypatch.setattr(p,"gh",hub); return out,hub

def test_make_leaves_only_the_copy_and_report(ready):
    out,_=ready
    assert sorted(f.suffix for f in out.iterdir())==[".bundle",".manifest",".txt"]
    assert "PASS" in (out/"report.txt").read_text()

@pytest.mark.parametrize("kw",[{"content":row(False)},{"name":"foufi.jsonl"},{"content":'{"a":1}\n'}])
def test_make_rejects_bad_content(tmp_path,kw):
    s,_=source(tmp_path,**kw); out=tmp_path/"out"; out.mkdir()
    with pytest.raises(b.Fail): p.make(out,str(s))
    assert not list(out.iterdir())

def test_publish_and_prune(ready):
    out,hub=ready; hub.add(tag(200)); hub.add(tag(3),draft=True); hub.add("notes"); recent=tag(40); hub.add(recent)
    kept,deleted,failed=p.publish(out); new,=b.copies(out)
    assert set(hub.rel)=={new.stem,recent,"notes"} and not hub.rel[new.stem]["draft"] and (kept,deleted,failed)==(2,2,0)

def test_takedown_deletes_every_older_copy(ready):
    out,hub=ready; hub.add(tag(40)); hub.add(tag(8)); hub.add("notes"); p.publish(out,True); new,=b.copies(out)
    assert set(hub.rel)=={new.stem,"notes"}

@pytest.mark.parametrize("takedown",[False,True])
@pytest.mark.parametrize("fail",[("release","create"),("release","download"),("release","edit"),"damage","public"])
def test_failed_publish_keeps_older_copies(ready,fail,takedown):
    out,hub=ready; hub.add(tag(200)); hub.add(tag(8)); before=dict(hub.rel)
    if fail=="damage": hub.damage=True
    elif fail=="public": hub.private=False
    else: hub.fail=fail
    with pytest.raises(b.Fail): p.publish(out,takedown)
    assert hub.rel==before and not (out/"check").exists()

@pytest.mark.parametrize("takedown",[False,True])
def test_failed_deletion_does_not_fail_the_good_copy(ready,takedown,monkeypatch,capsys):
    out,hub=ready; old=[tag(200),tag(210),tag(220)]
    for t in old: hub.add(t)
    hub.stuck={old[1]}; new,=b.copies(out)
    monkeypatch.setattr(sys,"argv",["x","publish",str(out)]+["--takedown"]*takedown)
    if takedown:
        with pytest.raises(SystemExit) as e: p.main()
        assert "new copy is good" in str(e.value) and "takedown is NOT complete: 1" in str(e.value)
    else: p.main()
    text=capsys.readouterr().out
    assert "restore-tested: PASS" in text and "deleted: 2; not deleted: 1" in text and ("::warning::" in text)!=takedown
    assert set(hub.rel)=={new.stem,old[1]} and not hub.rel[new.stem]["draft"]

@pytest.mark.parametrize("takedown",[False,True])
def test_other_releases_are_never_deleted(ready,takedown):
    out,hub=ready; other=[tag(d) for d in range(200,205)]
    hub.add(other[0],files=()); hub.add(other[1],files=(".bundle",)); hub.add(other[2],files=(".bundle",".manifest",".zip"))
    hub.add(other[3],name="my notes"); hub.add(other[4],draft=True,files=(".zip",)); part=tag(300); hub.add(part,draft=True,files=(".bundle",))
    p.publish(out,takedown); new,=b.copies(out)
    assert set(hub.rel)=={new.stem,*other}

def test_log_hides_names(tmp_path,monkeypatch,capsys):
    def make(_): raise b.Fail("git clone: secret-name")
    monkeypatch.setattr(p,"make",make); monkeypatch.setattr(sys,"argv",["x","make",str(tmp_path)])
    with pytest.raises(SystemExit) as e: p.main()
    assert "secret-name" not in str(e.value) and "git clone failed" in str(e.value)

def test_workflow_keeps_keys_apart():
    text=(ROOT/".github/workflows/private-backup.yml").read_text()
    make,store=text.split("- name: Make and restore-test")[1].split("- name: Store, test again")
    assert "secrets.BACKUP_WRITE_TOKEN" not in make and "secrets.RESEARCH_READ_TOKEN" not in store
    assert "github.ref == 'refs/heads/main'" in text and "environment: private-backup" in text
    assert "upload-artifact" not in text and "actions/cache" not in text and "pull_request" not in text
