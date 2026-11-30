"""Original federation schema used by control migration 0001 and legacy installations."""

from backend.security import store


def initialize_federation() -> None:
    """Run once during application startup, after the control store exists."""
    with store.control_connection() as connection, connection.cursor() as cursor:
        cursor.execute("""CREATE TABLE IF NOT EXISTS federation_links (
                id VARCHAR(64) PRIMARY KEY,
                source_tenant_id VARCHAR(100) NOT NULL, source_entity_id VARCHAR(191) NOT NULL,
                target_tenant_id VARCHAR(100) NOT NULL, target_entity_id VARCHAR(191) NOT NULL,
                relation_type VARCHAR(100) NOT NULL, label VARCHAR(200) NOT NULL,
                status VARCHAR(32) NOT NULL DEFAULT 'pending', reason TEXT NOT NULL,
                created_by VARCHAR(100) NOT NULL, reviewed_by VARCHAR(100),
                created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL,
                UNIQUE KEY uq_federation_edge(source_tenant_id,source_entity_id,
                    target_tenant_id,target_entity_id,relation_type),
                KEY ix_federation_source(source_tenant_id,source_entity_id),
                KEY ix_federation_target(target_tenant_id,target_entity_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci""")
