"""Lógica de domínio do Sistema Click & Collect.

Concentra as regras dos casos de uso UC01–UC13 e os "sistemas externos" simulados:
- Pagamentos: cobrar()/estornar() (mock, sempre aprova salvo quando pedido recusar).
- Notificações: notificar() grava numa caixa de avisos visível (UC11).
- Estoque: tabelas estoque/consultas (UC03).
- Temporizador: relógio simulado via offset em config (UC13).
"""
import io
import uuid
from datetime import datetime, timedelta, timezone

import segno

from db import get_conn

# Horário de Brasília como offset fixo (UTC-3). Evitamos zoneinfo/tzdata, que pode não
# existir no ambiente serverless do Vercel (causava 500 por falha de importação).
FUSO = timezone(timedelta(hours=-3))
PRAZO_HORAS = 48  # prazo padrão para retirada (UC05)

STATUS_ATIVO = ("recebido", "em_separacao", "pronto")  # pedidos ainda "abertos"


# --------------------------------------------------------------------------- #
# Relógio simulado (Temporizador do Sistema)                                   #
# --------------------------------------------------------------------------- #
def _get_offset(cur):
    cur.execute("SELECT valor FROM config WHERE chave = 'clock_offset_seconds'")
    row = cur.fetchone()
    return int(row["valor"]) if row else 0


def _agora(cur):
    """Hora 'atual' do sistema = relógio real + offset simulado (UTC-aware)."""
    return datetime.now(timezone.utc) + timedelta(seconds=_get_offset(cur))


def hora_simulada():
    with get_conn() as conn, conn.cursor() as cur:
        return _agora(cur)


# --------------------------------------------------------------------------- #
# Sistemas externos simulados                                                  #
# --------------------------------------------------------------------------- #
def cobrar(valor, aprovar=True):
    """Pagamentos (mock). Retorna True se aprovado."""
    return bool(aprovar)


def estornar(cur, pedido):
    """Solicita estorno ao Sistema de Pagamentos (mock) e registra evento."""
    _evento(cur, pedido["id"], "estorno", "Estorno solicitado ao Sistema de Pagamentos.")


def notificar(cur, pedido, tipo, mensagem):
    """UC11 — grava uma notificação para o cliente e registra no histórico."""
    cur.execute(
        "INSERT INTO notificacoes (pedido_id, cliente_email, tipo, mensagem) "
        "VALUES (%s, %s, %s, %s)",
        (pedido["id"], pedido["cliente_email"], tipo, mensagem),
    )
    _evento(cur, pedido["id"], "notificacao", f"Notificação enviada: {mensagem}")


def _evento(cur, pedido_id, tipo, descricao):
    cur.execute(
        "INSERT INTO eventos (pedido_id, tipo, descricao) VALUES (%s, %s, %s)",
        (pedido_id, tipo, descricao),
    )


# --------------------------------------------------------------------------- #
# Lojas e estoque (UC02, UC03)                                                 #
# --------------------------------------------------------------------------- #
def listar_lojas(cep=None):
    """UC02 — lista lojas; se CEP informado, prioriza match por prefixo (2 dígitos)."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM lojas ORDER BY nome")
        lojas = cur.fetchall()
    if cep:
        digitos = "".join(c for c in cep if c.isdigit())[:2]
        if digitos:
            prox = [l for l in lojas if "".join(c for c in l["cep"] if c.isdigit()).startswith(digitos)]
            if prox:
                return prox
    return lojas


def get_loja(loja_id):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM lojas WHERE id = %s", (loja_id,))
        return cur.fetchone()


def estoque_da_loja(loja_id):
    """UC03 — produtos da loja com disponibilidade em tempo real."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT p.id, p.sku, p.nome, p.preco, p.imagem_url, e.quantidade "
            "FROM produtos p JOIN estoque e ON e.produto_id = p.id "
            "WHERE e.loja_id = %s ORDER BY p.nome",
            (loja_id,),
        )
        return cur.fetchall()


# --------------------------------------------------------------------------- #
# Checkout / criação de pedido (UC04, UC05, UC06)                              #
# --------------------------------------------------------------------------- #
def _gera_codigo():
    return "CC-" + uuid.uuid4().hex[:8].upper()


