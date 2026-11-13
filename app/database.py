"""Direct SQLAlchemy/PyMySQL persistence with SQLite development support."""
from contextlib import contextmanager
import json
import ssl
from sqlalchemy import Column, DateTime, Integer, MetaData, Table, create_engine, event, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from .config import get_settings, ROOT, normalize_database_url
from .models import Base

WRITE_LOCK_NAME = 'newswire-write'
MIGRATION_VERSION = 1
migration_metadata = MetaData()
schema_versions = Table(
    'newswire_schema_versions', migration_metadata,
    Column('version', Integer, primary_key=True),
    Column('applied_at', DateTime(timezone=False), nullable=False),
    mysql_engine='InnoDB', mysql_charset='utf8mb4',
)


def mysql_connection_options(url, production=False):
    """Translate common provider/mysql2 SSL DSN options into a verified context.

    A provider's JSON `ssl={"rejectUnauthorized":true}` is not a PyMySQL query
    parameter. Parse it once, remove TLS options from the URL, and pass a native
    SSLContext. TLS verification is enabled by default; production cannot disable
    TLS/certificate or hostname verification. No connection is opened here.
    """
    query = dict(url.query)
    tls_keys = {'ssl', 'ssl_mode', 'ssl-mode', 'ssl_ca', 'ssl_cert', 'ssl_key',
                'ssl_check_hostname', 'ssl_verify_cert', 'ssl_verify_identity'}
    supplied = {key: query.pop(key) for key in tls_keys if key in query}
    try:
        if any(not isinstance(value, str) for value in supplied.values()):
            raise ValueError
        enabled, verify, hostname = True, True, True
        ca, cert, key = supplied.get('ssl_ca'), supplied.get('ssl_cert'), supplied.get('ssl_key')
        if 'ssl' in supplied:
            raw = supplied['ssl']
            options = json.loads(raw) if raw[:1] in {'{', '[', '"'} or raw in {'true', 'false', 'null'} else raw
            if isinstance(options, dict):
                if set(options) - {'rejectUnauthorized'}:
                    raise ValueError
                if 'rejectUnauthorized' in options:
                    if not isinstance(options['rejectUnauthorized'], bool):
                        raise ValueError
                    verify = options['rejectUnauthorized']
            elif options is True or str(options).lower() in {'true', '1', 'required'}:
                enabled = True
            elif options is False or str(options).lower() in {'false', '0', 'disabled'}:
                enabled = False
            else:
                raise ValueError
        mode = supplied.get('ssl_mode', supplied.get('ssl-mode', 'VERIFY_IDENTITY')).upper().replace('-', '_')
        if mode not in {'DISABLED', 'REQUIRED', 'VERIFY_CA', 'VERIFY_IDENTITY'}:
            raise ValueError
        if mode == 'DISABLED':
            enabled = False
        elif mode == 'REQUIRED':
            verify, hostname = False, False
        elif mode == 'VERIFY_CA':
            hostname = False
        for option, kind in [('ssl_check_hostname', 'hostname'), ('ssl_verify_identity', 'hostname'), ('ssl_verify_cert', 'verify')]:
            if option in supplied:
                value = supplied[option].lower()
                if value not in {'true', 'false', '1', '0'}:
                    raise ValueError
                if kind == 'hostname':
                    hostname = value in {'true', '1'}
                else:
                    verify = value in {'true', '1'}
        if not verify:
            hostname = False
        if production and not (enabled and verify and hostname):
            raise ValueError
        args = {'charset': 'utf8mb4', 'connect_timeout': 10}
        if enabled:
            context = ssl.create_default_context(cafile=ca)
            context.check_hostname = hostname
            if not verify:
                context.verify_mode = ssl.CERT_NONE
            if cert:
                context.load_cert_chain(cert, key)
            elif key:
                raise ValueError
            args['ssl'] = context
        return url.set(query=query), args
    except Exception:
        raise RuntimeError('Invalid MySQL TLS configuration; production requires verified TLS') from None


