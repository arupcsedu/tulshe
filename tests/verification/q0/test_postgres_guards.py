"""D1 database guards exercised in rolled-back synthetic transactions."""

from uuid import uuid4

import psycopg
import pytest


def journal_fixture(conn):
    suffix = uuid4().hex
    workspace, journal = f"qa_guard_workspace_{suffix}", f"qa_guard_journal_{suffix}"
    conn.execute("INSERT INTO workspaces(id,name,plan) VALUES(%s,'QA rollback-only fixture','team')", (workspace,))
    conn.execute("INSERT INTO journals(id,workspace_id,operation_id,kind) VALUES(%s,%s,%s,'guard-test')", (journal, workspace, f"qa_guard_operation_{suffix}"))
    return journal


def test_unbalanced_journal_is_rejected_at_deferred_boundary(verification_dsn):
    with psycopg.connect(verification_dsn) as conn:
        with conn.transaction(force_rollback=True):
            with pytest.raises(psycopg.errors.RaiseException):
                with conn.transaction():
                    journal = journal_fixture(conn)
                    conn.execute("INSERT INTO postings(journal_id,account,credits) VALUES(%s,'issuance',100)", (journal,))
                    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_journal_without_postings_is_rejected(verification_dsn):
    with psycopg.connect(verification_dsn) as conn:
        with conn.transaction(force_rollback=True):
            with pytest.raises(psycopg.errors.RaiseException):
                with conn.transaction():
                    journal_fixture(conn)
                    conn.execute("SET CONSTRAINTS ALL IMMEDIATE")


@pytest.mark.parametrize("target", ["postings", "journals"])
def test_posted_financial_history_cannot_be_rewritten(verification_dsn, target):
    with psycopg.connect(verification_dsn) as conn:
        with conn.transaction(force_rollback=True):
            journal = journal_fixture(conn)
            conn.execute("INSERT INTO postings(journal_id,account,credits) VALUES(%s,'available',100),(%s,'issuance',-100)", (journal, journal))
            conn.execute("SET CONSTRAINTS ALL IMMEDIATE")
            with pytest.raises(psycopg.errors.RaiseException):
                with conn.transaction():
                    if target == "postings":
                        conn.execute("UPDATE postings SET credits=credits+1 WHERE journal_id=%s", (journal,))
                    else:
                        conn.execute("UPDATE journals SET kind='rewritten' WHERE id=%s", (journal,))
