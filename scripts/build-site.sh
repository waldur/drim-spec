#!/bin/sh
# Assembles the published site in the directory given (default: _site): the
# schemas at their $id URLs (https://drim.waldur.com/schemas/…) and the
# specification.
set -eu
out="${1:-_site}"
rm -rf "$out"
mkdir -p "$out"
cp -r schemas "$out/schemas"
cp -r spec "$out/spec"
echo drim.waldur.com > "$out/CNAME"
# Served as is: no Jekyll processing of the files.
touch "$out/.nojekyll"
cat > "$out/index.html" <<'HTML'
<!doctype html><meta charset="utf-8"><title>DRIM</title>
<h1>DRIM: Disaster Recovery Infosystem Manifest</h1>
<p><a href="https://github.com/waldur/drim-spec">Specification and sources</a></p>
<ul><li><a href="schemas/v1beta1/manifest.schema.json">manifest.schema.json (v1beta1)</a></li>
<li><a href="schemas/v1beta1/capability-descriptor.schema.json">capability-descriptor.schema.json (v1beta1)</a></li></ul>
HTML
