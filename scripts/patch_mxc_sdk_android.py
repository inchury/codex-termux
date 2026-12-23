#!/usr/bin/env python3
"""Guard desktop-only MXC policy logging when cross-compiling for Android.

Only audited revisions are patched. Android still fails closed in
ensure_host_supported(); never enable an unsupported sandbox backend.
Use Cargo.lock to select the actual dependency, not an old cached checkout.
"""
from pathlib import Path
import os
import sys
import tomllib

repo = Path(__file__).resolve().parents[1]
with (repo / "codex-rs" / "Cargo.lock").open("rb") as file:
    lock = tomllib.load(file)
sources = {
    p.get("source", "")
    for p in lock["package"]
    if p["name"] == "mxc-sdk"
    and p.get("source", "").startswith("git+https://github.com/microsoft/mxc?")
}
if not sources:
    print("No Microsoft MXC git dependency in Cargo.lock; skipping Android patch")
    sys.exit(0)

home = Path(os.environ.get("CARGO_HOME", str(Path.home() / ".cargo")))
expected_counts = {"b211201": 2, "c662018": 3, "d666552": 3}
cfg = '#[cfg(any(target_os = "windows", target_os = "linux", target_os = "macos"))]'
call = "    crate::mxc_engine::run::log_policy_hash(request, logger);"
replacement = "    " + cfg + "\n" + call

for dependency in sorted(sources):
    revision = dependency.rsplit("#", 1)[-1]
    if len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
        sys.exit(f"MXC dependency is not locked to a git commit: {dependency}")
    short = revision[:7]
    matches = sorted((home / "git" / "checkouts").glob(
        f"mxc-*/{short}*/src/mxc-sdk/src/core/mxc_engine/dispatch.rs"
    ))
    if not matches:
        sys.exit(f"Locked mxc-sdk checkout {short} missing after cargo fetch")
    for path in matches:
        source = path.read_text()
        module = path.with_name("mod.rs").read_text()
        desktop_only = cfg + "\nmod run;" in module
        count = source.count(call)
        guarded = source.count(replacement)
        expected = expected_counts.get(short)

        if expected is None:
            # Do not silently skip the same known failure on a new revision.
            # A changed implementation must be reviewed before modifying it.
            if desktop_only and count > guarded:
                sys.exit(f"mxc-sdk {short}: desktop-only run logging still unguarded; review Android compatibility patch")
            print(f"mxc-sdk {short}: known unguarded logging pattern absent; no patch applied")
            continue

        if not desktop_only or count != expected:
            sys.exit(f"mxc-sdk {short}: expected desktop-only run module and {expected} logging calls, found {count}")
        # Verify that the host rejection remains in place before every call.
        host_guard = "    ensure_host_supported()?;"
        functions = source.split("\npub fn ")
        affected = [f for f in functions if call in f]
        if len(affected) != expected or any(
            host_guard not in f.split(call, 1)[0] for f in affected
        ):
            sys.exit(f"mxc-sdk {short}: host rejection guard changed; refusing patch")
        if guarded == expected:
            print(f"Already patched {path}")
            continue
        if guarded:
            sys.exit(f"mxc-sdk {short}: partially patched source; refusing duplicate guards")
        path.write_text(source.replace(call, replacement))
        print(f"Guarded {count} desktop-only mxc-sdk calls in {path}")
