import json
import math
import os
import tempfile
from pathlib import Path
from datetime import datetime, timezone

UTC = timezone.utc


def stamp(value):
    t = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not t.tzinfo:
        raise ValueError('timezone')
    return t.astimezone(UTC)


def finite(value):
    n = float(value)
    if not math.isfinite(n):
        raise ValueError('non finite')
    return n


def read(path):
    return json.loads(Path(path).read_text(), parse_constant=finite, parse_float=finite)


C = read(Path(__file__).with_name('config.json'))


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + '\n'


def publish(files):
    # Stage every file before replacing any. Actions publishes the set in one commit.
    staged = {}
    try:
        for name, body in files.items():
            dest = Path(name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile('w', dir=dest.parent, delete=False) as f:
                staged[dest] = Path(f.name)
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
        for dest, tmp in staged.items():
            tmp.replace(dest)
    finally:
        for tmp in staged.values():
            tmp.unlink(missing_ok=True)
