"""Popula o banco com lojas, produtos e estoque de exemplo (idempotente).

Só insere se a tabela de lojas estiver vazia, para não duplicar em cada cold start
do ambiente serverless.
"""
from db import get_conn

LOJAS = [
    ("MegaLoja Centro",    "01000-000", "Rua Direita, 100 - Centro, São Paulo/SP"),
    ("MegaLoja Zona Sul",  "04500-000", "Av. Santo Amaro, 2000 - São Paulo/SP"),
    ("MegaLoja Zona Norte","02000-000", "Av. Braz Leme, 500 - São Paulo/SP"),
    ("MegaLoja Campinas",  "13000-000", "Av. Francisco Glicério, 1200 - Campinas/SP"),
]

PRODUTOS = [
    ("FON-001", "Fone de Ouvido Bluetooth",   199.90),
    ("TEC-002", "Teclado Mecânico RGB",        349.00),
    ("MOU-003", "Mouse Gamer 16000 DPI",       179.90),
    ("MON-004", 'Monitor 24" Full HD',         899.00),
    ("HDM-005", "Cabo HDMI 2.1 (2m)",           49.90),
    ("WEB-006", "Webcam HD 1080p",             259.00),
    ("SSD-007", "SSD 1TB NVMe",                629.00),
    ("CAR-008", "Carregador USB-C 65W",        129.90),
]

# Estoque por loja e produto (por índice de PRODUTOS). Alguns zerados de propósito
# para demonstrar bloqueio de venda de item indisponível (UC03).
#            FON TEC MOU MON HDM WEB SSD CAR
ESTOQUE = {
    0: [     5,  3,  8,  2, 20,  0,  4,  10],  # Centro
    1: [     2,  0,  5,  1, 15,  3,  0,   7],  # Zona Sul
    2: [    10,  6,  0,  4,  8,  2,  6,   0],  # Zona Norte
    3: [     1,  1,  1,  0,  5,  1,  1,   1],  # Campinas (estoque baixo)
}


def run():
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) AS n FROM lojas")
        if cur.fetchone()["n"] > 0:
            return  # já populado

        loja_ids = []
        for nome, cep, endereco in LOJAS:
            cur.execute(
                "INSERT INTO lojas (nome, cep, endereco) VALUES (%s, %s, %s) RETURNING id",
                (nome, cep, endereco),
            )
            loja_ids.append(cur.fetchone()["id"])

        produto_ids = []
        for sku, nome, preco in PRODUTOS:
            cur.execute(
                "INSERT INTO produtos (sku, nome, preco) VALUES (%s, %s, %s) RETURNING id",
                (sku, nome, preco),
            )
            produto_ids.append(cur.fetchone()["id"])

        for li, loja_id in enumerate(loja_ids):
            for pi, produto_id in enumerate(produto_ids):
                cur.execute(
                    "INSERT INTO estoque (loja_id, produto_id, quantidade) VALUES (%s, %s, %s)",
                    (loja_id, produto_id, ESTOQUE[li][pi]),
                )

        cur.execute(
            "INSERT INTO config (chave, valor) VALUES ('clock_offset_seconds', '0') "
            "ON CONFLICT (chave) DO NOTHING"
        )
