import contextlib
import io
import json
import unittest
from unittest import mock

import cmd_guard_hook as guard


class SafetyGuardTests(unittest.TestCase):
    def test_powershell_variables_and_commit_message_are_data(self):
        for command in (
            "pwsh -Command '$count = 3; Write-Output $count'",
            'git commit -m "document git reset --hard and DROP DATABASE"',
            "git commit -m 'cost $5; explain --force'",
            "git commit -m 'literal $(example)'",
            'git commit -m "first line\nsecond line"',
            'git push --force-with-lease',
        ):
            self.assertIsNone(guard.check_command(command), command)

    def test_destructive_and_nested_commands_request_review(self):
        for command in ('git reset --hard', 'git push -f origin main', 'git clean -fd',
                        "pwsh -Command 'git reset --hard'", 'Remove-Item -Recurse -Force $HOME',
                        'git commit -m ok; git reset --hard',
                        'git commit -m "$(git reset --hard)"', 'git commit -m ok\ngit reset --hard'):
            result = guard.evaluate_command({'toolCall': {'args': {'CommandLine': command}}})
            self.assertEqual(result['decision'], 'force_ask', command)

    def test_invalid_json_logs_error_and_fails_open(self):
        output, errors = io.StringIO(), io.StringIO()
        with mock.patch('sys.stdin', io.StringIO('{broken')), \
             contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            self.assertEqual(guard.main(), 0)
        self.assertEqual(json.loads(output.getvalue()), {'decision': 'allow'})
        self.assertIn('failed open', errors.getvalue())
