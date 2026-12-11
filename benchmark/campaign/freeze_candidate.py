# SPDX-License-Identifier: CPAL-1.0
"""Create a local benchmark overlay; production packaging uses scripts/build_bundle.py."""
import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import shutil
import subprocess as sp
import sys
import tempfile

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from qcs.bundle import verify_bundle, write_manifest


def revision(repo):
    return sp.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", required=True, type=Path)
    parser.add_argument("--ql", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    bundle, ql, out = (path.resolve() for path in (args.bundle, args.ql, args.out))
    if out.exists():
        parser.error("output must not exist")
    with tempfile.TemporaryDirectory(prefix="qcs-candidate-", dir=out.parent) as tmp:
        tmp = Path(tmp)
        sp.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir",
                "--name", "qcs-core", "--distpath", tmp / "frozen", "--workpath", tmp / "work",
                "--specpath", tmp, "--paths", REPO, "--paths", ql, "--collect-all", "qcs",
                "--collect-submodules", "quantum_leap", "--copy-metadata", "cryptography",
                "--copy-metadata", "quantum-leap-transport", "--copy-metadata", "quantum-content-server",
                REPO / "scripts/bundle_entry.py"], cwd=REPO, check=True)
        stage = tmp / "bundle"
        stage.mkdir()
        for item in ("bin", "examples", "runtimes", "licenses"):
            shutil.copytree(bundle / item, stage / item, symlinks=True)
        for item in ("ATTRIBUTION.md", "LICENSE"):
            shutil.copy2(bundle / item, stage / item)
        inventory = stage / "licenses/dependencies.json"
        previous = json.loads(inventory.read_text())
        inventory.write_text(json.dumps({k: v for k, v in previous.items() if not k.startswith("lib/qcs/")},
                                        indent=2, sort_keys=True) + "\n")
        shutil.copytree(tmp / "frozen/qcs-core", stage / "lib/qcs", symlinks=True)
        sp.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-o", stage / "bin/qcs-worker",
                REPO / "scripts/native/process_worker.c"], check=True)
        (stage / "bin/qcs-worker").chmod(0o755)
        (stage / "runtimes/node/bin/node.real").chmod(0o755)
        (stage / "BUNDLE.txt").write_text(
            "Local benchmark overlay on Fedora. The retained dependency inventory covers the reused "
            "PHP and Node runtime files. Use the production bundle builder for release qualification.\n")
        old_manifest_bytes = (bundle / "manifest.json").read_bytes()
        old_manifest = json.loads(old_manifest_bytes)
        versions = old_manifest["versions"] | {
            "qcs": importlib.metadata.version("quantum-content-server"),
            "quantum_leap": importlib.metadata.version("quantum-leap-transport"),
            "python": platform.python_version(),
            "pyinstaller": importlib.metadata.version("pyinstaller"),
        }
        write_manifest(stage, {"version": versions["qcs"], "versions": versions,
                               "baseline_manifest_sha256": hashlib.sha256(old_manifest_bytes).hexdigest(),
                               "source": {"qcs": revision(REPO), "quantum_leap": revision(ql)}})
        verify_bundle(stage)
        sp.run([stage / "bin/qcs", "self-test"], check=True)
        stage.rename(out)


if __name__ == "__main__":
    main()