def criar_pedido(loja_id, cliente_nome, cliente_email, itens, aprovar_pagamento=True,
                 autorizado_nome=None, autorizado_doc=None):
    """UC04 (+UC05, +UC06). itens = [{produto_id, qtd}].

    Valida estoque, cobra (mock), registra pedido, baixa estoque e gera código/prazo.
    Retorna (codigo, erro). Em caso de erro, codigo=None e erro é a mensagem.
    """
    if not itens:
        return None, "Selecione ao menos um produto."

    with get_conn() as conn, conn.cursor() as cur:
        # Carrega e valida estoque de cada item (UC03 / critério: não vender sem estoque).
        resolvidos = []
        for it in itens:
            cur.execute(
                "SELECT p.id, p.nome, p.preco, e.quantidade "
                "FROM produtos p JOIN estoque e ON e.produto_id = p.id "
                "WHERE e.loja_id = %s AND p.id = %s",
                (loja_id, it["produto_id"]),
            )
            row = cur.fetchone()
            if not row:
                return None, "Produto indisponível nesta loja."
            if it["qtd"] < 1:
                continue
            if row["quantidade"] < it["qtd"]:
                return None, f"Estoque insuficiente para {row['nome']} (disponível: {row['quantidade']})."
            resolvidos.append({**row, "qtd": it["qtd"]})

        if not resolvidos:
            return None, "Selecione ao menos um produto."

        # Pagamentos (mock) — UC04.
        valor_total = sum(r["preco"] * r["qtd"] for r in resolvidos)
        if not cobrar(valor_total, aprovar=aprovar_pagamento):
            return None, "Pagamento recusado. O pedido não foi criado."

        # UC05 — gera código único, token do QR e prazo de retirada.
        codigo = _gera_codigo()
        qr_token = uuid.uuid4().hex
        prazo = _agora(cur) + timedelta(hours=PRAZO_HORAS)

        cur.execute(
            "INSERT INTO pedidos (codigo, qr_token, loja_id, cliente_nome, cliente_email, "
            "status, prazo_retirada, autorizado_nome, autorizado_doc, pago) "
            "VALUES (%s, %s, %s, %s, %s, 'recebido', %s, %s, %s, true) RETURNING *",
            (codigo, qr_token, loja_id, cliente_nome, cliente_email, prazo,
             autorizado_nome or None, autorizado_doc or None),
        )
        pedido = cur.fetchone()

        for r in resolvidos:
            cur.execute(
                "INSERT INTO pedido_itens (pedido_id, produto_id, nome, preco, qtd) "
                "VALUES (%s, %s, %s, %s, %s)",
                (pedido["id"], r["id"], r["nome"], r["preco"], r["qtd"]),
            )
            # Baixa de estoque (UC04).
            cur.execute(
                "UPDATE estoque SET quantidade = quantidade - %s "
                "WHERE loja_id = %s AND produto_id = %s",
                (r["qtd"], loja_id, r["id"]),
            )

        _evento(cur, pedido["id"], "pedido", "Pedido recebido e pagamento confirmado.")
        if autorizado_nome:
            _evento(cur, pedido["id"], "autorizacao",
                     f"Retirada autorizada para terceiro: {autorizado_nome}.")
        return codigo, None


# --------------------------------------------------------------------------- #
# Consulta de pedidos (UC07)                                                   #
# --------------------------------------------------------------------------- #
def get_pedido_por_codigo(codigo):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM pedidos WHERE codigo = %s", (codigo,))
        return _hidratar(cur, cur.fetchone())


def get_pedido_por_id(pedido_id):
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM pedidos WHERE id = %s", (pedido_id,))
        return _hidratar(cur, cur.fetchone())


def _hidratar(cur, pedido):
    """Anexa itens, eventos, loja e flags derivadas ao dicionário do pedido."""
    if not pedido:
        return None
    cur.execute("SELECT * FROM pedido_itens WHERE pedido_id = %s ORDER BY id", (pedido["id"],))
    pedido["itens"] = cur.fetchall()
    cur.execute("SELECT * FROM eventos WHERE pedido_id = %s ORDER BY id", (pedido["id"],))
    pedido["eventos"] = cur.fetchall()
    cur.execute("SELECT * FROM lojas WHERE id = %s", (pedido["loja_id"],))
    pedido["loja"] = cur.fetchone()
    pedido["total"] = sum(i["preco"] * i["qtd"] for i in pedido["itens"]
                          if i["status"] != "em_falta")
    pedido["tem_item_em_falta"] = any(i["status"] == "em_falta" for i in pedido["itens"])
    return pedido


