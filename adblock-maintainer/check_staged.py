import re,sys
allowed=re.compile(r'adblock-maintainer/published/(?:current\.sgmodule|HOLD|versions/[0-9a-f]{64}/(?:module\.sgmodule|manifest\.json))\Z')
paths=sys.stdin.read().splitlines()
if not paths or not all(allowed.fullmatch(x) for x in paths):
    raise SystemExit("HOLD: unexpected staged output")
