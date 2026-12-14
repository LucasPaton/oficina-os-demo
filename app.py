"""Oficina Demo — sistema de OS: rotas, login por usuário e senha (só o admin cria usuários) e CSRF."""
import hmac
import io
import math
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from datetime import date

from flask import (Flask, Response, abort, flash, g, jsonify, redirect, render_template,
                   request, session)
from markupsafe import Markup
from werkzeug.security import check_password_hash, generate_password_hash

import db

STATUS = ["Entrada", "Em andamento", "Concluída", "Entregue", "Cancelada"]
CAMPOS_OFICINA = ["oficina_nome", "oficina_endereco", "oficina_cnpj", "oficina_telefone", "oficina_email"]
CAMPOS_CLI = ["nome", "telefone", "cpf_cnpj", "email", "endereco"]
CAMPOS_VEI = ["marca", "modelo", "ano", "cor", "combustivel"]
PROXIMO = {"Entrada": ("Em andamento", "Iniciar serviço"),
           "Em andamento": ("Concluída", "Concluir serviço"),
           "Concluída": ("Entregue", "Marcar como entregue")}
STATUS_CLS = dict(zip(STATUS, ["entrada", "andamento", "concluida", "entregue", "cancelada"]))
VALOR_MAX = 10**11  # R$ 1 bilhão: barra lixo que estouraria o INTEGER do SQLite


def _tipo_arquivo(b):
    """Extensão pelo conteúdo real do arquivo (não confia no nome enviado)."""
    if b[:3] == b"\xff\xd8\xff":
        return "jpg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    if b[:5] == b"%PDF-":
        return "pdf"


AVISO_REVISAO = "Texto da nota lido automaticamente. Revise o resumo: a leitura pode conter erros."
MIMES = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp", "pdf": "application/pdf"}
ARQUIVO_MAX = 16 * 1024 * 1024  # por arquivo anexado
# Modo de leitura do Tesseract: 6 = bloco único de texto (bom para nota escaneada reta).
# Se as colunas saírem embaralhadas, experimente 4 ou 3 (variável OFICINA_OCR_PSM).
OCR_PSM = os.environ.get("OFICINA_OCR_PSM", "6")


def _tesseract():
    """Caminho do programa Tesseract, ou None se não estiver instalado."""
    padrao_windows = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
    return (os.environ.get("OFICINA_TESSERACT") or shutil.which("tesseract")
            or (padrao_windows if os.path.exists(padrao_windows) else None))


# Linhas de nota/cupom fiscal que não interessam no resumo impresso. Ajuste aqui se
# aparecer outro tipo de sujeira nas notas da oficina ("." = letra que pode vir com acento).
OCR_RUIDO = re.compile(
    r"^(av(enida)?\b|rua\b|cep\b|tele?fone|fone\b|documento auxiliar|eletr.nica$|c.digo\b|qtde\s+v"
    r"|forma de pagamento|troco\b|informa..o dos tributos|\(?lei federal|via consumidor)", re.I)
# Daqui para baixo é só chave de acesso, QR code e protocolo: corta o resto da nota.
OCR_FIM = re.compile(r"consulte pela chave|chave de acesso|consumidor n.o|consulta via|protocolo de autoriza", re.I)
TESSDATA_LOCAL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tessdata")


# Texto de print de tela é pequeno demais para o Tesseract. Imagem com o lado maior
# abaixo de OCR_LADO_MIN pixels é ampliada OCR_AMPLIA vezes antes da leitura.
# (Foto de celular e digitalização do CamScanner já passam desse tamanho.)
OCR_LADO_MIN = int(os.environ.get("OFICINA_OCR_LADO_MIN", "2600"))
OCR_AMPLIA = int(os.environ.get("OFICINA_OCR_AMPLIA", "3"))
MESES = "janeiro|fevereiro|mar.o|abril|maio|junho|julho|agosto|setembro|outubro|novembro|dezembro"


def _amplia(caminho):
    """Cópia ampliada (PNG temporário) de uma imagem pequena, ou None se não precisar."""
    try:
        from PIL import Image
    except ImportError:  # sem Pillow a leitura segue no tamanho original
        return None
    try:
        with Image.open(caminho) as im:
            if max(im.size) >= OCR_LADO_MIN:
                return None
            fd, saida = tempfile.mkstemp(suffix=".png")
            os.close(fd)
            im.convert("L").resize((im.width * OCR_AMPLIA, im.height * OCR_AMPLIA),
                                   Image.LANCZOS).save(saida)
            return saida
    except (OSError, ValueError):
        return None


# Para o cartão da Pi não encher: foto grande é guardada reduzida e em JPEG. Reduz até o
# lado maior chegar a FOTO_LADO ou o menor a 3/4 disso, o que vier primeiro: foto de celular
# 4000x3000 vira 2600x1950, e cupom comprido e estreito (884x3532) não é encolhido.
# O lado maior nunca cai abaixo do limite do OCR, então "Ler de novo" segue funcionando igual.
# Nota ficou ilegível? Aumente a qualidade (até 95) em OFICINA_FOTO_QUALIDADE.
FOTO_LADO = int(os.environ.get("OFICINA_FOTO_LADO", str(OCR_LADO_MIN)))
FOTO_QUALIDADE = int(os.environ.get("OFICINA_FOTO_QUALIDADE", "75"))