# --------------------------------------------------------------------------- #
# QR Code (UC05 / UC12)                                                        #
# --------------------------------------------------------------------------- #
def qr_svg(dado):
    import re
    buff = io.BytesIO()
    segno.make(dado, error="m").save(buff, kind="svg", scale=4, border=2, dark="#17594a")
    svg = buff.getvalue().decode("utf-8")
    # segno gera o <svg> com width/height fixos e SEM viewBox; sem viewBox o CSS
    # width:100% não escala (o QR fica no canto e parece descentralizado). Injeta o
    # viewBox a partir das dimensões para o SVG escalar e centralizar corretamente.
    m = re.search(r'<svg[^>]*?width="(\d+(?:\.\d+)?)"[^>]*?height="(\d+(?:\.\d+)?)"', svg)
    if m and "viewBox" not in svg:
        svg = svg.replace("<svg ", f'<svg viewBox="0 0 {m.group(1)} {m.group(2)}" ', 1)
    return svg


# --------------------------------------------------------------------------- #
# Separação na loja / tablet (UC08, UC09, UC10)                                #
# --------------------------------------------------------------------------- #
def fila_separacao(loja_id=None):
    """UC08 — pedidos aguardando separação/preparo."""
    with get_conn() as conn, conn.cursor() as cur:
        sql = ("SELECT p.*, l.nome AS loja_nome FROM pedidos p JOIN lojas l ON l.id = p.loja_id "
               "WHERE p.status IN ('recebido', 'em_separacao')")
        params = []
        if loja_id:
            sql += " AND p.loja_id = %s"
            params.append(loja_id)
        sql += " ORDER BY p.criado_em"
        cur.execute(sql, params)
        pedidos = cur.fetchall()
        for p in pedidos:
            cur.execute(
                "SELECT count(*) FILTER (WHERE status='separado') AS sep, count(*) AS tot "
                "FROM pedido_itens WHERE pedido_id = %s",
                (p["id"],),
            )
            c = cur.fetchone()
            p["separados"], p["total_itens"] = c["sep"], c["tot"]
        return pedidos


def marcar_item_separado(item_id):
    """UC08 — marca um item como separado e move o pedido para 'em_separacao'."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM pedido_itens WHERE id = %s", (item_id,))
        item = cur.fetchone()
        if not item or item["status"] == "em_falta":
            return
        cur.execute("UPDATE pedido_itens SET status = 'separado' WHERE id = %s", (item_id,))
        cur.execute(
            "UPDATE pedidos SET status = 'em_separacao' "
            "WHERE id = %s AND status = 'recebido'",
            (item["pedido_id"],),
        )
        _evento(cur, item["pedido_id"], "separacao", f"Item separado: {item['nome']}.")


def marcar_item_em_falta(item_id):
    """UC09 — funcionário sinaliza item em falta; notifica o cliente e ajusta o estoque."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM pedido_itens WHERE id = %s", (item_id,))
        item = cur.fetchone()
        if not item:
            return
        cur.execute("UPDATE pedido_itens SET status = 'em_falta' WHERE id = %s", (item_id,))
        cur.execute("SELECT * FROM pedidos WHERE id = %s", (item["pedido_id"],))
        pedido = cur.fetchone()
        # Ajuste de estoque: o item não estava fisicamente disponível (zera no estoque).
        cur.execute(
            "UPDATE estoque SET quantidade = 0 WHERE loja_id = %s AND produto_id = %s",
            (pedido["loja_id"], item["produto_id"]),
        )
        _evento(cur, pedido["id"], "item_falta", f"Item em falta na separação: {item['nome']}.")
        notificar(cur, pedido, "item_falta",
                  f"O item '{item['nome']}' está em falta. Escolha substituir, remover ou cancelar o pedido.")


