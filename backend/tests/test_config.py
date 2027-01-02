"""Configuration profiles: production must fail clearly on missing/weak secrets; development stays convenient but never ships a fixed secret."""

import re

import pytest

from app import config

STRONG_DB = "postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=verify-full&sslrootcert=system"
GOOD_PROD = {
    "APP_ENV": "production",
    "DATABASE_URL": STRONG_DB,
    "JWT_SECRET": "k3J9-vB2mQx7LpZ4tR8nW1yH6cF0dS5aG-uE",
    "CORS_ORIGINS": "https://logistics.example.org",
}


def prod(**over):
    e = dict(GOOD_PROD)
    e.update(over)
    return e


def problems(env):
    with pytest.raises(config.ConfigError) as ei:
        config.load(env)
    return " | ".join(ei.value.problems)


def test_valid_production_profile_loads_with_safe_defaults():
    s = config.load(GOOD_PROD)
    assert s.is_production and s.cookie_secure and not s.enable_api_docs and not s.auto_seed_scenario
    assert s.password_scrypt_log_n >= 15 and not s.jwt_secret_is_ephemeral


def test_production_reports_every_missing_required_setting_at_once():
    p = problems({"APP_ENV": "production"})
    assert "DATABASE_URL is required" in p and "JWT_SECRET is required" in p and "CORS_ORIGINS is required" in p


@pytest.mark.parametrize("secret", ["short", "changeme" * 6, "your-secret-" + "x" * 30, "a" * 40, "example-secret-value-1234567890-abcdef"])
def test_weak_or_placeholder_jwt_secrets_are_rejected(secret):
    assert "JWT_SECRET" in problems(prod(JWT_SECRET=secret))


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://logistics:logistics@db:5432/logistics",
        "postgresql+psycopg://u:postgres@db/x",
        "postgresql+psycopg://u@db/x",
        "postgresql+psycopg://u:CHANGE_ME_please_123@db/x",
        "postgresql+psycopg://u:short@db/x",
    ],
)
def test_default_or_weak_database_credentials_are_rejected_in_production(url):
    assert "DATABASE_URL" in problems(prod(DATABASE_URL=url))


@pytest.mark.parametrize(
    "origins,frag",
    [
        ("*", "wildcard"),
        ("http://logistics.example.org", "https"),
        ("logistics.example.org", "not a valid origin"),
        ("https://a.example.org/path", "not a valid origin"),
    ],
)
def test_cors_rules(origins, frag):
    assert frag in problems(prod(CORS_ORIGINS=origins))


def test_insecure_cookie_and_cheap_hashing_are_refused_in_production():
    assert "COOKIE_SECURE" in problems(prod(COOKIE_SECURE="0"))
    assert "PASSWORD_SCRYPT_LOG_N" in problems(prod(PASSWORD_SCRYPT_LOG_N="12"))


def test_development_defaults_are_convenient_but_secrets_are_never_fixed():
    a, b = config.load({}), config.load({})
    assert a.app_env == "development" and a.enable_api_docs and not a.cookie_secure and a.auto_seed_scenario
    assert a.jwt_secret_is_ephemeral and a.jwt_secret != b.jwt_secret and len(a.jwt_secret) >= 32  # random per load, no hard-coded value
    assert "logistics:logistics" not in a.database_url  # no default password anywhere


def test_test_profile_never_auto_seeds():
    assert config.load({"APP_ENV": "test"}).auto_seed_scenario is False


def test_unknown_profile_is_validated_as_production():
    p = problems({"APP_ENV": "staging"})
    assert "APP_ENV must be one of" in p and "JWT_SECRET is required" in p


def test_admin_bootstrap_pair_and_pins_and_numbers_are_validated():
    assert "must be set together" in problems(prod(BOOTSTRAP_ADMIN_USERNAME="root"))
    assert "64-character" in problems(prod(ML_FORECAST_SHA256="abc"))
    assert "integer" in problems(prod(RATE_LIMIT_PER_MINUTE="lots"))
    assert config.load(prod(ML_FORECAST_SHA256="A" * 64)).ml_pins == {"forecast": "a" * 64}


