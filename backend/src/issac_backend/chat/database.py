from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    Text,
    false,
)

metadata = MetaData()

threads = Table(
    "threads",
    metadata,
    Column("id", String, primary_key=True),
    Column("updated_at", BigInteger, nullable=False),
    Column("title", String),
    Column("pinned", Boolean, nullable=False, server_default=false()),
    Column("archived", Boolean, nullable=False, server_default=false()),
    Column("game_run_id", String),
    Column("game_variant", String),
)

runs = Table(
    "runs",
    metadata,
    Column("id", String, primary_key=True),
    Column("thread_id", String, ForeignKey("threads.id"), nullable=False),
    Column("question", Text, nullable=False),
    Column("response", Text, nullable=False),
    Column("status", String, nullable=False),
    Column("created_at", BigInteger, nullable=False),
    Column("model_messages", LargeBinary),
    Column("sources", LargeBinary),
    Column("usage", LargeBinary),
    Column("execution", LargeBinary),
    Index("ix_runs_thread_created", "thread_id", "created_at"),
)

settings = Table(
    "app_settings",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("preferences", LargeBinary, nullable=False),
)
