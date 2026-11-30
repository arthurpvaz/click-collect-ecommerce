"""Sistema Click & Collect — MegaLoja Online (MVP acadêmico).

Aplicação Flask única, com três áreas de navegação:
  - Cliente  : comprar, acompanhar, autorizar terceiro (UC01–UC07).
  - Loja     : fila de separação, separar, item em falta, marcar pronto, balcão (UC08–UC12).
  - Sistema  : central de notificações e temporizador/expiração (UC11, UC13).

Escopo: UC01–UC13 (UC14 Devolução e UC15 Relatórios ficam para versão futura — Seção 4 do doc).
"""
import os
from datetime import datetime

from dotenv import load_dotenv
from flask import (Flask, abort, flash, redirect, render_template, request,
                   url_for)

load_dotenv()

import db
import services as svc

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-click-collect-mvp")


@app.before_request
def _ensure_db():
    if request.path in ("/health", "/favicon.ico"):
        return  # não dependem do init do banco
    db.init_once()


# --------------------------------------------------------------------------- #
# Filtros de template                                                          #
# --------------------------------------------------------------------------- #
@app.template_filter("brl")
def brl(valor):
    try:
        return "R$ " + f"{float(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "R$ 0,00"


@app.template_filter("dt")
def dt(valor):
    if not isinstance(valor, datetime):
        return valor
    return valor.astimezone(svc.FUSO).strftime("%d/%m/%Y %H:%M")


# Miniatura por categoria do produto (evita depender de hospedar imagens).
_EMOJIS = [
    ("fone", "🎧"), ("teclado", "⌨️"), ("mouse", "🖱️"), ("monitor", "🖥️"),
    ("hdmi", "🔌"), ("cabo", "🔌"), ("webcam", "📷"), ("câmera", "📷"),
    ("ssd", "💾"), ("hd", "💾"), ("carregador", "🔋"), ("bateria", "🔋"),
]


@app.template_filter("emoji")
def emoji(nome):
    n = (nome or "").lower()
    for chave, icone in _EMOJIS:
        if chave in n:
            return icone
    return "📦"


@app.template_filter("parcela")
def parcela(valor):
    """Valor de 1 de 10 parcelas sem juros (apenas apresentação, estilo e-commerce)."""
    try:
        return brl(float(valor) / 10)
    except (TypeError, ValueError):
        return brl(0)


STATUS_LABEL = {
    "recebido": "Recebido",
    "em_separacao": "Em separação",
    "pronto": "Pronto para retirada",
    "retirado": "Retirado",
    "cancelado": "Cancelado",
    "pendente": "Pendente",
    "separado": "Separado",
    "em_falta": "Em falta",
}
app.jinja_env.globals["STATUS_LABEL"] = STATUS_LABEL


@app.context_processor
def _inject():
    return {"hora_simulada": svc.hora_simulada()}


# --------------------------------------------------------------------------- #
# Cliente — catálogo, busca por CEP, loja, checkout (UC01–UC06)                #
# --------------------------------------------------------------------------- #
@app.route("/")
def index():
    cep = request.args.get("cep", "").strip()
    q = request.args.get("q", "").strip()
    lojas = svc.listar_lojas(cep or None)
    produtos = svc.catalogo(q or None)
    return render_template("index.html", lojas=lojas, cep=cep, q=q, produtos=produtos)


@app.route("/loja/<int:loja_id>")
def loja(loja_id):  # UC01 + UC03
    loja = svc.get_loja(loja_id)
    if not loja:
        abort(404)
    itens = svc.estoque_da_loja(loja_id)
    return render_template("loja.html", loja=loja, itens=itens)


@app.route("/checkout", methods=["POST"])
def checkout():  # UC04 (tela) — monta o resumo a partir do que foi escolhido na loja
    loja_id = int(request.form["loja_id"])
    loja = svc.get_loja(loja_id)
    if not loja:
        abort(404)
    selecionados = []
    for item in svc.estoque_da_loja(loja_id):
        qtd = request.form.get(f"qtd_{item['id']}", "0")
        qtd = int(qtd) if qtd.isdigit() else 0
        if qtd > 0:
            selecionados.append({**item, "qtd": qtd})
    if not selecionados:
        flash("Selecione ao menos um produto com quantidade.", "erro")
        return redirect(url_for("loja", loja_id=loja_id))
    total = sum(s["preco"] * s["qtd"] for s in selecionados)
    return render_template("checkout.html", loja=loja, itens=selecionados, total=total)


