"""Checks on the source files: the Windows and MacOS copies match, and every Python file compiles."""
import os
import py_compile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# The table in CLAUDE.md: Windows name -> MacOS name
PAIRS = {
    "auto_rideon.py": "auto_rideon.py",
    "auto_rideon_app.pyw": "auto_rideon_app.py",
    "auto_rideon_gui.pyw": "auto_rideon_gui.py",
    "sniff_kickr.py": "sniff_kickr.py",
}


def python_files(folder):
    """Python files directly in a folder (not in .venv, which a live install has)."""
    return sorted(p for p in (ROOT / folder).iterdir() if p.suffix in (".py", ".pyw"))


def lines(path):
    return path.read_bytes().replace(b"\r\n", b"\n").split(b"\n")


class ParityTest(unittest.TestCase):
    def test_pairs_match_apart_from_line_endings(self):
        for win_name, mac_name in PAIRS.items():
            with self.subTest(windows=win_name, macos=mac_name):
                win, mac = lines(ROOT / "Windows" / win_name), lines(ROOT / "MacOS" / mac_name)
                for number, (a, b) in enumerate(zip(win, mac), 1):
                    if a != b:
                        self.fail(f"Windows/{win_name} and MacOS/{mac_name} differ at line {number}:\n"
                                  f"  Windows: {a!r}\n  MacOS:   {b!r}")
                self.assertEqual(len(win), len(mac),
                                 f"Windows/{win_name} and MacOS/{mac_name} have different lengths")

    def test_every_python_file_has_a_pair(self):
        self.assertEqual({p.name for p in python_files("Windows")}, set(PAIRS.keys()))
        self.assertEqual({p.name for p in python_files("MacOS")}, set(PAIRS.values()))


class CompileTest(unittest.TestCase):
    def test_every_python_file_compiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            for folder in ("Windows", "MacOS", "tests"):
                for path in python_files(folder):
                    with self.subTest(file=f"{folder}/{path.name}"):
                        py_compile.compile(str(path), cfile=os.path.join(tmp, "out.pyc"), doraise=True)


if __name__ == "__main__":
    unittest.main()