def test_database_target_never_contains_credentials():
    t = config.database_target(STRONG_DB)
    assert t == "db.internal:5432/logistics" and "Zk7" not in t and "svc_logistics" not in t


def test_error_message_does_not_echo_secret_values():
    secret = "short-secret-VALUE"
    with pytest.raises(config.ConfigError) as ei:
        config.load(prod(JWT_SECRET=secret))
    assert secret not in str(ei.value)


def test_migration_connection_is_validated_separately_and_auto_migrate_is_configurable():
    s = config.load(
        prod(
            MIGRATION_DATABASE_URL="postgresql+psycopg://owner:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=verify-full&sslrootcert=system",
            AUTO_MIGRATE="0",
        )
    )
    assert s.auto_migrate is False and s.migration_database_url.startswith("postgresql+psycopg://owner:")
    assert config.load(GOOD_PROD).auto_migrate is True and config.load(GOOD_PROD).migration_database_url is None


def test_deferring_the_hardening_migrations_also_stops_automatic_migration():
    assert config.load(GOOD_PROD).defer_hardening_migrations is False
    s = config.load({**GOOD_PROD, "DEFER_HARDENING_MIGRATIONS": "1", "AUTO_MIGRATE": "1"})
    assert s.defer_hardening_migrations is True and s.auto_migrate is False
    assert "MIGRATION_DATABASE_URL" in problems(prod(MIGRATION_DATABASE_URL="postgresql+psycopg://owner:postgres@db/x"))
    assert "MIGRATION_DATABASE_URL" in problems(prod(MIGRATION_DATABASE_URL="mysql://x"))


@pytest.mark.parametrize(
    "given",
    [
        "postgres://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=verify-full&sslrootcert=system",
        "postgresql://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=verify-full&sslrootcert=system",
    ],
)
def test_hosted_style_database_urls_are_normalised_to_the_psycopg3_driver(given):
    s = config.load(prod(DATABASE_URL=given, MIGRATION_DATABASE_URL=given))
    assert s.database_url.startswith("postgresql+psycopg://svc_logistics:") and s.migration_database_url.startswith("postgresql+psycopg://")
    from sqlalchemy import create_engine

    assert create_engine(s.database_url).dialect.driver == "psycopg"  # the engine really uses psycopg 3
    assert "weak" in problems(prod(DATABASE_URL="postgres://u:postgres@db/x"))  # the password rules still apply after normalising
    assert "DATABASE_URL must start" in problems(prod(DATABASE_URL="mysql://u:Zk7!pQ2vL9xTn4Rw@db/x"))


@pytest.mark.parametrize(
    "bad_url",
    [
        "postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres",
        "postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=disable",
        "postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=prefer",
        "postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=require",
        "postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=verify-ca",
    ],
)
def test_production_rejects_non_local_database_urls_without_strict_tls(bad_url):
    assert "must enforce verified TLS" in problems(prod(DATABASE_URL=bad_url))
    assert "MIGRATION_DATABASE_URL must enforce verified TLS" in problems(prod(MIGRATION_DATABASE_URL=bad_url))


def test_production_allow_sslmode_require_is_explicit_and_never_permits_weaker_modes():
    req_url = "postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode=require"
    s = config.load(prod(DATABASE_URL=req_url, ALLOW_DB_SSLMODE_REQUIRE="1"))
    assert s.allow_db_sslmode_require is True
    for weak in ("disable", "allow", "prefer", "verify-ca"):
        bad = f"postgresql+psycopg://svc_logistics:Zk7!pQ2vL9xTn4Rw@db.internal:5432/logistics?sslmode={weak}"
        assert "must enforce verified TLS" in problems(prod(DATABASE_URL=bad, ALLOW_DB_SSLMODE_REQUIRE="1"))


