"""Build a single-file agentparity.pyz (used by the Team beta PR check).

Usage: python -I -X utf8 build-pyz.py [output.pyz]
Default output: ../agentparity-team-beta/agentparity.pyz
"""
import pathlib
import shutil
import sys
import tempfile
import zipapp

root = pathlib.Path(__file__).resolve().parent
out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else root.parent / "agentparity-team-beta" / "agentparity.pyz"
tmp = pathlib.Path(tempfile.mkdtemp())
shutil.copytree(root / "src/agentparity", tmp / "agentparity", ignore=shutil.ignore_patterns("__pycache__"))
(tmp / "__main__.py").write_text("import sys\nfrom agentparity.cli import main\nsys.exit(main())\n", encoding="utf-8")
zipapp.create_archive(tmp, out)
print(f"built {out}")
