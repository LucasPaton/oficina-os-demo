# Oficina Demo: sistema de ordens de serviço

Sistema web para oficina mecânica. O fluxo vai da entrada do veículo à ordem de serviço (peças, mão de obra, laudo, pagamento) e termina na impressão em A4.

[![CI](https://github.com/LucasPaton/oficina-os-demo/actions/workflows/ci.yml/badge.svg)](https://github.com/LucasPaton/oficina-os-demo/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-SQLite-000000?logo=flask&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)

![Painel com os veículos na oficina](docs/img/painel.png)

## Sobre

Esta é uma **versão de demonstração, com dados fictícios**, de um sistema que desenvolvi e que roda em produção numa oficina real. Nenhum dado, nome ou marca real está neste repositório.

O sistema substitui as fichas de papel do atendimento:
- cadastra cliente e veículo pela placa;
- acompanha cada OS por status (Entrada, Em andamento, Concluída, Entregue);
- calcula totais e pagamentos;
- imprime a OS para o cliente assinar.

## Telas

| Ordem de serviço | Impressão em A4 |
|---|---|
| ![Tela de uma OS em andamento](docs/img/os.png) | ![OS pronta para imprimir ou salvar em PDF](docs/img/impressao.png) |

## Funcionalidades

- Painel com as OS na oficina, filtros por status e total a receber.
- Entrada rápida: digitou a placa, o sistema puxa veículo e cliente já cadastrados.
- OS com fluxo de status (Entrada → Em andamento → Concluída → Entregue, ou Cancelada),
  peças e serviços, desconto, forma de pagamento e trava dos itens após entregue e paga.
- Numeração de OS que nunca reaproveita número excluído.
- Cadastro de clientes e veículos com histórico de OS.
- Comprovantes de compra das peças anexados à OS, com leitura automática opcional (OCR).
- Impressão da OS em A4.
- Login por usuário e senha; só o administrador cria usuários, altera os dados da oficina e exclui OS. Proteção CSRF em todos os
  formulários e bloqueio de 15 minutos após 5 senhas erradas.

## Arquitetura

```mermaid
flowchart LR
    B["Navegador<br/>HTML + CSS, sem build"] -->|"HTTP, formularios com token CSRF"| W["Waitress"]
    W --> F["app.py<br/>Flask: rotas, sessao, CSRF, OCR"]
    F --> T["templates Jinja2<br/>telas e impressao A4"]
    F --> D["db.py<br/>esquema, dinheiro em centavos, numeracao"]
    D --> S[("SQLite<br/>oficina.db, anexos em BLOB")]
    F -.->|"subprocesso, opcional"| O["Tesseract OCR"]
    F -.-> P["Pillow<br/>amplia e comprime imagens"]
```

- `app.py` concentra as rotas dentro de uma fábrica `criar_app(caminho_db)`, o que permite que cada teste suba o app com um banco próprio.
- Uma conexão SQLite por requisição fica em `flask.g`; `after_request` dá `commit` e `teardown_appcontext` fecha. Se a rota lançar exceção, o commit não acontece e a requisição inteira é desfeita.
- `db.py` não conhece o Flask: esquema, parser de valores em reais, totais e numeração de OS são funções puras ou recebem a conexão, e são testadas direto.
- O OCR roda como subprocesso do Tesseract; se o executável não existir, a função devolve um aviso e o fluxo segue sem resumo automático.

## Modelo de dados

Sete tabelas, criadas por `db.py` com `CREATE TABLE IF NOT EXISTS` a cada conexão (sem ferramenta de migração) e com `PRAGMA foreign_keys=ON`, que no SQLite vem desligado por padrão.

```mermaid
erDiagram
    CLIENTE ||--o{ VEICULO : "dono atual"
    CLIENTE ||--o{ OS : "dono na data da OS"
    VEICULO ||--o{ OS : "atendido em"
    OS ||--o{ OS_ITEM : "CASCADE"
    OS ||--o{ OS_NOTA : "CASCADE"

    CLIENTE {
        int id PK
        text nome
        text telefone
        text cpf_cnpj
        text email
        text endereco
    }
    VEICULO {
        int id PK
        int cliente_id FK
        text placa UK "so letras e numeros, maiusculas"
        text marca
        text modelo
        text ano
        text combustivel
    }
    OS {
        int id PK
        int numero UK "numero exibido, nunca reaproveitado"
        int veiculo_id FK
        int cliente_id FK
        text status "Entrada, Em andamento, Concluida, Entregue, Cancelada"
        text entrada "data ISO"
        int km
        text problema
        text laudo
        int desconto "centavos, CHECK maior ou igual a 0"
        text forma_pgto
        int pago "0 ou 1"
        text pago_em
    }
    OS_ITEM {
        int id PK
        int os_id FK
        text tipo "CHECK peca ou servico"
        text descricao
        real qtd "CHECK maior que 0"
        int valor_unit "centavos, CHECK maior ou igual a 0"
    }
    OS_NOTA {
        int id PK
        int os_id FK
        text arquivo "nome gerado pelo sistema"
        text texto "resumo digitado ou lido por OCR"
        blob dados "arquivo comprimido"
    }
    USUARIO {
        int id PK
        text nome UK "COLLATE NOCASE"
        text senha "hash werkzeug"
        int admin
        int demo
    }
    CONFIG {
        text chave PK
        text valor
    }
```

- **`os.cliente_id` separado de `veiculo.cliente_id`:** o veículo aponta para o dono atual e a OS guarda quem era o dono quando o carro entrou. Se o carro for vendido, as OS antigas continuam no nome do cliente antigo.
- **`numero` separado do `id`:** o `id` é interno; o número impresso vem de `config.ultimo_numero`, que só cresce, então excluir a OS 0042 não faz a próxima reusar 0042.
- **`config` como chave-valor:** guarda dados da oficina, número inicial, último número e a chave de sessão gerada no primeiro boot.
- **Totais não são gravados:** peças, mão de obra, subtotal e total são calculados a partir de `os_item` e `desconto` em `db.totais`, então não existe total desatualizado.

## Fluxo da ordem de serviço

```mermaid
stateDiagram-v2
    [*] --> Entrada: entrada pela placa
    Entrada --> EmAndamento: Iniciar servico
    EmAndamento --> Concluida: Concluir servico
    Concluida --> Entregue: Marcar como entregue
    Entrada --> Cancelada
    EmAndamento --> Cancelada
    Concluida --> Cancelada
    Entregue --> Travada: marcada como paga
    Travada --> Entregue: desmarca pago ou muda status
    note right of Travada
        itens nao podem ser
        incluidos, editados ou excluidos
    end note
```

Os botões da tela seguem o caminho `Entrada → Em andamento → Concluída → Entregue` (mapa `PROXIMO` em `app.py`), mas o servidor só exige que o status pertença à lista; quem precisar corrigir um status escolhe outro no formulário da OS.

```mermaid
sequenceDiagram
    actor A as Atendente
    participant E as Tela de entrada
    participant F as app.py
    participant DB as SQLite
    A->>E: digita a placa
    E->>F: GET /api/placa/PLACA
    F->>DB: SELECT veiculo e cliente pela placa normalizada
    F-->>E: JSON com veiculo e cliente, ou 404
    E-->>A: formulario preenchido
    A->>F: POST /entrada com csrf
    F->>F: guarda confere token CSRF e sessao
    alt mesmo cliente pelo nome
        F->>DB: UPDATE cliente
    else carro mudou de dono ou cliente novo
        F->>DB: INSERT cliente
    end
    F->>DB: UPDATE ou INSERT veiculo, campo vazio nao apaga dado
    F->>DB: proximo_numero le e grava config.ultimo_numero
    F->>DB: INSERT os com o numero reservado
    F->>DB: COMMIT no after_request
    F-->>A: redireciona para /os/NUMERO
```

Depois da entrada, a OS recebe itens (peça ou serviço), comprovantes, laudo, desconto e pagamento, e é impressa em `/os/<numero>/imprimir`.

## Detalhes de implementação

- **Dinheiro como inteiro:** valores entram por `parse_brl`, que aceita `1.730,00`, `1730`, `1730,5` e `1730.50` e devolve centavos; `fmt_brl` faz o caminho inverso. O total do item é `int(qtd * valor_unit + 0.5)`, arredondado uma vez por item.

  ```python
  # 1.730,00 | 1730 | 1730,5 | 1730.50  (ponto seguido de 3 dígitos é milhar)
  _BRL = re.compile(r"^(?:(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?|(\d+)\.(\d{1,2}))$")

  def parse_brl(texto):
      t = (texto or "").replace("R$", "").replace(" ", "")
      m = _BRL.match(t)
      if not m:
          raise ValueError(f"Valor inválido: {texto!r}")
      reais, cent = (m[1].replace(".", ""), m[2]) if m[1] else (m[3], m[4])
      return int(reais) * 100 + int((cent or "0").ljust(2, "0"))
  ```

- **Regras repetidas no banco e na aplicação:** o formulário recusa desconto maior que o subtotal, e alterar ou excluir um item também é recusado se o desconto passar a estourar o novo subtotal. O banco tem `CHECK` para desconto e valor não negativos, quantidade positiva e tipo de item.
- **Numeração na mesma transação da OS:** `proximo_numero` grava `ultimo_numero` na mesma conexão e no mesmo commit do `INSERT` da OS; se a criação falhar, o número não é consumido, e a `UNIQUE` em `os.numero` barra duplicata.
- **Painel sem N+1:** `totais_por_os` busca os itens de todas as OS listadas com um único `SELECT ... WHERE os_id IN (?, ?, ...)` e soma em Python; contagens por status saem de `GROUP BY status`.
- **SQL à mão, sempre parametrizado:** valores vão por `?`. Os helpers `insert` e `update` montam só os nomes de coluna, e esses nomes vêm de listas fixas no código (`CAMPOS_CLI`, `CAMPOS_VEI`), nunca do formulário.
- **Upload validado pelo conteúdo:** `_tipo_arquivo` lê os bytes iniciais (JPEG, PNG, WEBP, PDF); o lote inteiro é validado antes de gravar qualquer arquivo; o OCR roda na imagem original e depois o Pillow comprime antes de salvar.
- **Chave de acesso da NF-e conferida:** o resumo do OCR só aceita a chave de 44 dígitos se o dígito verificador (módulo 11) bater.

## Segurança

- Senhas com `generate_password_hash` / `check_password_hash` do Werkzeug; usuário com 3 a 30 caracteres e senha com pelo menos 6.
- Token CSRF por sessão (`secrets.token_hex`) exigido em todo POST e comparado com `hmac.compare_digest`; sem token, a resposta é 400.
- Sessão renovada no login (`session.clear()` e novo token CSRF), cookie `HttpOnly` e `SameSite=Lax`.
- Bloqueio de 15 minutos após 5 senhas erradas, por IP + usuário, para que alguém errando de outro aparelho não tranque o usuário legítimo.
- Só administrador cria usuários, altera os dados da oficina e o número inicial em `/config` e exclui OS (`403` para os demais; usuário comum continua trocando a própria senha); `/primeiro-acesso` só funciona com o banco sem usuários e depois redireciona para o painel.
- Chave da sessão por `OFICINA_SECRET` ou gerada com `secrets.token_hex(32)` e guardada no banco.
- Anexos servidos com o tipo detectado no envio, `X-Content-Type-Options: nosniff` e nome de arquivo gerado pelo sistema.
- Contas de demonstração só entram com `DEMO_MODE` ligado, e sessões demo caem quando a variável é desligada.
- Contas de demonstração não trocam a senha nem excluem OS, clientes ou veículos (aviso na tela), para que um visitante não tranque os demais fora.

## Limitações conhecidas

- **Permissões em dois níveis:** administrador e usuário comum. Fora `/config`, criação de usuários e exclusão de OS, o usuário comum pode tudo (inclusive excluir cliente e veículo sem OS).
- **Demo pública:** as contas demo ainda editam e criam dados (OS, clientes, dados da oficina); o estado só volta ao original recriando o volume.
- **Trava parcial:** em OS entregue e paga o servidor bloqueia só os itens; laudo, desconto, status e comprovantes continuam editáveis (é assim que se destrava).
- **Transições de status livres:** qualquer status da lista é aceito, sem validar a sequência.
- **Bloqueio de login em memória:** zera quando o serviço reinicia e vale por processo, o que basta com um processo do Waitress.
- **Listas sem paginação:** o painel mostra as 200 OS mais recentes do filtro e o total a receber é somado em Python.
- **Anexos como BLOB:** mantém o backup em um arquivo só, mas o banco cresce com as fotos; acima de alguns GB vale mover para disco.
- **Esquema sem migrações:** `CREATE TABLE IF NOT EXISTS` não altera tabela existente; mudar uma coluna exige script manual.
- **SQLite e concorrência:** um escritor por vez. Serve para uma oficina com poucos usuários, não para várias unidades no mesmo banco.

## Como rodar

### Docker (mais rápido)

```bash
docker compose up --build
```

Abra http://localhost:8000 e entre com uma das contas de demonstração:

| Usuário     | Senha      | Perfil                                  |
|-------------|------------|-----------------------------------------|
| `admin`     | `demo1234` | administrador (usuários, `/config`, excluir OS) |
| `atendente` | `demo1234` | usuário comum                           |

O `compose.yaml` liga `DEMO_MODE=1`; na primeira subida o `seed.py` cria clientes, veículos e
OS fictícias em vários status. O banco fica no volume `dados`.

Para incluir o OCR na imagem: `docker compose build --build-arg COM_OCR=1`.

### Local (Python 3.12)

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt          # Windows: .venv\Scripts\pip
DEMO_MODE=1 .venv/bin/python seed.py               # PowerShell: $env:DEMO_MODE=1
DEMO_MODE=1 .venv/bin/python app.py                # http://localhost:8000
```

Sem `DEMO_MODE` e sem seed, o primeiro acesso pede para criar o administrador.

### Testes

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

São 21 testes de ponta a ponta com o cliente de teste do Flask, cada um com um banco SQLite temporário: login e bloqueio, CSRF, permissão de admin (`/config`, exclusão de OS, criação de usuários), criação de OS, status, totais, trava dos itens, numeração sem reaproveitamento, seed, modo demonstração, OCR ausente e parser de valores. A CI roda os testes e depois faz o build da imagem Docker com um smoke test em `/login`.

## Modo demonstração

- `seed.py` só roda com `DEMO_MODE=1` e só num banco sem usuários (seguro rodar a cada boot).
- As contas criadas pelo seed ficam marcadas como `demo` no banco e **só entram enquanto
  `DEMO_MODE` estiver ligado**. Desligou a variável, o login delas é recusado e as sessões
  abertas caem. Contas criadas normalmente não são afetadas.
- A tela de login mostra as credenciais apenas no modo demonstração.
- Com a sessão de uma conta demo, troca de senha e exclusão de OS, cliente e veículo são recusadas com o aviso "Modo demonstração: ... desativadas".

## Leitura automática de notas (opcional)

Ao anexar a foto ou o PDF digitalizado de uma nota fiscal, o sistema tenta ler o texto com o
[Tesseract](https://github.com/tesseract-ocr/tesseract) e monta um resumo (loja, CNPJ, número,
total, chave de acesso conferida pelo dígito verificador). **Sem o Tesseract instalado, tudo
funciona igual**: o arquivo é anexado e o sistema avisa que o resumo deve ser digitado.

- Linux: `sudo apt install tesseract-ocr tesseract-ocr-por`
- Windows: `winget install UB-Mannheim.TesseractOCR` (+ `por.traineddata` na pasta `tessdata/`)

Variáveis: `OFICINA_TESSERACT` (caminho do executável), `OFICINA_OCR_PSM` (modo de leitura).

## Configuração

| Variável         | Padrão       | Uso                                             |
|------------------|--------------|-------------------------------------------------|
| `OFICINA_DB`     | `oficina.db` | caminho do banco SQLite                         |
| `OFICINA_SECRET` | gerada       | chave da sessão (sem ela, é gerada e salva no banco) |
| `DEMO_MODE`      | desligado    | habilita seed e contas de demonstração          |

## Stack

- **Python 3.12 + Flask** (rotas e templates Jinja2), servido por **Waitress**.
- **SQLite** com SQL escrito à mão (sem ORM).
- **Tesseract** via subprocesso para OCR, **Pillow** para ampliar prints e comprimir fotos.
- HTML + CSS puros, sem framework de front-end nem JavaScript de build.
- **pytest**, **Docker** e **GitHub Actions** (testes + build e smoke test da imagem).

## Decisões técnicas

- **Dinheiro em centavos (`int`) em vez de `float`:** parser próprio para o formato brasileiro (`1.730,00`) e `CHECK` no banco contra valores negativos. Custo: converter na entrada e na saída de toda tela.
- **SQLite e SQL direto em vez de PostgreSQL com ORM:** um arquivo só, backup é copiar o arquivo; a oficina tem um servidor pequeno (Raspberry Pi) e poucos usuários simultâneos. Anexos ficam como BLOB pelo mesmo motivo. Custo: um escritor por vez e nenhuma ferramenta de migração.
- **Sem ORM e sem framework de front:** o sistema tem poucas tabelas e telas; menos dependências para manter num aparelho que fica anos sem atualização. Custo: SQL e HTML repetidos em alguns pontos.
- **Uma transação por requisição:** commit no `after_request` em vez de commits espalhados pelas rotas. Custo: uma rota longa (OCR de vários arquivos) segura o lock de escrita até terminar.
- **OCR local e opcional:** nada de dados de clientes saindo para APIs externas, e a ausência do Tesseract nunca quebra o fluxo. Custo: leitura pior que a de serviços pagos; o resumo sempre pede revisão.
- **Segurança básica sem bibliotecas extras:** CSRF por token na sessão comparado com `hmac.compare_digest`, cookies `HttpOnly`/`SameSite=Lax`, tipo de arquivo detectado pelo conteúdo (não pelo nome) e limite de tamanho por upload. Custo: código próprio para manter, em vez de Flask-WTF e Flask-Login.
- **Contas de demonstração isoladas por flag no banco** em vez de um usuário especial no código: o mesmo binário serve para demo e para uso real.

## Estrutura do projeto

```
app.py        rotas, autenticação, OCR
db.py         esquema SQLite e regras de dinheiro/numeração
seed.py       dados fictícios e contas de demonstração
templates/    telas (Jinja2)
static/       CSS e logo genérica
tests/        testes pytest
```

## Autor

Lucas Paton · [LinkedIn](https://www.linkedin.com/in/lucas-paton-120620268) · [GitHub](https://github.com/LucasPaton)
