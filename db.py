"""Acesso ao banco Postgres (Neon) via psycopg 3.

- get_conn(): abre uma conexão nova (padrão em ambiente serverless).
- init_once(): cria o schema (idempotente) e roda o seed se o banco estiver vazio.
"""
import os
import psycopg
from psycopg.rows import dict_row

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")

# Nomes de variável usados pelas integrações Vercel/Neon, em ordem de preferência.
# A integração nativa Neon cria DATABASE_URL; a de "Vercel Postgres" cria POSTGRES_URL.
_ENV_KEYS = (
    "DATABASE_URL",
    "POSTGRES_URL",
    "DATABASE_URL_UNPOOLED",
    "POSTGRES_URL_NON_POOLING",
    "POSTGRES_PRISMA_URL",
)

_initialized = False


def database_url():
    """Retorna (url, nome_da_variavel) da primeira variável de ambiente encontrada."""
    for key in _ENV_KEYS:
        val = os.environ.get(key)
        if val:
            return val, key
    return None, None


def get_conn():
    """Abre uma conexão com o Postgres, com linhas como dicionários."""
    url, _ = database_url()
    if not url:
        raise RuntimeError(
            "Nenhuma variável de conexão encontrada (procuradas: "
            + ", ".join(_ENV_KEYS)
            + "). No Vercel, confirme a integração do banco; localmente veja o .env.example."
        )
    return psycopg.connect(url, row_factory=dict_row)


def init_once():
    """Cria as tabelas (se não existirem) e popula dados de exemplo uma única vez."""
    global _initialized
    if _initialized:
        return
    with open(SCHEMA_PATH, encoding="utf-8") as fh:
        script = fh.read()
    # Remove comentários "-- ..." antes de dividir por ";" (um ';' dentro de um
    # comentário quebraria o split ingênuo).
    import re
    script = re.sub(r"--[^\n]*", "", script)
    with get_conn() as conn, conn.cursor() as cur:
        for stmt in script.split(";"):
            if stmt.strip():
                cur.execute(stmt)
    # Import tardio para evitar ciclo de importação.
    import seed
    seed.run()
    _initialized = True
