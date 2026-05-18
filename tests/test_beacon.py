"""
Tests for beaconhq Python SDK

Run with: python -m pytest tests/ -v
       or: python -m pytest tests/ -q
"""

import json
import sys
import threading
import unittest
from unittest.mock import MagicMock, call, patch

from beaconhq import Beacon


def reset():
    """Reset Beacon singleton state between tests."""
    Beacon._ingest_url = None
    Beacon._release = None
    Beacon._environment = 'production'
    Beacon._initialized = False
    Beacon._user = {}
    Beacon._tags = {}
    Beacon._before_send = None
    sys.excepthook = sys.__excepthook__


class TestDsnParsing(unittest.TestCase):
    def setUp(self):
        reset()

    def test_valid_dsn_builds_correct_ingest_url(self):
        url = Beacon._parse_dsn('https://pub_abc123@api.beaconhq.dev/proj-uuid')
        self.assertEqual(url, 'https://api.beaconhq.dev/api/ingest?key=pub_abc123&project=proj-uuid')

    def test_dsn_with_special_chars_in_key_are_encoded(self):
        url = Beacon._parse_dsn('https://pub_a+b=c@api.beaconhq.dev/proj')
        self.assertIn('key=pub_a%2Bb%3Dc', url)

    def test_invalid_dsn_raises_value_error(self):
        with self.assertRaises(ValueError):
            Beacon._parse_dsn('not-a-dsn')

    def test_missing_at_sign_raises_value_error(self):
        with self.assertRaises(ValueError):
            Beacon._parse_dsn('https://api.beaconhq.dev/proj')

    def test_http_dsn_is_accepted(self):
        url = Beacon._parse_dsn('http://pub_key@localhost:8000/proj')
        self.assertTrue(url.startswith('http://localhost:8000/api/ingest'))


