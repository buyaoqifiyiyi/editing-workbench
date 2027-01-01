"""Durable local checkpoints for paid media jobs."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path
import sqlite3


def _now():
    return datetime.now(timezone.utc).isoformat()


def _currency(cost):
    return str(cost.get('currency') or '').strip().upper()


def _check_project_budget(db, job, *, exclude_job_id=None):
    limits = job['project_budget']
    cost = job['cost']
    currency = _currency(cost)
    if cost['amount'] is None or currency in ('', 'UNKNOWN'):
        raise ValueError('Project budget requires a numeric quote in a known currency.')
    if currency not in limits:
        raise ValueError('The quote currency has no matching project budget.')

    total = Decimal(str(cost['amount']))
    # Unknown submissions and provider failures still reserve their estimated
    # cost because there is no verified billing or refund receipt.
    if exclude_job_id:
        rows = db.execute(
            "SELECT json_extract(record, '$.cost') FROM jobs WHERE project_id = ? AND id != ?",
            (job['project_id'], exclude_job_id),
        )
    else:
        rows = db.execute("SELECT json_extract(record, '$.cost') FROM jobs WHERE project_id = ?", (job['project_id'],))
    for (raw_cost,) in rows:
        previous = json.loads(raw_cost)
        previous_currency = _currency(previous)
        if previous_currency in ('', 'UNKNOWN') or (previous_currency == currency and previous['amount'] is None):
            raise ValueError('A previous generation has an unknown quote and prevents verifying the project budget.')
        if previous_currency == currency:
            total += Decimal(str(previous['amount']))
    if total > Decimal(str(limits[currency])):
        raise ValueError('Estimated cumulative generation cost exceeds the project budget.')


class GenerationLedger:
    def __init__(self, engine_dir):
        self.path = Path(engine_dir) / 'generation-jobs.sqlite3'

    @contextmanager
    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # The checkpoint can contain signed download URLs for synchronous jobs.
        try:
            self.path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
        with closing(sqlite3.connect(self.path, timeout=15)) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    dedup_key TEXT NOT NULL UNIQUE,
                    project_id TEXT,
                    record TEXT NOT NULL
                )
            """)
            db.execute('CREATE INDEX IF NOT EXISTS jobs_project ON jobs(project_id)')
            yield db

    @contextmanager
    def _open_readonly(self):
        """Open an existing ledger read-only without touching mtime or running DDL."""
        uri = self.path.resolve().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=15)) as db:
            db.execute('PRAGMA query_only=ON')
            yield db

    @staticmethod
    def _has_jobs_table(db):
        row = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='jobs'").fetchone()
        return row is not None

    def reserve(self, dedup_key, job):
        """Atomically claim the only right to send this job's POST."""
        with self._open() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT record FROM jobs WHERE dedup_key = ?', (dedup_key,)).fetchone()
            if row:
                return json.loads(row[0]), False
            if job['project_budget'] is not None:
                _check_project_budget(db, job)
            job = dict(job, created_at=_now(), updated_at=_now(), status='submitting')
            db.execute(
                'INSERT INTO jobs VALUES (?, ?, ?, ?)',
                (job['id'], dedup_key, job['project_id'], json.dumps(job)),
            )
            return job, True

    def release_unsubmitted(self, job_id):
        # Called only by the claimant before any provider submission was attempted.
        with self._open() as db:
            db.execute("DELETE FROM jobs WHERE id=? AND json_extract(record,'$.status')='submitting'", (job_id,))

    def update_reserved_cost(self, job_id, cost):
        """Atomically replace a submitting job's reserved cost and re-check project budget."""
        with self._open() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT record FROM jobs WHERE id = ?', (job_id,)).fetchone()
            if not row:
                raise ValueError('Unknown local generation job ID.')
            job = json.loads(row[0])
            if job.get('status') != 'submitting':
                raise ValueError('Cannot update reserved cost after submission.')
            updated = dict(job, cost=cost, updated_at=_now())
            if updated.get('project_budget') is not None:
                _check_project_budget(db, updated, exclude_job_id=job_id)
            db.execute('UPDATE jobs SET record = ? WHERE id = ?', (json.dumps(updated), job_id))
            return updated

    def get(self, job_id):
        if self.path.is_file():
            with self._open_readonly() as db:
                if self._has_jobs_table(db):
                    row = db.execute('SELECT record FROM jobs WHERE id = ?', (job_id,)).fetchone()
                    if row:
                        return json.loads(row[0])
        raise ValueError('Unknown local generation job ID.')

    def update(self, job_id, **changes):
        with self._open() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT record FROM jobs WHERE id = ?', (job_id,)).fetchone()
            job = json.loads(row[0])
            # Concurrent resumptions must not roll a completed job back.
            if job['status'] != 'completed' or changes.get('status') == 'completed':
                job.update(changes, updated_at=_now())
                db.execute('UPDATE jobs SET record = ? WHERE id = ?', (json.dumps(job), job_id))
            return job

    def jobs(self, project_id=None):
        if not self.path.is_file():
            return []
        with self._open_readonly() as db:
            if not self._has_jobs_table(db):
                return []
            if project_id is None:
                rows = db.execute('SELECT record FROM jobs ORDER BY rowid DESC')
            else:
                rows = db.execute('SELECT record FROM jobs WHERE project_id = ? ORDER BY rowid DESC', (project_id,))
            fields = (
                'id', 'project_id', 'node_id', 'provider_id', 'offering_key', 'kind',
                'protocol', 'status', 'task_id', 'cost', 'budget', 'project_budget', 'created_at',
                'updated_at', 'error', 'primary_path',
            )
            return [dict({key: job.get(key) for key in fields},
                         model_id=(job.get('route') or {}).get('invocation_id'))
                    for job in (json.loads(row[0]) for row in rows)]