@app.route("/pedido/criar", methods=["POST"])
def criar_pedido():  # UC04 + UC05 + UC06
    loja_id = int(request.form["loja_id"])
    nome = request.form.get("cliente_nome", "").strip()
    email = request.form.get("cliente_email", "").strip()
    if not nome or not email:
        flash("Informe nome e e-mail.", "erro")
        return redirect(url_for("loja", loja_id=loja_id))

    itens = []
    for key, val in request.form.items():
        if key.startswith("qtd_") and val.isdigit() and int(val) > 0:
            itens.append({"produto_id": int(key[4:]), "qtd": int(val)})

    aprovar = request.form.get("pagamento") != "recusar"
    autorizado_nome = request.form.get("autorizado_nome", "").strip() or None
    autorizado_doc = request.form.get("autorizado_doc", "").strip() or None

    codigo, erro = svc.criar_pedido(
        loja_id, nome, email, itens,
        aprovar_pagamento=aprovar,
        autorizado_nome=autorizado_nome, autorizado_doc=autorizado_doc,
    )
    if erro:
        flash(erro, "erro")
        return redirect(url_for("loja", loja_id=loja_id))
    return redirect(url_for("pedido", codigo=codigo))


@app.route("/pedido/<codigo>")
def pedido(codigo):  # UC07 (+ UC05 QR, + UC09 decisão de item em falta)
    pedido = svc.get_pedido_por_codigo(codigo)
    if not pedido:
        abort(404)
    qr = svc.qr_svg(pedido["qr_token"])
    substitutos = (svc.produtos_disponiveis(pedido["loja_id"])
                   if pedido["tem_item_em_falta"] else [])
    return render_template("pedido.html", pedido=pedido, qr=qr, substitutos=substitutos)


@app.route("/pedido/<codigo>/item/<int:item_id>/decisao", methods=["POST"])
def decidir_falta(codigo, item_id):  # UC09
    pedido = svc.get_pedido_por_codigo(codigo)
    if not pedido:
        abort(404)
    acao = request.form.get("acao")
    substituto_id = request.form.get("substituto_id")
    substituto_id = int(substituto_id) if substituto_id and substituto_id.isdigit() else None
    erro = svc.decidir_item_falta(pedido["id"], item_id, acao, substituto_id)
    flash(erro or "Decisão registrada.", "erro" if erro else "ok")
    return redirect(url_for("pedido", codigo=codigo))


# --------------------------------------------------------------------------- #
# Loja / Tablet — separação (UC08, UC09, UC10)                                 #
# --------------------------------------------------------------------------- #
@app.route("/loja/fila")
def loja_fila():  # UC08
    loja_id = request.args.get("loja_id")
    loja_id = int(loja_id) if loja_id and loja_id.isdigit() else None
    pedidos = svc.fila_separacao(loja_id)
    lojas = svc.listar_lojas()
    return render_template("loja_fila.html", pedidos=pedidos, lojas=lojas, loja_id=loja_id)


@app.route("/loja/pedido/<int:pedido_id>")
def loja_pedido(pedido_id):  # UC08/UC09/UC10
    pedido = svc.get_pedido_por_id(pedido_id)
    if not pedido:
        abort(404)
    return render_template("loja_pedido.html", pedido=pedido)


@app.route("/loja/pedido/<int:pedido_id>/item/<int:item_id>/separar", methods=["POST"])
def separar_item(pedido_id, item_id):  # UC08
    svc.marcar_item_separado(item_id)
    return redirect(url_for("loja_pedido", pedido_id=pedido_id))


