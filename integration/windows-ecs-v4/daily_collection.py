"""Daily headless collector + immutable handoff + existing durable sender.

Scheduled under the same Windows user as DPAPI. Login expiry fails closed.
"""
import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import agent
from handoff import receive_completed_export
from api_queue import enqueue_api


def handoff_api(db, sender, state, started_ns):
    report = state / 'collection-status.json'
    artifact = state / 'api-datasets.json'
    status = json.loads(report.read_text(encoding='utf-8'))
    if (status.get('status') != 'exported' or status.get('test_only') is not True
            or Path(status['output_path']).resolve() != artifact.resolve()
            or min(report.stat().st_mtime_ns, artifact.stat().st_mtime_ns) < started_ns):
        raise ValueError('stale_or_failed_api_receipt')
    captured = datetime.fromisoformat(json.loads(artifact.read_bytes())['captured_at'].replace('Z', '+00:00'))
    if not started_ns / 1e9 <= captured.timestamp() <= time.time() + 300:
        raise ValueError('api_capture_outside_current_run')
    return enqueue_api(db, sender, artifact, feed='quark_all_v1')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--config', type=Path, required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--send-only', action='store_true')
    mode.add_argument('--collect-only', action='store_true')
    args = p.parse_args()
    cfg = json.loads(args.config.read_text(encoding='utf-8'))
    feed = cfg.get('feed', 'brand_workbook')
    if feed not in ('brand_workbook', 'quark_all_v1'):
        raise ValueError('unapproved collection feed')
    if cfg['brand'] != '演示品牌丙' or cfg['endpoint'] != 'https://192.0.2.17' or cfg['test_only'] is not True:
        raise ValueError('unapproved collection configuration')
    state, sender = Path(cfg['collection_state']), Path(cfg['sender_state'])
    state.mkdir(parents=True, exist_ok=True)
    status = {'checked_at': datetime.now(timezone.utc).isoformat(), 'test_only': True}
    try:
        if not args.send_only:
            import msvcrt
            lock = (state / 'daily.lock').open('a+b')
            lock.seek(0)
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                lock.close()
                return 0
            try:
                started_ns = time.time_ns()
                root = Path(cfg['collector_root'])
                script = 'unattended_api_collect.mjs' if feed == 'quark_all_v1' else 'unattended_collect.mjs'
                child = [str(root / 'runtime/node.exe'), str(Path(__file__).with_name(script)),
                         str(root), str(state), cfg['brand'], 'collect']
                with (state / 'last-collector.log').open('w', encoding='utf-8') as log:
                    proc = subprocess.Popen(child, stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)
                    try:
                        code = proc.wait(timeout=3 * 3600)
                    except subprocess.TimeoutExpired:
                        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
                        raise RuntimeError('collection_timeout') from None
                if code:
                    raise RuntimeError('collector_blocked_or_failed')
                report = state / 'runtime/verification' / cfg['brand'] / 'validation-report.json'
                with agent.queue(sender, cfg['endpoint'], cfg['collector_id']) as db:
                    if feed == 'quark_all_v1':
                        handoff_api(db, sender, state, started_ns)
                    else:
                        receive_completed_export(db, sender, report, started_ns, feed='brand_workbook', test_only=True)
            finally:
                lock.close()
        if args.collect_only:
            status.update(status='collected_waiting_for_sender')
            return 0
        args2 = [sys.executable, str(Path(__file__).with_name('agent.py')), 'run', '--state', str(sender),
                 '--api-url', cfg['endpoint'], '--collector', cfg['collector_id']]
        result = subprocess.run(args2, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=subprocess.CREATE_NO_WINDOW, timeout=300)
        status.update(status='sender_cycle_completed' if result.returncode == 0 else 'sender_requires_attention')
        return result.returncode
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        status.update(status='failed', error_type=type(exc).__name__)
        return 2
    finally:
        target = state / ('sender-status.json' if args.send_only else 'daily-status.json')
        pending = target.with_suffix('.partial')
        pending.write_text(json.dumps(status), encoding='utf-8')
        os.replace(pending, target)


if __name__ == '__main__':
    raise SystemExit(main())