def decidir_item_falta(pedido_id, item_id, acao, substituto_id=None):
    """UC09 — decisão do cliente sobre um item em falta: remover | substituir | cancelar."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM pedido_itens WHERE id = %s AND pedido_id = %s",
                    (item_id, pedido_id))
        item = cur.fetchone()
        cur.execute("SELECT * FROM pedidos WHERE id = %s", (pedido_id,))
        pedido = cur.fetchone()
        if not item or not pedido or item["status"] != "em_falta":
            return "Ação indisponível para este item."

        if acao == "remover":
            cur.execute("DELETE FROM pedido_itens WHERE id = %s", (item_id,))
            _evento(cur, pedido_id, "item_falta", f"Cliente removeu o item em falta: {item['nome']}.")
            estornar(cur, pedido)
            cur.execute("SELECT count(*) AS n FROM pedido_itens WHERE pedido_id = %s", (pedido_id,))
            if cur.fetchone()["n"] == 0:
                _cancelar(cur, pedido, motivo="Pedido sem itens após remoção.")
                return None
            return None

        if acao == "substituir":
            if not substituto_id:
                return "Escolha um produto substituto."
            cur.execute(
                "SELECT p.id, p.nome, p.preco, e.quantidade FROM produtos p "
                "JOIN estoque e ON e.produto_id = p.id WHERE e.loja_id = %s AND p.id = %s",
                (pedido["loja_id"], substituto_id),
            )
            sub = cur.fetchone()
            if not sub or sub["quantidade"] < item["qtd"]:
                return "Produto substituto sem estoque suficiente."
            cur.execute(
                "UPDATE pedido_itens SET produto_id=%s, nome=%s, preco=%s, status='pendente' "
                "WHERE id = %s",
                (sub["id"], sub["nome"], sub["preco"], item_id),
            )
            cur.execute(
                "UPDATE estoque SET quantidade = quantidade - %s "
                "WHERE loja_id = %s AND produto_id = %s",
                (item["qtd"], pedido["loja_id"], sub["id"]),
            )
            _evento(cur, pedido_id, "item_falta",
                    f"Item '{item['nome']}' substituído por '{sub['nome']}'.")
            return None

        if acao == "cancelar":
            _cancelar(cur, pedido, motivo="Cliente cancelou após item em falta.")
            return None

        return "Ação inválida."


def marcar_pronto(pedido_id):
    """UC10 — marca pedido como pronto (todos os itens disponíveis separados) e notifica."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM pedidos WHERE id = %s", (pedido_id,))
        pedido = cur.fetchone()
        if not pedido or pedido["status"] not in ("recebido", "em_separacao"):
            return "Pedido não está em separação."
        cur.execute(
            "SELECT count(*) AS n FROM pedido_itens "
            "WHERE pedido_id = %s AND status = 'em_falta'",
            (pedido_id,),
        )
        if cur.fetchone()["n"] > 0:
            return "Há item em falta aguardando decisão do cliente."
        cur.execute(
            "SELECT count(*) AS n FROM pedido_itens "
            "WHERE pedido_id = %s AND status = 'pendente'",
            (pedido_id,),
        )
        if cur.fetchone()["n"] > 0:
            return "Ainda há itens pendentes de separação."
        cur.execute(
            "SELECT count(*) AS n FROM pedido_itens "
            "WHERE pedido_id = %s AND status = 'separado'",
            (pedido_id,),
        )
        if cur.fetchone()["n"] == 0:
            return "Nenhum item disponível para retirada."
        cur.execute("UPDATE pedidos SET status = 'pronto' WHERE id = %s", (pedido_id,))
        _evento(cur, pedido_id, "status", "Pedido pronto para retirada.")
        notificar(cur, pedido, "pronto",
                  f"Seu pedido {pedido['codigo']} está pronto para retirada! "
                  f"Apresente o código no balcão.")
        return None


# --------------------------------------------------------------------------- #
# Balcão / retirada (UC12)                                                     #
# --------------------------------------------------------------------------- #
def validar_retirada(codigo_ou_token):
    """UC12 — valida o código apresentado e libera a mercadoria (uso único)."""
    chave = (codigo_ou_token or "").strip()
    if not chave:
        return None, "Informe o código de retirada."
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT * FROM pedidos WHERE codigo = %s OR qr_token = %s",
            (chave, chave),
        )
        pedido = cur.fetchone()
        if not pedido:
            return None, "Código não encontrado."
        if pedido["codigo_usado"] or pedido["status"] == "retirado":
            return None, "Este código já foi utilizado. (Uso único)"
        if pedido["status"] == "cancelado":
            return None, "Pedido cancelado — não pode ser retirado."
        if pedido["status"] != "pronto":
            return None, "Pedido ainda não está pronto para retirada."
        cur.execute(
            "UPDATE pedidos SET status = 'retirado', codigo_usado = true WHERE id = %s",
            (pedido["id"],),
        )
        _evento(cur, pedido["id"], "retirada", "Retirada validada no balcão. Mercadoria entregue.")
        return _hidratar(cur, _reload(cur, pedido["id"])), None


def _reload(cur, pedido_id):
    cur.execute("SELECT * FROM pedidos WHERE id = %s", (pedido_id,))
    return cur.fetchone()


