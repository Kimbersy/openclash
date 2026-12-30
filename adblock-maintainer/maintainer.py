#!/usr/bin/env python3
"""Conservative Shadowrocket domain-rule publisher. Python 3.12 stdlib only."""
import argparse, hashlib, ipaddress, json, os, re, sys, tempfile
from pathlib import Path
from urllib.request import Request, build_opener, HTTPRedirectHandler

HERE = Path(__file__).resolve().parent
UPSTREAM = "TG-Twilight/AWAvenue-Ads-Rule"
PATH = "Filters/AWAvenue-Ads-Rule-Shadowrocket.module"
PIN = "0fa882e1479d6482d3311d8913de878e018585f0"
BLOB = "0d9cd2205e0e70632516e1f51abd487a048f4fcb"
OLD_PIN = "0e8b7f9f48530eebd0f7e5883a76475deb468310"
OLD_BLOB = "55e2ac5d14191be940aa95e036ec426772672f0e"
VERIFIED_HASH = "cb013ce30e1bd01ce87a57c9c7abcd1aa7a9bb0b40233b77ea8dd115c663064c"
LICENSE = (HERE/"LICENSE-GPL-3.0.txt").read_bytes()
PROTECTED = frozenset(json.loads((HERE/"protected.json").read_text()))
EXCLUDED = frozenset({"ap.dongdianqiu.com"}) # reviewed upstream shared endpoint
SENSITIVE_ROOTS = ("apple.com","icloud.com","github.com","githubusercontent.com","openai.com",
 "chatgpt.com","google.com","googleapis.com","googlevideo.com","ytimg.com","twimg.com",
 "x.com","iloader.app","paypal.com","alipay.com","weixin.qq.com","microsoft.com","live.com",
 "jpush.cn","jiguang.cn","getui.com","getui.net")
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}\Z")
SHA40 = re.compile(r"[0-9a-f]{40}\Z")
SHA64 = re.compile(r"[0-9a-f]{64}\Z")
MAX_BYTES=350_000

class GateError(ValueError): pass

def digest(b): return hashlib.sha256(b).hexdigest()
def gitblob(b): return hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest()
def match(rule,h):
    t,d=rule
    return h==d or (t=="DOMAIN-SUFFIX" and h.endswith("."+d))
def under(d,root): return d==root or d.endswith("."+root)

def parse(data, *, output=False, specialty=False):
    """Only one [Rule], strict fields; upstream IP and keyword are discarded, never published."""
    if len(data)>MAX_BYTES: raise GateError("input too large")
    try: s=data.decode("utf-8")
    except UnicodeError as e: raise GateError("not UTF-8") from e
    if any(ord(c)<32 and c not in "\n\r\t" for c in s): raise GateError("control byte")
    seen=0; rules=set(); excluded=0; discard=0
    for line in s.splitlines():
        l=line.strip()
        if not l or l.startswith("#"): continue
        if l=="[Rule]": seen+=1; continue
        if seen!=1 or l.startswith("["): raise GateError("unknown section or missing Rule")
        parts=l.split(",")
        if len(parts)<3: raise GateError("incomplete rule")
        t,d,p,*flags=parts
        if p!="REJECT" or len(flags)!=len(set(flags)): raise GateError("invalid action or flags")
        if t in ("IP-CIDR","DOMAIN-KEYWORD") and not output and not specialty:
            if t=="IP-CIDR":
                try: ipaddress.IPv4Network(d, strict=True)
                except ValueError as e: raise GateError("invalid IPv4 rule") from e
                allowed={"no-resolve","pre-matching"}
            else:
                if not re.fullmatch(r"[a-z0-9.-]+",d): raise GateError("invalid keyword")
                allowed={"extended-matching","pre-matching"}
            if set(flags)-allowed: raise GateError("unknown discarded-rule flags")
            discard+=1; continue
        if t not in ("DOMAIN","DOMAIN-SUFFIX") or not DOMAIN.fullmatch(d): raise GateError("unknown rule or invalid domain")
        if t=="DOMAIN-SUFFIX" and d in {"co.uk","com.cn","net.cn","org.cn","com.tw","co.jp","com.au","com.hk"}: raise GateError("public suffix")
        if (output or specialty) and flags or set(flags)-{"extended-matching","pre-matching"}: raise GateError("unknown matching flags")
        r=(t,d)
        if any(match(r,h) for h in PROTECTED) or (t=="DOMAIN-SUFFIX" and any(match(r,h) for h in SENSITIVE_ROOTS)):
            raise GateError("protected service collision: "+d)
        if any(under(d,root) for root in ("local","lan","internal","localhost")): raise GateError("local domain not allowed")
        if not specialty and any(match(r,h) for h in EXCLUDED):
            if output: raise GateError("shared endpoint present in output")
            excluded+=1; continue
        if r in rules: raise GateError("duplicate rule")
        rules.add(r)
    if seen!=1 or not rules: raise GateError("empty or multiple Rule sections")
    return frozenset(rules), {"excluded":excluded,"discarded":discard}

