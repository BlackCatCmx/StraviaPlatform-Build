#!/usr/bin/env bash
set -euo pipefail

cd upstream
bun --bun run bun ci
bun run build:web

cargo install --locked --version 0.1.13 patch-crate
cargo patch-crate --force
cargo run --locked --release -p stravia-vendor-base --bin stravia-build-vendors
cargo run --locked --release -p stravia-vendor-base --bin stravia-build-vendors -- --only=antigravity

# The host embeds the selected manifest; reuse the separately built base component.
python3 - <<'PY'
import json
import shutil
from pathlib import Path

base = Path("target/vendor-plugins")
bundled = Path("target/vendor-plugins-all")
records = json.loads((base / "manifest.json").read_text())
for record in records:
    shutil.copy2(base / record["file"], bundled / record["file"])
records += json.loads((bundled / "manifest.json").read_text())
if sorted(record["vendor_id"] for record in records) != ["antigravity", "base"]:
    raise SystemExit("Expected exactly the base and Antigravity components")
(bundled / "manifest.json").write_text(json.dumps(records, indent=2) + "\n")
PY

cargo build --locked --release -p stravia-server --features bundled-vendors --target x86_64-unknown-linux-gnu
install -Dm755 target/x86_64-unknown-linux-gnu/release/stravia-server ../dist/stravia-server
install -m644 LICENSE LICENSE-PLUGINS ../dist/
../dist/stravia-server --version
