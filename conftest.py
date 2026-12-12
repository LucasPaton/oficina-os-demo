import pytest


class Cli:
    """Cliente de teste; post() injeta o token CSRF da sessão."""

    def __init__(self, c):
        self.c = c

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def raw_post(self, url, data=None):
        return self.c.post(url, data=data or {})

    def post(self, url, follow=False, **dados):
        with self.c.session_transaction() as s:
            tok = s["csrf"]
        return self.c.post(url, data={**dados, "csrf": tok}, follow_redirects=follow)

    def login(self, nome, senha):
        self.get("/login")
        return self.post("/login", nome=nome, senha=senha)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.delenv("DEMO_MODE", raising=False)
    from app import criar_app
    a = criar_app(str(tmp_path / "t.db"))
    a.config["TESTING"] = True
    a.config["DB"] = str(tmp_path / "t.db")
    return a


@pytest.fixture
def cli(app):
    """Logado como administrador (criado pelo primeiro acesso)."""
    c = Cli(app.test_client())
    c.get("/primeiro-acesso")
    c.post("/primeiro-acesso", nome="gerente", senha="segredo1")
    return c


@pytest.fixture
def cli_os(cli):
    """Administrador logado, com a OS 1 já aberta."""
    cli.post("/entrada", placa="TST1A23", nome="Cliente Teste", telefone="(11) 90000-9999",
             marca="Fiat", modelo="Uno", problema="Motor falhando")
    return cli


@pytest.fixture(autouse=True)
def sem_tesseract(monkeypatch):
    """Por padrão os testes rodam como se o Tesseract não estivesse instalado."""
    import app
    monkeypatch.setattr(app, "_tesseract", lambda: None)
