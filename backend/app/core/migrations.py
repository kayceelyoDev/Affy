from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from backend.app.core.logging import logger


ACCOUNT_SCOPED_TABLES: list[str] = [
    "schedules",
    "runs",
    "audit_logs",
    "products",
    "clips",
    "aliases",
    "posts",
    "orders",
    "order_events",
    "sales_daily",
    "uploads",
    "extractions",
    "notifications",
    "ai_usage",
    "post_metrics_daily",
    "scorecards",
    "api_usage",
    "plans",
    "plan_slots",
    "point_events",
    "render_jobs",
    "withdrawals",
    "data_backups",
    "tracks",
]


COLUMN_MIGRATIONS: dict[str, list[tuple[str, str]]] = {
    "tracks": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("content_hash", "VARCHAR(64)"),
        ("source_kind", "VARCHAR(32) NOT NULL DEFAULT 'disk'"),
        ("status", "VARCHAR(32) NOT NULL DEFAULT 'ready'"),
        ("error_message", "TEXT"),
        ("favorite", "BOOLEAN NOT NULL DEFAULT 0"),
        ("use_count", "INTEGER NOT NULL DEFAULT 0"),
        ("last_used_at", "DATETIME"),
        ("peaks_json", "TEXT"),
        ("beat_ok", "BOOLEAN NOT NULL DEFAULT 1"),
    ],
    "clips": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("thumbnail_path", "VARCHAR(512)"),
        ("rotation", "INTEGER NOT NULL DEFAULT 0"),
        ("content_hash", "VARCHAR(64)"),
        ("use_count", "INTEGER NOT NULL DEFAULT 0"),
        ("last_used_at", "DATETIME"),
        ("favorite", "BOOLEAN NOT NULL DEFAULT 0"),
    ],
    "schedules": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("job_type", "VARCHAR(64)"),
        ("description", "VARCHAR(256)"),
        ("settings_json", "TEXT"),
    ],
    "posts": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("publish_provider", "VARCHAR(32) NOT NULL DEFAULT 'buffer'"),
        ("zernio_post_id", "VARCHAR(128)"),
        ("publish_status_detail", "VARCHAR(128)"),
        ("metrics_updated_at", "DATETIME"),
        ("tiktok_item_id", "VARCHAR(64)"),
        ("external_link", "VARCHAR(512)"),
    ],
    "products": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("tiktok_product_id", "VARCHAR(64)"),
        ("tiktok_product_url", "VARCHAR(512)"),
    ],
    "orders": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("sku_id", "VARCHAR(64)"),
        ("product_id_tiktok", "VARCHAR(64)"),
        ("shop_name", "VARCHAR(128)"),
        ("order_type", "VARCHAR(64)"),
        ("content_id", "VARCHAR(64)"),
        ("content_type", "VARCHAR(64)"),
        ("est_commission_base", "FLOAT"),
        ("actual_commission_base", "FLOAT"),
        ("commission_breakdown_json", "TEXT"),
        ("source", "VARCHAR(32) NOT NULL DEFAULT 'unknown'"),
        ("source_priority", "INTEGER NOT NULL DEFAULT 1"),
        ("attribution_method", "VARCHAR(32)"),
        ("last_upload_id", "INTEGER"),
        ("settlement_date_actual", "VARCHAR(32)"),
    ],
    "uploads": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("source_channel", "VARCHAR(32) NOT NULL DEFAULT 'web'"),
        ("ingest_summary_json", "TEXT"),
    ],
    "runs": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "audit_logs": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "aliases": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "order_events": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "sales_daily": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "extractions": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "notifications": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "ai_usage": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "post_metrics_daily": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("reach", "INTEGER"),
        ("engagement_rate", "FLOAT"),
        ("watch_time_min", "FLOAT"),
        ("avg_watch_time_sec", "FLOAT"),
    ],
    "scorecards": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "api_usage": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "plans": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
    "plan_slots": [
        ("account_id", "INTEGER NOT NULL DEFAULT 1"),
        ("slot_type", "VARCHAR(32)"),
        ("points_snapshot", "FLOAT"),
        ("selection_json", "TEXT"),
    ],
    "render_jobs": [("account_id", "INTEGER NOT NULL DEFAULT 1")],
}