def _comprime(dados, ext):
    """Foto reduzida e regravada em JPEG -> (dados, ext). Devolve o original se não ficar menor.

    nota: PDF fica como veio (o CamScanner já comprime, ~0,4 MB por página). Se PDF
    pesado virar problema, regravar a página embutida aqui.
    """
    if ext == "pdf":
        return dados, ext
    try:
        from PIL import Image, ImageOps
        with Image.open(io.BytesIO(dados)) as im:
            im = ImageOps.exif_transpose(im).convert("RGBA")  # foto de celular em pé continua em pé
            limpa = Image.new("RGB", im.size, "white")  # transparência vira branco, não preto
            limpa.paste(im, mask=im.getchannel("A"))
            f = max(FOTO_LADO * 3 / 4 / min(limpa.size), FOTO_LADO / max(limpa.size))
            if f < 1:
                limpa = limpa.resize((round(limpa.width * f), round(limpa.height * f)), Image.LANCZOS)
            buf = io.BytesIO()
            limpa.save(buf, "JPEG", quality=FOTO_QUALIDADE, optimize=True)
    except (ImportError, OSError, ValueError):  # sem Pillow ou imagem que não abre: guarda como veio
        return dados, ext
    # só troca se economizar pelo menos 20%: regravar JPEG por quase nada só perde qualidade
    return (buf.getvalue(), "jpg") if buf.tell() < 0.8 * len(dados) else (dados, ext)


def _resumo_ml(linhas):
    """Print de uma compra do Mercado Livre: nº da compra, data, produto, vendedor e total.

    nota: calibrado com um print da tela "Minhas compras" do site no computador.
    Print do aplicativo no celular pode ter outro layout; ajustar os padrões aqui.
    """
    texto = "\n".join(linhas)
    compra = re.search(r"(2000\d{12})(?!\d)", texto)  # nº de compra do ML: 16 dígitos, começa com 2000
    if not compra or not re.search(r"mercado\s?livre|minhas compras|detalhes? da (transa|compra)", texto, re.I):
        return None
    data = re.search(rf"\d{{1,2}} de (?:{MESES})(?: de \d{{4}})?", texto, re.I)
    total = re.search(r"Total pago\s*R.?\s*([\d.]*\d,\d{2})", texto, re.I)
    produto = vendedor = ""
    for i, l in enumerate(linhas[:-1]):
        seguinte = re.sub(r"^\W+", "", linhas[i + 1])
        if re.search(r"\(\d{8}\)", l) and not produto:  # linha do endereço (CEP); o produto vem logo depois
            produto = seguinte if len(seguinte) <= 60 else seguinte[:60].rsplit(" ", 1)[0] + "…"
        if re.search(r"Vende.or\b", l, re.I) and len(l) < 20:
            vendedor = seguinte
    partes = ["Mercado Livre", f"Compra nº {compra[1]}", data and data[0], produto,
              vendedor and f"Vendedor {vendedor}", total and f"Total pago R$ {total[1]}"]
    return " · ".join(p for p in partes if p)


def _chave_valida(chave):
    """Confere o dígito verificador (módulo 11) da chave de acesso de 44 dígitos."""
    if len(chave) != 44 or not chave.isdigit():
        return False
    resto = sum(int(d) * (2 + i % 8) for i, d in enumerate(reversed(chave[:43]))) % 11
    return int(chave[43]) == (0 if resto < 2 else 11 - resto)


def _resumo_fiscal(linhas):
    """Só o que prova a compra: loja, CNPJ, nº/série, emissão, total e chave de acesso.

    Devolve None se o texto não parecer nota/cupom fiscal (menos de 3 desses dados).
    nota: calibrado com cupom NFC-e; DANFE em folha A4 pode cair no texto geral.
    Para outros layouts, acrescentar padrões aqui.
    """
    texto = "\n".join(linhas)

    def acha(padrao):
        m = re.findall(padrao, texto, re.I)
        return m[-1] if m else None

    numero = acha(r"N[úu]mero\s*:?\s*(\d+)")
    serie = acha(r"S[ée]rie\s*:?\s*(\d+)")
    emissao = acha(r"Emiss[ãa]o\s*:?\s*(\d{2}/\d{2}/\d{4}(?:\s+\d{2}:\d{2}(?::\d{2})?)?)")
    total = acha(r"Valor Total\s*(?:R\$)?\s*(\d[\d.]*,\d{2})")
    chave = ""
    pos = [i for i, l in enumerate(linhas) if re.search(r"chave de acesso", l, re.I)]
    if pos:
        for l in linhas[pos[-1] + 1:]:
            if not re.fullmatch(r"[\d\s.]+", l):
                break
            chave += re.sub(r"\D", "", l)
    chave = chave if len(chave) == 44 else ""  # chave de NF-e/NFC-e tem sempre 44 dígitos
    if sum(map(bool, (numero, emissao, total, chave))) < 3:
        return None
    i_cnpj = next((i for i, l in enumerate(linhas) if re.search(r"CNPJ", l, re.I)), 1)
    cnpj = re.sub(r"\D", "", acha(r"\d{2}[\s.]?\d{3}[\s.]?\d{3}\s?/\s?\d{4}\s?-\s?\d{2}") or "")
    conferir = ""
    if _chave_valida(chave):  # chave conferida: CNPJ, série e número vêm dela, não da leitura
        cnpj, serie, numero = chave[6:20], str(int(chave[22:25])), str(int(chave[25:34]))
    elif chave:
        conferir = " (conferir a chave)"
    partes = [" ".join(linhas[:min(i_cnpj, 3)]),
              cnpj and f"CNPJ {cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}",
              numero and f"NF nº {numero}" + (f" série {serie}" if serie else ""),
              emissao and f"Emissão {emissao}",
              total and f"Total R$ {total}",
              chave and "Chave " + " ".join(chave[i:i + 4] for i in range(0, 44, 4)) + conferir]
    return " · ".join(p for p in partes if p)


