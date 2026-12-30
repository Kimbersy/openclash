"""Real upstream check, isolated output; never writes the tracked publication."""
from pathlib import Path
import tempfile,json,shutil
import maintainer as m
tracked=Path("published")
original=m.current(tracked)
assert m.digest(original)==m.VERIFIED_HASH
sha,raw=m.fetch()
rules,stats=m.parse(raw)
with tempfile.TemporaryDirectory() as d:
    root=Path(d)
    m.seed(root)
    result=m.update(root,lambda:(sha,raw))
    generated=m.render(rules)
    assert generated==m.current(root)
    assert m.read_version(root,m.digest(generated))==generated
    assert m.current(tracked)==original
    print(json.dumps({"source_commit":sha,"source_blob":m.gitblob(raw),"source_sha256":m.digest(raw),"rule_count":len(rules),"generated_sha256":m.digest(generated),"published_sha256":m.digest(original),"license_sha256":m.digest(m.LICENSE),"delta":result,"validation":"PASS"},sort_keys=True))
    # Initial publication is allowed only for the exact already-tested rule set.
    if generated!=original: raise SystemExit("HOLD: live source changed; keep the reviewed baseline")