def test_production_allows_tls_verify_full_and_compose_local_hosts():
    assert config.load(
        prod(DATABASE_URL="postgresql+psycopg://svc:Zk7!pQ2vL9xTn4Rw@db.example.org:5432/postgres?sslmode=verify-full&sslrootcert=system")
    ).is_production
    assert config.load(prod(DATABASE_URL="postgresql+psycopg://plsd_app:Zk7!pQ2vL9xTn4Rw@db:5432/logistics")).is_production
    assert config.load(prod(DATABASE_URL="postgresql+psycopg://plsd_app:Zk7!pQ2vL9xTn4Rw@localhost:5432/logistics")).is_production


def test_production_rejects_unparseable_database_uri_without_echoing_credentials():
    secret = "SecretVal99!Unparseable"
    bad_uri = f"postgresql+psycopg://svc:{secret}@[badhost:5432/postgres?sslmode=verify-full"
    p_db = problems(prod(DATABASE_URL=bad_uri))
    p_mig = problems(prod(MIGRATION_DATABASE_URL=bad_uri))
    assert "not a valid PostgreSQL URI" in p_db and secret not in p_db
    assert "not a valid PostgreSQL URI" in p_mig and secret not in p_mig


@pytest.mark.parametrize(
    "bad_pw, expected",
    [
        ("Fake%zzPass-9999", "invalid percent-escape"),
        ("TrailingPct-999%", "invalid percent-escape"),
        ("pa@ssW0rd-99999", "unencoded '@'"),
        ("space pass-9999", "whitespace or control"),
        ("longFirstPart1@Second/Tail99", "unencoded '@'"),
        ("longFirstPart1@Second?Tail99", "unencoded '@'"),
        ("sla/shW0rd-99999", "unencoded '/', '?' or '#'"),
        ("ha#shW0rd-999999", "unencoded '/', '?' or '#'"),
        ("qu?estW0rd-99999", "unencoded '/', '?' or '#'"),
    ],
)
def test_database_url_rejects_unencoded_special_chars_without_echoing_password(bad_pw, expected):
    bad_url = f"postgresql+psycopg://plsd_app:{bad_pw}@db.example.org:5432/postgres?sslmode=verify-full"
    for key in ("DATABASE_URL", "MIGRATION_DATABASE_URL"):
        with pytest.raises(config.ConfigError) as ei:
            config.load(prod(**{key: bad_url}))
        msg = str(ei.value)
        assert expected in msg
        assert bad_pw not in msg
        assert bad_url not in msg
        with pytest.raises(config.ConfigError, match=re.escape(expected)):
            config.load({key: bad_url})  # development mode too


def test_database_url_accepts_properly_percent_encoded_password():
    ok_url = "postgresql+psycopg://plsd_app:Fake%25zzPass%409999@db.example.org:5432/postgres?sslmode=verify-full&sslrootcert=system"
    s = config.load(prod(DATABASE_URL=ok_url, MIGRATION_DATABASE_URL=ok_url))
    assert s.is_production


def test_scrub_hides_unencoded_at_libpq_percent_tokens_and_configured_passwords(monkeypatch):
    from types import SimpleNamespace
    from app import observability

    fake_raw = "Cfg%zzSecret!9999"
    fake_encoded_raw = "Enc%25Sec%40ret999"
    fake_encoded_decoded = "Enc%Sec@ret999"
    monkeypatch.setattr(
        config,
        "DATABASE_URL",
        f"postgresql+psycopg://plsd_app:{fake_raw}@db.example.org:5432/postgres?sslmode=require",
    )
    monkeypatch.setattr(
        config,
        "settings",
        SimpleNamespace(
            database_url=f"postgresql+psycopg://plsd_app:{fake_raw}@db.example.org:5432/postgres?sslmode=require",
            migration_database_url=f"postgresql+psycopg://postgres:{fake_encoded_raw}@db.example.org:5432/postgres?sslmode=require",
        ),
    )

    assert "ssW0rd" not in observability.scrub("postgresql://u:pa@ssW0rd@h:5432/d")
    assert observability.scrub("postgresql://u:pa@ssW0rd@h:5432/d") == "postgresql://u:***@h:5432/d"

    libpq_err = f'invalid percent-encoded token: "{fake_raw}"'
    scrubbed_libpq = observability.scrub(libpq_err)
    assert fake_raw not in scrubbed_libpq and "invalid percent-encoded token" in scrubbed_libpq

    # Also covers an unquoted arbitrary message containing either raw or decoded configured password.
    assert fake_raw not in observability.scrub(f"connection failed with {fake_raw} on host")
    assert fake_encoded_raw not in observability.scrub(f"bad token {fake_encoded_raw}")
    assert fake_encoded_decoded not in observability.scrub(f"bad decoded {fake_encoded_decoded}")


