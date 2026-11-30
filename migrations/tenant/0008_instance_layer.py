"""Per-institution object bindings, reproducible questions, run summaries and business settings."""

from backend import db

TEST = "tests/migrations/test_instance_layer.py:test_upgrade_preserves_ontology_and_adds_empty_instance_metadata"


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS ont_bindings (
        id VARCHAR(64) PRIMARY KEY,object_type_id VARCHAR(191) NOT NULL,source_kind VARCHAR(16) NOT NULL,
        source_id VARCHAR(191) NOT NULL,sheet_name VARCHAR(255) NOT NULL DEFAULT '',key_columns JSON NOT NULL,
        property_map JSON NOT NULL,filters JSON NULL,status VARCHAR(20) NOT NULL DEFAULT 'draft',
        version INT NOT NULL DEFAULT 1,validated JSON NULL,source_version INT NOT NULL,object_version INT NOT NULL,
        created_by VARCHAR(64) NOT NULL,updated_by VARCHAR(64) NOT NULL,submitted_by VARCHAR(64) NULL,
        reviewed_by VARCHAR(64) NULL,editors JSON NOT NULL,created_at VARCHAR(40) NOT NULL,
        updated_at VARCHAR(40) NOT NULL,
        KEY ix_bnd_ot (object_type_id,status),KEY ix_bnd_src(source_kind,source_id),
        UNIQUE KEY uq_bnd_source(object_type_id,source_kind,source_id,sheet_name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS org_settings (
        setting_key VARCHAR(64) PRIMARY KEY,value JSON NOT NULL,
        updated_by VARCHAR(64) NOT NULL,updated_at VARCHAR(40) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS competency_questions (
        id VARCHAR(64) PRIMARY KEY,module_id VARCHAR(64) NOT NULL,question VARCHAR(1000) NOT NULL,usage_id BIGINT NULL,
        origin VARCHAR(12) NOT NULL DEFAULT 'manual',kind VARCHAR(12) NOT NULL,
        check_spec JSON NOT NULL,expected JSON NOT NULL,
        blocking TINYINT NOT NULL DEFAULT 0,status VARCHAR(12) NOT NULL DEFAULT 'active',last_result VARCHAR(8) NULL,
        last_run_at VARCHAR(40) NULL,created_by VARCHAR(64) NOT NULL,
        created_at VARCHAR(40) NOT NULL,updated_at VARCHAR(40) NOT NULL,
        KEY ix_cq_module(module_id,status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS cq_runs (
        id BIGINT PRIMARY KEY AUTO_INCREMENT,cq_id VARCHAR(64) NOT NULL,
        mode VARCHAR(16) NOT NULL,result VARCHAR(8) NOT NULL,
        actual JSON NULL,detail TEXT NULL,release_id VARCHAR(64) NULL,
        run_by VARCHAR(64) NOT NULL,run_at VARCHAR(40) NOT NULL,
        KEY ix_cq_run(cq_id,id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
