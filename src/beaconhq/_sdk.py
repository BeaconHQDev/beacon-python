"""
Beacon SDK — error tracking for Python
https://beaconhq.dev

Usage:
    from beaconhq import Beacon

    Beacon.init(dsn='https://pub_KEY@api.beaconhq.dev/PROJECT_ID')

    # Capture a caught exception
    try:
        risky()
    except Exception as e:
        Beacon.capture_exception(e)

    # Capture a message
    Beacon.capture_message('Something happened', level='warning')

    # Identify the current user
    Beacon.set_user(id='42', email='user@example.com', name='Alice')

    # Attach tags to every event
    Beacon.set_tag('server', 'web-01')
    Beacon.set_tag('region', 'us-east')

    # Filter or enrich events before they're sent
    Beacon.init(dsn='...', before_send=lambda event: None if event['level'] == 'info' else event)

DSN format: https://pub_KEY@host/projectId
"""

import sys
import traceback
import threading
import urllib.request
import json
import re
from urllib.parse import quote


class Beacon:
    _ingest_url = None
    _release = None
    _environment = 'production'
    _sdk_version = '1.0.0'
    _initialized = False
    _user = {}
    _tags = {}
    _before_send = None
    _lock = threading.Lock()

    # ── DSN parsing ────────────────────────────────────────────────────────────

    @classmethod
    def _parse_dsn(cls, dsn):
        m = re.match(r'^(https?)://([^@]+)@([^/]+)/(.+)$', dsn)
        if not m:
            raise ValueError(f'[Beacon] Invalid DSN: {dsn}')
        scheme, key, host, project_id = m.group(1), m.group(2), m.group(3), m.group(4)
        return (
            f'{scheme}://{host}/api/ingest'
            f'?key={quote(key, safe="")}'
            f'&project={quote(project_id, safe="")}'
        )

    # ── Public API ─────────────────────────────────────────────────────────────

    @classmethod
    def init(cls, dsn, release=None, environment='production', before_send=None):
        """Initialize the SDK. Call once at startup before any captures.

        Args:
            dsn:         Your project DSN from the Installation page.
            release:     App version string — ties errors to a release.
            environment: Deployment environment (e.g. 'production', 'staging').
            before_send: Optional callable(event) -> event | None. Return None
                         to drop the event, return the (optionally modified)
                         event dict to send it.
        """
        cls._ingest_url = cls._parse_dsn(dsn)
        cls._release = release
        cls._environment = environment
        cls._before_send = before_send
        cls._initialized = True
        cls._install_excepthook()

    @classmethod
    def set_user(cls, id=None, email=None, name=None):
        """Set the current user context. Attaches to every subsequent event."""
        with cls._lock:
            cls._user = {k: v for k, v in {'id': id, 'email': email, 'name': name}.items() if v is not None}

    @classmethod
    def set_tag(cls, key, value):
        """Set a global tag that attaches to every subsequent event."""
        with cls._lock:
            cls._tags[key] = value

    @classmethod
    def capture_exception(cls, exc, extra=None):
        """Capture a caught exception with its traceback."""
        if not cls._initialized:
            return
        stack = ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        cls._send(cls._build_payload(type(exc).__name__, str(exc), 'error', stack, extra))

    @classmethod
    def capture_message(cls, message, level='info', extra=None):
        """Capture a plain message at the given level."""
        if not cls._initialized:
            return
        cls._send(cls._build_payload('Message', message, level, '', extra))

    # ── Unhandled exception hook ───────────────────────────────────────────────

    @classmethod
    def _install_excepthook(cls):
        prev = sys.excepthook

        def _hook(exc_type, exc_value, exc_tb):
            stack = ''.join(traceback.format_exception(exc_type, exc_value, exc_tb))
            cls._send(cls._build_payload(exc_type.__name__, str(exc_value), 'error', stack))
            # Chain the previous hook so terminal output / other reporters are preserved
            if prev and prev is not sys.__excepthook__:
                prev(exc_type, exc_value, exc_tb)
            else:
                sys.__excepthook__(exc_type, exc_value, exc_tb)

        sys.excepthook = _hook

    # ── Payload builder ────────────────────────────────────────────────────────

    @classmethod
    def _build_payload(cls, type_, message, level, stack, extra=None):
        with cls._lock:
            user = dict(cls._user)
            tags = dict(cls._tags)
        return {
            'type': type_,
            'message': message,
            'level': level,
            'stack': stack,
            'release': cls._release,
            'environment': cls._environment,
            'sdk_version': cls._sdk_version,
            'user_id_ext': user.get('id'),
            'user_email': user.get('email'),
            'user_name': user.get('name'),
            'tags': tags,
            'extra': extra or {},
        }

    # ── Fire-and-forget HTTP transport ────────────────────────────────────────

    @classmethod
    def _send(cls, payload):
        """Run before_send, then POST payload to ingest in a daemon thread."""
        url = cls._ingest_url
        if not url:
            return

        # before_send hook — return None to drop, return event to send
        if cls._before_send is not None:
            try:
                payload = cls._before_send(payload)
            except Exception:
                pass  # bad before_send should never silence the event
        if payload is None:
            return

        def _post():
            try:
                data = json.dumps(payload).encode('utf-8')
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                urllib.request.urlopen(req, timeout=5)
            except Exception:
                pass  # Never let Beacon crash the host app

        threading.Thread(target=_post, daemon=True).start()
