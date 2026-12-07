import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from acerola_orion import guillotine as guard


class GuardLauncherTests(unittest.TestCase):
    def test_vbs_quoting_paths_and_injection(self):
        self.assertEqual(guard._vbs_quote('a"b'), '"a""b"')
        body = guard._build_guard_launcher_vbs('D:/Python with spaces/pythonw.exe', 'D:/source code', 'D:/isolated home')
        self.assertIn('ws.CurrentDirectory = "D:/source code"', body)
        self.assertIn('""D:/Python with spaces/pythonw.exe"" -m acerola_orion guard daemon', body)
        self.assertIn('ws.Environment("PROCESS")("ACEROLA_ORION_HOME") = "D:/isolated home"', body)
        for bad in ('bad\rpath', 'bad\npath', 'bad\x00path', 'bad"path'):
            for values in ((bad, 'D:/source', None), ('D:/pythonw.exe', bad, None), ('D:/pythonw.exe', 'D:/source', bad)):
                with self.subTest(values=values), self.assertRaises(ValueError):
                    guard._build_guard_launcher_vbs(*values)

    def test_managed_refresh_install_and_uninstall_without_real_tasks(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {'ACEROLA_ORION_HOME': tmp}), \
                mock.patch.object(guard.sys, 'platform', 'win32'), \
                mock.patch.object(guard.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '', '')) as run, \
                mock.patch.object(guard, 'is_mutex_held', return_value=True), \
                mock.patch.object(guard, 'stop_guard_daemon', return_value={'ok': True}):
            with mock.patch.object(guard, '_resolve_pythonw_executable', return_value='D:/old/pythonw.exe'):
                first = guard.install_guard_autostart()
            resolved_tmp = Path(tmp).resolve()
            path = Path(first['launcher_vbs'])
            self.assertEqual(path.parent, resolved_tmp)
            self.assertIn('D:/old/pythonw.exe', path.read_text(encoding='utf-16'))
            with mock.patch.object(guard, '_resolve_pythonw_executable', return_value='D:/new/pythonw.exe'):
                guard.install_guard_autostart()
            self.assertIn('D:/new/pythonw.exe', path.read_text(encoding='utf-16'))
            self.assertIn(str(resolved_tmp), path.read_text(encoding='utf-16'))
            self.assertTrue(guard.uninstall_guard_autostart()['launcher_removed'])
            self.assertFalse(path.exists())
            path.write_text('external user script', encoding='utf-8')
            self.assertFalse(guard.uninstall_guard_autostart()['launcher_removed'])
            self.assertEqual(path.read_text(encoding='utf-8'), 'external user script')
            with self.assertRaises(ValueError):
                guard.write_guard_launcher()
            path.unlink()
            path.mkdir()
            self.assertFalse(guard.uninstall_guard_autostart()['launcher_removed'])
            with self.assertRaises(ValueError):
                guard.write_guard_launcher()
            self.assertGreaterEqual(run.call_count, 4)