@app.route("/loja/pedido/<int:pedido_id>/item/<int:item_id>/falta", methods=["POST"])
def item_falta(pedido_id, item_id):  # UC09
    svc.marcar_item_em_falta(item_id)
    flash("Item sinalizado como em falta. Cliente notificado.", "ok")
    return redirect(url_for("loja_pedido", pedido_id=pedido_id))


@app.route("/loja/pedido/<int:pedido_id>/pronto", methods=["POST"])
def pedido_pronto(pedido_id):  # UC10
    erro = svc.marcar_pronto(pedido_id)
    flash(erro or "Pedido marcado como pronto. Cliente notificado.", "erro" if erro else "ok")
    return redirect(url_for("loja_pedido", pedido_id=pedido_id))


# --------------------------------------------------------------------------- #
# Balcão — validação de retirada (UC12)                                        #
# --------------------------------------------------------------------------- #
@app.route("/balcao", methods=["GET", "POST"])
def balcao():  # UC12
    resultado = None
    erro = None
    if request.method == "POST":
        resultado, erro = svc.validar_retirada(request.form.get("codigo"))
    return render_template("balcao.html", resultado=resultado, erro=erro)


# --------------------------------------------------------------------------- #
# Sistema — notificações (UC11) e temporizador (UC13)                          #
# --------------------------------------------------------------------------- #
@app.route("/notificacoes")
def notificacoes():  # UC11
    email = request.args.get("email", "").strip()
    itens = svc.listar_notificacoes(email or None)
    return render_template("notificacoes.html", notificacoes=itens, email=email)


@app.route("/admin")
def admin():
    return render_template("admin.html", pedidos=_pedidos_expiraveis())


def _pedidos_expiraveis():
    with db.get_conn() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT p.id, p.codigo, p.status, p.prazo_retirada, l.nome AS loja_nome "
            "FROM pedidos p JOIN lojas l ON l.id = p.loja_id "
            "WHERE p.status IN ('recebido','em_separacao','pronto') "
            "ORDER BY p.prazo_retirada"
        )
        return cur.fetchall()


@app.route("/admin/avancar-tempo", methods=["POST"])
def avancar_tempo():  # UC13
    horas = request.form.get("horas", "0")
    horas = int(horas) if horas.lstrip("-").isdigit() else 0
    cancelados = svc.avancar_tempo(horas)
    flash(f"Relógio avançado em {horas}h. Pedidos cancelados por expiração: {cancelados}.", "ok")
    return redirect(url_for("admin"))


@app.route("/admin/forcar-expiracao", methods=["POST"])
def forcar_expiracao():  # UC13
    pedido_id = int(request.form["pedido_id"])
    cancelados = svc.forcar_expiracao(pedido_id)
    flash(f"Expiração forçada. Pedidos cancelados: {cancelados}.", "ok")
    return redirect(url_for("admin"))


@app.route("/favicon.ico")
def favicon():
    return redirect(url_for("static", filename="icons/favicon.ico"))


@app.route("/health")
def health():
    """Diagnóstico de deploy: Python, qual variável de banco foi achada e se conecta.
    Não expõe a senha. Útil para depurar o 500 no Vercel.
    """
    import sys
    url, key = db.database_url()
    info = {
        "python": sys.version.split()[0],
        "db_env_var": key or "NENHUMA ENCONTRADA",
    }
    if url:
        try:
            with db.get_conn() as conn, conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                info["db_connect"] = "ok" if cur.fetchone()["ok"] == 1 else "falhou"
        except Exception as e:  # noqa: BLE001
            info["db_connect"] = f"ERRO: {type(e).__name__}: {e}"
    else:
        info["db_connect"] = "sem URL — configure a variável de ambiente"
    return info


@app.errorhandler(Exception)
def erro_geral(e):
    # Se SHOW_ERRORS estiver definido (ex.: no Vercel durante a depuração), mostra o
    # traceback real em vez de um 500 genérico. Remova a variável depois de resolver.
    if os.environ.get("SHOW_ERRORS"):
        import traceback
        return "<pre>" + traceback.format_exc() + "</pre>", 500
    raise e


@app.errorhandler(404)
def nao_encontrado(e):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(debug=True, port=5000)
