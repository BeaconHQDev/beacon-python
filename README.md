# Beacon Python SDK

Error tracking for Python applications — a lightweight, zero-dependency SDK for [Beacon](https://beaconhq.dev).

## Installation

```bash
pip install beaconhq
```

## Quick Start

```python
from beaconhq import Beacon

Beacon.init(dsn='https://pub_KEY@api.beaconhq.dev/PROJECT_ID')
```

Get your DSN from the **Installation** page in the Beacon dashboard.

## Usage

### Capture exceptions

```python
try:
    risky_operation()
except Exception as e:
    Beacon.capture_exception(e)
```

### Capture messages

```python
Beacon.capture_message('Something noteworthy happened')
Beacon.capture_message('Disk space low', level='warning')
Beacon.capture_message('Payment failed', level='error')
```

### Identify users

```python
Beacon.set_user(id='42', email='user@example.com', name='Alice')
```

Call `set_user` after login and the user context will attach to every subsequent event.

### Add tags

```python
Beacon.set_tag('server', 'web-01')
Beacon.set_tag('region', 'us-east')
```

Tags appear on every event captured after they are set.

### Filter or enrich events with `before_send`

```python
def scrub_pii(event):
    # Drop info-level events entirely
    if event['level'] == 'info':
        return None
    # Redact sensitive fields
    event['message'] = event['message'].replace(secret, '[REDACTED]')
    return event

Beacon.init(dsn='...', before_send=scrub_pii)
```

Return `None` to drop the event, or return the (optionally modified) event dict to send it.

### Release and environment

```python
Beacon.init(
    dsn='https://pub_KEY@api.beaconhq.dev/PROJECT_ID',
    release='2.4.1',
    environment='production',
)
```

## Framework Integration

### Django

Add to `settings.py`:

```python
import os
from beaconhq import Beacon

Beacon.init(
    dsn=os.environ['BEACON_DSN'],
    release=os.environ.get('APP_VERSION'),
    environment=os.environ.get('DJANGO_ENV', 'production'),
)
```

For request-level user context, add a middleware in `settings.py`:

```python
MIDDLEWARE = [
    # ...existing middleware...
    'myapp.middleware.BeaconUserMiddleware',
]
```

```python
# myapp/middleware.py
from beaconhq import Beacon

class BeaconUserMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated:
            Beacon.set_user(
                id=str(request.user.pk),
                email=request.user.email,
                name=request.user.get_full_name(),
            )
        return self.get_response(request)
```

### Flask

```python
import os
from flask import Flask, g
from beaconhq import Beacon

app = Flask(__name__)

Beacon.init(
    dsn=os.environ['BEACON_DSN'],
    release=os.environ.get('APP_VERSION'),
    environment=os.environ.get('FLASK_ENV', 'production'),
)

@app.before_request
def set_beacon_user():
    from flask_login import current_user
    if current_user.is_authenticated:
        Beacon.set_user(id=str(current_user.id), email=current_user.email)

@app.errorhandler(Exception)
def handle_exception(e):
    Beacon.capture_exception(e)
    raise e
```

## Unhandled Exceptions

`Beacon.init()` automatically installs a `sys.excepthook` to capture unhandled exceptions before the process terminates. No additional configuration required.

## License

MIT