def test_scrub_redacts_bearer_json_passwords_session_cookie_and_failing_row():
    from app.observability import scrub

    samples = [
        ("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig", "eyJhbGciOiJIUzI1NiJ9"),
        ('{"username": "admin", "password": "MySecretPassword!1"}', "MySecretPassword!1"),
        ("{'current_password': 'OldPassValue!99', 'new_password': 'NewPassValue!88'}", "OldPassValue!99"),
        ("Cookie: plsd_session=tok_secret_value_12345; theme=dark", "tok_secret_value_12345"),
        ("DETAIL: Failing row contains (1, admin, scrypt$15$salt$hashvalue, viewer).", "scrypt$15$salt$hashvalue"),
    ]
    for raw, secret in samples:
        cleaned = scrub(raw)
        assert secret not in cleaned, f"secret leaked in {cleaned!r}"
        assert "***" in cleaned


def test_production_verify_full_requires_valid_sslrootcert(tmp_path):
    no_cert = "postgresql+psycopg://svc:Zk7!pQ2vL9xTn4Rw@db.example.org:5432/postgres?sslmode=verify-full"
    assert "must specify sslrootcert" in problems(prod(DATABASE_URL=no_cert))
    assert "must specify sslrootcert" in problems(prod(MIGRATION_DATABASE_URL=no_cert))

    missing = tmp_path / "missing-ca.crt"
    assert "does not exist" in problems(prod(DATABASE_URL=f"{no_cert}&sslrootcert={missing}"))

    not_pem = tmp_path / "bad-ca.crt"
    not_pem.write_text("not a certificate", encoding="utf-8")
    assert "does not contain a PEM certificate" in problems(prod(DATABASE_URL=f"{no_cert}&sslrootcert={not_pem}"))

    multi = f"{no_cert}&sslrootcert=system&sslrootcert={not_pem}"
    assert "multiple sslrootcert" in problems(prod(DATABASE_URL=multi))

    supa_base = "postgresql+psycopg://plsd_app:Zk7!pQ2vL9xTn4Rw@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres?sslmode=verify-full"
    assert "Supabase Root 2021 CA" in problems(prod(DATABASE_URL=f"{supa_base}&sslrootcert=system"))

    good_pem = tmp_path / "prod-ca-2021.crt"
    good_pem.write_text("-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n", encoding="utf-8")
    s = config.load(prod(DATABASE_URL=f"{supa_base}&sslrootcert={good_pem}"))
    assert s.is_production

    # Simulate unreadable parent directory (/etc/secrets without group 1000 access on Linux)
    from pathlib import Path as _Path

    orig_is_file = _Path.is_file

    def deny_dir(self):
        if self == good_pem:
            raise PermissionError(13, "Permission denied", str(self))
        return orig_is_file(self)

    import unittest.mock as _mock

    with _mock.patch.object(_Path, "is_file", deny_dir):
        assert "is not accessible" in problems(prod(DATABASE_URL=f"{supa_base}&sslrootcert={good_pem}"))