def approved_baseline():
    data=(HERE/"fixtures/baseline.sgmodule").read_bytes()
    if digest(data)!=VERIFIED_HASH: raise GateError("verified baseline hash mismatch")
    return parse(data,output=True)[0]

def gate(old,new,baseline):
    if not 900<=len(new)<=1200: raise GateError("rule count outside bounds")
    add=new-old; rem=old-new
    if len(add)>15 or len(rem)>15 or len(new-baseline)>100 or len(baseline-new)>100:
        raise GateError("incremental/cumulative change needs review")
    for t,d in add:
        if t=="DOMAIN-SUFFIX" or any(under(d,r) for r in SENSITIVE_ROOTS) or re.search(r"(^|[.-])(auth|login|pay|payment|account|api|ap|apimg|update|push|sync)([.-]|$)",d):
            raise GateError("new sensitive or suffix rule needs review: "+d)
    return {"added":len(add),"removed":len(rem)}

def render(rules):
    # No upstream metadata or device-specific values are forwarded into the output.
    head=("#!name=AWAvenue conservative domain rules\n"
          "#!desc=Domain-only ad and tracking filters; no scripts or interception.\n"
          "# Derived from TG-Twilight/AWAvenue-Ads-Rule (GPL-3.0).\n"
          "# https://github.com/TG-Twilight/AWAvenue-Ads-Rule\n"
          "# Modified: selected domain rules, matching flags omitted. License follows.\n")
    out=(head+"\n".join("# "+l for l in LICENSE.decode().splitlines())+"\n[Rule]\n"+
         "\n".join(",".join((*r,"REJECT")) for r in sorted(rules))+"\n").encode()
    if parse(out,output=True)[0]!=rules: raise GateError("render mismatch")
    return out

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): raise GateError("redirect refused")

def get(url,limit=MAX_BYTES):
    # Calls only hardcoded GitHub HTTPS hosts. No user URLs or proxies. Optional ephemeral CI token goes to exact public API ref only.
    from urllib.request import ProxyHandler
    if not url.startswith(("https://api.github.com/","https://raw.githubusercontent.com/")): raise GateError("not an approved host")
    headers={"User-Agent":"conservative-rule-maintainer/1","Accept-Encoding":"identity"}
    token=os.environ.get("AD_RULES_API_TOKEN")
    if token and url==f"https://api.github.com/repos/{UPSTREAM}/git/ref/heads/main":
        headers["Authorization"]="Bearer "+token
    req=Request(url,headers=headers)
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=15) as resp:
        if resp.status!=200 or resp.geturl()!=url: raise GateError("unexpected HTTP response")
        length=resp.headers.get("Content-Length")
        b=resp.read(limit+1)
        if len(b)>limit or (length is not None and int(length)!=len(b)): raise GateError("body size mismatch")
        return b

def fetch(fetcher=get):
    ref=json.loads(fetcher(f"https://api.github.com/repos/{UPSTREAM}/git/ref/heads/main"))
    sha=ref["object"]["sha"]
    if ref.get("ref")!="refs/heads/main" or ref["object"].get("type")!="commit" or not SHA40.fullmatch(sha): raise GateError("invalid upstream ref")
    raw=f"https://raw.githubusercontent.com/{UPSTREAM}/{sha}/"
    data=fetcher(raw+PATH)
    if fetcher(raw+"LICENSE")!=LICENSE: raise GateError("license changed; review")
    return sha,data

def atomic(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".pending-",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)