TABLE_REBUILDS: list[tuple[str, str, str, list[str]]] = [
    (
        "products",
        "uq_products_account_name",
        """
        CREATE TABLE _mig_products (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL DEFAULT 1,
            name VARCHAR(128) NOT NULL,
            category VARCHAR(64) NOT NULL DEFAULT 'General',
            folder_path VARCHAR(255) NOT NULL,
            commission_rate FLOAT NOT NULL DEFAULT 0.10,
            margin_rate FLOAT NOT NULL DEFAULT 0.30,
            target_demographic VARCHAR(255),
            active BOOLEAN NOT NULL DEFAULT 1,
            hook_ideas TEXT,
            tiktok_product_id VARCHAR(64),
            tiktok_product_url VARCHAR(512),
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_products_account_name UNIQUE (account_id, name),
            CONSTRAINT uq_products_account_folder UNIQUE (account_id, folder_path)
        )
        """,
        [
            "CREATE INDEX IF NOT EXISTS ix_products_account_id ON products (account_id)",
            "CREATE INDEX IF NOT EXISTS ix_products_name ON products (name)",
            "CREATE INDEX IF NOT EXISTS ix_products_category ON products (category)",
        ],
    ),
    (
        "aliases",
        "uq_aliases_account_raw",
        """
        CREATE TABLE _mig_aliases (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL DEFAULT 1,
            product_id INTEGER,
            raw_alias VARCHAR(255) NOT NULL,
            normalized_alias VARCHAR(255) NOT NULL,
            confidence FLOAT NOT NULL DEFAULT 1.0,
            status VARCHAR(32) NOT NULL DEFAULT 'linked',
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_aliases_account_raw UNIQUE (account_id, raw_alias),
            FOREIGN KEY(product_id) REFERENCES products (id)
        )
        """,
        [
            "CREATE INDEX IF NOT EXISTS ix_aliases_account_id ON aliases (account_id)",
            "CREATE INDEX IF NOT EXISTS ix_aliases_product_id ON aliases (product_id)",
            "CREATE INDEX IF NOT EXISTS ix_aliases_raw_alias ON aliases (raw_alias)",
            "CREATE INDEX IF NOT EXISTS ix_aliases_normalized_alias ON aliases (normalized_alias)",
        ],
    ),
    (
        "orders",
        "uq_orders_account_order_id",
        """
        CREATE TABLE _mig_orders (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL DEFAULT 1,
            order_id VARCHAR(64) NOT NULL,
            status_stage VARCHAR(64) NOT NULL DEFAULT 'unpaid',
            product_id INTEGER,
            product_name_raw VARCHAR(255) NOT NULL,
            price FLOAT NOT NULL DEFAULT 0.0,
            quantity INTEGER NOT NULL DEFAULT 1,
            gmv FLOAT NOT NULL DEFAULT 0.0,
            commission_rate FLOAT NOT NULL DEFAULT 0.10,
            est_commission FLOAT,
            actual_commission FLOAT,
            settle_date_est VARCHAR(32),
            settle_date_changes INTEGER NOT NULL DEFAULT 0,
            is_shop_ads BOOLEAN NOT NULL DEFAULT 0,
            matched_post_id INTEGER,
            confidence FLOAT NOT NULL DEFAULT 1.0,
            order_date VARCHAR(32),
            sku_id VARCHAR(64),
            product_id_tiktok VARCHAR(64),
            shop_name VARCHAR(128),
            order_type VARCHAR(64),
            content_id VARCHAR(64),
            content_type VARCHAR(64),
            est_commission_base FLOAT,
            actual_commission_base FLOAT,
            commission_breakdown_json TEXT,
            source VARCHAR(32) NOT NULL DEFAULT 'unknown',
            source_priority INTEGER NOT NULL DEFAULT 1,
            last_upload_id INTEGER,
            settlement_date_actual VARCHAR(32),
            extra_json TEXT,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_orders_account_order_id UNIQUE (account_id, order_id),
            FOREIGN KEY(product_id) REFERENCES products (id),
            FOREIGN KEY(matched_post_id) REFERENCES posts (id)
        )
        """,
        [
            "CREATE INDEX IF NOT EXISTS ix_orders_account_id ON orders (account_id)",
            "CREATE INDEX IF NOT EXISTS ix_orders_order_id ON orders (order_id)",
            "CREATE INDEX IF NOT EXISTS ix_orders_status_stage ON orders (status_stage)",
            "CREATE INDEX IF NOT EXISTS ix_orders_product_id ON orders (product_id)",
            "CREATE INDEX IF NOT EXISTS ix_orders_product_id_tiktok ON orders (product_id_tiktok)",
            "CREATE INDEX IF NOT EXISTS ix_orders_content_id ON orders (content_id)",
        ],
    ),
    (
        "plans",
        "uq_plans_account_date",
        """
        CREATE TABLE _mig_plans (
            id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL DEFAULT 1,
            date VARCHAR(16) NOT NULL,
            status VARCHAR(32) NOT NULL DEFAULT 'draft',
            dry_run BOOLEAN NOT NULL DEFAULT 0,
            created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT uq_plans_account_date UNIQUE (account_id, date)
        )
        """,
        [
            "CREATE INDEX IF NOT EXISTS ix_plans_account_id ON plans (account_id)",
            "CREATE INDEX IF NOT EXISTS ix_plans_date ON plans (date)",
        ],
    ),
]


