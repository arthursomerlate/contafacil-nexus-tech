from flask import Flask, render_template, request, redirect, url_for, flash
import sqlite3
from pathlib import Path
from datetime import date

app = Flask(__name__)
app.secret_key = "contafacil-chave-local"
DB_PATH = Path(__file__).with_name("contafacil.db")

CONTAS_INICIAIS = [
    ("1.1.01", "Caixa", "ATIVO", "CIRCULANTE", "D"),
    ("1.1.02", "Bancos Conta Movimento", "ATIVO", "CIRCULANTE", "D"),
    ("1.1.03", "Contas a Receber", "ATIVO", "CIRCULANTE", "D"),
    ("1.1.04", "Estoques de Mercadorias", "ATIVO", "CIRCULANTE", "D"),
    ("1.2.01", "Veículos", "ATIVO", "NAO_CIRCULANTE", "D"),
    ("1.2.02", "Máquinas e Equipamentos", "ATIVO", "NAO_CIRCULANTE", "D"),
    ("2.1.01", "Fornecedores", "PASSIVO", "CIRCULANTE", "C"),
    ("2.1.02", "Empréstimos e Financiamentos", "PASSIVO", "CIRCULANTE", "C"),
    ("2.1.03", "Impostos a Pagar", "PASSIVO", "CIRCULANTE", "C"),
    ("3.1.01", "Capital Social", "PL", "PATRIMONIO_LIQUIDO", "C"),
    ("3.1.02", "Lucros ou Prejuízos Acumulados", "PL", "PATRIMONIO_LIQUIDO", "C"),
    ("4.1.01", "Receita de Vendas", "RECEITA", "RESULTADO", "C"),
    ("5.1.01", "Custo das Mercadorias Vendidas (CMV)", "DESPESA", "RESULTADO", "D"),
    ("5.1.02", "Despesas Operacionais", "DESPESA", "RESULTADO", "D"),
    ("5.1.03", "Despesas Administrativas", "DESPESA", "RESULTADO", "D"),
]