def _make_ephemeral_ca_and_leaf(tmp_path, prefix: str, *, dns_name: str = "127.0.0.1", ip_san: str | None = "127.0.0.1", expired: bool = False):
    import datetime
    import ipaddress
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"{prefix}-Test-CA")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=30))
        .not_valid_after(now + datetime.timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .sign(ca_key, hashes.SHA256())
    )
    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    sans: list[x509.GeneralName] = [x509.DNSName(dns_name)]
    if ip_san:
        sans.append(x509.IPAddress(ipaddress.ip_address(ip_san)))
    nb = now - datetime.timedelta(days=30) if expired else now - datetime.timedelta(days=1)
    na = now - datetime.timedelta(days=1) if expired else now + datetime.timedelta(days=7)
    leaf_cert = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, dns_name)]))
        .issuer_name(ca_name)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(nb)
        .not_valid_after(na)
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    ca_path = tmp_path / f"{prefix}_ca.pem"
    leaf_path = tmp_path / f"{prefix}_leaf.pem"
    key_path = tmp_path / f"{prefix}_leaf.key"
    ca_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    leaf_path.write_bytes(leaf_cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    return ca_path, leaf_path, key_path


def _start_tls_mock_pg(cert_path, key_path):
    import socket
    import ssl
    import struct
    import threading

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(4)
    port = srv.getsockname()[1]

    def handle_one(raw_conn):
        tls_conn = None
        try:
            raw_conn.settimeout(5)
            hdr = raw_conn.recv(8)
            if len(hdr) == 8 and struct.unpack("!II", hdr)[1] == 80877103:
                raw_conn.sendall(b"S")
                tls_conn = ctx.wrap_socket(raw_conn, server_side=True)
                tls_conn.settimeout(5)
                startup = tls_conn.recv(4096)
                if startup:
                    # Minimal PostgreSQL AuthenticationOk + ReadyForQuery('I')
                    tls_conn.sendall(b"R\x00\x00\x00\x08\x00\x00\x00\x00Z\x00\x00\x00\x05I")
                    tls_conn.recv(1024)
        except OSError:
            pass
        finally:
            try:
                (tls_conn or raw_conn).close()
            except OSError:
                pass

    stop = threading.Event()

    def serve():
        srv.settimeout(0.5)
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=handle_one, args=(conn,), daemon=True).start()
        srv.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    return port, stop, t


def test_tls_verify_full_real_x509_certificates(tmp_path):
    """Genuine TLS X.509 handshake verification against a mock PostgreSQL SSL listener (replaces M-B)."""
    import psycopg

    ca_ok, leaf_ok, key_ok = _make_ephemeral_ca_and_leaf(tmp_path, "valid", dns_name="localhost", ip_san="127.0.0.1")
    ca_wrong, _, _ = _make_ephemeral_ca_and_leaf(tmp_path, "wrong", dns_name="localhost", ip_san="127.0.0.1")
    ca_exp, leaf_exp, key_exp = _make_ephemeral_ca_and_leaf(tmp_path, "expired", dns_name="localhost", ip_san="127.0.0.1", expired=True)
    ca_host, leaf_host, key_host = _make_ephemeral_ca_and_leaf(tmp_path, "mismatch", dns_name="other.example.com", ip_san=None)

    port_ok, stop_ok, t_ok = _start_tls_mock_pg(leaf_ok, key_ok)
    port_exp, stop_exp, t_exp = _start_tls_mock_pg(leaf_exp, key_exp)
    port_host, stop_host, t_host = _start_tls_mock_pg(leaf_host, key_host)
    try:
        # 1. Valid CA + matching host succeeds completely through PostgreSQL startup
        with psycopg.connect(f"postgresql://plsd_app:x@127.0.0.1:{port_ok}/postgres?sslmode=verify-full&sslrootcert={ca_ok}&connect_timeout=3") as conn:
            assert conn.info.status == psycopg.pq.ConnStatus.OK

        # 2. Wrong CA fails with certificate verification error
        with pytest.raises(psycopg.OperationalError, match=r"(?i)certificate verify failed"):
            psycopg.connect(f"postgresql://plsd_app:x@127.0.0.1:{port_ok}/postgres?sslmode=verify-full&sslrootcert={ca_wrong}&connect_timeout=3")

        # 3. Expired certificate signed by trusted CA fails verification
        with pytest.raises(psycopg.OperationalError, match=r"(?i)certificate.*expired|certificate verify failed"):
            psycopg.connect(f"postgresql://plsd_app:x@127.0.0.1:{port_exp}/postgres?sslmode=verify-full&sslrootcert={ca_exp}&connect_timeout=3")

        # 4. Hostname mismatch fails under verify-full (whereas verify-ca succeeds, proving verify-full is strictly enforced)
        with pytest.raises(psycopg.OperationalError, match=r"(?i)does not match|hostname|certificate verify failed"):
            psycopg.connect(f"postgresql://plsd_app:x@127.0.0.1:{port_host}/postgres?sslmode=verify-full&sslrootcert={ca_host}&connect_timeout=3")
        with psycopg.connect(f"postgresql://plsd_app:x@127.0.0.1:{port_host}/postgres?sslmode=verify-ca&sslrootcert={ca_host}&connect_timeout=3") as conn:
            assert conn.info.status == psycopg.pq.ConnStatus.OK

        # 5. Missing root cert fails closed under verify-full
        missing_ca = tmp_path / "does_not_exist.pem"
        with pytest.raises(psycopg.OperationalError, match=r"(?i)root certificate file"):
            psycopg.connect(f"postgresql://plsd_app:x@127.0.0.1:{port_ok}/postgres?sslmode=verify-full&sslrootcert={missing_ca}&connect_timeout=3")
    finally:
        for s in (stop_ok, stop_exp, stop_host):
            s.set()
        for t in (t_ok, t_exp, t_host):
            t.join(5)


