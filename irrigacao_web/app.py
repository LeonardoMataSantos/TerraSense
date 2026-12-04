from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from functools import wraps
import sqlite3
import os

from fuzzy_logic import calcular_decisao_fuzzy

app = Flask(__name__)


app.secret_key = "troque-esta-chave-por-uma-bem-aleatoria"

ADMIN_USUARIO = "admin"
ADMIN_SENHA_HASH = generate_password_hash("irrigacao123")

TEMPO_LIMITE_ONLINE = 15


dados = {
    "temperatura": 0,
    "solo": 0,
    "solo_valido": False,
    "bomba": "Desligada",
    "status": "Aguardando dados",
    "tempo_irrigando_segundos": 0
}

ultima_atualizacao = None

ARQUIVO_MODO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modo_atual.txt")
MODOS_VALIDOS = ("automatico", "manual_ligar", "manual_desligar", "fuzzy")


def carregar_modo():
    try:
        with open(ARQUIVO_MODO, encoding="utf-8") as f:
            m = f.read().strip()
    except OSError:
        return "automatico"
    if m == "manual_ligar":
        return "manual_desligar"
    return m if m in MODOS_VALIDOS else "automatico"


def salvar_modo(m):
    try:
        with open(ARQUIVO_MODO, "w", encoding="utf-8") as f:
            f.write(m)
    except OSError:
        pass


modo_atual = carregar_modo()

ultima_decisao_fuzzy = None


def criar_banco():

    conn = sqlite3.connect('dados.db')
    cursor = conn.cursor()

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS leituras (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            temperatura REAL,
            solo INTEGER,
            bomba TEXT,
            data TEXT,
            modo TEXT,
            tempo_irrigando REAL,
            acionamentos INTEGER
        )
    ''')

    colunas = [c[1] for c in cursor.execute("PRAGMA table_info(leituras)")]
    if 'modo' not in colunas:
        cursor.execute("ALTER TABLE leituras ADD COLUMN modo TEXT")
    if 'tempo_irrigando' not in colunas:
        cursor.execute("ALTER TABLE leituras ADD COLUMN tempo_irrigando REAL")
    if 'acionamentos' not in colunas:
        cursor.execute("ALTER TABLE leituras ADD COLUMN acionamentos INTEGER")

    conn.commit()
    conn.close()


criar_banco()


def login_necessario(func):

    @wraps(func)
    def wrapper(*args, **kwargs):

        if not session.get("logado"):

            if request.path.startswith("/api/") or request.path == "/controle":
                return jsonify({"erro": "não autenticado"}), 401

            return redirect(url_for('login'))

        return func(*args, **kwargs)

    return wrapper


@app.route('/login', methods=['GET', 'POST'])
def login():

    erro = None

    if request.method == 'POST':

        usuario = request.form.get('usuario', '')
        senha = request.form.get('senha', '')

        if usuario == ADMIN_USUARIO and check_password_hash(ADMIN_SENHA_HASH, senha):

            session['logado'] = True
            session['usuario'] = usuario

            return redirect(url_for('dashboard'))

        erro = "Usuário ou senha inválidos."

    return render_template('login.html', erro=erro)


@app.route('/logout')
def logout():

    session.clear()

    return redirect(url_for('home'))


@app.route('/')
def home():

    return render_template('index.html')


@app.route('/dashboard')
@login_necessario
def dashboard():

    return render_template('dashboard.html', usuario=session.get('usuario'))


@app.route('/dados', methods=['POST'])
def receber_dados():

    global ultima_atualizacao, ultima_decisao_fuzzy, modo_atual

    temperatura_raw = request.form.get('temperatura', '0')
    solo_raw = request.form.get('solo', '0')
    bomba = request.form.get('bomba', 'Desligada')
    tempo_irrigando_raw = request.form.get('tempo_irrigando', '0')
    acionamentos_raw = request.form.get('acionamentos')

    try:
        temperatura = float(temperatura_raw)
    except (TypeError, ValueError):
        temperatura = 0.0

    try:
        solo_num = int(solo_raw)
    except (TypeError, ValueError):
        solo_num = -1

    try:
        tempo_irrigando = round(float(tempo_irrigando_raw), 1)
    except (TypeError, ValueError):
        tempo_irrigando = dados.get('tempo_irrigando_segundos', 0)

    try:
        acionamentos = int(acionamentos_raw)
    except (TypeError, ValueError):
        acionamentos = None

    solo_valido = solo_num >= 0

    dados['temperatura'] = temperatura
    dados['solo'] = solo_num if solo_valido else 0
    dados['solo_valido'] = solo_valido
    dados['bomba'] = bomba
    dados['status'] = "Online"
    dados['tempo_irrigando_segundos'] = tempo_irrigando

    ultima_atualizacao = datetime.now()

    conn = sqlite3.connect('dados.db')
    cursor = conn.cursor()

    cursor.execute('''
        INSERT INTO leituras (temperatura, solo, bomba, data, modo, tempo_irrigando, acionamentos)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (
        temperatura,
        solo_num,
        bomba,
        ultima_atualizacao.isoformat(),
        modo_atual,
        tempo_irrigando,
        acionamentos
    ))

    conn.commit()
    conn.close()

    if solo_valido:
        ultima_decisao_fuzzy = calcular_decisao_fuzzy(solo_num, temperatura)
    else:
        ultima_decisao_fuzzy = None

    return comando_para_esp32()


