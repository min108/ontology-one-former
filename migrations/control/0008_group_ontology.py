"""Versioned group metadata, per-institution sharing and review receipts."""

from backend import db

TEST = "tests/migrations/test_group_ontology.py:test_group_schema_preserves_source_and_existing_grants"

DOMAINS = (
    ("procurement", "招标采购"),
    ("discipline", "纪检监察"),
    ("finance", "财务资金"),
    ("hr", "干部人事"),
    ("investment", "投资并购"),
    ("tech_security", "科技安全"),
    ("audit", "审计整改"),
    ("governance", "公司治理"),
    ("related_party", "关联交易"),
    ("integrity", "廉洁从业"),
    ("conduct", "作风建设"),
    ("asset", "资产管理"),
    ("construction", "工程建设"),
    ("contract", "合同管理"),
    ("payment", "资金支付"),
    ("authority", "权限管理"),
    ("data_governance", "数据治理"),
    ("risk_compliance", "风险合规"),
    ("inspection", "巡视巡察"),
    ("tax", "税务管理"),
    ("safety", "安全生产"),
    ("overseas", "境外经营"),
    ("logistics", "后勤保障"),
    ("general", "综合"),
)


def up(conn: db.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_domains (
        code VARCHAR(64) PRIMARY KEY,
        name VARCHAR(100) NOT NULL,
        sort_order INT NOT NULL,
        status VARCHAR(16) NOT NULL DEFAULT 'active'
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_group_releases (
        status VARCHAR(16) NOT NULL DEFAULT 'published',
        id VARCHAR(64) PRIMARY KEY,
        module_key VARCHAR(100) NOT NULL,
        version VARCHAR(20) NOT NULL,
        manifest_hash CHAR(64) NOT NULL,
        published_by VARCHAR(64) NOT NULL,
        published_at VARCHAR(40) NOT NULL,
        UNIQUE KEY (module_key, version)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_group_elements (
        release_id VARCHAR(64) NOT NULL,
        element_key VARCHAR(191) NOT NULL,
        entity_id VARCHAR(191) NOT NULL,
        kind VARCHAR(64) NOT NULL,
        title VARCHAR(500) NOT NULL,
        card_text MEDIUMTEXT NOT NULL,
        snapshot JSON NOT NULL,
        is_current TINYINT NOT NULL,
        PRIMARY KEY (release_id, element_key),
        KEY ix_fge_current (is_current, kind)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_org_ontologies (
        tenant_id VARCHAR(64) PRIMARY KEY,
        owner_name VARCHAR(120) NULL,
        status VARCHAR(16) NOT NULL,
        registered_by VARCHAR(64) NOT NULL,
        registered_at VARCHAR(40) NOT NULL,
        first_published_at VARCHAR(40) NULL,
        updated_at VARCHAR(40) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_modules (
        policy JSON NULL,
        active_batch VARCHAR(64) NULL,
        id VARCHAR(64) PRIMARY KEY,
        tenant_id VARCHAR(64) NOT NULL,
        module_id VARCHAR(64) NOT NULL,
        module_key VARCHAR(100) NOT NULL,
        part_type VARCHAR(16) NOT NULL,
        name VARCHAR(255) NOT NULL,
        domain_code VARCHAR(64) NOT NULL,
        owner_name VARCHAR(120) NULL,
        release_id VARCHAR(64) NULL,
        release_version VARCHAR(20) NULL,
        sharing_level TINYINT NOT NULL DEFAULT 1,
        status VARCHAR(16) NOT NULL,
        stats JSON NULL,
        health INT NULL,
        registered_by VARCHAR(64) NOT NULL,
        registered_at VARCHAR(40) NOT NULL,
        published_at VARCHAR(40) NULL,
        updated_at VARCHAR(40) NOT NULL,
        UNIQUE KEY (tenant_id, module_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_module_elements (
        fed_module_id VARCHAR(64) NOT NULL,
        entity_id VARCHAR(191) NOT NULL,
        element_key VARCHAR(191) NOT NULL,
        kind VARCHAR(64) NOT NULL,
        title VARCHAR(500) NOT NULL,
        one_liner VARCHAR(1000) NULL,
        version INT NOT NULL,
        status VARCHAR(16) NOT NULL,
        identity_key VARCHAR(191) NULL,
        PRIMARY KEY (fed_module_id, entity_id),
        KEY ix_fme_kind (kind),
        KEY ix_fme_identity (identity_key)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_module_relations (
        fed_module_id VARCHAR(64) NOT NULL,
        relation_id VARCHAR(191) NOT NULL,
        source_entity_id VARCHAR(191) NOT NULL,
        target_entity_id VARCHAR(191) NOT NULL,
        type VARCHAR(64) NOT NULL,
        label VARCHAR(255) NULL,
        PRIMARY KEY (fed_module_id, relation_id),
        KEY ix_fmr_source (source_entity_id),
        KEY ix_fmr_target (target_entity_id)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_onboarding (
        revision INT NOT NULL DEFAULT 1,
        expected_release VARCHAR(64) NULL,
        id VARCHAR(64) PRIMARY KEY,
        batch_id VARCHAR(64) NOT NULL,
        fed_module_id VARCHAR(64) NOT NULL,
        release_id VARCHAR(64) NOT NULL,
        stage VARCHAR(16) NOT NULL,
        checks JSON NULL,
        submitted_by VARCHAR(64) NOT NULL,
        reviewer VARCHAR(64) NULL,
        decision_note TEXT NULL,
        timeline JSON NOT NULL,
        created_at VARCHAR(40) NOT NULL,
        updated_at VARCHAR(40) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_alignments (
        batch_id VARCHAR(64) NOT NULL,
        target_module VARCHAR(64) NULL,
        KEY ix_fa_batch(batch_id),
        id VARCHAR(64) PRIMARY KEY,
        fed_module_id VARCHAR(64) NOT NULL,
        entity_id VARCHAR(191) NOT NULL,
        entity_version INT NOT NULL,
        group_element_key VARCHAR(191) NULL,
        group_release_version VARCHAR(20) NULL,
        relation VARCHAR(12) NOT NULL,
        difference JSON NULL,
        property_map JSON NULL,
        score DECIMAL(4,3) NULL,
        status VARCHAR(16) NOT NULL,
        proposed_by VARCHAR(64) NOT NULL,
        confirmed_by VARCHAR(64) NULL,
        reason TEXT NULL,
        created_at VARCHAR(40) NOT NULL,
        decided_at VARCHAR(40) NULL,
        KEY ix_fa_group (group_element_key)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_conflicts (
        batch_id VARCHAR(64) NOT NULL,
        result_ref VARCHAR(191) NULL,
        KEY ix_fc_batch(batch_id),
        id VARCHAR(64) PRIMARY KEY,
        fed_module_id VARCHAR(64) NOT NULL,
        type VARCHAR(20) NOT NULL,
        refs JSON NOT NULL,
        description TEXT NOT NULL,
        suggestion VARCHAR(24) NULL,
        status VARCHAR(16) NOT NULL DEFAULT 'open',
        resolution VARCHAR(24) NULL,
        resolution_note TEXT NULL,
        proposed_by VARCHAR(64) NULL,
        resolved_by VARCHAR(64) NULL,
        created_at VARCHAR(40) NOT NULL,
        resolved_at VARCHAR(40) NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.execute("""CREATE TABLE IF NOT EXISTS fed_barriers (
        id VARCHAR(64) PRIMARY KEY,
        a_tenant VARCHAR(64) NOT NULL,
        b_tenant VARCHAR(64) NOT NULL,
        max_level TINYINT NOT NULL,
        reason VARCHAR(500) NOT NULL,
        valid_to VARCHAR(40) NULL,
        created_by VARCHAR(64) NOT NULL,
        created_at VARCHAR(40) NOT NULL
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
    conn.executemany(
        "INSERT IGNORE INTO fed_domains(code,name,sort_order) VALUES(?,?,?)",
        [(code, name, index) for index, (code, name) in enumerate(DOMAINS, 1)],
    )
