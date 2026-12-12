"""Banco SQLite e regras de dinheiro. Valores sempre em centavos (int)."""
import re
import sqlite3

from werkzeug.security import generate_password_hash

ESQUEMA = """
CREATE TABLE IF NOT EXISTS config(chave TEXT PRIMARY KEY, valor TEXT);
CREATE TABLE IF NOT EXISTS cliente(
  id INTEGER PRIMARY KEY, nome TEXT NOT NULL, telefone TEXT, cpf_cnpj TEXT,
  email TEXT, endereco TEXT);
CREATE TABLE IF NOT EXISTS veiculo(
  id INTEGER PRIMARY KEY, cliente_id INTEGER NOT NULL REFERENCES cliente(id),
  placa TEXT NOT NULL UNIQUE, marca TEXT, modelo TEXT, ano TEXT, cor TEXT,
  combustivel TEXT);
CREATE TABLE IF NOT EXISTS os(
  id INTEGER PRIMARY KEY, numero INTEGER NOT NULL UNIQUE,
  veiculo_id INTEGER NOT NULL REFERENCES veiculo(id),
  cliente_id INTEGER NOT NULL REFERENCES cliente(id),
  status TEXT NOT NULL DEFAULT 'Entrada', entrada TEXT NOT NULL, previsao TEXT,
  km INTEGER, problema TEXT, avarias TEXT, laudo TEXT, observacoes TEXT,
  desconto INTEGER NOT NULL DEFAULT 0 CHECK(desconto >= 0), forma_pgto TEXT,
  pago INTEGER NOT NULL DEFAULT 0, pago_em TEXT);
CREATE TABLE IF NOT EXISTS os_item(
  id INTEGER PRIMARY KEY,
  os_id INTEGER NOT NULL REFERENCES os(id) ON DELETE CASCADE,
  tipo TEXT NOT NULL CHECK(tipo IN ('peca','servico')),
  descricao TEXT NOT NULL, qtd REAL NOT NULL CHECK(qtd > 0),
  valor_unit INTEGER NOT NULL CHECK(valor_unit >= 0), incluido_em TEXT);
CREATE TABLE IF NOT EXISTS os_nota(
  id INTEGER PRIMARY KEY,
  os_id INTEGER NOT NULL REFERENCES os(id) ON DELETE CASCADE,
  arquivo TEXT NOT NULL, texto TEXT, criado_em TEXT, dados BLOB);
CREATE TABLE IF NOT EXISTS usuario(
  id INTEGER PRIMARY KEY, nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
  senha TEXT NOT NULL, admin INTEGER NOT NULL DEFAULT 0,
  demo INTEGER NOT NULL DEFAULT 0);
"""


def conectar(caminho):
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(ESQUEMA)
    return con


def tem_usuarios(con):
    return con.execute("SELECT 1 FROM usuario LIMIT 1").fetchone() is not None


def criar_usuario(con, nome, senha, admin=False, demo=False):
    """Insere o usuário (quem chama dá o commit). ValueError com mensagem em português se inválido."""
    nome = (nome or "").strip()
    if not 3 <= len(nome) <= 30:
        raise ValueError("O usuário precisa ter de 3 a 30 caracteres.")
    if len(senha or "") < 6:
        raise ValueError("A senha precisa ter pelo menos 6 caracteres.")
    try:
        con.execute("INSERT INTO usuario(nome, senha, admin, demo) VALUES(?,?,?,?)",
                    (nome, generate_password_hash(senha), int(admin), int(demo)))
    except sqlite3.IntegrityError:
        raise ValueError("Esse usuário já existe.") from None


def cfg(con, chave, padrao=""):
    r = con.execute("SELECT valor FROM config WHERE chave=?", (chave,)).fetchone()
    return r["valor"] if r and r["valor"] is not None else padrao


def set_cfg(con, chave, valor):
    con.execute("INSERT INTO config VALUES(?,?) ON CONFLICT(chave) DO UPDATE SET valor=excluded.valor",
                (chave, str(valor)))


# 1.730,00 | 1730 | 1730,5 | 1730.50  (ponto seguido de 3 dígitos é milhar)
_BRL = re.compile(r"^(?:(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?|(\d+)\.(\d{1,2}))$")


def parse_brl(texto):
    """'1.730,00' -> 173000. ValueError se não for um valor válido."""
    t = (texto or "").replace("R$", "").replace(" ", "")
    m = _BRL.match(t)
    if not m:
        raise ValueError(f"Valor inválido: {texto!r}")
    reais, cent = (m[1].replace(".", ""), m[2]) if m[1] else (m[3], m[4])
    return int(reais) * 100 + int((cent or "0").ljust(2, "0"))


def fmt_brl(centavos):
    return f"{centavos // 100:,}".replace(",", ".") + f",{centavos % 100:02d}"


def norm_placa(texto):
    return re.sub(r"[^A-Za-z0-9]", "", texto or "").upper()


def total_item(item):
    return int(item["qtd"] * item["valor_unit"] + 0.5)


def totais(itens, desconto):
    pecas = sum(total_item(i) for i in itens if i["tipo"] == "peca")
    mao = sum(total_item(i) for i in itens if i["tipo"] == "servico")
    return dict(pecas=pecas, mao_de_obra=mao, subtotal=pecas + mao,
                desconto=desconto, total=pecas + mao - desconto)


def proximo_numero(con):
    """Reserva e devolve o próximo número de OS; número nunca é reaproveitado."""
    try:
        inicial = int(cfg(con, "numero_inicial", "1"))
    except ValueError:
        inicial = 1
    n = max(inicial, int(cfg(con, "ultimo_numero", "0")) + 1)
    set_cfg(con, "ultimo_numero", n)
    return n
