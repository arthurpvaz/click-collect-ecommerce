# Sistema Click & Collect — MegaLoja Online (MVP)

MVP acadêmico do Sistema Click & Collect descrito no documento *Visão do Sistema*
(disciplina de Fundamentos de Engenharia de Software). Permite comprar online e retirar
em loja física, com controle de estoque por unidade, código único de retirada (QR Code),
fila de separação no tablet, notificações e cancelamento por prazo expirado.

- **Stack:** Python + Flask + Jinja2, banco **Postgres (Neon)**.
- **Deploy:** Vercel (runtime Python serverless).
- **Escopo:** casos de uso **UC01–UC13**. UC14 (Devolução na loja) e UC15 (Relatórios e
  indicadores) ficam para versão futura, conforme a Seção 4 do documento.
- **Sistemas externos simulados dentro do app:** Pagamentos (mock), Notificações (caixa de
  avisos visível), Estoque (tabela própria) e Temporizador (relógio simulado).

## Como rodar localmente

1. **Crie um banco Postgres grátis no [Neon](https://neon.tech)** e copie a *connection
   string* (use a opção *Pooled connection*).
2. Configure o ambiente:
   ```bash
   cp .env.example .env
   # edite .env e cole sua DATABASE_URL do Neon
   ```
3. Instale as dependências e rode:
   ```bash
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   python app.py
   ```
4. Acesse **http://localhost:5000**. Na primeira requisição o schema é criado e os dados
   de exemplo (lojas, produtos, estoque) são inseridos automaticamente.

## Como publicar no Vercel

1. Suba o projeto para um repositório Git (GitHub/GitLab) e **importe no Vercel**.
2. No painel do projeto no Vercel, adicione a integração **Neon Postgres** (Storage) — ela
   injeta a variável `DATABASE_URL` automaticamente. (Ou defina `DATABASE_URL` manualmente
   em *Settings → Environment Variables*.)
3. Faça o deploy. O `vercel.json` já configura o runtime Python (`api/index.py`) e inclui
   os templates/estáticos. O schema e o seed inicializam na primeira visita.

> Observação técnica: o Vercel é serverless e tem sistema de arquivos efêmero — por isso o
> MVP usa Postgres (Neon) em vez de um arquivo SQLite, que não persistiria entre requisições.

## Roteiro de demonstração (cada passo cita o caso de uso)

| Passo | O que fazer | Casos de uso |
|-------|-------------|--------------|
| 1 | Na home, buscar loja por **CEP** e escolher uma unidade | UC02, UC01 |
| 2 | Ver o estoque da loja em tempo real; itens sem estoque ficam bloqueados | UC03 |
| 3 | Escolher quantidades → **Checkout** → preencher dados → (opcional) autorizar terceiro → pagar | UC04, UC06 |
| 4 | Na página do pedido, ver **QR Code + código + prazo** e o status/histórico | UC05, UC07 |
| 5 | Em **Loja / Tablet → Fila de separação**, abrir o pedido e marcar itens como *separado* | UC08 |
| 6 | Marcar o pedido como **Pronto** → conferir aviso em **Notificações** | UC10, UC11 |
| 7 | Em **Balcão**, informar o código → retirada liberada. Repetir o código → recusado (uso único) | UC12 |
| 8 | Em outro pedido, marcar um item como **Em falta** → cliente decide substituir/remover/cancelar | UC09 |
| 9 | Em **Sistema → Temporizador**, *Forçar expiração* ou *Avançar tempo* → pedido cancelado + estorno + notificação | UC13 |

## Estrutura

```
app.py          Rotas Flask + filtros de template
services.py     Regras de domínio (pedidos, estoque, pagamento, notificações, prazo, QR)
db.py           Conexão Postgres (psycopg) + init idempotente
schema.sql      DDL (Postgres)
seed.py         Dados de exemplo (lojas, produtos, estoque)
api/index.py    Entrypoint do Vercel
vercel.json     Configuração de deploy
templates/      Telas (cliente, loja/tablet, balcão, notificações, temporizador)
static/style.css Estilo responsivo (acessível, alvos grandes p/ tablet)
static/icons/   Favicon e ícones do app (favicon.ico/.svg, PNGs, apple-touch, PWA 192/512, webmanifest)
```

## Mapeamento dos requisitos não funcionais (RNF)

- **Confiabilidade:** código de retirada de uso único; estoque conferido antes de finalizar;
  estoque por loja.
- **Rastreabilidade:** tabela `eventos` guarda o histórico de cada pedido.
- **Compatibilidade / Usabilidade:** layout responsivo com alvos grandes para tablet.
- **Acessibilidade:** HTML semântico, `label` em todos os campos, foco visível, bom contraste.