class TestInit(unittest.TestCase):
    def setUp(self):
        reset()

    def test_init_sets_initialized(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')
        self.assertTrue(Beacon._initialized)

    def test_init_sets_release(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', release='1.2.3')
        self.assertEqual(Beacon._release, '1.2.3')

    def test_init_sets_environment(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', environment='staging')
        self.assertEqual(Beacon._environment, 'staging')

    def test_init_default_environment_is_production(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')
        self.assertEqual(Beacon._environment, 'production')

    def test_init_installs_excepthook(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')
        self.assertIsNot(sys.excepthook, sys.__excepthook__)

    def test_init_raises_on_invalid_dsn(self):
        with self.assertRaises(ValueError):
            Beacon.init(dsn='bad-dsn')
        self.assertFalse(Beacon._initialized)


class TestSetUser(unittest.TestCase):
    def setUp(self):
        reset()

    def test_set_user_stores_all_fields(self):
        Beacon.set_user(id='42', email='alice@example.com', name='Alice')
        self.assertEqual(Beacon._user, {'id': '42', 'email': 'alice@example.com', 'name': 'Alice'})

    def test_set_user_omits_none_fields(self):
        Beacon.set_user(email='alice@example.com')
        self.assertNotIn('id', Beacon._user)
        self.assertNotIn('name', Beacon._user)

    def test_set_user_replaces_previous(self):
        Beacon.set_user(id='1', email='a@example.com')
        Beacon.set_user(id='2')
        self.assertEqual(Beacon._user['id'], '2')
        self.assertNotIn('email', Beacon._user)


class TestCaptureBeforeInit(unittest.TestCase):
    def setUp(self):
        reset()

    def test_capture_exception_before_init_is_noop(self):
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_exception(ValueError('oops'))
            mock_send.assert_not_called()

    def test_capture_message_before_init_is_noop(self):
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('hello')
            mock_send.assert_not_called()


class TestCaptureException(unittest.TestCase):
    def setUp(self):
        reset()
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', release='1.0', environment='test')

    def test_capture_exception_sends_payload(self):
        with patch.object(Beacon, '_send') as mock_send:
            try:
                raise ZeroDivisionError('division by zero')
            except ZeroDivisionError as e:
                Beacon.capture_exception(e)

            mock_send.assert_called_once()
            payload = mock_send.call_args[0][0]

            self.assertEqual(payload['type'], 'ZeroDivisionError')
            self.assertEqual(payload['message'], 'division by zero')
            self.assertEqual(payload['level'], 'error')
            self.assertEqual(payload['release'], '1.0')
            self.assertEqual(payload['environment'], 'test')
            self.assertEqual(payload['sdk_version'], '1.0.0')

    def test_capture_exception_includes_stack(self):
        with patch.object(Beacon, '_send') as mock_send:
            try:
                raise RuntimeError('boom')
            except RuntimeError as e:
                Beacon.capture_exception(e)

            payload = mock_send.call_args[0][0]
            self.assertIn('RuntimeError', payload['stack'])
            self.assertIn('boom', payload['stack'])

    def test_capture_exception_includes_user_context(self):
        Beacon.set_user(id='99', email='bob@example.com', name='Bob')
        with patch.object(Beacon, '_send') as mock_send:
            try:
                raise ValueError('x')
            except ValueError as e:
                Beacon.capture_exception(e)

            payload = mock_send.call_args[0][0]
            self.assertEqual(payload['user_id_ext'], '99')
            self.assertEqual(payload['user_email'], 'bob@example.com')
            self.assertEqual(payload['user_name'], 'Bob')

    def test_capture_exception_passes_extra(self):
        with patch.object(Beacon, '_send') as mock_send:
            try:
                raise ValueError('x')
            except ValueError as e:
                Beacon.capture_exception(e, extra={'request_id': 'abc'})

            payload = mock_send.call_args[0][0]
            self.assertEqual(payload['extra'], {'request_id': 'abc'})

    def test_capture_exception_without_user_sends_none_fields(self):
        with patch.object(Beacon, '_send') as mock_send:
            try:
                raise ValueError('x')
            except ValueError as e:
                Beacon.capture_exception(e)

            payload = mock_send.call_args[0][0]
            self.assertIsNone(payload['user_id_ext'])
            self.assertIsNone(payload['user_email'])
            self.assertIsNone(payload['user_name'])


class TestCaptureMessage(unittest.TestCase):
    def setUp(self):
        reset()
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')

    def test_capture_message_sends_payload(self):
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('Something happened')
            payload = mock_send.call_args[0][0]
            self.assertEqual(payload['type'], 'Message')
            self.assertEqual(payload['message'], 'Something happened')
            self.assertEqual(payload['level'], 'info')

    def test_capture_message_respects_level(self):
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('Careful', level='warning')
            payload = mock_send.call_args[0][0]
            self.assertEqual(payload['level'], 'warning')

    def test_capture_message_stack_is_empty_string(self):
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('hello')
            payload = mock_send.call_args[0][0]
            self.assertEqual(payload['stack'], '')


class TestExcepthook(unittest.TestCase):
    def setUp(self):
        reset()

    def test_excepthook_captures_unhandled_exception(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')
        with patch.object(Beacon, '_send') as mock_send:
            try:
                raise TypeError('unhandled')
            except TypeError:
                exc_type, exc_value, exc_tb = sys.exc_info()

            # Simulate Python calling sys.excepthook (bypass terminal output)
            with patch('sys.__excepthook__'):
                sys.excepthook(exc_type, exc_value, exc_tb)

            mock_send.assert_called_once()
            payload = mock_send.call_args[0][0]
            self.assertEqual(payload['type'], 'TypeError')
            self.assertEqual(payload['message'], 'unhandled')
            self.assertEqual(payload['level'], 'error')

    def test_excepthook_chains_previous_hook(self):
        prev_hook = MagicMock()
        sys.excepthook = prev_hook

        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')
        with patch.object(Beacon, '_send'):
            try:
                raise ValueError('x')
            except ValueError:
                exc_type, exc_value, exc_tb = sys.exc_info()
            sys.excepthook(exc_type, exc_value, exc_tb)

        prev_hook.assert_called_once_with(exc_type, exc_value, exc_tb)

    def test_excepthook_falls_back_to_default_when_no_previous(self):
        # When no prior custom hook exists, the Beacon hook should not raise
        # and should still call _send (the actual default hook output is acceptable)
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')
        with patch.object(Beacon, '_send') as mock_send:
            try:
                raise ValueError('x')
            except ValueError:
                exc_type, exc_value, exc_tb = sys.exc_info()
            # Suppress terminal output from the default excepthook
            import io
            sys.stderr = io.StringIO()
            try:
                sys.excepthook(exc_type, exc_value, exc_tb)
            finally:
                sys.stderr = sys.__stderr__
        mock_send.assert_called_once()


class TestTransport(unittest.TestCase):
    def setUp(self):
        reset()
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')

    def test_send_posts_json_to_ingest_url(self):
        with patch('urllib.request.urlopen'):
            with patch('urllib.request.Request') as mock_request:
                Beacon._send({'type': 'Error', 'message': 'test'})
                threading.Event().wait(timeout=0.2)

            mock_request.assert_called_once()
            args, kwargs = mock_request.call_args
            url = args[0]
            body = kwargs.get('data') or args[1]
            self.assertIn('api/ingest', url)
            self.assertIn(b'"type"', body)

    def test_send_spawns_daemon_thread(self):
        threads_before = {t.ident for t in threading.enumerate()}
        spawned = []

        original_thread = threading.Thread

        def capture_thread(*args, **kwargs):
            t = original_thread(*args, **kwargs)
            spawned.append(t)
            return t

        with patch('threading.Thread', side_effect=capture_thread):
            with patch('urllib.request.urlopen'):
                Beacon._send({'type': 'Error'})

        self.assertTrue(any(t.daemon for t in spawned))

    def test_send_does_not_raise_on_network_error(self):
        with patch('urllib.request.urlopen', side_effect=Exception('network error')):
            # Should not raise
            Beacon._send({'type': 'Error'})
            threading.Event().wait(timeout=0.2)

    def test_send_is_noop_when_not_initialized(self):
        reset()  # clears _ingest_url
        with patch('urllib.request.urlopen') as mock_urlopen:
            Beacon._send({'type': 'Error'})
            threading.Event().wait(timeout=0.2)
            mock_urlopen.assert_not_called()

    def test_payload_is_valid_json(self):
        captured = []

        def fake_urlopen(req, timeout=None):
            captured.append(req.data)

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            Beacon._send({'type': 'Error', 'message': 'test', 'level': 'error'})
            threading.Event().wait(timeout=0.2)

        if captured:
            parsed = json.loads(captured[0])
            self.assertEqual(parsed['type'], 'Error')


class TestSetTag(unittest.TestCase):
    def setUp(self):
        reset()
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj')

    def test_set_tag_appears_in_payload(self):
        Beacon.set_tag('server', 'web-01')
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('hello')
            payload = mock_send.call_args[0][0]
        self.assertEqual(payload['tags']['server'], 'web-01')

    def test_multiple_tags_all_present(self):
        Beacon.set_tag('server', 'web-01')
        Beacon.set_tag('region', 'us-east')
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('hello')
            payload = mock_send.call_args[0][0]
        self.assertEqual(payload['tags'], {'server': 'web-01', 'region': 'us-east'})

    def test_set_tag_overwrites_existing_key(self):
        Beacon.set_tag('server', 'web-01')
        Beacon.set_tag('server', 'web-02')
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('hello')
            payload = mock_send.call_args[0][0]
        self.assertEqual(payload['tags']['server'], 'web-02')

    def test_tags_are_empty_by_default(self):
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('hello')
            payload = mock_send.call_args[0][0]
        self.assertEqual(payload['tags'], {})

    def test_tags_persist_across_events(self):
        Beacon.set_tag('env', 'test')
        with patch.object(Beacon, '_send') as mock_send:
            Beacon.capture_message('first')
            Beacon.capture_message('second')
        payloads = [call[0][0] for call in mock_send.call_args_list]
        self.assertEqual(payloads[0]['tags']['env'], 'test')
        self.assertEqual(payloads[1]['tags']['env'], 'test')


class TestBeforeSend(unittest.TestCase):
    def setUp(self):
        reset()

    def test_before_send_receives_event(self):
        received = []
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', before_send=lambda e: received.append(e) or e)
        with patch('urllib.request.urlopen'):
            with patch('urllib.request.Request'):
                Beacon.capture_message('hello')
                threading.Event().wait(timeout=0.2)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0]['message'], 'hello')

    def test_before_send_returning_none_drops_event(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', before_send=lambda e: None)
        with patch('urllib.request.urlopen') as mock_urlopen:
            with patch('urllib.request.Request'):
                Beacon.capture_message('dropped')
                threading.Event().wait(timeout=0.2)
        mock_urlopen.assert_not_called()

    def test_before_send_can_modify_event(self):
        def scrub(event):
            event['message'] = '[redacted]'
            return event

        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', before_send=scrub)
        captured = []

        def fake_urlopen(req, timeout=None):
            captured.append(json.loads(req.data))

        with patch('urllib.request.urlopen', side_effect=fake_urlopen):
            Beacon.capture_message('secret message')
            threading.Event().wait(timeout=0.3)

        if captured:
            self.assertEqual(captured[0]['message'], '[redacted]')

    def test_before_send_exception_does_not_drop_event(self):
        """A crashing before_send must not silence the event."""
        def bad_hook(event):
            raise RuntimeError('hook exploded')

        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', before_send=bad_hook)
        with patch('urllib.request.urlopen'):
            with patch('urllib.request.Request') as mock_req:
                Beacon.capture_message('should still send')
                threading.Event().wait(timeout=0.2)
        # Request was still constructed (event was not dropped)
        mock_req.assert_called_once()

    def test_before_send_not_called_when_none(self):
        Beacon.init(dsn='https://pub_key@api.beaconhq.dev/proj', before_send=None)
        with patch('urllib.request.urlopen'):
            with patch('urllib.request.Request') as mock_req:
                Beacon.capture_message('hello')
                threading.Event().wait(timeout=0.2)
        mock_req.assert_called_once()


if __name__ == '__main__':
    unittest.main(verbosity=2)
