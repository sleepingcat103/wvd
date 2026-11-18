import http.client
import json
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from web_ui import BrowserServer


class FakeBridge:
    def __init__(self):
        self.pending = []

    def bootstrap(self):
        return {'ok': True, 'running': False}

    def poll(self):
        events, self.pending = self.pending, []
        return events

    def save(self, patch):
        return {'ok': True, 'values': patch}


class BrowserServerTests(unittest.TestCase):
    def setUp(self):
        self.bridge = FakeBridge()
        self.server = BrowserServer(self.bridge, port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, args=None, headers=None, raw=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        request_headers = {'Content-Type': 'application/json', 'X-WVD-Token': self.server.token}
        request_headers.update(headers or {})
        body = raw if raw is not None else json.dumps({'args': args or []})
        connection.request('POST', '/api/' + path, body, request_headers)
        response = connection.getresponse()
        data = json.loads(response.read())
        connection.close()
        return response.status, data

    def test_page_serves_browser_transport(self):
        connection = http.client.HTTPConnection('127.0.0.1', self.server.server_port)
        connection.request('GET', '/')
        response = connection.getresponse()
        html = response.read().decode()
        self.assertEqual(response.status, 200)
        self.assertIn('window.WVD_WEB_CONFIG', html)
        self.assertIn(self.server.token, html)
        self.assertEqual(response.getheader('Cache-Control'), 'no-store')
        connection.close()

    def test_localized_html_keeps_browser_transport(self):
        server = BrowserServer(self.bridge, port=0,
                               html='<head></head><body>English UI</body>')
        try:
            self.assertIn(b'English UI', server.html)
            self.assertIn(server.token.encode(), server.html)
            self.assertIn(b'window.WVD_WEB_CONFIG', server.html)
        finally:
            server.server_close()

    def test_existing_bridge_operations(self):
        self.assertTrue(self.request('bootstrap')[1]['result']['ok'])
        self.assertEqual(self.request('save', [{'EMU_PATH': '/sdk/emulator/emulator'}])[1]
                         ['result']['values']['EMU_PATH'], '/sdk/emulator/emulator')

    def test_independent_tab_event_cursors(self):
        self.bridge.pending.append({'type': 'run_finished'})
        first = self.request('poll', [0])[1]['result']
        second = self.request('poll', [0])[1]['result']
        self.assertEqual(first, second)
        self.assertEqual(len(first['events']), 1)
        self.assertEqual(self.request('poll', [first['cursor']])[1]['result']['events'], [])

    def test_event_history_is_bounded_without_browser(self):
        with self.server.api_lock:
            self.bridge.pending.extend({'type': 'log', 'i': i} for i in range(2500))
            self.server.service_actions()
            self.assertEqual(len(self.server.events), 2000)

    def test_rejects_missing_token_and_foreign_origin(self):
        self.assertEqual(self.request('save', [{}], {'X-WVD-Token': ''})[0], 403)
        self.assertEqual(self.request('save', [{}], {'Origin': 'https://example.com'})[0], 403)
        self.assertEqual(self.request('bootstrap', headers={'X-WVD-Token': 'é'})[0], 403)

    def test_rejects_dns_rebinding_host(self):
        self.assertEqual(self.request('bootstrap', headers={'Host': 'example.com'})[0], 403)

    def test_native_controls_and_internal_methods_are_not_exposed(self):
        for name in ('close_window', 'choose_emu_path', '__init__', 'shutdown'):
            self.assertEqual(self.request(name)[0], 404)

    def test_invalid_requests(self):
        self.assertEqual(self.request('save', raw='broken json')[0], 400)
        self.assertEqual(self.request('save', raw='[]')[0], 400)
        self.assertEqual(self.request('save', raw='{"args": {}}')[0], 400)
        self.assertEqual(self.request('poll', [-1])[0], 400)
        self.assertEqual(self.request('save', [{}], {'Content-Type': 'text/plain'})[0], 415)

    def test_port_conflict_is_reported(self):
        with self.assertRaises(OSError):
            BrowserServer(self.bridge, port=self.server.server_port)


if __name__ == '__main__':
    unittest.main()
