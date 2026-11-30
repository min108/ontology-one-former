"""Persist the manual five-step scenario dossier alongside existing projects and ontology modules."""

from backend import db

TEST = "tests/migrations/test_construction_workspace.py:test_scenario_schema_preserves_core_rows"


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_scenarios (
        id VARCHAR(64) PRIMARY KEY,
        module_id VARCHAR(64) NOT NULL UNIQUE,
        project_id VARCHAR(191) NOT NULL UNIQUE,
        process_id VARCHAR(191) NULL,
        title VARCHAR(100) NOT NULL,
        proposition TEXT NOT NULL, proposition_raw TEXT NULL,
        goal TEXT NULL, scope_in TEXT NULL, scope_out TEXT NULL, start_event TEXT NULL, end_result TEXT NULL,
        domain_code VARCHAR(64) NOT NULL DEFAULT 'general',
        lifecycle VARCHAR(12) NOT NULL DEFAULT 'drafting',
        revising TINYINT NOT NULL DEFAULT 0,
        current_step TINYINT NOT NULL DEFAULT 1,
        step_states JSON NOT NULL,
        maintainer_user_id VARCHAR(64) NULL,
        checkup JSON NULL, value_estimate JSON NULL, answerability JSON NULL,
        origin VARCHAR(12) NOT NULL,
        state_version INT NOT NULL DEFAULT 1,
        created_by VARCHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_members (
        scenario_id VARCHAR(64) NOT NULL, user_id VARCHAR(64) NOT NULL,
        role VARCHAR(12) NOT NULL,
        familiar_steps JSON NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'active',
        invited_by VARCHAR(64) NULL, joined_at VARCHAR(40) NULL, ended_at VARCHAR(40) NULL,
        PRIMARY KEY (scenario_id, user_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_problems (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, scenario_id VARCHAR(64) NOT NULL, seq INT NOT NULL,
        title VARCHAR(200) NOT NULL, step_keys JSON NOT NULL, current_practice TEXT NULL, pain TEXT NULL,
        scale_note VARCHAR(255) NULL, priority TINYINT NULL, source_refs JSON NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'active', created_by VARCHAR(64) NOT NULL,
        created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, UNIQUE KEY (scenario_id, seq)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_usages (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, scenario_id VARCHAR(64) NOT NULL, seq INT NOT NULL,
        problem_ids JSON NOT NULL, question VARCHAR(500) NOT NULL,
        usage_type VARCHAR(8) NOT NULL,
        expected_output VARCHAR(500) NULL, human_decisions JSON NULL,
        acceptance JSON NOT NULL,
        users_note VARCHAR(255) NULL,
        time_saving JSON NULL,
        cq_id VARCHAR(64) NULL, answerability VARCHAR(8) NOT NULL DEFAULT 'no',
        status VARCHAR(12) NOT NULL DEFAULT 'active', created_by VARCHAR(64) NOT NULL,
        created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, UNIQUE KEY (scenario_id, seq)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_open_items (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, scenario_id VARCHAR(64) NOT NULL,
        type VARCHAR(8) NOT NULL,
        subject JSON NOT NULL, description VARCHAR(500) NOT NULL,
        ask_id VARCHAR(64) NULL, task_id VARCHAR(191) NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'open',
        resolution TEXT NULL, created_at VARCHAR(40) NOT NULL, resolved_at VARCHAR(40) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_statements (
        id VARCHAR(64) PRIMARY KEY,
        module_id VARCHAR(64) NOT NULL,
        scenario_id VARCHAR(64) NULL, speaker_id VARCHAR(64) NOT NULL,
        speaker_label VARCHAR(255) NOT NULL,
        context VARCHAR(500) NULL,
        text TEXT NOT NULL,
        origin VARCHAR(20) NOT NULL,
        evidence_ref JSON NULL,
        is_decision TINYINT NOT NULL DEFAULT 0,
        withdrawn_at VARCHAR(40) NULL, withdrawn_reason VARCHAR(500) NULL, created_at VARCHAR(40) NOT NULL,
        KEY ix_stm_scn (scenario_id, created_at), KEY ix_stm_module (module_id, created_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_followups (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, scenario_id VARCHAR(64) NOT NULL,
        type VARCHAR(12) NOT NULL,
        description VARCHAR(500) NOT NULL, owner_user_id VARCHAR(64) NULL, due_date VARCHAR(10) NULL,
        blocking TINYINT NOT NULL DEFAULT 0,
        link JSON NULL,
        status VARCHAR(12) NOT NULL DEFAULT 'open', created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_acceptances (
        id BIGINT PRIMARY KEY AUTO_INCREMENT, scenario_id VARCHAR(64) NOT NULL, release_id VARCHAR(64) NULL,
        cq_results JSON NULL, trials JSON NULL, consistency JSON NULL, limitations JSON NULL,
        summary TEXT NULL, definition_snapshot JSON NULL,
        status VARCHAR(12) NOT NULL,
        created_by VARCHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL, decided_at VARCHAR(40) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS scn_refs (
        scenario_id VARCHAR(64) NOT NULL, entity_id VARCHAR(191) NOT NULL,
        source VARCHAR(12) NOT NULL,
        created_by VARCHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL,
        PRIMARY KEY (scenario_id, entity_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
