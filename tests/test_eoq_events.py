"""Neutral EOQ extension contracts, independent of installed extensions."""
import argparse
import importlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from acerola_orion.core.kernel import HookBus, HookEvents, OrionKernel
from acerola_orion.plugins import eoq_hook
from acerola_orion.plugins.eoq_plugin import EoqPlugin


class EoqEventTests(unittest.TestCase):
    def test_cli_zero_result_and_parameter_ownership(self):
        bus = HookBus()
        plugin = EoqPlugin()
        plugin.register_hooks(bus)
        def extend(context):
            context['parser'].add_argument('action', choices=['extension'])
            context['handled'] = True
        def handle(context):
            self.assertEqual(context['cmd'], 'eoq')
            context.update(handled=True, result=0)
        bus.on('eoq_cli_extend', extend)
        bus.on('eoq_cli_handle', handle)
        parser = argparse.ArgumentParser()
        plugin.register_cli(parser.add_subparsers(dest='cmd'))
        args = parser.parse_args(['eoq', 'extension'])
        self.assertEqual(plugin.handle_cli('eoq', args), 0)

    def test_launchers_and_ui_share_mutable_context(self):
        bus = HookBus()
        plugin = EoqPlugin()
        plugin.register_hooks(bus)
        host = mock.Mock()
        def launch(context):
            self.assertEqual((context['py_exe'], context['pyw_exe'], context['pkg_root']), ('py', 'pyw', '.'))
            context['launchers']['extra.ps1'] = 'extension'
        def claim(context):
            context['handled'] = True
        bus.on('eoq_extra_launchers', launch)
        bus.on('eoq_ui_register', claim)
        bus.on('eoq_ui_sync', claim)
        self.assertEqual(plugin.extra_launchers('py', 'pyw', '.')['extra.ps1'], 'extension')
        plugin.register_ui(host)
        host.add_radar_action_widget.assert_not_called()
        with mock.patch('acerola_orion.plugins.eoq_plugin.is_eoq_window_unrestricted') as neutral:
            plugin._on_enrich_radar(SimpleNamespace(conv_id='window'))
            plugin._on_radar_state_changed(SimpleNamespace(conv_id='window'))
        neutral.assert_not_called()

    def test_hook_claims_empty_and_denial_survive_listener_error(self):
        kernel = OrionKernel()
        payload = {'hookEventName': 'PreToolUse'}
        config, state = {'extension_key': 3}, {'conversations': {}}
        for suffix, event, handler, expected in (
            ('pre_invocation', 'PreInvocation', 'handle_pre_invocation', {}),
            ('pre_tool_use', 'PreToolUse', 'handle_pre_tool_use', {'decision': 'deny'}),
            ('post_tool_use', 'PostToolUse', 'handle_post_tool_use', {}),
        ):
            def claim(context):
                self.assertIs(context['payload'], payload)
                self.assertIs(context['config'], config)
                self.assertIs(context['state'], state)
                self.assertEqual(context['now_ep'], 123.0)
                context.update(handled=True, result=expected)
                raise ValueError('extension failed after claiming')
            kernel.bus.on('eoq_hook_' + suffix, claim)
            with mock.patch.object(eoq_hook, '_is_eoq_plugin_disabled', return_value=False), \
                 mock.patch.object(eoq_hook, 'get_kernel', return_value=kernel), \
                 mock.patch.object(eoq_hook, 'load_config', return_value=config), \
                 mock.patch.object(eoq_hook, 'load_state', return_value=state), \
                 mock.patch.object(eoq_hook, handler) as neutral, \
                 mock.patch.object(eoq_hook, 'save_state') as save, \
                 self.assertLogs('acerola_orion.core.kernel', level='WARNING'):
                self.assertEqual(eoq_hook.dispatch(payload, event, 123.0), expected)
            neutral.assert_not_called()
            save.assert_not_called()

    def test_disabled_gate_precedes_loading_and_config_keeps_extension_keys(self):
        for env in ({'ACEROLA_ORION_DISABLE_PLUGINS': '1'},
                    {'ACEROLA_ORION_DISABLE_PLUGINS': '', 'ACEROLA_ORION_DISABLED_PLUGINS': 'eoq_guard'}):
            with mock.patch.dict(os.environ, env), mock.patch.object(eoq_hook, 'load_config') as load:
                self.assertEqual(eoq_hook.dispatch({'hookEventName': 'PreToolUse'}), {'decision': 'allow'})
            load.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            path.write_text(json.dumps({'extension_key': {'mode': 'custom'}}), encoding='utf-8')
            with mock.patch.dict(os.environ, {'EOQ_GUARD_CONFIG': str(path)}):
                config = eoq_hook.load_config()
            self.assertEqual(config['extension_key'], {'mode': 'custom'})
            self.assertFalse(any(key.startswith('unattended_') for key in config))

    def test_eight_event_constants(self):
        for name in ('CLI_EXTEND', 'CLI_HANDLE', 'EXTRA_LAUNCHERS', 'UI_REGISTER', 'UI_SYNC',
                     'HOOK_PRE_INVOCATION', 'HOOK_PRE_TOOL_USE', 'HOOK_POST_TOOL_USE'):
            self.assertIn(getattr(HookEvents, 'EOQ_' + name), HookEvents.ALL)

    def test_stale_state_cannot_undo_window_relock_or_erase_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state.json'
            path.write_text(json.dumps({'metadata': {'extension': True}, 'conversations': {
                'window': {'unrestricted': False, 'pending_cliff_prompts': [], 'updated_at': 123.0}}}), encoding='utf-8')
            stale = {'conversations': {'window': {'unrestricted': True, 'prompt_tokens': 180000, 'updated_at': 123.0}}}
            with mock.patch.dict(os.environ, {'EOQ_GUARD_STATE': str(path)}):
                eoq_hook.save_state(stale, 123.0)
            saved = json.loads(path.read_text(encoding='utf-8'))
            self.assertFalse(saved['conversations']['window']['unrestricted'])
            self.assertTrue(saved['metadata']['extension'])
            self.assertEqual(saved['conversations']['window']['prompt_tokens'], 180000)


class ExtraPathTests(unittest.TestCase):
    def test_external_package_paths_are_ordered_lazy_deduplicated_and_disabled(self):
        import acerola_orion.plugins as package
        original = list(package.__path__)
        self.addCleanup(setattr, package, '__path__', original)
        ep = SimpleNamespace(name='sample', module='sample_extension.plugin', value='sample_extension.plugin:create')
        extension = SimpleNamespace(ORION_PLUGIN_EXTRA_PATHS=['first', 'second', 'first'])
        with mock.patch.dict(os.environ, {'ACEROLA_ORION_DISABLE_PLUGINS': '', 'ACEROLA_ORION_DISABLED_PLUGINS': ''}), \
             mock.patch('importlib.metadata.entry_points', return_value=[ep]), \
             mock.patch('importlib.import_module', return_value=extension) as load:
            importlib.reload(package)
            self.assertEqual(list(package.__path__)[-2:], ['first', 'second'])
            load.assert_called_once_with('sample_extension')
        for env in ({'ACEROLA_ORION_DISABLE_PLUGINS': '1'},
                    {'ACEROLA_ORION_DISABLE_PLUGINS': '', 'ACEROLA_ORION_DISABLED_PLUGINS': 'sample'}):
            with mock.patch.dict(os.environ, env), \
                 mock.patch('importlib.metadata.entry_points', return_value=[ep]), \
                 mock.patch('importlib.import_module') as load:
                importlib.reload(package)
            load.assert_not_called()
