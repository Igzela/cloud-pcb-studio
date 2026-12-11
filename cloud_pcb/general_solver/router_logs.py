"""Persist actual router subprocess evidence, including partial timeout output."""

import re
from pathlib import Path

_FASTROUTE_PASS = re.compile(
    r'^\s*(\d+\.\d+) INFO +Auto-routing pass #([1-9]\d*) was completed in ',
    re.MULTILINE,
)
_FASTROUTE_DEADLINE = re.compile(
    r'^\s*(\d+\.\d+) WARN +--max-time \((\d+) s\) reached: finishing with the best result so far$',
    re.MULTILINE,
)


def fastroute_progress(log):
    """Summarize only recognizable work and internal deadlines in FastRoute logs."""
    passes = [(float(stamp), int(number)) for stamp, number in _FASTROUTE_PASS.findall(log)]
    deadlines = [(float(stamp), int(seconds)) for stamp, seconds in _FASTROUTE_DEADLINE.findall(log)]
    if not passes and not deadlines:
        return None

    result = dict(pass_reports=len(passes))
    if passes:
        stamp, number = max(passes)
        result.update(last_reported_pass=number, last_pass_report_time_s=stamp)
    if deadlines:
        stamp, seconds = min(deadlines)
        result.update(internal_time_limit=dict(seconds=seconds, reported_at_s=stamp),
                      pass_reports_before_limit=sum(when < stamp for when, _ in passes))
    return result


def _text(value):
    if value is None:
        return ''
    return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else str(value)


def save_router_log(path, command, returncode, stdout=None, stderr=None, *, timed_out=False, input_dsn=None):
    path = Path(path)
    text = _text(stdout) + '\n' + _text(stderr)
    if timed_out:
        text += '\n[runner: process timed out; partial output preserved]\n'
    path.write_text(text, encoding='utf-8')
    record = dict(command=[str(c) for c in command], returncode=None if timed_out else returncode,
                  timed_out=timed_out, log=path.name)
    if record['command'] and Path(record['command'][0]).name == 'fastroute':
        progress = fastroute_progress(text)
        if progress is not None:
            record['fastroute_progress'] = progress
    if input_dsn is not None:
        record['input_dsn'] = input_dsn
    return record
