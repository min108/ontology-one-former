"""Enterprise identity mapping and short-lived, browser-bound sign-in challenges."""

from backend import db

TEST = "tests/migrations/test_workforce.py:test_workforce_upgrade_is_additive"


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS sec_user_identities (
        user_id VARCHAR(64) PRIMARY KEY,employee_no VARCHAR(64) NOT NULL UNIQUE,
        issuer_hash CHAR(64) NULL,idp_subject VARCHAR(255) COLLATE utf8mb4_bin NULL,
        dept_snapshot VARCHAR(255) NOT NULL DEFAULT '',position_snapshot VARCHAR(255) NOT NULL DEFAULT '',
        employment VARCHAR(12) NOT NULL DEFAULT 'active',handoff_pending TINYINT NOT NULL DEFAULT 0,
        updated_at VARCHAR(40) NOT NULL,UNIQUE KEY uq_workforce_subject(issuer_hash,idp_subject)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sec_oidc_challenges (
        state_hash CHAR(64) PRIMARY KEY,browser_hash CHAR(64) NOT NULL,config_hash CHAR(64) NOT NULL,
        expires_at BIGINT NOT NULL,KEY ix_oidc_expiry(expires_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
