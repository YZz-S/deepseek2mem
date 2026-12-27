"""Guard CI supply-chain hardening: pinned actions, scoped token, hashed deps."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_ci_workflow_is_permission_scoped_and_sha_pinned():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert re.search(r"^permissions:\s*\n\s+contents:\s*read\s*$", ci, re.M)
    uses = re.findall(r"uses:\s*([^@\s]+)@([^\s#]+)", ci)
    assert uses
    for action, ref in uses:
        assert re.fullmatch(r"[0-9a-f]{40}", ref), f"{action} not pinned to a commit SHA: {ref}"
    assert "pip install --require-hashes -r requirements-dev.txt" in ci


def test_requirements_dev_are_hash_pinned():
    req = (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")
    blocks, current = [], ""
    for line in req.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        current += (" " if current else "") + line.strip()
        if not line.rstrip().endswith("\\"):
            blocks.append(current)
            current = ""
    assert blocks
    for block in blocks:
        assert re.search(r"==[^\s;]+", block), block
        assert "--hash=sha256:" in block, block
