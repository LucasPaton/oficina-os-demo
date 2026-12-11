"""Popula o banco com dados fictícios e cria as contas de demonstração.

Uso:  DEMO_MODE=1 python seed.py      (banco em OFICINA_DB, padrão oficina.db)

Só roda com DEMO_MODE ligado e só se o banco ainda não tiver usuários, então é seguro
chamar a cada inicialização do container. Todos os nomes, placas e telefones são inventados.
"""
import os
import sys
from datetime import date, timedelta

import db
from app import modo_demo

SENHA_DEMO = "demo1234"
USUARIOS = [("admin", True), ("atendente", False)]

OFICINA = {"oficina_nome": "Oficina Demo", "oficina_cnpj": "00.000.000/0001-00",
           "oficina_telefone": "(11) 90000-0000", "oficina_email": "contato@oficina-demo.example",
           "oficina_endereco": "Rua Exemplo, 100 - Centro - Cidade Fictícia/SP"}

# (nome, telefone, e-mail, [(placa, marca, modelo, ano, cor, combustível)])
CLIENTES = [
    ("Ana Beatriz Moreira", "(11) 90000-0101", "ana.moreira@example.com",
     [("ABC1D23", "Volkswagen", "Gol 1.6", "2018", "Prata", "Flex")]),
    ("Bruno Carvalho Teixeira", "(11) 90000-0102", "",
     [("BRA2E19", "Fiat", "Argo Drive", "2021", "Branco", "Flex"),
      ("DEM0A11", "Fiat", "Strada Freedom", "2022", "Vermelho", "Flex")]),
    ("Carla Nogueira Prado", "(11) 90000-0103", "carla.prado@example.com",
     [("EXE3F45", "Chevrolet", "Onix LT", "2020", "Preto", "Flex")]),
    ("Diego Fonseca Lima", "(11) 90000-0104", "",
     [("FIC4G67", "Toyota", "Corolla XEi", "2019", "Cinza", "Flex")]),
    ("Elaine Duarte Rocha", "(11) 90000-0105", "elaine.rocha@example.com",
     [("GHI5H89", "Honda", "Fit EX", "2016", "Azul", "Flex")]),
    ("Transportes Exemplo Ltda", "(11) 90000-0106", "frota@transportes-exemplo.example",
     [("JKL6I01", "Renault", "Master Furgão", "2017", "Branco", "Diesel")]),
]

P, S = "peca", "servico"
# (índice do veículo na lista achatada, status, dias atrás, km, problema, laudo, pago, forma, itens)
ORDENS = [
    (0, "Entregue", 40, 98200, "Barulho na suspensão dianteira",
     "Bieletas e buchas da bandeja gastas. Substituídas.", True, "Pix",
     [(P, "Bieleta dianteira", 2, 8900), (P, "Bucha da bandeja", 4, 3500), (S, "Mão de obra suspensão", 1, 18000)]),
    (1, "Entregue", 25, 42150, "Revisão dos 40 mil km", "Revisão feita conforme manual.", True, "Cartão de crédito",
     [(P, "Óleo 5W30 sintético (litro)", 4, 5200), (P, "Filtro de óleo", 1, 4500), (P, "Filtro de ar", 1, 6900),
      (S, "Revisão completa", 1, 25000)]),
    (2, "Concluída", 6, 61800, "Ar-condicionado não gela", "Vazamento no condensador. Peça trocada e gás recarregado.",
     False, "", [(P, "Condensador", 1, 72000), (S, "Recarga de gás R134a", 1, 22000), (S, "Mão de obra", 1, 15000)]),
    (3, "Em andamento", 3, 87400, "Luz da injeção acesa e falha em marcha lenta", "", False, "",
     [(P, "Jogo de velas", 1, 16000), (P, "Bobina de ignição", 1, 38000), (S, "Diagnóstico com scanner", 1, 12000)]),
    (4, "Em andamento", 2, 120300, "Troca da correia dentada", "", False, "",
     [(P, "Kit correia dentada + tensor", 1, 54000), (S, "Mão de obra correia", 1, 35000)]),
    (5, "Entrada", 1, 154000, "Freio rangendo e pedal baixo", "", False, "", []),
    (6, "Entrada", 0, 210500, "Revisão de frota: óleo, filtros e freios", "", False, "", []),
    (2, "Cancelada", 15, 61500, "Orçamento de pintura do para-choque", "Cliente desistiu do serviço.", False, "", []),
]


def popular(con):
    for nome, admin in USUARIOS:
        db.criar_usuario(con, nome, SENHA_DEMO, admin=admin, demo=True)
    for k, v in OFICINA.items():
        db.set_cfg(con, k, v)
    veiculos = []  # (veiculo_id, cliente_id), na ordem de CLIENTES
    for nome, tel, email, carros in CLIENTES:
        cid = con.execute("INSERT INTO cliente(nome, telefone, email) VALUES(?,?,?)", (nome, tel, email)).lastrowid
        for placa, marca, modelo, ano, cor, comb in carros:
            vid = con.execute("INSERT INTO veiculo(cliente_id, placa, marca, modelo, ano, cor, combustivel) "
                              "VALUES(?,?,?,?,?,?,?)", (cid, placa, marca, modelo, ano, cor, comb)).lastrowid
            veiculos.append((vid, cid))
    hoje = date.today()
    for iv, status, dias, km, problema, laudo, pago, forma, itens in ORDENS:
        vid, cid = veiculos[iv]
        entrada_d = hoje - timedelta(days=dias)
        entrada = entrada_d.isoformat()
        oid = con.execute(
            "INSERT INTO os(numero, veiculo_id, cliente_id, status, entrada, previsao, km, problema, laudo, "
            "forma_pgto, pago, pago_em) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (db.proximo_numero(con), vid, cid, status, entrada, (entrada_d + timedelta(days=3)).isoformat(),
             km, problema, laudo, forma, int(pago), entrada if pago else None)).lastrowid
        for tipo, desc, qtd, valor in itens:
            con.execute("INSERT INTO os_item(os_id, tipo, descricao, qtd, valor_unit, incluido_em) "
                        "VALUES(?,?,?,?,?,?)", (oid, tipo, desc, qtd, valor, entrada))
    con.commit()


if __name__ == "__main__":
    if not modo_demo():
        sys.exit("seed.py só roda com DEMO_MODE=1 (cria contas com senha pública).")
    con = db.conectar(os.environ.get("OFICINA_DB", "oficina.db"))
    if db.tem_usuarios(con):
        print("Banco já tem usuários; seed ignorado.")
    else:
        popular(con)
        print(f"Seed ok: {len(CLIENTES)} clientes, {len(ORDENS)} OS, usuários admin/atendente (senha {SENHA_DEMO}).")
