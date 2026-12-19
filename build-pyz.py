"""Rebuild team-beta/agentparity.pyz from src/ (run: python -I -X utf8 build-pyz.py)."""
import pathlib, shutil, tempfile, zipapp
root = pathlib.Path(__file__).parent
tmp = pathlib.Path(tempfile.mkdtemp())
shutil.copytree(root / "src/agentparity", tmp / "agentparity", ignore=shutil.ignore_patterns("__pycache__"))
(tmp / "__main__.py").write_text("import sys\nfrom agentparity.cli import main\nsys.exit(main())\n", encoding="utf-8")
zipapp.create_archive(tmp, root / "team-beta/agentparity.pyz")
print("built team-beta/agentparity.pyz")
