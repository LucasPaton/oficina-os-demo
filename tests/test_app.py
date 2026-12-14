import io

import db
import seed


def html(r):
    return r.get_data(as_text=True)


# ---------- autenticação ----------

def test_sem_login_redireciona(cli, app):
    from conftest import Cli
    anon = Cli(app.test_client())
    r = anon.get("/")
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")


def test_login_senha_errada_e_bloqueio(cli, app):
    from conftest import Cli
    c = Cli(app.test_client())
    for _ in range(5):
        assert "incorretos" in html(c.login("gerente", "errada"))
    assert c.login("gerente", "segredo1").status_code == 429  # bloqueado mesmo com a senha certa


def test_login_e_sair(cli, app):
    from conftest import Cli
    c = Cli(app.test_client())
    assert c.login("gerente", "segredo1").status_code == 302
    assert c.get("/").status_code == 200
    c.post("/sair")
    assert c.get("/").status_code == 302


def test_post_sem_csrf_recusado(cli):
    assert cli.raw_post("/entrada", {"placa": "AAA1B22", "nome": "X"}).status_code == 400


# ---------- permissões ----------

def test_usuario_comum_nao_cria_usuario(cli, app):
    from conftest import Cli
    cli.post("/usuarios", nome="balcao", senha="balcao123")
    c = Cli(app.test_client())
    assert c.login("balcao", "balcao123").status_code == 302
    assert c.post("/usuarios", nome="intruso", senha="intruso123").status_code == 403
    assert "Usuários" not in html(c.get("/config"))  # lista de usuários só para o admin
    assert c.login("intruso", "intruso123").status_code == 200  # não foi criado


def _comum(cli, app):
    from conftest import Cli
    cli.post("/usuarios", nome="balcao", senha="balcao123")
    c = Cli(app.test_client())
    c.login("balcao", "balcao123")
    return c


def test_usuario_comum_recebe_403_em_config_e_exclusao(cli_os, app):
    c = _comum(cli_os, app)
    assert c.post("/config", oficina_nome="Invadida").status_code == 403
    assert c.post("/config", numero_inicial="500").status_code == 403
    assert c.post("/os/1/excluir").status_code == 403
    assert "Invadida" not in html(c.get("/config")) and "Excluir esta OS" not in html(c.get("/os/1"))
    assert c.post("/config", senha_atual="balcao123", senha_nova="outra123").status_code == 302  # a própria senha pode


def test_admin_altera_config_e_exclui_os(cli_os):
    assert "Configurações salvas." in html(cli_os.post("/config", oficina_nome="Oficina Nova", follow=True))
    assert "OS 0001 excluída." in html(cli_os.post("/os/1/excluir", follow=True))


def test_admin_cria_usuario(cli):
    r = cli.post("/usuarios", nome="mecanico", senha="mecanico1", follow=True)
    assert "Usuário mecanico criado." in html(r)


# ---------- ordens de serviço ----------

def test_criar_os(cli):
    r = cli.post("/entrada", placa="tst-1a23", nome="Cliente Teste", problema="Freio")
    assert r.status_code == 302 and r.headers["Location"].endswith("/os/1")
    h = html(cli.get("/os/1"))
    assert "TST1A23" in h and "Cliente Teste" in h and "Entrada" in h


def test_entrada_exige_placa_e_nome(cli):
    assert "obrigatórios" in html(cli.post("/entrada", placa="", nome=""))


def test_mudar_status(cli_os):
    assert cli_os.post("/os/1/status", status="Em andamento").status_code == 302
    assert "Em andamento" in html(cli_os.get("/?status=Em andamento"))
    assert cli_os.post("/os/1/status", status="Inventado").status_code == 400


def test_itens_e_total(cli_os):
    cli_os.post("/os/1/item", tipo="peca", descricao="Vela", qtd="4", valor_unit="25,50")
    cli_os.post("/os/1/item", tipo="servico", descricao="Mão de obra", qtd="1", valor_unit="1.200,00")
    assert "1.302,00" in html(cli_os.get("/os/1"))


def test_os_entregue_e_paga_trava_itens(cli_os):
    cli_os.post("/os/1", status="Entregue", pago="1")
    assert cli_os.post("/os/1/item", tipo="peca", descricao="X", qtd="1", valor_unit="1").status_code == 409


