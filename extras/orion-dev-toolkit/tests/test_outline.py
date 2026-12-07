import contextlib
import io
from pathlib import Path
import re
import tempfile
import unittest

import code_outline


class OutlineTests(unittest.TestCase):
    def test_python_symbols_query_and_read_only_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'sample.py'
            source = 'class Service:\n    def run(self, value: int) -> int:\n        return value + 1\n'
            path.write_text(source, encoding='utf-8')
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(code_outline.main([str(path), '--query', 'run']), 0)
            self.assertIn('run', output.getvalue())
            self.assertEqual(path.read_text(encoding='utf-8'), source)
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_directory_scan_selects_source_and_skips_media_and_hidden_directories(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'main.py').write_text('def main(): pass', encoding='utf-8')
            (root / 'photo.png').write_bytes(b'not-source')
            (root / '.hidden').mkdir()
            (root / '.hidden' / 'secret.py').write_text('hidden', encoding='utf-8')
            self.assertEqual(code_outline.iter_target_files([str(root)]), [root / 'main.py'])

    def test_skills_are_explicit_assets_and_template_is_valid_python(self):
        root = Path(__file__).resolve().parents[1]
        for skill in ('microkernel-arch', 'version-seal'):
            self.assertTrue((root / 'skills' / skill / 'SKILL.md').is_file())
        template = root / 'skills/microkernel-arch/references/python_microkernel_template.md'
        blocks = re.findall(r'```python\n(.*?)```', template.read_text(encoding='utf-8'), re.S)
        self.assertTrue(blocks)
        for block in blocks:
            compile(block, str(template), 'exec')