# --------------------------------------------------------------------------- #
# Temporizador / cancelamento por prazo (UC13)                                 #
# --------------------------------------------------------------------------- #
def _cancelar(cur, pedido, motivo):
    """Cancela um pedido: devolve estoque dos itens não retirados, estorna e notifica."""
    cur.execute(
        "SELECT * FROM pedido_itens WHERE pedido_id = %s AND status IN ('pendente','separado')",
        (pedido["id"],),
    )
    for item in cur.fetchall():
        cur.execute(
            "UPDATE estoque SET quantidade = quantidade + %s "
            "WHERE loja_id = %s AND produto_id = %s",
            (item["qtd"], pedido["loja_id"], item["produto_id"]),
        )
    cur.execute("UPDATE pedidos SET status = 'cancelado' WHERE id = %s", (pedido["id"],))
    _evento(cur, pedido["id"], "cancelamento", motivo)
    estornar(cur, pedido)
    notificar(cur, pedido, "cancelado",
              f"Seu pedido {pedido['codigo']} foi cancelado. {motivo} O valor será estornado.")


def processar_expiracoes():
    """UC13 — cancela pedidos cujo prazo já passou (segundo o relógio simulado)."""
    with get_conn() as conn, conn.cursor() as cur:
        agora = _agora(cur)
        cur.execute(
            "SELECT * FROM pedidos WHERE status IN ('recebido','em_separacao','pronto') "
            "AND prazo_retirada < %s",
            (agora,),
        )
        expirados = cur.fetchall()
        for pedido in expirados:
            _cancelar(cur, pedido, motivo="Prazo de retirada expirado.")
        return len(expirados)


def avancar_tempo(horas):
    """Soma horas ao relógio simulado e processa expirações (Temporizador do Sistema)."""
    with get_conn() as conn, conn.cursor() as cur:
        offset = _get_offset(cur) + int(horas) * 3600
        cur.execute(
            "INSERT INTO config (chave, valor) VALUES ('clock_offset_seconds', %s) "
            "ON CONFLICT (chave) DO UPDATE SET valor = EXCLUDED.valor",
            (str(offset),),
        )
    return processar_expiracoes()


def forcar_expiracao(pedido_id):
    """Coloca o prazo de um pedido no passado (para demonstrar o UC13 na hora)."""
    with get_conn() as conn, conn.cursor() as cur:
        agora = _agora(cur)
        cur.execute(
            "UPDATE pedidos SET prazo_retirada = %s "
            "WHERE id = %s AND status IN ('recebido','em_separacao','pronto')",
            (agora - timedelta(hours=1), pedido_id),
        )
    return processar_expiracoes()


# --------------------------------------------------------------------------- #
# Notificações (UC11)                                                          #
# --------------------------------------------------------------------------- #
def listar_notificacoes(email=None):
    with get_conn() as conn, conn.cursor() as cur:
        if email:
            cur.execute(
                "SELECT n.*, p.codigo FROM notificacoes n LEFT JOIN pedidos p ON p.id = n.pedido_id "
                "WHERE n.cliente_email = %s ORDER BY n.id DESC",
                (email,),
            )
        else:
            cur.execute(
                "SELECT n.*, p.codigo FROM notificacoes n LEFT JOIN pedidos p ON p.id = n.pedido_id "
                "ORDER BY n.id DESC LIMIT 100"
            )
        return cur.fetchall()


def produtos_disponiveis(loja_id):
    """Produtos com estoque > 0 na loja (usado para substituição de item em falta)."""
    with get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT p.id, p.nome, p.preco, e.quantidade FROM produtos p "
            "JOIN estoque e ON e.produto_id = p.id "
            "WHERE e.loja_id = %s AND e.quantidade > 0 ORDER BY p.nome",
            (loja_id,),
        )
        return cur.fetchall()


def catalogo(q=None):
    """Catálogo geral de produtos para a vitrine (home), com nº de lojas com estoque.

    Opcionalmente filtra por termo de busca no nome (UC de vitrine; apoia UC01–UC03).
    """
    with get_conn() as conn, conn.cursor() as cur:
        sql = (
            "SELECT p.id, p.sku, p.nome, p.preco, p.imagem_url, "
            "count(*) FILTER (WHERE e.quantidade > 0) AS lojas_disp "
            "FROM produtos p LEFT JOIN estoque e ON e.produto_id = p.id "
        )
        params = []
        if q:
            sql += "WHERE p.nome ILIKE %s "
            params.append(f"%{q}%")
        sql += "GROUP BY p.id, p.sku, p.nome, p.preco, p.imagem_url ORDER BY p.nome"
        cur.execute(sql, params)
        return cur.fetchall()
