"""Acesso ao banco Postgres (Neon) via psycopg 3.

- get_conn(): abre uma conexão nova (padrão em ambiente serverless).
- init_once(): cria o schema (idempotente) e roda o seed se o banco estiver vazio.
"""
import os
import psycopg
from psycopg.rows import dict_row

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")

_initialized = False


def get_conn():
    """Abre uma conexão com DATABASE_URL, com linhas como dicionários."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL não definida. Crie um banco Neon grátis e configure a variável "
            "de ambiente (veja o .env.example e o README)."
        )
    return psycopg.connect(url, row_factory=dict_row)


def init_once():
    """Cria as tabelas (se não existirem) e popula dados de exemplo uma única vez."""
    global _initialized
    if _initialized:
        return
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        script = fh.read()
    with get_conn() as conn, conn.cursor() as cur:
        for stmt in script.split(";"):
            if stmt.strip():
                cur.execute(stmt)
    # Import tardio para evitar ciclo de importação.
    import seed
    seed.run()
    _initialized = True
