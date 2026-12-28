import os
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./fb_autopost.db")
# Render / Heroku PostgreSQL sometimes emits postgres:// which SQLAlchemy 2.x rejects
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema():
    """Create tables and apply lightweight additive column migrations for existing DBs."""
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    if "posts" not in inspector.get_table_names():
        return

    existing_cols = {col["name"] for col in inspector.get_columns("posts")}
    dt_type = "TIMESTAMP" if DATABASE_URL.startswith("postgresql") else "DATETIME"
    migrations = []
    if "media_paths" not in existing_cols:
        migrations.append("ALTER TABLE posts ADD COLUMN media_paths TEXT")
    if "link_url" not in existing_cols:
        migrations.append("ALTER TABLE posts ADD COLUMN link_url VARCHAR(1000)")
    if "updated_at" not in existing_cols:
        migrations.append(f"ALTER TABLE posts ADD COLUMN updated_at {dt_type}")

    if migrations:
        with engine.begin() as conn:
            for stmt in migrations:
                conn.execute(text(stmt))

    if "social_accounts" in inspector.get_table_names():
        account_cols = {col["name"] for col in inspector.get_columns("social_accounts")}
        account_migrations = []
        if "platform" not in account_cols:
            account_migrations.append(
                "ALTER TABLE social_accounts ADD COLUMN platform VARCHAR(20) NOT NULL DEFAULT 'facebook'"
            )
        if "encrypted_refresh_token" not in account_cols:
            account_migrations.append("ALTER TABLE social_accounts ADD COLUMN encrypted_refresh_token TEXT")
        if "refresh_token_expires_at" not in account_cols:
            account_migrations.append(f"ALTER TABLE social_accounts ADD COLUMN refresh_token_expires_at {dt_type}")
        if account_migrations:
            with engine.begin() as conn:
                for stmt in account_migrations:
                    conn.execute(text(stmt))

    if "auto_reply_logs" in inspector.get_table_names():
        log_cols = {col["name"] for col in inspector.get_columns("auto_reply_logs")}
        if "product_code_sent" not in log_cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE auto_reply_logs ADD COLUMN product_code_sent VARCHAR(32)"))
        if account_migrations:
            with engine.begin() as conn:
                for stmt in account_migrations:
                    conn.execute(text(stmt))

    post_cols = {col["name"] for col in inspect(engine).get_columns("posts")}
    post_migrations = []
    for column, column_type, default in [
        ("tiktok_consent", "BOOLEAN", "FALSE"),
        ("tiktok_privacy_level", "VARCHAR(32)", None),
        ("tiktok_allow_comment", "BOOLEAN", "FALSE"),
        ("tiktok_allow_duet", "BOOLEAN", "FALSE"),
        ("tiktok_allow_stitch", "BOOLEAN", "FALSE"),
        ("tiktok_disclose_commercial", "BOOLEAN", "FALSE"),
        ("tiktok_brand_content", "BOOLEAN", "FALSE"),
        ("tiktok_brand_organic", "BOOLEAN", "FALSE"),
    ]:
        if column not in post_cols:
            default_sql = f" NOT NULL DEFAULT {default}" if default else ""
            post_migrations.append(
                f"ALTER TABLE posts ADD COLUMN {column} {column_type}{default_sql}"
            )
    if post_migrations:
        with engine.begin() as conn:
            for stmt in post_migrations:
                conn.execute(text(stmt))

    if "auto_reply_rules" in inspector.get_table_names():
        rule_cols = {col["name"] for col in inspector.get_columns("auto_reply_rules")}
        rule_migrations = []
        if "quick_replies" not in rule_cols:
            rule_migrations.append("ALTER TABLE auto_reply_rules ADD COLUMN quick_replies TEXT")
        if "trigger_source" not in rule_cols:
            rule_migrations.append("ALTER TABLE auto_reply_rules ADD COLUMN trigger_source VARCHAR(20) DEFAULT 'both'")
        if rule_migrations:
            with engine.begin() as conn:
                for stmt in rule_migrations:
                    conn.execute(text(stmt))

    if "auto_reply_logs" in inspector.get_table_names():
        log_cols = {col["name"] for col in inspector.get_columns("auto_reply_logs")}
        log_migrations = []
        if "source" not in log_cols:
            log_migrations.append("ALTER TABLE auto_reply_logs ADD COLUMN source VARCHAR(20) DEFAULT 'comment'")
        if "quick_replies_sent" not in log_cols:
            log_migrations.append("ALTER TABLE auto_reply_logs ADD COLUMN quick_replies_sent TEXT")
        if log_migrations:
            with engine.begin() as conn:
                for stmt in log_migrations:
                    conn.execute(text(stmt))
