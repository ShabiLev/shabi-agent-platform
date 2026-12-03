"""``shabi sbom`` (registered from cli.py): generate/validate the CycloneDX SBOM and the third-party license inventory."""
from __future__ import annotations

import json
from pathlib import Path


def cmd_sbom(args) -> int:
    from . import sbom
    root = sbom.platform_root()
    if args.validate:
        path = Path(args.validate)
        errs = sbom.validate_sbom(json.loads(path.read_text(encoding="utf-8")))
        [print("  -", e) for e in errs]
        print("PASS (structural CycloneDX 1.5 checks; JSON schema not vendored)" if not errs else "FAIL")
        return 0 if not errs else 1
    if args.stdout:
        print(json.dumps(sbom.build_sbom(root), indent=2, ensure_ascii=False))
        return 0
    if not args.out and not (root / "docs").is_dir():
        print("ERROR: no docs/ directory in an installed package; pass --out DIR (and optionally --licenses FILE)")
        return 2
    res = sbom.write_outputs(root, Path(args.out) if args.out else None, Path(args.licenses) if args.licenses else None)
    print(f"SBOM:     {res['sbom']} ({res['components']} components)")
    print(f"Licenses: {res['licenses']}")
    risks = [r for r in sbom.capability_records(root) if r["risk"] in ("COPYLEFT-STRONG", "NONCOMMERCIAL", "COPYLEFT-WEAK", "RESTRICTED")]
    for r in risks:
        print(f"  license-risk {r['risk']}: capability {r['id']} ({r['spdx']}, {r['restriction']}); governed candidate, review needed")
    print("Inventory only; no legal conclusion is made. Components with NOASSERTION licenses are unverified.")
    return 0


def register(subparsers) -> None:
    x = subparsers.add_parser("sbom", help="Generate the CycloneDX 1.5 SBOM + third-party license inventory (offline; inventory, not legal advice)")
    x.add_argument("--out", help="Directory for the SBOM JSON (default docs/release/v0.4.0/sbom in a checkout)")
    x.add_argument("--licenses", help="Path for THIRD_PARTY_LICENSES.md (default docs/THIRD_PARTY_LICENSES.md in a checkout)")
    x.add_argument("--stdout", action="store_true", help="Print the SBOM JSON instead of writing files")
    x.add_argument("--validate", metavar="FILE", help="Structurally validate an existing SBOM file")
    x.set_defaults(func=cmd_sbom)