def test_numero_de_os_nao_reaproveita(cli_os):
    cli_os.post("/os/1/excluir")
    r = cli_os.post("/entrada", placa="TST1A23", nome="Cliente Teste")
    assert r.headers["Location"].endswith("/os/2")


# ---------- modo demonstração ----------

def _semeia(app):
    con = db.conectar(app.config["DB"])
    seed.popular(con)
    con.close()


def test_seed_popula_varios_status(app):
    _semeia(app)
    con = db.conectar(app.config["DB"])
    status = {r[0] for r in con.execute("SELECT DISTINCT status FROM os")}
    assert status == {"Entrada", "Em andamento", "Concluída", "Entregue", "Cancelada"}
    assert con.execute("SELECT COUNT(*) FROM cliente").fetchone()[0] == len(seed.CLIENTES)


def test_conta_demo_so_entra_com_demo_mode(app, monkeypatch):
    from conftest import Cli
    _semeia(app)
    c = Cli(app.test_client())
    assert c.login("admin", seed.SENHA_DEMO).status_code == 200  # recusada sem DEMO_MODE
    monkeypatch.setenv("DEMO_MODE", "1")
    assert c.login("admin", seed.SENHA_DEMO).status_code == 302
    assert c.get("/").status_code == 200
    monkeypatch.delenv("DEMO_MODE")
    assert c.get("/").status_code == 302  # sessão demo cai quando o modo é desligado


def test_atendente_demo_nao_e_admin(app, monkeypatch):
    from conftest import Cli
    _semeia(app)
    monkeypatch.setenv("DEMO_MODE", "1")
    c = Cli(app.test_client())
    c.login("atendente", seed.SENHA_DEMO)
    assert c.post("/usuarios", nome="novo", senha="novo1234").status_code == 403


def test_modo_demo_bloqueia_senha_e_exclusao(app, monkeypatch):
    from conftest import Cli
    _semeia(app)
    monkeypatch.setenv("DEMO_MODE", "1")
    c = Cli(app.test_client())
    c.login("admin", seed.SENHA_DEMO)
    r = c.post("/config", senha_atual=seed.SENHA_DEMO, senha_nova="trocada1")
    assert "estão desativadas" in html(r)
    r = c.post("/os/1/excluir", follow=True)
    assert "estão desativadas" in html(r)
    con = db.conectar(app.config["DB"])
    assert con.execute("SELECT 1 FROM os WHERE numero=1").fetchone()
    con.close()
    c.post("/sair")
    assert c.login("admin", seed.SENHA_DEMO).status_code == 302  # senha continua a mesma


def test_login_mostra_credenciais_so_no_modo_demo(app, monkeypatch):
    from conftest import Cli
    _semeia(app)
    c = Cli(app.test_client())
    assert "demo1234" not in html(c.get("/login"))
    monkeypatch.setenv("DEMO_MODE", "1")
    assert "demo1234" in html(c.get("/login"))


# ---------- OCR opcional ----------

PNG_1PX = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                        "1f15c4890000000d49444154789c6360000002000154a24f5f0000000049454e44ae426082")


def test_ocr_sem_tesseract_degrada(cli_os):
    from app import ler_nota
    texto, erro = ler_nota(PNG_1PX, "png")
    assert texto is None and "Tesseract não instalado" in erro
    r = cli_os.c.post("/os/1/nota", data={"csrf": _csrf(cli_os), "arquivo": (io.BytesIO(PNG_1PX), "n.png")},
                      content_type="multipart/form-data", follow_redirects=True)
    assert r.status_code == 200 and "Tesseract não instalado" in html(r)


def _csrf(cli):
    with cli.c.session_transaction() as s:
        return s["csrf"]


# ---------- regras de dinheiro ----------

def test_parse_e_formata_brl():
    assert db.parse_brl("1.730,00") == 173000
    assert db.parse_brl("R$ 12,5") == 1250
    assert db.fmt_brl(173000) == "1.730,00"
    for ruim in ["", "abc", "1,234"]:
        try:
            db.parse_brl(ruim)
        except ValueError:
            continue
        raise AssertionError(ruim)