def store_version(root,data,ref,source):
    if not SHA40.fullmatch(ref): raise GateError("invalid source commit")
    h=digest(data); p=root/"versions"/h
    p.mkdir(parents=True,exist_ok=True)
    meta={"module_sha256":h,"upstream_commit":ref,"upstream_blob":gitblob(source),"upstream_sha256":digest(source)}
    mp=p/"module.sgmodule"; jp=p/"manifest.json"
    if jp.exists():
        # Existing version is immutable and must still verify. Equal module from a later source is no-op.
        if read_version(root,h)!=data: raise GateError("snapshot mismatch")
    else:
        atomic(mp,data); atomic(jp,(json.dumps(meta,sort_keys=True,indent=2)+"\n").encode())
    return h

def read_version(root,h):
    if not SHA64.fullmatch(h): raise GateError("invalid version id")
    p=root/"versions"/h
    data=(p/"module.sgmodule").read_bytes()
    m=json.loads((p/"manifest.json").read_text())
    if digest(data)!=h or m["module_sha256"]!=h or not SHA40.fullmatch(m["upstream_commit"]) or not SHA64.fullmatch(m["upstream_sha256"]) or not SHA40.fullmatch(m["upstream_blob"]): raise GateError("snapshot corrupted")
    parse(data,output=True)
    return data

def current(root):
    data=(root/"current.sgmodule").read_bytes()
    if read_version(root,digest(data))!=data: raise GateError("current version not verified")
    return data

def seed(root):
    source=(HERE/"fixtures/upstream-20261230.module").read_bytes()
    if gitblob(source)!=BLOB: raise GateError("baseline source mismatch")
    rules,_=parse(source)
    if rules!=approved_baseline(): raise GateError("installed baseline rules differ")
    data=render(rules) # generic public metadata, same rules; original baseline remains an offline fixture
    if (root/"current.sgmodule").exists():
        old=current(root)
        if old!=data: raise GateError("refusing to overwrite current")
        return digest(old)
    h=store_version(root,data,PIN,source); atomic(root/"current.sgmodule",data)
    return h

def update(root, supplier=fetch):
    if (root/"HOLD").exists(): return {"status":"paused"}
    old=current(root); oldrules=parse(old,output=True)[0]
    ref,source=supplier()
    if not SHA40.fullmatch(ref): raise GateError("invalid immutable ref")
    new,stats=parse(source)
    diff=gate(oldrules,new,approved_baseline())
    if new==oldrules: return {"status":"unchanged",**diff}
    data=render(new); h=store_version(root,data,ref,source)
    atomic(root/"current.sgmodule",data)
    return {"status":"updated","module_sha256":h,**diff,**stats}

def rollback(root,h):
    current(root)
    data=read_version(root,h)
    atomic(root/"HOLD",b"Rolled back; explicit review required before resuming.\n")
    atomic(root/"current.sgmodule",data)
    return h

def specialty(src,dest):
    # Local-only output; exact rules only, no wholesale conversion of scripts/rewrite.
    rules,_=parse(src.read_bytes(),specialty=True)
    if not all(t=="DOMAIN" for t,d in rules) or len(rules)>30: raise GateError("specialty requires exact reviewed domains (<=30)")
    atomic(dest,("#!name=Reviewed specialty domain module\n[Rule]\n"+"\n".join(",".join((*r,"REJECT")) for r in sorted(rules))+"\n").encode())

def main():
    p=argparse.ArgumentParser()
    p.add_argument("command",choices=["seed","update","rollback","status","specialty"])
    p.add_argument("--root",type=Path,default=Path("published"))
    p.add_argument("--version")
    p.add_argument("--input",type=Path); p.add_argument("--output",type=Path)
    args=p.parse_args()
    try:
        if args.command=="seed": print(seed(args.root))
        elif args.command=="update": print(json.dumps(update(args.root)))
        elif args.command=="rollback":
            if not args.version: raise GateError("version required")
            print(rollback(args.root,args.version))
        elif args.command=="status": print(json.dumps({"module_sha256":digest(current(args.root)),"paused":(args.root/"HOLD").exists()}))
        elif args.command=="specialty":
            if not args.input or not args.output: raise GateError("input and output required")
            specialty(args.input,args.output)
    except (ValueError,OSError,KeyError,TypeError) as e:
        print("HOLD:",str(e),file=sys.stderr); return 1
    return 0
if __name__=="__main__": sys.exit(main())
