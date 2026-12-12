# Oficina Demo — sistema de ordens de serviço

Sistema web para oficina mecânica: entrada do veículo → ordem de serviço (peças, mão de obra,
laudo, pagamento) → impressão em A4. Esta é uma **versão de demonstração com dados fictícios**
de um sistema que roda em produção numa oficina real; nenhum dado, nome ou marca real está
neste repositório.

## Telas

> _Capturas de tela em breve._
>
> `docs/img/painel.png` · `docs/img/os.png` · `docs/img/impressao.png`

## Funcionalidades

- Painel com as OS na oficina, filtros por status e total a receber.
- Entrada rápida: digitou a placa, o sistema puxa veículo e cliente já cadastrados.
- OS com fluxo de status (Entrada → Em andamento → Concluída → Entregue, ou Cancelada),
  peças e serviços, desconto, forma de pagamento e trava de edição após entregue e paga.
- Numeração de OS que nunca reaproveita número excluído.
- Cadastro de clientes e veículos com histórico de OS.
- Comprovantes de compra das peças anexados à OS, com leitura automática opcional (OCR).
- Impressão da OS em A4.
- Login por usuário e senha; só o administrador cria usuários. Proteção CSRF em todos os
  formulários e bloqueio de 15 minutos após 5 senhas erradas.

## Como rodar

### Docker (mais rápido)

```bash
docker compose up --build
```

Abra http://localhost:8000 e entre com uma das contas de demonstração:

| Usuário     | Senha      | Perfil                                  |
|-------------|------------|-----------------------------------------|
| `admin`     | `demo1234` | administrador (cria usuários)           |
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

## Modo demonstração

- `seed.py` só roda com `DEMO_MODE=1` e só num banco sem usuários (seguro rodar a cada boot).
- As contas criadas pelo seed ficam marcadas como `demo` no banco e **só entram enquanto
  `DEMO_MODE` estiver ligado**. Desligou a variável, o login delas é recusado e as sessões
  abertas caem. Contas criadas normalmente não são afetadas.
- A tela de login mostra as credenciais apenas no modo demonstração.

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

## Decisões

- **Dinheiro em centavos (`int`)**, nunca `float`; parser próprio para o formato brasileiro
  (`1.730,00`), com `CHECK` no banco contra valores negativos.
- **SQLite e SQL direto**: um arquivo só, backup é copiar o arquivo; a oficina tem um
  servidor pequeno (Raspberry Pi) e poucos usuários simultâneos. Anexos ficam como BLOB pelo
  mesmo motivo.
- **Sem ORM e sem framework de front**: o sistema tem poucas tabelas e telas; menos
  dependências para manter num aparelho que fica anos sem atualização.
- **OCR local e opcional**: nada de dados de clientes saindo para APIs externas, e a
  ausência do Tesseract nunca quebra o fluxo.
- **Segurança básica sem bibliotecas extras**: CSRF por token na sessão comparado com
  `hmac.compare_digest`, cookies `HttpOnly`/`SameSite=Lax`, tipo de arquivo detectado pelo
  conteúdo (não pelo nome) e limite de tamanho por upload.
- **Contas de demonstração isoladas por flag no banco** em vez de um usuário especial no
  código: o mesmo binário serve para demo e para uso real.

## Estrutura

```
app.py        rotas, autenticação, OCR
db.py         esquema SQLite e regras de dinheiro/numeração
seed.py       dados fictícios e contas de demonstração
templates/    telas (Jinja2)
static/       CSS e logo genérica
tests/        testes pytest
```