def test_scrub_is_linear_time_under_adversarial_inputs_and_redacts_lc_fields():
    import time
    from app.observability import MAX_SCRUB_LEN, scrub

    adversarial = [
        '"password":"' + "\\" * 30,
        '"password":"' + "\\" * 39,
        '"password":"' + "\\" * 2000,
        '"password":"' + "\\" * 10000,
        '"password":"\\' * 500,
        "postgresql://user:" + ":" * 5000 + "@" * 5000 + "host/db",
        "failing row contains (" * 500 + "secret_row_data",
        'invalid percent-encoded token: "' + "a" * 20000,
        '{"password":"' + "s" * (MAX_SCRUB_LEN + 5000) + '"}',
    ]
    for sample in adversarial:
        t0 = time.perf_counter()
        out = scrub(sample)
        dt = time.perf_counter() - t0
        assert dt < 0.25, f"scrub took {dt:.3f}s on adversarial input of len {len(sample)}"
        assert len(out) <= MAX_SCRUB_LEN + 32

    # Verify truncated input never leaks unredacted tail
    tail_secret = "TAIL_SECRET_XYZ_987654"
    huge = "x" * (MAX_SCRUB_LEN + 100) + tail_secret
    assert tail_secret not in scrub(huge)

    # Verify L-C fields are redacted in text and JSON
    lc_samples = [
        ("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNzd29yZA=="),
        ('{"access_token": "tok_access_12345"}', "tok_access_12345"),
        ('{"csrf_token": "tok_csrf_67890"}', "tok_csrf_67890"),
        ('{"password_hash": "scrypt$32768$8$3$salt$hashval"}', "scrypt$32768$8$3$salt$hashval"),
        ("access_token=qs_access_123 csrf_token=qs_csrf_456 password_hash=scrypt$1$2$3$s$h", "qs_access_123"),
        ("access_token=qs_access_123 csrf_token=qs_csrf_456 password_hash=scrypt$1$2$3$s$h", "qs_csrf_456"),
        ("access_token=qs_access_123 csrf_token=qs_csrf_456 password_hash=scrypt$1$2$3$s$h", "scrypt$1$2$3$s$h"),
    ]
    for raw, secret in lc_samples:
        cleaned = scrub(raw)
        assert secret not in cleaned, f"L-C secret leaked in {cleaned!r}"
        assert "***" in cleaned