async def _rebuild_table_if_needed(
    conn,
    table_name: str,
    required_constraint_token: str,
    create_sql: str,
    index_sqls: list[str],
) -> None:
    """Rebuild a SQLite table if its DDL lacks the multi-account composite constraint."""
    res = await conn.execute(
        text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:t"),
        {"t": table_name},
    )
    row = res.fetchone()
    if not row or not row[0]:
        return
    ddl = row[0]
    if required_constraint_token in ddl:
        return

    src_cols_res = await conn.execute(text(f"PRAGMA table_info({table_name})"))
    src_cols = [r[1] for r in src_cols_res.fetchall()]
    if not src_cols:
        return

    await conn.execute(text(f"DROP TABLE IF EXISTS _mig_{table_name}"))
    await conn.execute(text(create_sql))

    dst_cols_res = await conn.execute(text(f"PRAGMA table_info(_mig_{table_name})"))
    dst_cols = [r[1] for r in dst_cols_res.fetchall()]
    common_cols = [c for c in dst_cols if c in src_cols]
    col_list = ", ".join(common_cols)

    await conn.execute(text("BEGIN IMMEDIATE"))
    try:
        if common_cols:
            await conn.execute(
                text(
                    f"INSERT INTO _mig_{table_name} ({col_list}) "
                    f"SELECT {col_list} FROM {table_name}"
                )
            )
        await conn.execute(text(f"DROP TABLE {table_name}"))
        await conn.execute(text(f"ALTER TABLE _mig_{table_name} RENAME TO {table_name}"))
        for idx_sql in index_sqls:
            await conn.execute(text(idx_sql))
        await conn.execute(text("COMMIT"))
        logger.info("schema_table_rebuilt_multi_account", table=table_name)
    except Exception:
        await conn.execute(text("ROLLBACK"))
        raise