def conectar():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def iniciar_banco():
    with conectar() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS empresas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS plano_contas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT UNIQUE NOT NULL,
            nome TEXT NOT NULL,
            grupo TEXT NOT NULL,
            subgrupo TEXT NOT NULL,
            natureza TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS lancamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data TEXT NOT NULL,
            historico TEXT NOT NULL,
            valor REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS partidas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lancamento_id INTEGER NOT NULL,
            conta_id INTEGER NOT NULL,
            tipo TEXT NOT NULL CHECK(tipo IN ('D','C')),
            valor REAL NOT NULL,
            FOREIGN KEY(lancamento_id) REFERENCES lancamentos(id),
            FOREIGN KEY(conta_id) REFERENCES plano_contas(id)
        );
        """)
        if db.execute("SELECT COUNT(*) FROM empresas").fetchone()[0] == 0:
            db.execute("INSERT INTO empresas (nome) VALUES (?)", ("Empresa Exemplo",))
        if db.execute("SELECT COUNT(*) FROM plano_contas").fetchone()[0] == 0:
            db.executemany(
                "INSERT INTO plano_contas (codigo,nome,grupo,subgrupo,natureza) VALUES (?,?,?,?,?)",
                CONTAS_INICIAIS
            )

def contas_com_saldo(db):
    contas = db.execute("SELECT * FROM plano_contas ORDER BY codigo").fetchall()
    resultado = []
    for c in contas:
        deb = db.execute("SELECT COALESCE(SUM(valor),0) FROM partidas WHERE conta_id=? AND tipo='D'", (c["id"],)).fetchone()[0]
        cred = db.execute("SELECT COALESCE(SUM(valor),0) FROM partidas WHERE conta_id=? AND tipo='C'", (c["id"],)).fetchone()[0]
        saldo = deb - cred if c["natureza"] == "D" else cred - deb
        resultado.append({**dict(c), "debito": deb, "credito": cred, "saldo": saldo})
    return resultado

def totais():
    with conectar() as db:
        contas = contas_com_saldo(db)
    soma = lambda grupo, sub=None: sum(c["saldo"] for c in contas if c["grupo"] == grupo and (sub is None or c["subgrupo"] == sub))
    ativo_c = soma("ATIVO", "CIRCULANTE")
    ativo_nc = soma("ATIVO", "NAO_CIRCULANTE")
    passivo_c = soma("PASSIVO", "CIRCULANTE")
    passivo_nc = soma("PASSIVO", "NAO_CIRCULANTE")
    pl_contas = soma("PL")
    receita = soma("RECEITA")
    despesas = soma("DESPESA")
    resultado = receita - despesas
    ativo = ativo_c + ativo_nc
    passivo = passivo_c + passivo_nc
    pl = pl_contas + resultado
    caixa_bancos = sum(c["saldo"] for c in contas if c["codigo"] in ("1.1.01", "1.1.02"))
    liquidez = ativo_c / passivo_c if passivo_c else None
    endividamento = (passivo / ativo * 100) if ativo else 0
    return locals()

@app.route("/")
def inicio():
    t = totais()
    return render_template("index.html", t=t, pagina="inicio")

@app.route("/lancamentos", methods=["GET", "POST"])
def lancamentos():
    with conectar() as db:
        contas = db.execute("SELECT * FROM plano_contas ORDER BY codigo").fetchall()
        if request.method == "POST":
            data_l = request.form.get("data") or date.today().isoformat()
            historico = request.form.get("historico", "").strip()
            try:
                valor = round(float(request.form.get("valor", "0").replace(",", ".")), 2)
                debito = int(request.form["debito"])
                credito = int(request.form["credito"])
                if not historico or valor <= 0 or debito == credito:
                    raise ValueError
                else:
                    cur = db.execute(
                        "INSERT INTO lancamentos (data,historico,valor) VALUES (?,?,?)",
                        (data_l, historico, valor)
                    )
                    lid = cur.lastrowid

                    db.executemany(
                        "INSERT INTO partidas (lancamento_id,conta_id,tipo,valor) VALUES (?,?,?,?)",
                        [(lid, debito, "D", valor), (lid, credito, "C", valor)]
                    )

                    totais = db.execute("""
                        SELECT
                            COALESCE(SUM(CASE WHEN tipo='D' THEN valor ELSE 0 END), 0),
                            COALESCE(SUM(CASE WHEN tipo='C' THEN valor ELSE 0 END), 0)
                        FROM partidas
                        WHERE lancamento_id=?
                    """, (lid,)).fetchone()

                    if round(totais[0], 2) != round(totais[1], 2):
                        db.rollback()
                        flash("Lançamento não balanceado! Confira débitos e créditos.", "erro")
                    else:
                        db.commit()
                        flash("Lançamento registrado com débitos e créditos iguais!", "sucesso")
                        return redirect(url_for("lancamentos"))
            except (ValueError, KeyError):
                flash("Confira a data, o histórico, o valor e as contas selecionadas.", "erro")
        historico = db.execute("""
            SELECT l.*, d.nome AS conta_debito, c.nome AS conta_credito
            FROM lancamentos l
            JOIN partidas pd ON pd.lancamento_id=l.id AND pd.tipo='D'
            JOIN plano_contas d ON d.id=pd.conta_id
            JOIN partidas pc ON pc.lancamento_id=l.id AND pc.tipo='C'
            JOIN plano_contas c ON c.id=pc.conta_id
            ORDER BY l.data DESC, l.id DESC
        """).fetchall()
    return render_template("lancamentos.html", contas=contas, historico=historico, pagina="lancamentos", hoje=date.today().isoformat())

@app.route("/plano")
def plano():
    with conectar() as db:
        contas = db.execute("SELECT * FROM plano_contas ORDER BY codigo").fetchall()
    return render_template("plano.html", contas=contas, pagina="plano")

@app.route("/razao")
def razao():
    with conectar() as db:
        contas = db.execute("SELECT * FROM plano_contas ORDER BY codigo").fetchall()
        selecionada = request.args.get("conta", type=int)
        if not selecionada and contas:
            selecionada = contas[0]["id"]
        conta = db.execute("SELECT * FROM plano_contas WHERE id=?", (selecionada,)).fetchone() if selecionada else None
        movimentos = []
        saldo = 0
        if conta:
            linhas = db.execute("""
                SELECT l.data,l.historico,p.tipo,p.valor
                FROM partidas p JOIN lancamentos l ON l.id=p.lancamento_id
                WHERE p.conta_id=? ORDER BY l.data,l.id,p.id
            """, (selecionada,)).fetchall()
            for linha in linhas:
                saldo += linha["valor"] if (linha["tipo"] == conta["natureza"]) else -linha["valor"]
                movimentos.append({**dict(linha), "saldo": saldo})
    return render_template("razao.html", contas=contas, conta=conta, movimentos=movimentos, pagina="razao")

@app.route("/balanco")
def balanco():
    t = totais()
    return render_template("balanco.html", t=t, pagina="balanco")

@app.route("/dre")
def dre():
    t = totais()
    return render_template("dre.html", t=t, pagina="dre")

if __name__ == "__main__":
    iniciar_banco()
    app.run(debug=True)
