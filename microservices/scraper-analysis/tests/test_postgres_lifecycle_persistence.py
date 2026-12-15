from datetime import datetime, timezone

from scraper_analysis.config import Settings
from scraper_analysis.models.evidence import Evidence
from scraper_analysis.storage import db, store


class _Cursor:
    def __init__(self) -> None:
        self.statement = ""
        self.parameters = ()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, statement, parameters=()):
        self.statement = statement
        self.parameters = parameters


class _Connection:
    def __init__(self, cursor: _Cursor) -> None:
        self._cursor = cursor

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return self._cursor


def test_postgres_evidence_insert_binds_every_lifecycle_column(monkeypatch):
    cursor = _Cursor()
    monkeypatch.setattr(db, "connect", lambda settings: _Connection(cursor))
    monkeypatch.setattr(store, "get_embedding", lambda text: None)

    item = Evidence(
        symbol="AAPL",
        title="Lifecycle persistence test",
        source_name="test",
        source_type="general_news",
        retrieved_at=datetime(2026, 10, 11, tzinfo=timezone.utc),
    )
    store.PostgresEvidenceStore(Settings(database_url="postgresql://localhost/test")).save_evidence([item])

    assert cursor.statement.count("%s") == 29
    assert len(cursor.parameters) == 29


def test_postgres_upsert_keeps_the_furthest_lifecycle_stage(monkeypatch):
    cursor = _Cursor()
    monkeypatch.setattr(db, "connect", lambda settings: _Connection(cursor))
    monkeypatch.setattr(store, "get_embedding", lambda text: None)
    item = Evidence(symbol="AAPL", title="t", source_name="test", source_type="general_news",
                    retrieved_at=datetime(2026, 10, 11, tzinfo=timezone.utc))
    store.PostgresEvidenceStore(Settings(database_url="postgresql://localhost/test")).save_evidence([item])

    assert "lifecycle_status = EXCLUDED.lifecycle_status" not in cursor.statement
    assert "archived_at = COALESCE(evidence.archived_at, EXCLUDED.archived_at)" in cursor.statement
    # The policy timestamps are bound for a record whose source set none.
    assert datetime(2026, 10, 18, tzinfo=timezone.utc) in cursor.parameters


def test_one_failed_embedding_ends_embedding_for_the_rest_of_the_batch(monkeypatch):
    cursor = _Cursor()
    monkeypatch.setattr(db, "connect", lambda settings: _Connection(cursor))
    asked = []
    monkeypatch.setattr(store, "get_embedding", lambda text: asked.append(text))  # returns None: the provider failed
    items = [
        Evidence(
            symbol="AAPL", title=f"t{n}", source_name="test", source_type="general_news",
            retrieved_at=datetime(2026, 10, 11, tzinfo=timezone.utc),
        )
        for n in range(5)
    ]

    store.PostgresEvidenceStore(Settings(database_url="postgresql://localhost/test")).save_evidence(items)

    assert len(asked) == 1
    assert "unavailable" in cursor.parameters  # the last item was still saved, without a vector
