# Resumo do projeto

Versão pública de demonstração do sistema de OS, com marca e dados fictícios.
Publicado em https://github.com/LucasPaton/oficina-os-demo (CI com testes e build Docker).

## O que foi construído

- **App** (`app.py`, `db.py`, `templates/`, `static/style.css`): mesma arquitetura e regras do
  sistema original (Flask + SQLite + OCR opcional), com a marca trocada para **"Oficina Demo"**
  e logo genérica nova em SVG (`static/logo.svg`, chave inglesa branca em fundo laranja).
- **Modo demonstração**:
  - coluna `usuario.demo` no banco; `db.criar_usuario(..., demo=True)`;
  - login de conta demo é recusado sem `DEMO_MODE=1`, e uma sessão demo aberta cai quando a
    variável é desligada;
  - a tela de login mostra as credenciais só no modo demonstração;
  - sessões de conta demo não trocam a senha nem excluem OS, clientes ou veículos (aviso na tela).
- **Permissões**: coluna `usuario.admin`. Só o administrador cria usuários, altera os dados da
  oficina e o número inicial em `/config` e exclui OS; os demais recebem 403 (a própria senha
  continua liberada).
- **Seed** (`seed.py`): 6 clientes fictícios (5 pessoas e 1 empresa), 7 veículos, 8 OS cobrindo
  os 5 status (Entrada, Em andamento, Concluída, Entregue, Cancelada), com itens, pagas e a
  receber; dados da oficina fictícios (CNPJ zerado, e-mails `example.com`, telefones
  `(11) 90000-xxxx`). Só roda com `DEMO_MODE=1` e só num banco sem usuários.
  Contas: `admin` / `demo1234` (administrador) e `atendente` / `demo1234` (comum).
- **OCR opcional**: código do original mantido; sem Tesseract o anexo é salvo e aparece o aviso
  para digitar o resumo (coberto por teste). Na imagem Docker o Tesseract entra só com
  `--build-arg COM_OCR=1`.
- **Testes** (`tests/test_app.py`, 21 testes): autenticação (redirecionamento, senha errada e
  bloqueio, sair, CSRF), permissão (usuário comum recebe 403 ao criar usuário, em `/config` e ao excluir OS; admin consegue),
  criar OS, mudar status, itens e totais, trava de OS entregue e paga, numeração sem
  reaproveitar, seed, modo demo (contas, sessão, troca de senha e exclusão bloqueadas), OCR ausente, parser de valores.
- **Docker**: `Dockerfile` (python:3.12-slim, usuário sem root, banco em `/data`, roda o seed e
  sobe o waitress) e `compose.yaml` (porta 8000, `DEMO_MODE=1`, volume `dados`).
- **CI** (`.github/workflows/ci.yml`): job de testes e job que constrói a imagem, sobe o container
  e confere que a tela de login responde em modo demonstração.
- **README.md** em PT-BR: o que é, capturas de tela (`docs/img/`), arquitetura, como rodar, modo demo, OCR,
  variáveis, stack e decisões.

## O que ficou de fora (de propósito)

- Banco, backups, `.env`, segredos, `deploy/` (hosts reais), configuração local do editor, logo,
  favicon, ícones e manifest do original: nada disso foi copiado.
- Testes e arquivos de OCR do original (`tests/*_real_ocr.txt`, chave de acesso e CNPJ reais,
  nomes e placas de clientes): os testes foram reescritos do zero com dados inventados.
  Por isso a demo tem menos testes de OCR que o original (os parsers de nota e de print de
  compra estão no código, mas sem teste com texto real).
- `db.migrar` (migração de anexos de versões antigas) e o design doc/plano em `docs/`: só
  faziam sentido para o banco de produção.
- Reset automático da demo: as contas demo ainda criam e editam dados; voltar ao estado
  original exige recriar o volume.

## Decisões

- Copiei o código do original em vez de reescrever: é o que demonstra o trabalho real, e as
  alterações ficaram pequenas (marca, logo, modo demo, remoção de `migrar`).
- Contas demo marcadas no banco (`demo=1`) em vez de usuário especial no código: o mesmo app
  serve para demo e uso real, e desligar `DEMO_MODE` desativa só essas contas.
- `seed.py` idempotente (ignora banco com usuários) para poder rodar a cada boot do container.
- `requirements.txt` só com o necessário em produção; `pytest` foi para `requirements-dev.txt`.
- O README diz que a demo vem de um sistema em uso numa oficina real, sem nome nem local.
  O placeholder de nota em `templates/os.html` citava uma sigla de estado; troquei por
  "Autopeças Exemplo".

## Comandos e resultados

```
> python -m venv .venv
> .venv/Scripts/pip install -r requirements.txt -r requirements-dev.txt
> .venv/Scripts/python -m pytest -q
.....................                                                       [100%]
21 passed
```

Smoke local (banco temporário fora do repo):

```
> python seed.py
seed.py só roda com DEMO_MODE=1 (cria contas com senha pública).
> DEMO_MODE=1 python seed.py
Seed ok: 6 clientes, 8 OS, usuários admin/atendente (senha demo1234).
> DEMO_MODE=1 python seed.py
Banco já tem usuários; seed ignorado.
> DEMO_MODE=1 waitress-serve --listen=127.0.0.1:8765 --call app:criar_app
GET  /login                 -> 200, mostra "Modo demonstração"
POST /login admin/demo1234  -> 302
GET  /?status=todas         -> 200, lista as OS do seed
GET  /os/3                  -> 200
GET  /os/3/imprimir         -> 200
GET  /static/logo.svg       -> 200
```

Também abri o painel no navegador logado como `admin`: 5 OS na oficina, R$ 2.640,00 a receber.

**Não verificado localmente:** `docker build` / `docker compose up` (Docker não está instalado
nesta máquina). O job `docker` do CI faz o build e o smoke test do container quando a branch for
enviada ao GitHub.

Varredura antes do commit (fora de `.venv` e `.git`), sem ocorrências: nome e domínio da
oficina real, nomes de pessoas, placa, telefone, CNPJ e chave de acesso que estavam no projeto
original (a lista de termos não foi gravada aqui de propósito). Busca por IPs:

```
grep -rnoE "([0-9]{1,3}\.){3}[0-9]{1,3}"   -> só 0.0.0.0 (endereço de bind em app.py e Dockerfile)
```
