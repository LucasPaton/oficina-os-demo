<p align="center"><img src="docs/banner.svg" width="100%" alt="Oficina OS: ordens de serviço, clientes e financeiro de uma oficina"></p>

<p align="center">
  <a href="https://github.com/LucasPaton/oficina-os-demo/actions/workflows/ci.yml"><img src="https://github.com/LucasPaton/oficina-os-demo/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/Python_3.12-1F2937?style=flat-square&logo=python&logoColor=F97316" alt="Python 3.12">
  <img src="https://img.shields.io/badge/Flask-1F2937?style=flat-square&logo=flask&logoColor=F97316" alt="Flask">
  <img src="https://img.shields.io/badge/SQLite-1F2937?style=flat-square&logo=sqlite&logoColor=F97316" alt="SQLite">
  <img src="https://img.shields.io/badge/Docker_Compose-1F2937?style=flat-square&logo=docker&logoColor=F97316" alt="Docker Compose">
</p>

**Troca as fichas de papel da oficina por um fluxo digital: da entrada do veículo à OS impressa para o cliente assinar.**
Peças, mão de obra, laudo, pagamento e comprovantes ficam na mesma ordem de serviço, com dinheiro em centavos e impressão em A4.
Sobe com `docker compose up --build` e já vem com dados fictícios e contas de demonstração.

**[Telas](#telas) · [Arquitetura](#arquitetura) · [Como rodar](#como-rodar) · [Detalhes técnicos](docs/detalhes-tecnicos.md)**

![Painel com os veículos na oficina, totais por status e valor a receber](docs/img/painel.png)

## Visão geral

Esta é uma **versão de demonstração, com dados fictícios**, de um sistema que desenvolvi e que roda em produção numa oficina real. Nenhum dado, nome ou marca real está neste repositório.

O sistema substitui as fichas de papel do atendimento:
- cadastra cliente e veículo pela placa;
- acompanha cada OS por status (Entrada, Em andamento, Concluída, Entregue);
- calcula totais e pagamentos;
- imprime a OS para o cliente assinar.

### Telas

| Ordem de serviço | Impressão em A4 |
|---|---|
| ![Tela de uma OS em andamento](docs/img/os.png) | ![OS pronta para imprimir ou salvar em PDF](docs/img/impressao.png) |

### Funcionalidades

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

## O que o projeto demonstra

- **Regra de negócio real** modelada em SQL: fluxo de status, trava dos itens após entregue e paga, numeração que nunca reaproveita número.
- **Dinheiro sem `float`**: parser do formato brasileiro (`1.730,00`) para centavos e `CHECK` no banco.
- **Segurança sem biblioteca extra**: CSRF por token, bloqueio após senhas erradas, upload validado pelo conteúdo e perfis admin/comum.
- **OCR local e opcional** de notas fiscais, com chave de acesso conferida pelo dígito verificador.
- **Entrega simples**: Flask + Waitress num container, 21 testes de ponta a ponta e build da imagem no CI.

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

### Stack

- **Python 3.12 + Flask** (rotas e templates Jinja2), servido por **Waitress**.
- **SQLite** com SQL escrito à mão (sem ORM).
- **Tesseract** via subprocesso para OCR, **Pillow** para ampliar prints e comprimir fotos.
- HTML + CSS puros, sem framework de front-end nem JavaScript de build.
- **pytest**, **Docker** e **GitHub Actions** (testes + build e smoke test da imagem).

Modelo de dados, fluxo da OS, detalhes de implementação, segurança, modo demonstração, OCR e configuração: [docs/detalhes-tecnicos.md](docs/detalhes-tecnicos.md).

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


## Testes e CI

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

São 21 testes de ponta a ponta com o cliente de teste do Flask, cada um com um banco SQLite temporário: login e bloqueio, CSRF, permissão de admin (`/config`, exclusão de OS, criação de usuários), criação de OS, status, totais, trava dos itens, numeração sem reaproveitamento, seed, modo demonstração, OCR ausente e parser de valores. A CI roda os testes e depois faz o build da imagem Docker com um smoke test em `/login`.

## Decisões técnicas

- **Dinheiro em centavos (`int`) em vez de `float`:** parser próprio para o formato brasileiro (`1.730,00`) e `CHECK` no banco contra valores negativos. Custo: converter na entrada e na saída de toda tela.
- **SQLite e SQL direto em vez de PostgreSQL com ORM:** um arquivo só, backup é copiar o arquivo; a oficina tem um servidor pequeno (Raspberry Pi) e poucos usuários simultâneos. Anexos ficam como BLOB pelo mesmo motivo. Custo: um escritor por vez e nenhuma ferramenta de migração.
- **Sem ORM e sem framework de front:** o sistema tem poucas tabelas e telas; menos dependências para manter num aparelho que fica anos sem atualização. Custo: SQL e HTML repetidos em alguns pontos.
- **Uma transação por requisição:** commit no `after_request` em vez de commits espalhados pelas rotas. Custo: uma rota longa (OCR de vários arquivos) segura o lock de escrita até terminar.
- **OCR local e opcional:** nada de dados de clientes saindo para APIs externas, e a ausência do Tesseract nunca quebra o fluxo. Custo: leitura pior que a de serviços pagos; o resumo sempre pede revisão.
- **Segurança básica sem bibliotecas extras:** CSRF por token na sessão comparado com `hmac.compare_digest`, cookies `HttpOnly`/`SameSite=Lax`, tipo de arquivo detectado pelo conteúdo (não pelo nome) e limite de tamanho por upload. Custo: código próprio para manter, em vez de Flask-WTF e Flask-Login.
- **Contas de demonstração isoladas por flag no banco** em vez de um usuário especial no código: o mesmo binário serve para demo e para uso real.

## Limitações e próximos passos

- **Permissões em dois níveis:** administrador e usuário comum. Fora `/config`, criação de usuários e exclusão de OS, o usuário comum pode tudo (inclusive excluir cliente e veículo sem OS).
- **Demo pública:** as contas demo ainda editam e criam dados (OS, clientes, dados da oficina); o estado só volta ao original recriando o volume.
- **Trava parcial:** em OS entregue e paga o servidor bloqueia só os itens; laudo, desconto, status e comprovantes continuam editáveis (é assim que se destrava).
- **Transições de status livres:** qualquer status da lista é aceito, sem validar a sequência.
- **Bloqueio de login em memória:** zera quando o serviço reinicia e vale por processo, o que basta com um processo do Waitress.
- **Listas sem paginação:** o painel mostra as 200 OS mais recentes do filtro e o total a receber é somado em Python.
- **Anexos como BLOB:** mantém o backup em um arquivo só, mas o banco cresce com as fotos; acima de alguns GB vale mover para disco.
- **Esquema sem migrações:** `CREATE TABLE IF NOT EXISTS` não altera tabela existente; mudar uma coluna exige script manual.
- **SQLite e concorrência:** um escritor por vez. Serve para uma oficina com poucos usuários, não para várias unidades no mesmo banco.

## Autor

Lucas Paton · [LinkedIn](https://www.linkedin.com/in/lucas-paton-120620268) · [GitHub](https://github.com/LucasPaton)
