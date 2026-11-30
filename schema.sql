-- Schema do Sistema Click & Collect (MegaLoja Online) — Postgres (Neon)
-- Todas as tabelas usam CREATE TABLE IF NOT EXISTS para init idempotente no serverless.

CREATE TABLE IF NOT EXISTS lojas (
    id       integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nome     text NOT NULL,
    cep      text NOT NULL,
    endereco text NOT NULL
);

CREATE TABLE IF NOT EXISTS produtos (
    id    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    sku   text UNIQUE NOT NULL,
    nome  text NOT NULL,
    preco numeric(10,2) NOT NULL,
    imagem_url text          -- opcional: URL de foto real (se vazio, usa ícone da categoria)
);

-- Migração aditiva para bancos já existentes (idempotente).
ALTER TABLE produtos ADD COLUMN IF NOT EXISTS imagem_url text;

-- Estoque por loja (UC03 / RNF: estoque em tempo real por unidade)
CREATE TABLE IF NOT EXISTS estoque (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    loja_id    integer NOT NULL REFERENCES lojas(id),
    produto_id integer NOT NULL REFERENCES produtos(id),
    quantidade integer NOT NULL DEFAULT 0,
    UNIQUE (loja_id, produto_id)
);

-- Pedido Click & Collect. status: recebido | em_separacao | pronto | retirado | cancelado
CREATE TABLE IF NOT EXISTS pedidos (
    id              integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo          text UNIQUE NOT NULL,          -- número do pedido (UC05)
    qr_token        text UNIQUE NOT NULL,          -- token do QR Code (UC05)
    codigo_usado    boolean NOT NULL DEFAULT false, -- uso único (RNF Confiabilidade / UC12)
    loja_id         integer NOT NULL REFERENCES lojas(id),
    cliente_nome    text NOT NULL,
    cliente_email   text NOT NULL,
    status          text NOT NULL DEFAULT 'recebido',
    prazo_retirada  timestamptz NOT NULL,          -- prazo máximo p/ retirada (UC05 / UC13)
    autorizado_nome text,                          -- terceiro autorizado (UC06)
    autorizado_doc  text,
    pago            boolean NOT NULL DEFAULT false,
    criado_em       timestamptz NOT NULL DEFAULT now()
);

-- Itens do pedido. status: pendente | separado | em_falta
CREATE TABLE IF NOT EXISTS pedido_itens (
    id         integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pedido_id  integer NOT NULL REFERENCES pedidos(id) ON DELETE CASCADE,
    produto_id integer NOT NULL REFERENCES produtos(id),
    nome       text NOT NULL,
    preco      numeric(10,2) NOT NULL,
    qtd        integer NOT NULL,
    status     text NOT NULL DEFAULT 'pendente'
);

-- Histórico de eventos do pedido (UC07 / RNF Rastreabilidade)
CREATE TABLE IF NOT EXISTS eventos (
    id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pedido_id integer NOT NULL REFERENCES pedidos(id) ON DELETE CASCADE,
    tipo      text NOT NULL,
    descricao text NOT NULL,
    criado_em timestamptz NOT NULL DEFAULT now()
);

-- Caixa de notificações do cliente (UC11 / Sistema de Notificações simulado)
CREATE TABLE IF NOT EXISTS notificacoes (
    id            integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pedido_id     integer REFERENCES pedidos(id) ON DELETE CASCADE,
    cliente_email text NOT NULL,
    tipo          text NOT NULL,
    mensagem      text NOT NULL,
    criado_em     timestamptz NOT NULL DEFAULT now()
);

-- Configuração simples (ex.: offset do relógio simulado p/ demonstrar UC13)
CREATE TABLE IF NOT EXISTS config (
    chave text PRIMARY KEY,
    valor text NOT NULL
);
