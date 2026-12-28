from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path


class InlineScriptParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.scripts: list[str] = []
        self._inside_script = False
        self._current: list[str] = []
        self._external = False

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "script":
            self._inside_script = True
            self._current = []
            self._external = any(name.lower() == "src" for name, _ in attrs)

    def handle_data(self, data):
        if self._inside_script and not self._external:
            self._current.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "script" and self._inside_script:
            if not self._external:
                self.scripts.append("".join(self._current))
            self._inside_script = False
            self._current = []
            self._external = False


class HomeScriptSyntaxTests(unittest.TestCase):
    def test_inline_home_scripts_pass_node_syntax_check(self):
        node = shutil.which("node")
        if node is None:
            self.skipTest("Node.js is unavailable; inline script syntax check is optional locally")

        home = Path(__file__).resolve().parents[1] / "src" / "crow_os" / "home.html"
        parser = InlineScriptParser()
        parser.feed(home.read_text(encoding="utf-8"))
        scripts = [script for script in parser.scripts if script.strip()]
        self.assertTrue(scripts, "home.html should contain an inline application script")

        for index, script in enumerate(scripts, start=1):
            with self.subTest(script=index):
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".js", encoding="utf-8", delete=False
                ) as temp:
                    temp.write(script)
                    temp_path = Path(temp.name)
                try:
                    result = subprocess.run(
                        [node, "--check", str(temp_path)],
                        capture_output=True,
                        text=True,
                        timeout=15,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
                finally:
                    temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
