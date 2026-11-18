import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
# utils redirects process streams on import; keep the test runner's streams.
stdout, stderr = sys.stdout, sys.stderr
try:
    import main
    import gui
finally:
    sys.stdout, sys.stderr = stdout, stderr


class ModeTests(unittest.TestCase):
    def test_cli_modes(self):
        for argv, headless, web in [([], False, False), (['-headless'], True, False),
                                    (['--web', '--port', '9000'], False, True)]:
            with patch.object(sys, 'argv', ['wvd'] + argv):
                args = main.parse_args()
                self.assertEqual((args.headless, args.web), (headless, web))
        for argv in [['--web', '--headless'], ['--web', '--port', '0'],
                     ['--web', '--port', '65536']]:
            with patch.object(sys, 'argv', ['wvd'] + argv), self.assertRaises(SystemExit):
                main.parse_args()

    def test_browser_skips_native_ui_and_controls_task(self):
        cwd = os.getcwd()
        started = threading.Event()
        app = None

        def fake_farm(setting):
            started.set()
            main.GlobalStopEvent.wait(5)
            setting._FINISHINGCALLBACK()

        with tempfile.TemporaryDirectory() as folder:
            try:
                os.chdir(folder)
                with patch.object(gui, 'PreflightCheck', side_effect=AssertionError('Native preflight')), \
                     patch.object(gui.webview, 'create_window', side_effect=AssertionError('Native window')), \
                     patch.object(main, 'AutoUpdater'), \
                     patch.object(main.AppController, '_schedule_periodic_update_check'), \
                     patch.object(main, 'Factory', return_value=fake_farm):
                    app = main.AppController(False, None, web=True, port=0)
                    self.assertIsNone(app.main_window._window)
                    self.assertTrue(app.main_window.bootstrap()['ok'])
                    app.main_window.save({'EMU_PATH': '/sdk/emulator/emulator'})
                    self.assertEqual(main.LoadConfig()['EMU_PATH'], '/sdk/emulator/emulator')
                    app.main_window.start_quest()
                    self.assertTrue(started.wait(2))
                    app.main_window.stop_quest()
                    app.quest_threading.join(timeout=2)
                    self.assertFalse(app.quest_threading.is_alive())
                    self.assertFalse(app.main_window.bootstrap()['running'])
                    self.assertTrue(any(e['type'] == 'run_finished' for e in app.main_window.poll()))
            finally:
                if app:
                    app._stop.set()
                    main.GlobalStopEvent.set()
                    app._queue_thread.join(timeout=2)
                    app.web_server.server_close()
                    app.main_window.shutdown()
                os.chdir(cwd)


if __name__ == '__main__':
    unittest.main()