async def ensure_default_account(engine: AsyncEngine) -> None:
    """Idempotently ensure default Account #1 ('Main Account') exists."""
    async with engine.begin() as conn:
        res = await conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' AND name='accounts'")
        )
        if not res.fetchone():
            return
        existing = (await conn.execute(text("SELECT id FROM accounts WHERE id = 1 OR is_default = 1 LIMIT 1"))).fetchone()
        if not existing:
            await conn.execute(
                text(
                    "INSERT INTO accounts (id, slug, name, handle, color, is_default, is_active, created_at, updated_at) "
                    "VALUES (1, 'main', 'Main Account', NULL, '#0ea5e9', 1, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
            logger.info("default_account_seeded", account_id=1, name="Main Account")


async def ensure_schema(engine: AsyncEngine) -> None:
    """Idempotently adds new columns, composite unique constraints, indexes, and default account."""
    async with engine.begin() as conn:
        for table_name, columns in COLUMN_MIGRATIONS.items():
            res = await conn.execute(text(f"PRAGMA table_info({table_name})"))
            existing = {row[1] for row in res.fetchall()}
            if not existing:
                continue
            for col_name, col_ddl in columns:
                if col_name not in existing:
                    await conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_ddl}")
                    )
                    logger.info("schema_column_added", table=table_name, column=col_name)

        # Populate job_type on legacy Account 1 schedules when unset
        sched_cols_res = await conn.execute(text("PRAGMA table_info(schedules)"))
        sched_cols = {r[1] for r in sched_cols_res.fetchall()}
        if "job_type" in sched_cols:
            await conn.execute(
                text("UPDATE schedules SET job_type = id WHERE job_type IS NULL OR job_type = ''")
            )

    # Rebuild tables that previously had single-column UNIQUE constraints (outside active TX for PRAGMA foreign_keys=OFF)
    async with engine.connect() as raw_conn:
        autocommit_conn = await raw_conn.execution_options(isolation_level="AUTOCOMMIT")
        await autocommit_conn.execute(text("PRAGMA foreign_keys=OFF"))
        try:
            for tbl, token, ddl_sql, idx_list in TABLE_REBUILDS:
                await _rebuild_table_if_needed(autocommit_conn, tbl, token, ddl_sql, idx_list)
        finally:
            await autocommit_conn.execute(text("PRAGMA foreign_keys=ON"))

    async with engine.begin() as conn:
        existing_tables: set[str] = set()
        for tbl in ACCOUNT_SCOPED_TABLES:
            res = await conn.execute(text(f"PRAGMA table_info({tbl})"))
            if res.fetchall():
                existing_tables.add(tbl)
                await conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl}_account_id ON {tbl} (account_id)"))
        tracks_res = await conn.execute(text("PRAGMA table_info(tracks)"))
        if tracks_res.fetchall():
            existing_tables.add("tracks")
        if "tracks" in existing_tables:
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tracks_content_hash ON tracks (content_hash)"))
        if "clips" in existing_tables:
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_clips_content_hash ON clips (content_hash)"))
        if "orders" in existing_tables:
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_orders_product_id_tiktok ON orders (product_id_tiktok)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_orders_content_id ON orders (content_id)"))
        if "posts" in existing_tables:
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_posts_tiktok_item_id ON posts (tiktok_item_id)"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_posts_publish_provider ON posts (publish_provider)"))
            await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_posts_zernio_post_id ON posts (zernio_post_id)"))
            settings_res = await conn.execute(text("PRAGMA table_info(settings)"))
            if settings_res.fetchall():
                await conn.execute(
                    text(
                        """
                        UPDATE posts
                        SET publish_provider = 'zernio'
                        WHERE status IN ('ready_to_post', 'failed', 'scheduled_app')
                          AND (buffer_post_id IS NULL OR TRIM(buffer_post_id) = '')
                          AND (zernio_post_id IS NULL OR TRIM(zernio_post_id) = '')
                          AND COALESCE(publish_provider, 'buffer') = 'buffer'
                          AND (
                              EXISTS (
                                  SELECT 1 FROM settings s
                                  WHERE s.key = (:acct_prefix || posts.account_id || :prov_suffix)
                                    AND LOWER(TRIM(s.value)) = 'zernio'
                              )
                              OR (
                                  posts.account_id = 1
                                  AND NOT EXISTS (SELECT 1 FROM settings s2 WHERE s2.key = :acct1_key)
                                  AND EXISTS (
                                      SELECT 1 FROM settings s3
                                      WHERE s3.key = :prov_key
                                        AND LOWER(TRIM(s3.value)) = 'zernio'
                                  )
                              )
                          )
                        """
                    ),
                    {
                        "acct_prefix": "acct:",
                        "prov_suffix": ":PUBLISHER_PROVIDER",
                        "acct1_key": "acct:1:PUBLISHER_PROVIDER",
                        "prov_key": "PUBLISHER_PROVIDER",
                    },
                )
        if "post_metrics_daily" in existing_tables and "posts" in existing_tables:
            await conn.execute(
                text(
                    """
                    UPDATE post_metrics_daily
                    SET source = 'zernio'
                    WHERE source = 'buffer'
                      AND post_id IN (
                          SELECT id FROM posts WHERE zernio_post_id IS NOT NULL AND TRIM(zernio_post_id) != ''
                      )
                    """
                )
            )
        if "products" in existing_tables:
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_products_tiktok_product_id ON products (tiktok_product_id)"))
            if "orders" in existing_tables:
                await conn.execute(
                    text(
                        """
                        UPDATE products
                        SET tiktok_product_id = (
                            SELECT o.product_id_tiktok
                            FROM orders o
                            WHERE o.product_id = products.id
                              AND o.account_id = products.account_id
                              AND o.product_id_tiktok IS NOT NULL
                              AND TRIM(o.product_id_tiktok) != ''
                            ORDER BY o.id DESC
                            LIMIT 1
                        )
                        WHERE tiktok_product_id IS NULL OR TRIM(tiktok_product_id) = ''
                        """
                    )
                )

        # Additive tables (strictly non-destructive for live upgrades)
        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS withdrawals (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL DEFAULT 1,
                    amount FLOAT NOT NULL,
                    currency VARCHAR(16) NOT NULL DEFAULT 'PHP',
                    channel VARCHAR(64) NOT NULL DEFAULT 'gcash',
                    reference_no VARCHAR(128),
                    withdrawal_date VARCHAR(16) NOT NULL,
                    status VARCHAR(32) NOT NULL DEFAULT 'recorded',
                    notes TEXT,
                    receipt_path VARCHAR(255),
                    source VARCHAR(32) NOT NULL DEFAULT 'web',
                    telegram_chat_id VARCHAR(64),
                    telegram_message_id VARCHAR(64),
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(account_id) REFERENCES accounts (id)
                )
                """
            )
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_withdrawals_account_id ON withdrawals (account_id)"))
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_withdrawals_withdrawal_date ON withdrawals (withdrawal_date)"))

        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS data_backups (
                    id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER NOT NULL DEFAULT 1,
                    label VARCHAR(160) NOT NULL,
                    scope VARCHAR(64) NOT NULL DEFAULT 'full',
                    file_path VARCHAR(255) NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    summary_json TEXT,
                    created_by VARCHAR(64) NOT NULL DEFAULT 'system',
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY(account_id) REFERENCES accounts (id)
                )
                """
            )
        )
        await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_data_backups_account_id ON data_backups (account_id)"))

        await conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS bot_chat_states (
                    chat_id VARCHAR(64) NOT NULL PRIMARY KEY,
                    active_account_id INTEGER NOT NULL DEFAULT 1,
                    pending_action_json TEXT,
                    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        )

    await ensure_default_account(engine)
