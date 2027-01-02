"""Release gate M-2: the AUTO_MIGRATE=0 schema check refuses an older schema and accepts a newer one (migrate-first releases, code rollback)."""

import logging

import pytest

from app import migrate


def test_matching_schema_is_accepted():
    assert migrate.check_schema_version("0006", "0006") == "0006"


def test_newer_schema_is_accepted_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="logistics.migrate"):
        assert migrate.check_schema_version("0007", "0006") == "0007"
    assert any("newer than this release" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("have", ["0004", "0005", None])
def test_older_or_missing_schema_is_refused(have):
    with pytest.raises(migrate.MigrationError, match="needs 0006"):
        migrate.check_schema_version(have, "0006")


def test_versions_compare_numerically_not_as_text():
    assert migrate.check_schema_version("0010", "0009") == "0010"
    with pytest.raises(migrate.MigrationError):
        migrate.check_schema_version("0009", "0010")