def _limpa_ocr(bruto):
    """Resumo curto do texto lido: dados fiscais se for nota; senão o texto sem sujeira."""
    limpas = [l for l in (re.sub(r"\s+", " ", x).strip(" |") for x in bruto.splitlines()) if l]
    fiscal = _resumo_fiscal(limpas) or _resumo_ml(limpas)
    if fiscal:
        return fiscal[:2000]
    uteis = []
    for linha in bruto.splitlines():
        linha = re.sub(r"\s+", " ", linha).strip(" |")
        if OCR_FIM.search(linha):
            break
        if sum(c.isalnum() for c in linha) >= 3 and not OCR_RUIDO.match(linha):
            uteis.append(linha)
    return " · ".join(uteis)[:2000]


def _jpeg_do_pdf(b):
    """A página escaneada (maior JPEG embutido) de um PDF de scanner, ou None.

    nota: só PDF de digitalização (CamScanner e afins), que guarda a página como
    JPEG puro e só a primeira/maior página. PDF de texto (DANFE gerado pelo emissor)
    não é lido; para isso, renderizar com pdftoppm (poppler).
    """
    candidatos = []
    for m in re.finditer(rb"\xff\xd8\xff", b):
        fim = b.find(b"endstream", m.start())
        if fim > 0:
            candidatos.append(b[m.start():fim].rstrip(b"\r\n"))
    return max(candidatos, key=len, default=None)


def ler_nota(dados, ext):
    """Lê o texto da nota (foto ou PDF escaneado) com o Tesseract -> (texto, erro)."""
    exe = _tesseract()
    if not exe:
        return None, "Leitura automática indisponível (Tesseract não instalado neste computador). Digite o resumo."
    falha = "Não consegui ler o texto desta nota. Tire outra com o CamScanner, em local iluminado, ou digite o resumo."
    if ext == "pdf":
        dados, ext = _jpeg_do_pdf(dados), "jpg"
        if not dados:
            return None, "Este PDF não tem uma página digitalizada (foto) dentro. Digite o resumo."
    fd, caminho = tempfile.mkstemp(suffix="." + ext)  # o Tesseract lê de arquivo
    temps = [caminho]
    with os.fdopen(fd, "wb") as fh:
        fh.write(dados)
    ampliada = _amplia(caminho)
    if ampliada:
        temps.append(ampliada)
        caminho = ampliada
    try:
        # Português: do sistema (apt install tesseract-ocr-por) ou da pasta tessdata/ do projeto.
        local = (["--tessdata-dir", TESSDATA_LOCAL]
                 if os.path.exists(os.path.join(TESSDATA_LOCAL, "por.traineddata")) else [])
        for lingua in (["-l", "por", *local], []):  # sem português, cai no idioma padrão
            try:
                r = subprocess.run([exe, caminho, "stdout", *lingua, "--psm", OCR_PSM],
                                   capture_output=True, timeout=90)
            except (OSError, subprocess.TimeoutExpired):
                return None, falha
            if r.returncode == 0:
                texto = _limpa_ocr(r.stdout.decode("utf-8", "replace"))
                return (texto, None) if texto else (None, falha)
        return None, falha
    finally:
        for t in temps:
            os.remove(t)


AVISO_DEMO = "Modo demonstração: troca de senha e exclusões estão desativadas nas contas de demonstração."
DEMO_BLOQUEADO = {"os_excluir", "cliente_excluir", "veiculo_excluir"}


def modo_demo():
    """Contas de demonstração (criadas pelo seed.py) só entram com DEMO_MODE=1."""
    return os.environ.get("DEMO_MODE", "").lower() in ("1", "true", "sim", "yes")


def _data(t):
    try:
        return date.fromisoformat(t or "").isoformat()
    except ValueError:
        return None


def _km(t):
    t = (t or "").strip().replace(".", "")
    return int(t) if t.isascii() and t.isdigit() and len(t) <= 9 else None


def _km_erro(f):
    if f.get("km", "").strip() and _km(f["km"]) is None:
        return "Km inválido. Digite só números, por exemplo 84500."


def _fmt_qtd(q):
    return f"{q:g}".replace(".", ",")


def _fmt_data(iso):
    return "/".join(reversed(iso.split("-"))) if iso else ""


def _campos(f, nomes):
    """Só os campos presentes no formulário, sem espaços nas pontas."""
    return {k: f[k].strip() for k in nomes if k in f}


def _item_form(f):
    """Valida o formulário de item -> (dados, erro)."""
    desc = f.get("descricao", "").strip()
    q = f.get("qtd", "").strip()
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", q):  # 1.000 = mil, não 1
        q = q.replace(".", "")
    try:
        qtd = float(q.replace(",", "."))
    except ValueError:
        qtd = 0
    if f.get("tipo") not in ("peca", "servico"):
        return None, "Tipo de item inválido."
    if not desc:
        return None, "Descrição do item é obrigatória."
    if not (math.isfinite(qtd) and 0 < qtd <= 1e6):
        return None, "Quantidade deve ser maior que zero."
    try:
        valor = db.parse_brl(f.get("valor_unit", ""))
    except ValueError:
        valor = VALOR_MAX + 1
    if valor > VALOR_MAX:
        return None, "Valor inválido. Use o formato 1.730,00."
    return dict(tipo=f["tipo"], descricao=desc, qtd=qtd, valor_unit=valor), None


