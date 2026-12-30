import json,tempfile,unittest,os
from pathlib import Path
from unittest.mock import patch, MagicMock
import maintainer as m
SRC=(m.HERE/'fixtures/upstream-20261230.module').read_bytes()
OLD=(m.HERE/'fixtures/upstream-20261229.module').read_bytes()
ADD=b'DOMAIN,ad.new-network.example,REJECT,extended-matching,pre-matching\n'
class Acceptance(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root=Path(self.t.name)/'output'
        self.start=m.seed(self.root); self.orig=m.current(self.root)
    def update(self,data): return m.update(self.root,lambda:("a"*40,data))
    def reject(self,src):
        with self.assertRaises(m.GateError): self.update(src)
        self.assertEqual(m.current(self.root),self.orig)
    def test_exact_installed_rule_set(self):
        self.assertEqual(len(m.approved_baseline()),1024)
        self.assertEqual(m.parse(self.orig,output=True)[0],m.approved_baseline())
        self.assertEqual(m.gitblob(SRC),m.BLOB)
        self.assertEqual(m.gitblob(OLD),m.OLD_BLOB)
    def test_pinned_fetch(self):
        urls=[]
        def get(u):
            urls.append(u)
            if 'api.github.com' in u: return json.dumps({"ref":"refs/heads/main","object":{"type":"commit","sha":m.PIN}}).encode()
            if u.endswith('/LICENSE'): return m.LICENSE
            return SRC
        self.assertEqual(m.fetch(get),(m.PIN,SRC))
        self.assertEqual(len(urls),3)
        self.assertTrue(all(m.PIN in u for u in urls[1:]))
    def test_ephemeral_token_api_only(self):
        urls=[f"https://api.github.com/repos/{m.UPSTREAM}/git/ref/heads/main",
              f"https://raw.githubusercontent.com/{m.UPSTREAM}/{m.PIN}/{m.PATH}"]
        reqs=[]
        def open_request(req,timeout):
            reqs.append(req)
            r=MagicMock(); r.status=200; r.geturl.return_value=req.full_url
            r.headers={}; r.read.return_value=b"data"
            cm=MagicMock(); cm.__enter__.return_value=r
            return cm
        with patch.dict(os.environ,{"AD_RULES_API_TOKEN":"synthetic-test-token"}), patch.object(m,"build_opener") as op:
            op.return_value.open.side_effect=open_request
            for u in urls: self.assertEqual(m.get(u),b"data")
        self.assertEqual(reqs[0].get_header("Authorization"),"Bearer synthetic-test-token")
        self.assertIsNone(reqs[1].get_header("Authorization"))
    def test_bad_ref(self):
        with self.assertRaises(m.GateError): m.fetch(lambda u:b'{"ref":"refs/heads/main","object":{"type":"commit","sha":"main"}}')
    def test_license_change(self):
        def get(u):
            if 'api.github.com' in u: return json.dumps({"ref":"refs/heads/main","object":{"type":"commit","sha":m.PIN}}).encode()
            return b'changed' if u.endswith('/LICENSE') else SRC
        with self.assertRaises(m.GateError): m.fetch(get)
    def test_unchanged_real_snapshot(self):
        self.assertEqual(self.update(SRC)['status'],'unchanged')
        self.assertEqual(m.current(self.root),self.orig)
        self.assertEqual(len(list((self.root/'versions').iterdir())),1)
    def test_safe_increment_and_rollback(self):
        r=self.update(SRC+ADD); self.assertEqual(r['status'],'updated')
        self.assertEqual(r['added'],1)
        self.assertNotEqual(m.current(self.root),self.orig)
        self.assertEqual(m.read_version(self.root,self.start),self.orig)
        self.assertEqual(m.rollback(self.root,self.start),self.start)
        self.assertEqual(m.current(self.root),self.orig)
        self.assertEqual(m.update(self.root,lambda:self.fail('paused update fetched source')),{"status":"paused"})
    def test_safe_removal(self):
        line=next(l for l in SRC.splitlines(keepends=True) if l.startswith(b'DOMAIN,') and b'ap.dongdianqiu.com,' not in l)
        self.assertEqual(self.update(SRC.replace(line,b'',1))['removed'],1)
    def test_invalid_section(self): self.reject(SRC+b'\n[Script]\nfoo=bad\n')
    def test_unknown_rule(self): self.reject(SRC+b'DOMAIN-REGEX,.*,REJECT\n')
    def test_policy(self): self.reject(SRC+b'DOMAIN,abc.example,DIRECT\n')
    def test_protected_service(self): self.reject(SRC+b'DOMAIN,api.github.com,REJECT\n')
    def test_suffix(self): self.reject(SRC+b'DOMAIN-SUFFIX,example.org,REJECT\n')
    def test_sensitive(self): self.reject(SRC+b'DOMAIN,api.new-network.example,REJECT\n')
    def test_push_service(self): self.reject(SRC+b'DOMAIN,abc.jpush.cn,REJECT\n')
    def test_new_shared_endpoint(self): self.reject(SRC+b'DOMAIN,apimg.example.net,REJECT\n')
    def test_local_domain(self): self.reject(SRC+b'DOMAIN,example.local,REJECT\n')
    def test_unknown_flag(self): self.reject(SRC+b'DOMAIN,foo.example,REJECT,unverified\n')
    def test_truncated(self): self.reject(b'[Rule]\nDOMAIN,a.example,REJECT\n')
    def test_too_large(self): self.reject(SRC+b'#'*m.MAX_BYTES)
    def test_duplicate(self): self.reject(SRC+next(l for l in SRC.splitlines(keepends=True) if l.startswith(b'DOMAIN,') and b'ap.dongdianqiu.com,' not in l))
    def test_mass_change(self): self.reject(SRC+b''.join(f'DOMAIN,ad{i}.example,REJECT\n'.encode() for i in range(16)))
    def test_cumulative_drift(self):
        base=m.approved_baseline(); old=base|{('DOMAIN',f'ad{i}.example') for i in range(100)}
        with self.assertRaises(m.GateError): m.gate(old,old|{('DOMAIN','ad101.example')},base)
    def test_network_failure(self):
        def fail(): raise TimeoutError('network')
        with self.assertRaises(TimeoutError): m.update(self.root,fail)
        self.assertEqual(m.current(self.root),self.orig)
    def test_publication_failure(self):
        real=m.atomic
        def fail(path,data):
            if path.name=='current.sgmodule': raise OSError('write failure')
            return real(path,data)
        with patch.object(m,'atomic',fail):
            with self.assertRaises(OSError): self.update(SRC+ADD)
        self.assertEqual(m.current(self.root),self.orig)
    def test_corrupt_snapshot(self):
        self.update(SRC+ADD); before=m.current(self.root)
        (self.root/'versions'/self.start/'module.sgmodule').write_bytes(b'invalid')
        with self.assertRaises(m.GateError): m.rollback(self.root,self.start)
        self.assertEqual(m.current(self.root),before)
    def test_real_historical_diff_quarantined(self):
        old=m.parse(OLD)[0]; new=m.parse(SRC)[0]
        self.assertEqual((len(old),len(new),len(new-old),len(old-new)),(1013,1024,13,2))
        with self.assertRaises(m.GateError): m.gate(old,new,m.approved_baseline())
    def test_specialty_local(self):
        p=Path(self.t.name)/'special.in'; q=Path(self.t.name)/'special.sgmodule'
        p.write_text('[Rule]\nDOMAIN,ads.example,REJECT\n')
        m.specialty(p,q); self.assertIn('DOMAIN,ads.example,REJECT',q.read_text())
        self.assertEqual(m.current(self.root),self.orig)
    def test_specialty_no_rewrite(self):
        p=Path(self.t.name)/'special.in'; q=Path(self.t.name)/'special.sgmodule'
        p.write_text('[Rule]\nDOMAIN,a.example,REJECT\n[MITM]\nhostname=x.com\n')
        with self.assertRaises(m.GateError): m.specialty(p,q)
        self.assertFalse(q.exists())
if __name__=='__main__': unittest.main(verbosity=2)
