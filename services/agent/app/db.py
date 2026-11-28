from uuid import uuid4

import psycopg2

from app.config import POSTGRES_DB, POSTGRES_HOST, POSTGRES_PASSWORD, POSTGRES_USER
from app.models import Job


def _get_conn():
    return psycopg2.connect(
        host=POSTGRES_HOST,
        dbname=POSTGRES_DB,
        user=POSTGRES_USER,
        password=POSTGRES_PASSWORD,
    )


class Db:
    def __init__(self, get_conn=_get_conn):
        self._get_conn = get_conn
        self._conn = self._get_conn()

    def _connection(self):
        if self._conn.closed:
            self._conn = self._get_conn()
        return self._conn

    def fetch_job(self, job_id: str) -> Job:
        conn = self._connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                SELECT prompt, issue_number, repo, model, branch, type, parent_job_id, task_index
                FROM jobs
                WHERE id = %s
                """,
                (job_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return Job(
                job_id=job_id,
                prompt=row[0],
                issue_number=row[1],
                repo=row[2],
                model=row[3],
                branch=row[4],
                type=row[5],
                parent_job_id=row[6],
                task_index=row[7],
            )
        except Exception as e:
            print("Error fetching job! " + str(e))
            conn.rollback()
        finally:
            cur.close()

    def create_task(
        self,
        parent_job_id: str,
        prompt: str,
        repo: str,
        model: str = None,
        branch: str = None,
        task_index: int = 0,
    ) -> str:
        task_id = str(uuid4())
        conn = self._connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                INSERT INTO jobs (
                    id, prompt, repo, model, branch, type, status, parent_job_id, task_index
                )
                VALUES (%s, %s, %s, %s, %s, 'task', 'queued', %s, %s)
                """,
                (task_id, prompt, repo, model, branch, parent_job_id, task_index),
            )
            conn.commit()
            return task_id
        except Exception as e:
            print("Error creating task! " + str(e))
            conn.rollback()
            raise
        finally:
            cur.close()

    def mark_running(self, job: Job):
        conn = self._connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                UPDATE jobs
                SET status = 'running',
                    started_at = NOW(),
                    artifact_path = %s
                WHERE id = %s
                """,
                (str(job.artifact_path), job.job_id),
            )
            conn.commit()
        except Exception as e:
            print("Error marking job as running! " + str(e))
            conn.rollback()
        finally:
            cur.close()

    def record_pr_number(self, job_id: str, pr_number: int):
        conn = self._connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                UPDATE jobs
                SET pr_number = %s
                WHERE id = %s
                """,
                (pr_number, job_id),
            )
            conn.commit()
        except Exception as e:
            print("Error recording pr number! " + str(e))
            conn.rollback()
        finally:
            cur.close()

    def complete_job(self, job_id: str, status: str, error_desc: str, pr_number=None):
        conn = self._connection()
        cur = conn.cursor()
        try:
            cur.execute(
                """
                UPDATE jobs
                SET status = %s,
                    error = %s,
                    pr_number = COALESCE(%s, pr_number),
                    completed_at = NOW()
                WHERE id = %s
                """,
                (status, error_desc, pr_number, job_id),
            )
            conn.commit()
        except Exception as e:
            print("Error completing job! " + str(e))
            conn.rollback()
        finally:
            cur.close()