def build_engine(settings):
    """Build an engine without connecting or revealing its credentials."""
    url = make_url(normalize_database_url(settings.database_url))
    sqlite = url.get_backend_name() == 'sqlite'
    if settings.production and sqlite:
        raise RuntimeError('Production requires the project-managed MySQL database; SQLite is development/demo only')
    kwargs = {
        'pool_pre_ping': True, 'pool_recycle': 300, 'hide_parameters': True,
        'json_serializer': lambda value: json.dumps(value, ensure_ascii=False),
    }
    if sqlite:
        if url.database and url.database != ':memory:' and not url.database.startswith('file:'):
            file = ROOT / url.database
            file.parent.mkdir(parents=True, exist_ok=True)
            url = url.set(database=str(file))
        kwargs['connect_args'] = {'check_same_thread': False, 'timeout': 30}
    else:
        url, args = mysql_connection_options(url, settings.production)
        kwargs.update(pool_size=2, max_overflow=2, isolation_level='READ COMMITTED', connect_args=args)
    try:
        result = create_engine(url, **kwargs)
    except ImportError:
        raise RuntimeError('Install PyMySQL 1.x to use the MySQL database') from None
    except Exception:
        raise RuntimeError('Database engine configuration is invalid; check server-side settings') from None
    if sqlite:
        @event.listens_for(result, 'connect')
        def sqlite_pragmas(connection, record):
            cursor = connection.cursor()
            try:
                cursor.execute('PRAGMA foreign_keys=ON')
                cursor.execute('PRAGMA journal_mode=WAL')
                cursor.execute('PRAGMA busy_timeout=30000')
            finally:
                cursor.close()
    return result


settings = get_settings()
engine = build_engine(settings)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db():
    """Create local tables only; deployed MySQL must already be migrated."""
    if engine.dialect.name == 'sqlite':
        Base.metadata.create_all(engine)
        return
    try:
        with engine.connect() as connection:
            version = connection.scalar(select(schema_versions.c.version).where(schema_versions.c.version == MIGRATION_VERSION).limit(1))
            if version != MIGRATION_VERSION:
                raise RuntimeError
            for table in Base.metadata.sorted_tables:
                connection.execute(select(*table.columns).limit(1)).close()
    except Exception:
        raise RuntimeError(
            'MySQL database is unavailable or not migrated; run scripts/migrate_demo.py '
            'and check server-side connectivity/permissions'
        ) from None


@contextmanager
def write_lock(session):
    """Pin GET_LOCK/RELEASE_LOCK to one physical connection across commit.

    A Session normally returns its connection to the pool at commit. Binding it
    temporarily to an external connection keeps the advisory lock owned until
    RELEASE_LOCK runs. End any prior clean read transaction first, then refresh
    identities in caller SELECTs. Never silently commit unrelated pending changes.
    """
    bind = session.get_bind()
    if bind.dialect.name == 'sqlite':
        yield
        return
    if session.new or session.dirty or session.deleted:
        raise RuntimeError('Write operation requires a clean session before acquiring the database lock')
    session.rollback()
    previous_bind = session.bind
    with bind.connect() as connection:
        acquired = False
        session.bind = connection
        try:
            acquired = connection.scalar(text('SELECT GET_LOCK(:name, :timeout)'), {'name': WRITE_LOCK_NAME, 'timeout': 30}) == 1
            connection.commit()  # GET_LOCK is connection-scoped, not transaction-scoped.
            if not acquired:
                raise RuntimeError('Database write lock timed out; retry the operation')
            yield
        finally:
            try:
                session.rollback()
                if acquired:
                    released = connection.scalar(text('SELECT RELEASE_LOCK(:name)'), {'name': WRITE_LOCK_NAME})
                    connection.commit()
                    if released != 1:
                        connection.invalidate()
                        raise RuntimeError('Database write lock cleanup failed; connection discarded')
            except Exception:
                connection.invalidate()  # Physical close releases a lock even on cleanup failure.
                raise
            finally:
                session.bind = previous_bind


def acquire_write_lock(session):
    """Compatibility helper; use write_lock as a context manager for MySQL."""
    if session.get_bind().dialect.name != 'sqlite':
        raise RuntimeError('MySQL writes must use the connection-scoped write_lock context manager')


def get_db():
    with SessionLocal() as session:
        yield session
