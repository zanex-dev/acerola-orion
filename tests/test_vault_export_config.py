from contextlib import closing, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock
import zipfile

from acerola_orion import __main__ as cli, vault


class ConfigExportTests(unittest.TestCase):
    def test_directory_filters_before_read_and_sqlite_wal_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home'
            home.mkdir()
            (home / 'config.json').write_text(json.dumps({'vault_auto_backup': True,
                'TOKEN': 'never export', 'nested': {'clientSecret': 'hidden', 'enabled': True},
                'env': {'value': 'hidden'}, 'command': 'hidden',
                'entries': [{'AUTH': 'hidden', 'enabled': True}]}), encoding='utf-8')
            for name in ('secret.json', 'cookie.json', 'photo.png', 'unknown.db'):
                (home / name).write_bytes(b'not readable config')
            (home / 'ui_prefs.json').write_text('{}', encoding='utf-8')
            original_link_check = vault._is_reparse_or_link
            original_read = Path.read_text

            def guarded_read(path, *args, **kwargs):
                self.assertNotIn(path.name, ('secret.json', 'cookie.json', 'photo.png', 'unknown.db', 'ui_prefs.json'))
                return original_read(path, *args, **kwargs)

            with closing(sqlite3.connect(home / 'ledger.db')) as writer:
                writer.execute('PRAGMA journal_mode=WAL')
                writer.execute('PRAGMA wal_autocheckpoint=0')
                writer.execute('CREATE TABLE stats (value INTEGER)')
                writer.execute('INSERT INTO stats VALUES (42)')
                writer.commit()
                self.assertTrue((home / 'ledger.db-wal').exists())
                with mock.patch.object(vault, '_is_reparse_or_link', side_effect=lambda p:
                        p == home / 'ui_prefs.json' or original_link_check(p)), \
                        mock.patch.object(Path, 'read_text', guarded_read):
                    result = vault.export_config(root / 'export', home=home)
            dest = Path(result['output'])
            cfg = json.loads((dest / 'config.json').read_text(encoding='utf-8'))
            self.assertEqual(cfg, {'vault_auto_backup': True, 'nested': {'enabled': True}, 'entries': [{'enabled': True}]})
            with closing(sqlite3.connect(dest / 'ledger.db')) as db:
                self.assertEqual(db.execute('SELECT value FROM stats').fetchall(), [(42,)])
                self.assertEqual(db.execute('PRAGMA quick_check').fetchone(), ('ok',))
            manifest = json.loads((dest / 'export_manifest.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['entry_count'], 2)
            self.assertGreaterEqual(manifest['skipped']['sensitive'], 2)
            self.assertEqual(manifest['skipped']['media'], 1)
            self.assertEqual(manifest['skipped']['links'], 1)
            self.assertNotIn(str(home), json.dumps(manifest))
            self.assertEqual(set(manifest['paths']), {'config.json', 'ledger.db'})
            with self.assertRaises(FileExistsError):
                vault.export_config(dest, home=home)

    def test_zip_cli_explicit_home_overrides_environment_and_default_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home, other = root / 'selected', root / 'other'
            home.mkdir(); other.mkdir()
            (home / 'config.json').write_text('{"enabled":true}', encoding='utf-8')
            (other / 'ui_prefs.json').write_text('{}', encoding='utf-8')
            output = root / 'config.zip'
            with mock.patch.dict(os.environ, {'ACEROLA_ORION_HOME': str(other)}), \
                    mock.patch.object(cli, 'get_kernel', side_effect=AssertionError('export must not discover plugins')), \
                    mock.patch.object(cli, 'OrionVault', side_effect=AssertionError('must not initialize index')), \
                    redirect_stdout(io.StringIO()) as stdout:
                code = cli.main(['vault', 'export-config', '--home', str(home), '--output', str(output), '--json'])
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(stdout.getvalue())['ok'])
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(set(archive.namelist()), {'config.json', 'export_manifest.json'})
            a = vault.export_config(home=home)['output']
            b = vault.export_config(home=home)['output']
            self.assertNotEqual(a, b)
            self.assertTrue(Path(a).is_relative_to(home))
            self.assertFalse((home / 'chat_vault/vault_index.db').exists())

    def test_reparse_source_or_destination_parent_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'home'
            home.mkdir()
            with mock.patch.object(vault, '_is_reparse_or_link', side_effect=lambda p: p == home):
                with self.assertRaises(ValueError):
                    vault.export_config(root / 'export', home=home)
            linked_parent = root / 'linked'
            linked_parent.mkdir()
            with mock.patch.object(vault, '_is_reparse_or_link', side_effect=lambda p: p == linked_parent):
                with self.assertRaises(ValueError):
                    vault.export_config(linked_parent / 'export', home=home)
