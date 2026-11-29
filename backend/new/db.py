from sqlalchemy import event, inspect, text
from sqlmodel import SQLModel, create_engine, Session
from new.config import settings

engine = create_engine(settings.database_url, echo=False, hide_parameters=True)


@event.listens_for(engine, "connect")
def _sqlite_pragmas(connection, _record):
    if engine.dialect.name == "sqlite":
        # Overwrite deleted rows, so "delete my data" leaves nothing in the file.
        connection.execute("PRAGMA secure_delete=ON")


def init_db():
    SQLModel.metadata.create_all(engine)
    # create_all never alters existing tables, so add owner_id to databases
    # created before per-browser scoping. Old rows get '' and match no one.
    with engine.begin() as conn:
        for table in ("runs", "resumes"):
            if "owner_id" not in {c["name"] for c in inspect(conn).get_columns(table)}:
                conn.execute(text(
                    f"ALTER TABLE {table} ADD COLUMN owner_id VARCHAR NOT NULL DEFAULT ''"
                ))
                conn.execute(text(
                    f"CREATE INDEX IF NOT EXISTS ix_{table}_owner_id ON {table} (owner_id)"
                ))


def get_session():
    with Session(engine) as session:
        yield session