def comando_para_esp32():
    if modo_atual == "fuzzy":

        if ultima_decisao_fuzzy is not None and ultima_decisao_fuzzy["liga_bomba"]:
            return "fuzzy_ligar"

        return "fuzzy_desligar"

    return modo_atual


@app.route('/modo', methods=['GET'])
def consultar_modo():
    return comando_para_esp32()


@app.route('/controle', methods=['POST'])
@login_necessario
def controle():

    global modo_atual

    corpo = request.get_json(silent=True) or {}
    acao = corpo.get('acao')

    if acao == 'ligar':
        modo_atual = 'manual_ligar'

    elif acao == 'desligar':
        modo_atual = 'manual_desligar'

    elif acao == 'automatico':
        modo_atual = 'automatico'

    elif acao == 'fuzzy':
        modo_atual = 'fuzzy'

    else:
        return jsonify({"erro": "ação inválida"}), 400

    salvar_modo(modo_atual)

    return jsonify({"ok": True, "modo": modo_atual})


@app.route('/api/dados')
@login_necessario
def api_dados():

    status_calculado = "Aguardando dados"

    if ultima_atualizacao is not None:

        segundos = (datetime.now() - ultima_atualizacao).total_seconds()
        status_calculado = "Online" if segundos <= TEMPO_LIMITE_ONLINE else "Offline"

    resposta = dict(dados)
    resposta['status'] = status_calculado
    resposta['modo'] = modo_atual

    return jsonify(resposta)


@app.route('/api/fuzzy')
@login_necessario
def api_fuzzy():

    if ultima_decisao_fuzzy is None:

        return jsonify({
            "disponivel": False,
            "mensagem": "Aguardando leitura válida do sensor de solo."
        })

    resposta = dict(ultima_decisao_fuzzy)
    resposta['disponivel'] = True
    resposta['modo_ativo'] = (modo_atual == 'fuzzy')

    return jsonify(resposta)


@app.route('/api/historico')
@login_necessario
def historico():

    conn = sqlite3.connect('dados.db')
    cursor = conn.cursor()

    cursor.execute('''
        SELECT temperatura, solo, bomba, data
        FROM leituras
        WHERE solo >= 0
        ORDER BY id DESC
        LIMIT 20
    ''')

    resultado = cursor.fetchall()
    conn.close()

    lista = []

    for temperatura, solo, bomba, data in reversed(resultado):

        lista.append({
            "temperatura": temperatura,
            "solo": solo,
            "bomba": bomba,
            "data": data
        })

    return jsonify(lista)


if __name__ == '__main__':

    app.run(
        host='0.0.0.0',
        port=5000,
        debug=False
    )