def criar_app(caminho_db=None):
    caminho_db = caminho_db or os.environ.get("OFICINA_DB", "oficina.db")
    app = Flask(__name__)
    con = db.conectar(caminho_db)
    chave = os.environ.get("OFICINA_SECRET") or db.cfg(con, "secret_key")
    if not chave:
        chave = secrets.token_hex(32)
        db.set_cfg(con, "secret_key", chave)
        con.commit()
    con.close()
    app.secret_key = chave
    app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      MAX_CONTENT_LENGTH=4 * ARQUIVO_MAX)  # vários anexos por envio
    app.jinja_env.filters.update(brl=db.fmt_brl, data=_fmt_data, qtd=_fmt_qtd,
                                 total_item=db.total_item,
                                 scls=lambda st: STATUS_CLS.get(st, ''))

    # ---------- infraestrutura ----------

    def bd():
        if "con" not in g:
            g.con = db.conectar(caminho_db)
        return g.con

    def update(tabela, id_, d):
        if d:
            bd().execute(f"UPDATE {tabela} SET {','.join(k + '=?' for k in d)} WHERE id=?",
                         [*d.values(), id_])

    def insert(tabela, d):
        return bd().execute(f"INSERT INTO {tabela}({','.join(d)}) VALUES({','.join('?' * len(d))})",
                            list(d.values())).lastrowid

    def um(sql, *p):
        return bd().execute(sql, p).fetchone()

    def todos(sql, *p):
        return bd().execute(sql, p).fetchall()

    @app.after_request
    def _commit(resp):  # só grava se a requisição terminou sem exceção
        if "con" in g:
            g.con.commit()
        return resp

    @app.teardown_appcontext
    def _fecha(exc):
        con = g.pop("con", None)
        if con:
            con.close()

    @app.before_request
    def guarda():
        if request.endpoint == "static":
            return
        if request.method == "POST":
            tok = session.get("csrf")
            if not tok or not hmac.compare_digest(tok.encode(), request.form.get("csrf", "").encode()):
                abort(400)
        if session.get("demo") and not modo_demo():  # DEMO_MODE desligado derruba sessão demo
            session.clear()
        session.setdefault("csrf", secrets.token_hex(16))
        if session.get("demo") and request.endpoint in DEMO_BLOQUEADO:
            flash(AVISO_DEMO)
            return redirect(request.path.rsplit("/excluir", 1)[0])
        if not db.tem_usuarios(bd()):
            if request.endpoint != "primeiro_acesso":
                return redirect("/primeiro-acesso")
        elif not (session.get("ok") and session.get("usuario")) and request.endpoint != "login":
            return redirect("/login")

    @app.context_processor
    def _ctx():
        return dict(csrf_input=Markup(f'<input type="hidden" name="csrf" value="{session.get("csrf", "")}">'),
                    oficina=db.cfg(bd(), "oficina_nome") or "Oficina Demo", STATUS=STATUS)

    @app.errorhandler(413)
    def _grande(e):
        return "Envio muito grande (máximo 16 MB por arquivo). Volte e envie menos arquivos por vez.", 413

    def totais_por_os(oss):
        """{id da OS: total em centavos} com uma consulta só."""
        por_os = {}
        if oss:
            for i in todos(f"SELECT * FROM os_item WHERE os_id IN ({','.join('?' * len(oss))})",
                           *[o["id"] for o in oss]):
                por_os.setdefault(i["os_id"], []).append(i)
        return {o["id"]: db.totais(por_os.get(o["id"], []), o["desconto"])["total"] for o in oss}

    def entrar(nome, admin, demo=False):
        session.clear()
        session.update(ok=True, usuario=nome, admin=bool(admin), demo=bool(demo),
                       csrf=secrets.token_hex(16))
        session.permanent = True

    def usuario_atual():
        return um("SELECT * FROM usuario WHERE nome=?", session.get("usuario", ""))

    # ---------- login e configurações ----------

    @app.route("/primeiro-acesso", methods=["GET", "POST"])
    def primeiro_acesso():
        if db.tem_usuarios(bd()):
            return redirect("/")
        erro = None
        if request.method == "POST":
            nome, senha = request.form.get("nome", "").strip(), request.form.get("senha", "")
            try:
                db.criar_usuario(bd(), nome, senha, admin=True)
            except ValueError as e:
                erro = str(e)
            else:
                entrar(nome, True)
                return redirect("/config")
        return render_template("login.html", erro=erro, primeiro=True)

    # (ip, nome) -> (erros seguidos, hora do ultimo erro). Por ip+nome para que
    # alguem errando de outro aparelho nao tranque o usuario legitimo fora.
    # nota: em memoria, zera ao reiniciar o servico; basta com 1 processo do waitress.
    falhas = {}
    MAX_FALHAS, BLOQUEIO = 5, 15 * 60

    @app.route("/login", methods=["GET", "POST"])
    def login():
        erro = None
        if request.method == "POST":
            nome = request.form.get("nome", "").strip()
            chave = (request.remote_addr, nome.lower())
            n, quando = falhas.get(chave, (0, 0))
            agora = time.time()
            if n >= MAX_FALHAS and agora - quando < BLOQUEIO:
                erro = "Muitas tentativas erradas. Espere 15 minutos e tente de novo."
                return render_template("login.html", erro=erro, primeiro=False, demo=modo_demo()), 429
            u = um("SELECT * FROM usuario WHERE nome=?", nome)
            if u and u["demo"] and not modo_demo():  # contas de demonstração só valem com DEMO_MODE
                u = None
            if u and check_password_hash(u["senha"], request.form.get("senha", "")):
                falhas.pop(chave, None)
                entrar(u["nome"], u["admin"], u["demo"])
                return redirect("/")
            falhas[chave] = ((0 if agora - quando >= BLOQUEIO else n) + 1, agora)
            erro = "Usuário ou senha incorretos."
        return render_template("login.html", erro=erro, primeiro=False, demo=modo_demo())

    @app.route("/sair", methods=["POST"])
    def sair():
        session.clear()
        return redirect("/login")

    @app.route("/config", methods=["GET", "POST"])
    def config():
        erro = None
        if request.method == "POST":
            f = request.form
            nova, ni = f.get("senha_nova", ""), f.get("numero_inicial", "").strip()
            if (_campos(f, CAMPOS_OFICINA) or ni) and not session.get("admin"):
                abort(403)  # dados da oficina e numeração só o administrador altera
            if nova and session.get("demo"):
                erro = AVISO_DEMO
            elif nova and not check_password_hash(usuario_atual()["senha"], f.get("senha_atual", "")):
                erro = "Senha atual incorreta."
            elif nova and len(nova) < 6:
                erro = "A nova senha precisa ter pelo menos 6 caracteres."
            elif ni and not (ni.isascii() and ni.isdigit() and len(ni) <= 9):
                erro = "Número inicial da OS inválido."
            else:
                for k, v in _campos(f, CAMPOS_OFICINA).items():
                    db.set_cfg(bd(), k, v)
                if ni:
                    db.set_cfg(bd(), "numero_inicial", ni)
                if nova:
                    update("usuario", usuario_atual()["id"], dict(senha=generate_password_hash(nova)))
                flash("Configurações salvas.")
                return redirect("/config")
        c = {k: db.cfg(bd(), k) for k in CAMPOS_OFICINA + ["numero_inicial"]}
        gb = 1024 ** 3
        espaco = dict(banco=os.path.getsize(caminho_db) / gb,
                      livre=shutil.disk_usage(os.path.dirname(os.path.abspath(caminho_db))).free / gb)
        usuarios = todos("SELECT nome, admin FROM usuario ORDER BY nome") if session.get("admin") else None
        return render_template("config.html", erro=erro, c=c, espaco=espaco, usuarios=usuarios)

    @app.route("/usuarios", methods=["POST"])
    def novo_usuario():
        if not session.get("admin"):  # só o administrador cria usuários
            abort(403)
        try:
            db.criar_usuario(bd(), request.form.get("nome", ""), request.form.get("senha", ""))
        except ValueError as e:
            flash(str(e))
        else:
            flash(f"Usuário {request.form['nome'].strip()} criado.")
        return redirect("/config")

    # ---------- lista e entrada ----------

    @app.route("/")
    def lista():
        q, st = request.args.get("q", "").strip(), request.args.get("status", "")
        pagar = request.args.get("pagar") == "1"
        sql = ("SELECT o.*, c.nome, v.placa, v.marca, v.modelo FROM os o "
               "JOIN cliente c ON c.id=o.cliente_id JOIN veiculo v ON v.id=o.veiculo_id WHERE 1")
        p = []
        if q:
            sql += " AND (c.nome LIKE ? OR CAST(o.numero AS TEXT)=?"
            p += [f"%{q}%", q.lstrip("0")]
            if db.norm_placa(q):
                sql += " OR v.placa LIKE ?"
                p.append(f"%{db.norm_placa(q)}%")
            sql += ")"
        if pagar:
            sql += " AND o.pago=0 AND o.status<>'Cancelada'"
        elif st in STATUS:
            sql += " AND o.status=?"
            p.append(st)
        elif st != "todas" and not q:  # padrão: só o que está na oficina
            sql += " AND o.status NOT IN ('Entregue','Cancelada')"
        # nota: mostra só as 200 mais recentes; paginar se a busca não bastar.
        oss = todos(sql + " ORDER BY o.numero DESC LIMIT 200", *p)
        total = totais_por_os(oss)
        if pagar:
            oss = [o for o in oss if total[o["id"]] > 0]
        cont = {r["status"]: r["n"] for r in todos("SELECT status, COUNT(*) n FROM os GROUP BY status")}
        # nota: soma em Python todas as OS não pagas; trocar por SQL se passar de milhares.
        devendo = [x for x in totais_por_os(todos(
            "SELECT id, desconto FROM os WHERE pago=0 AND status<>'Cancelada'")).values() if x > 0]
        return render_template("os_lista.html", oss=oss, total=total, q=q, status=st, pagar=pagar,
                               cont=cont, a_receber=sum(devendo), n_receber=len(devendo),
                               hoje=date.today().isoformat())

    @app.route("/entrada", methods=["GET", "POST"])
    def entrada():
        f, erro = request.form, None
        if request.method == "POST":
            placa, nome = db.norm_placa(f.get("placa")), f.get("nome", "").strip()
            if not placa or not nome:
                erro = "Placa e nome do cliente são obrigatórios."
            elif _km_erro(f):
                erro = _km_erro(f)
            else:
                dc = _campos(f, CAMPOS_CLI)
                cid = f.get("cliente_id", "")
                cli = um("SELECT id, nome FROM cliente WHERE id=?", cid) if cid else None
                # Nome diferente do cadastrado = outro dono: não renomeia o cliente antigo
                # (correção de nome é feita na tela do cliente).
                if cli and cli["nome"].casefold() == nome.casefold():
                    cid = cli["id"]
                    update("cliente", cid, dc)
                else:  # cliente novo (ou carro mudou de dono)
                    cid = insert("cliente", dc)
                dv = {**_campos(f, CAMPOS_VEI), "cliente_id": cid}
                v = um("SELECT id FROM veiculo WHERE placa=?", placa)
                if v:  # campo em branco não apaga o que já estava cadastrado
                    vid = v["id"]
                    update("veiculo", vid, {k: x for k, x in dv.items() if x})
                else:
                    vid = insert("veiculo", {**dv, "placa": placa})
                n = db.proximo_numero(bd())
                insert("os", dict(numero=n, veiculo_id=vid, cliente_id=cid,
                                  entrada=_data(f.get("entrada")) or date.today().isoformat(),
                                  previsao=_data(f.get("previsao")), km=_km(f.get("km")),
                                  problema=f.get("problema", "").strip(),
                                  avarias=f.get("avarias", "").strip()))
                return redirect(f"/os/{n}")
        val = f.to_dict() if request.method == "POST" else {"placa": request.args.get("placa", "")}
        return render_template("entrada.html", erro=erro, val=val, hoje=date.today().isoformat())

    @app.route("/api/placa/<placa>")
    def api_placa(placa):
        v = um("SELECT * FROM veiculo WHERE placa=?", db.norm_placa(placa))
        if not v:
            abort(404)
        return jsonify(veiculo=dict(v), cliente=dict(um("SELECT * FROM cliente WHERE id=?", v["cliente_id"])))

    # ---------- OS ----------

    def pega_os(numero):
        return um("SELECT * FROM os WHERE numero=?", numero) or abort(404)

    def itens_de(o):
        return todos("SELECT * FROM os_item WHERE os_id=? ORDER BY tipo, id", o["id"])

    def ctx_os(o):
        itens = itens_de(o)
        return dict(o=o, itens=itens, t=db.totais(itens, o["desconto"]),
                    cli=um("SELECT * FROM cliente WHERE id=?", o["cliente_id"]),
                    v=um("SELECT * FROM veiculo WHERE id=?", o["veiculo_id"]),
                    travada=o["status"] == "Entregue" and bool(o["pago"]),
                    # sem a coluna dados: não carrega os arquivos só para montar a tela
                    notas=todos("SELECT id, arquivo, texto FROM os_nota WHERE os_id=? ORDER BY id", o["id"]),
                    proximo=PROXIMO.get(o["status"]))

    def exige_destravada(o):
        if o["status"] == "Entregue" and o["pago"]:
            abort(409, "OS entregue e paga: mude o status para editar os itens.")

    @app.route("/os/<int:numero>", methods=["GET", "POST"])
    def os_tela(numero):
        o, erro, fi, item_id = pega_os(numero), None, None, None
        if request.method == "POST":
            f = request.form
            desconto = o["desconto"]
            if "desconto" in f:
                try:
                    desconto = db.parse_brl(f["desconto"]) if f["desconto"].strip() else 0
                except ValueError:
                    desconto = None
            if "status" in f and f["status"] not in STATUS:
                erro = "Status inválido."
            elif _km_erro(f):
                erro = _km_erro(f)
            elif desconto is None:
                erro = "Desconto: valor inválido. Use o formato 1.730,00."
            elif desconto > db.totais(itens_de(o), 0)["subtotal"]:
                erro = "Desconto maior que o subtotal da OS."
            else:
                pago = 1 if f.get("pago") else 0
                d = _campos(f, ["problema", "avarias", "laudo", "observacoes", "forma_pgto"])
                if "status" in f:
                    d["status"] = f["status"]
                d.update(desconto=desconto, pago=pago,
                         pago_em=(o["pago_em"] or date.today().isoformat()) if pago else None)
                if "km" in f:
                    d["km"] = _km(f["km"])
                if "previsao" in f:
                    d["previsao"] = _data(f["previsao"])
                update("os", o["id"], d)
                flash("OS salva.")
                return redirect(f"/os/{numero}")
        elif request.args.get("editar", "").isdigit():
            it = um("SELECT * FROM os_item WHERE id=? AND os_id=?", request.args["editar"], o["id"])
            if it:
                item_id = it["id"]
                fi = dict(tipo=it["tipo"], descricao=it["descricao"], qtd=_fmt_qtd(it["qtd"]),
                          valor_unit=db.fmt_brl(it["valor_unit"]))
        return render_template("os.html", erro=erro, fi=fi, item_id=item_id, **ctx_os(o))

    def desconto_estoura(o, itens):
        if db.totais(itens, 0)["subtotal"] < o["desconto"]:
            return "O desconto ficaria maior que o subtotal. Reduza o desconto antes de alterar este item."

    @app.route("/os/<int:numero>/item", methods=["POST"], defaults={"item_id": None})
    @app.route("/os/<int:numero>/item/<int:item_id>", methods=["POST"])
    def item_salvar(numero, item_id):
        o = pega_os(numero)
        exige_destravada(o)
        if item_id and not um("SELECT 1 FROM os_item WHERE id=? AND os_id=?", item_id, o["id"]):
            abort(404)
        d, erro = _item_form(request.form)
        if not erro and item_id:
            erro = desconto_estoura(o, [i for i in itens_de(o) if i["id"] != item_id] + [d])
        if erro:
            return render_template("os.html", erro=erro, fi=request.form.to_dict(),
                                   item_id=item_id, **ctx_os(o))
        if item_id:
            update("os_item", item_id, d)
        else:
            insert("os_item", {**d, "os_id": o["id"], "incluido_em": date.today().isoformat()})
        return redirect(f"/os/{numero}#itens")

    @app.route("/os/<int:numero>/item/<int:item_id>/excluir", methods=["POST"])
    def item_excluir(numero, item_id):
        o = pega_os(numero)
        exige_destravada(o)
        erro = desconto_estoura(o, [i for i in itens_de(o) if i["id"] != item_id])
        if erro:
            return render_template("os.html", erro=erro, fi=None, item_id=None, **ctx_os(o))
        bd().execute("DELETE FROM os_item WHERE id=? AND os_id=?", (item_id, o["id"]))
        return redirect(f"/os/{numero}#itens")

    @app.route("/os/<int:numero>/excluir", methods=["POST"])
    def os_excluir(numero):
        if not session.get("admin"):
            abort(403)
        o = pega_os(numero)
        bd().execute("DELETE FROM os WHERE id=?", (o["id"],))  # itens e notas vão junto (CASCADE)
        flash(f"OS {numero:04d} excluída.")
        return redirect("/")

    @app.route("/os/<int:numero>/status", methods=["POST"])
    def os_status(numero):
        o = pega_os(numero)
        if request.form.get("status") not in STATUS:
            abort(400)
        update("os", o["id"], {"status": request.form["status"]})
        return redirect(f"/os/{numero}")

    # ---------- comprovantes de compra das peças (ficam dentro do banco) ----------
    # nota: arquivos como BLOB no SQLite (backup = um arquivo só). Se o banco passar de
    # alguns GB, mover os anexos para disco e guardar só o caminho.

    @app.route("/os/<int:numero>/nota", methods=["POST"])
    def nota_enviar(numero):
        o = pega_os(numero)
        arquivos = [d for d in (a.read() for a in request.files.getlist("arquivo")) if d]
        texto = request.form.get("texto", "").strip()[:2000]
        hoje = date.today().isoformat()

        def recusa(msg):
            return render_template("os.html", fi=None, item_id=None, erro=msg, **ctx_os(o))

        if not arquivos:
            if not texto:
                return recusa("Arquivo inválido: anexe a foto (JPG, PNG, WEBP) ou o PDF da nota, "
                              "ou escreva o resumo da compra.")
            # compra sem nota em papel (Mercado Livre etc.): só o texto
            insert("os_nota", dict(os_id=o["id"], arquivo="", texto=texto, criado_em=hoje))
            return redirect(f"/os/{numero}#notas")
        exts = [_tipo_arquivo(d) for d in arquivos]
        if not all(exts):  # valida o lote inteiro antes de gravar qualquer um
            return recusa("Arquivo inválido: só foto (JPG, PNG, WEBP) ou PDF. Nenhum arquivo foi salvo.")
        if any(len(d) > ARQUIVO_MAX for d in arquivos):
            return recusa("Arquivo muito grande: o máximo é 16 MB por arquivo. Nenhum arquivo foi salvo.")
        avisos = []
        for i, (dados, ext) in enumerate(zip(arquivos, exts)):
            resumo = texto if i == 0 else ""  # resumo digitado vale para o primeiro arquivo
            if not resumo:  # e tem prioridade sobre a leitura automática
                resumo, erro = ler_nota(dados, ext)
                avisos.append(erro or AVISO_REVISAO)
            dados, ext = _comprime(dados, ext)  # depois da leitura: o OCR vê a foto original
            # nome gerado aqui, nunca o do usuário; serve só para saber o tipo do arquivo
            insert("os_nota", dict(os_id=o["id"], arquivo=f"os{numero}-{secrets.token_hex(8)}.{ext}",
                                   dados=dados, texto=resumo or "", criado_em=hoje))
        for msg in dict.fromkeys(avisos):  # sem repetir o mesmo aviso
            flash(msg)
        return redirect(f"/os/{numero}#notas")

    def pega_nota(o, nid):
        return um("SELECT id, arquivo FROM os_nota WHERE id=? AND os_id=?", nid, o["id"]) or abort(404)

    @app.route("/os/<int:numero>/nota/<int:nid>", methods=["POST"])
    def nota_texto(numero, nid):
        n = pega_nota(pega_os(numero), nid)
        update("os_nota", n["id"], {"texto": request.form.get("texto", "").strip()[:2000]})
        return redirect(f"/os/{numero}#notas")

    @app.route("/os/<int:numero>/nota/<int:nid>/ler", methods=["POST"])
    def nota_ler(numero, nid):
        n = pega_nota(pega_os(numero), nid)
        dados = um("SELECT dados FROM os_nota WHERE id=?", n["id"])["dados"]
        if not dados:
            abort(404)
        texto, erro = ler_nota(dados, n["arquivo"].rsplit(".", 1)[-1])
        if texto:
            update("os_nota", n["id"], {"texto": texto})
        flash(erro or AVISO_REVISAO)
        return redirect(f"/os/{numero}#notas")

    @app.route("/os/<int:numero>/nota/<int:nid>/excluir", methods=["POST"])
    def nota_excluir(numero, nid):
        n = pega_nota(pega_os(numero), nid)
        bd().execute("DELETE FROM os_nota WHERE id=?", (n["id"],))
        return redirect(f"/os/{numero}#notas")

    @app.route("/nota/<int:nid>")
    def nota_arquivo(nid):
        n = um("SELECT arquivo, dados FROM os_nota WHERE id=?", nid) or abort(404)
        if not n["dados"]:
            abort(404)
        return Response(n["dados"], mimetype=MIMES.get(n["arquivo"].rsplit(".", 1)[-1], "application/octet-stream"),
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"})

    @app.route("/os/<int:numero>/imprimir")
    def os_imprimir(numero):
        of = {k[8:]: db.cfg(bd(), k) for k in CAMPOS_OFICINA}
        logo = os.path.exists(os.path.join(app.static_folder, "logo.svg"))
        return render_template("os_print.html", of=of, logo=logo, **ctx_os(pega_os(numero)))

    # ---------- clientes e veículos ----------

    @app.route("/clientes")
    def clientes():
        q = request.args.get("q", "").strip()
        # carros do cliente: os que são dele hoje e os que ele já trouxe em alguma OS
        dele = "(v.cliente_id=c.id OR v.id IN (SELECT veiculo_id FROM os WHERE cliente_id=c.id))"
        sql = ("SELECT c.*, (SELECT group_concat(x, ' · ') FROM (SELECT DISTINCT "
               "trim(coalesce(v.marca,'') || ' ' || coalesce(v.modelo,'')) || ' (' || v.placa || ')' x "
               f"FROM veiculo v WHERE {dele})) carros FROM cliente c")
        p = []
        if q:
            np = db.norm_placa(q)
            sql += (" WHERE c.nome LIKE ? OR c.telefone LIKE ? OR EXISTS (SELECT 1 FROM veiculo v "
                    f"WHERE {dele} AND (v.placa LIKE ? OR v.marca LIKE ? OR v.modelo LIKE ?))")
            p = [f"%{q}%", f"%{q}%", f"%{np}%" if np else "", f"%{q}%", f"%{q}%"]
        return render_template("clientes.html", clientes=todos(sql + " ORDER BY c.nome LIMIT 500", *p), q=q)

    @app.route("/cliente/<int:cid>", methods=["GET", "POST"])
    def cliente(cid):
        cl, erro = um("SELECT * FROM cliente WHERE id=?", cid) or abort(404), None
        if request.method == "POST":
            d = _campos(request.form, CAMPOS_CLI)
            if not d.get("nome"):
                erro = "Nome é obrigatório."
            else:
                update("cliente", cid, d)
                flash("Cliente salvo.")
                return redirect(f"/cliente/{cid}")
        return render_template(
            "cliente.html", erro=erro, cl=cl,
            veiculos=todos("SELECT * FROM veiculo WHERE cliente_id=? ORDER BY placa", cid),
            oss=todos("SELECT o.*, v.placa FROM os o JOIN veiculo v ON v.id=o.veiculo_id "
                      "WHERE o.cliente_id=? ORDER BY o.numero DESC", cid))

    @app.route("/cliente/<int:cid>/excluir", methods=["POST"])
    def cliente_excluir(cid):
        if um("SELECT 1 FROM os WHERE cliente_id=? OR veiculo_id IN "
              "(SELECT id FROM veiculo WHERE cliente_id=?)", cid, cid):
            flash("Não é possível excluir: tem OS vinculada.")
            return redirect(f"/cliente/{cid}")
        bd().execute("DELETE FROM veiculo WHERE cliente_id=?", (cid,))
        bd().execute("DELETE FROM cliente WHERE id=?", (cid,))
        flash("Cliente excluído.")
        return redirect("/clientes")

    @app.route("/veiculo/<int:vid>", methods=["GET", "POST"])
    def veiculo(vid):
        v, erro = um("SELECT * FROM veiculo WHERE id=?", vid) or abort(404), None
        if request.method == "POST":
            d = _campos(request.form, CAMPOS_VEI)
            if "placa" in request.form:
                d["placa"] = db.norm_placa(request.form["placa"])
                if not d["placa"]:
                    erro = "Placa é obrigatória."
                elif um("SELECT 1 FROM veiculo WHERE placa=? AND id<>?", d["placa"], vid):
                    erro = "Placa já cadastrada em outro veículo."
            if not erro:
                update("veiculo", vid, d)
                flash("Veículo salvo.")
                return redirect(f"/veiculo/{vid}")
        return render_template(
            "veiculo.html", erro=erro, v=v,
            cl=um("SELECT * FROM cliente WHERE id=?", v["cliente_id"]),
            oss=todos("SELECT o.*, c.nome FROM os o JOIN cliente c ON c.id=o.cliente_id "
                      "WHERE o.veiculo_id=? ORDER BY o.numero DESC", vid))

    @app.route("/veiculo/<int:vid>/excluir", methods=["POST"])
    def veiculo_excluir(vid):
        v = um("SELECT * FROM veiculo WHERE id=?", vid) or abort(404)
        if um("SELECT 1 FROM os WHERE veiculo_id=?", vid):
            flash("Não é possível excluir: tem OS vinculada.")
            return redirect(f"/veiculo/{vid}")
        bd().execute("DELETE FROM veiculo WHERE id=?", (vid,))
        flash("Veículo excluído.")
        return redirect(f"/cliente/{v['cliente_id']}")

    return app


if __name__ == "__main__":
    import sys
    if sys.argv[1:2] == ["criar-usuario"]:
        # python app.py criar-usuario NOME [--admin]   (senha em OFICINA_NOVA_SENHA, ou perguntada)
        import getpass
        senha = os.environ.get("OFICINA_NOVA_SENHA") or getpass.getpass("Senha: ")
        con = db.conectar(os.environ.get("OFICINA_DB", "oficina.db"))
        try:
            db.criar_usuario(con, sys.argv[2], senha, admin="--admin" in sys.argv)
        except ValueError as e:
            sys.exit(str(e))
        con.commit()
        print(f"Usuário {sys.argv[2]} criado.")
    else:
        # Servidor de desenvolvimento do Flask. Em produção/Docker roda o waitress (ver Dockerfile).
        criar_app().run(host="0.0.0.0", port=8000)
