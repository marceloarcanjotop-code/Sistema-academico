import os
from io import BytesIO
from functools import wraps

from flask import Flask, flash, jsonify, redirect, render_template, request, send_file, session, url_for
from mysql.connector import Error

from db import IntegrityError, database_label, execute, fetch_all, fetch_one, is_sqlite
from relatorios import gerar_relatorio_json, gerar_relatorio_pdf
from auth import autenticar_usuario, registrar_usuario


app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET_KEY", "sistema-academico-dev")


TIPOS_USUARIO = {"aluno", "professor", "secretaria"}


def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "usuario_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated_function


def staff_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "usuario_id" not in session:
            return redirect(url_for("login"))
        if session.get("usuario_tipo") == "aluno":
            return redirect(url_for("minhas_disciplinas"))
        return f(*args, **kwargs)

    return decorated_function


def secretaria_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if "usuario_id" not in session:
            return redirect(url_for("login"))
        if session.get("usuario_tipo") != "secretaria":
            flash("Apenas a secretaria pode gerenciar cadastros.", "warning")
            return redirect(url_for("alunos"))
        return f(*args, **kwargs)

    return decorated_function


def iniciar_sessao(usuario):
    session["usuario_id"] = usuario["id"]
    session["usuario_nome"] = usuario["nome"]
    session["usuario_email"] = usuario["email"]
    session["usuario_tipo"] = usuario["tipo"]
    session["aluno_id"] = usuario.get("aluno_id")
    session["professor_id"] = usuario.get("professor_id")


def destino_por_tipo(tipo):
    if tipo == "aluno":
        return "minhas_disciplinas"
    if tipo == "professor":
        return "alunos"
    return "index"


def coletar_dados_registro(form):
    return {
        "tipo": form.get("tipo", "").strip(),
        "nome": form.get("nome", "").strip(),
        "email": form.get("email", "").strip().lower(),
        "senha": form.get("password", "").strip(),
        "senha2": form.get("password2", "").strip(),
        "cpf": form.get("cpf", "").strip(),
        "matricula": form.get("matricula", "").strip(),
        "curso": form.get("curso", "").strip(),
        "registro": form.get("registro", "").strip(),
        "area": form.get("area", "").strip(),
    }


def validar_registro(dados):
    if dados["tipo"] not in TIPOS_USUARIO:
        return "Escolha aluno, professor ou secretaria antes de cadastrar."
    if not dados["nome"] or not dados["email"] or not dados["senha"]:
        return "Preencha nome, email e senha."
    if "@" not in dados["email"]:
        return "Informe um email valido."
    if dados["senha"] != dados["senha2"]:
        return "As senhas nao correspondem."
    if len(dados["senha"]) < 6:
        return "A senha deve ter pelo menos 6 caracteres."
    if dados["tipo"] == "aluno" and (
        not dados["cpf"] or not dados["matricula"] or not dados["curso"]
    ):
        return "Para aluno, informe CPF, matricula e curso."
    if dados["tipo"] == "professor" and (
        not dados["cpf"] or not dados["registro"] or not dados["area"]
    ):
        return "Para professor, informe CPF, registro e area."
    return None


def get_dashboard_counts():
    return {
        "alunos": fetch_one("SELECT COUNT(*) AS total FROM alunos")["total"],
        "professores": fetch_one("SELECT COUNT(*) AS total FROM professores")["total"],
        "disciplinas": fetch_one("SELECT COUNT(*) AS total FROM disciplinas")["total"],
        "matriculas": fetch_one(
            "SELECT COUNT(*) AS total FROM matriculas WHERE ativo = 1"
        )["total"],
    }


def get_dados_relatorio_banco():
    alunos = fetch_all(
        """
        SELECT id, nome, cpf, matricula, curso, criado_em
          FROM alunos
         ORDER BY nome
        """
    )
    professores = fetch_all(
        """
        SELECT id, nome, cpf, registro, area, criado_em
          FROM professores
         ORDER BY nome
        """
    )
    disciplinas = fetch_all(
        """
        SELECT d.id, d.nome, d.codigo, d.carga_horaria,
               COALESCE(p.nome, 'Sem professor') AS professor,
               d.criado_em
          FROM disciplinas d
          LEFT JOIN professores p ON p.id = d.professor_id
         ORDER BY d.nome
        """
    )
    matriculas = fetch_all(
        """
        SELECT m.id, a.nome AS aluno, a.matricula,
               d.nome AS disciplina, d.codigo,
               CASE WHEN m.ativo = 1 THEN 'ativa' ELSE 'removida' END AS status,
               m.criado_em, m.removido_em
          FROM matriculas m
          JOIN alunos a ON a.id = m.aluno_id
          JOIN disciplinas d ON d.id = m.disciplina_id
         ORDER BY d.nome, a.nome
        """
    )

    return {
        "banco": database_label(),
        "alunos": alunos,
        "professores": professores,
        "disciplinas": disciplinas,
        "matriculas": matriculas,
    }


@app.errorhandler(Error)
def handle_database_error(error):
    return render_template("erro.html", error=error), 500


@app.route("/login", methods=["GET", "POST"])
def login():
    tipo = request.values.get("tipo", "aluno").strip()
    if tipo not in TIPOS_USUARIO:
        tipo = "aluno"

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        senha = request.form.get("password", "").strip()
        resultado = autenticar_usuario(email, senha, tipo)
        if resultado["success"]:
            iniciar_sessao(resultado["usuario"])
            return redirect(url_for(destino_por_tipo(tipo)))
        flash(resultado["error"], "warning")

    return render_template("login.html", tipo=tipo, modo="login")


@app.route("/cadastro", methods=["GET", "POST"])
def cadastro():
    tipo = request.values.get("tipo", "aluno").strip()
    if tipo not in TIPOS_USUARIO:
        tipo = "aluno"

    if request.method == "POST":
        dados = coletar_dados_registro(request.form)
        erro = validar_registro(dados)
        if erro:
            flash(erro, "warning")
            return render_template("login.html", tipo=dados["tipo"], modo="cadastro")

        try:
            resultado = registrar_usuario(dados)
        except IntegrityError:
            resultado = {"success": False, "error": "Ja existe cadastro com estes dados."}

        if resultado["success"]:
            flash("Cadastro realizado. Agora entre com seu email e senha.", "success")
            return redirect(url_for("login", tipo=dados["tipo"]))
        flash(resultado["error"], "warning")
        return render_template("login.html", tipo=dados["tipo"], modo="cadastro")

    return render_template("login.html", tipo=tipo, modo="cadastro")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/minhas-disciplinas")
@login_required
def minhas_disciplinas():
    if session.get("usuario_tipo") != "aluno":
        return redirect(url_for("index"))

    disciplinas = []
    if session.get("aluno_id"):
        disciplinas = fetch_all(
            """
            SELECT m.id AS matricula_id,
                   d.nome AS disciplina,
                   COALESCE(p.nome, 'Sem professor') AS professor,
                   m.nota
              FROM matriculas m
              JOIN disciplinas d ON d.id = m.disciplina_id
              LEFT JOIN professores p ON p.id = d.professor_id
             WHERE m.aluno_id = %s AND m.ativo = 1
             ORDER BY d.nome
            """,
            (session["aluno_id"],),
        )

    return render_template("aluno_dashboard.html", disciplinas=disciplinas)


@app.route("/")
@secretaria_required
def index():
    counts = get_dashboard_counts()
    disciplinas = fetch_all(
        """
        SELECT d.id, d.nome, d.codigo, d.carga_horaria,
               COALESCE(p.nome, 'Sem professor') AS professor,
               COUNT(m.aluno_id) AS total_alunos
          FROM disciplinas d
          LEFT JOIN professores p ON p.id = d.professor_id
          LEFT JOIN matriculas m ON m.disciplina_id = d.id AND m.ativo = 1
         GROUP BY d.id, d.nome, d.codigo, d.carga_horaria, p.nome
         ORDER BY d.nome
        """
    )
    return render_template(
        "index.html",
        counts=counts,
        database_label=database_label(),
        disciplinas=disciplinas,
    )


@app.get("/relatorios/json")
@secretaria_required
def baixar_relatorio_json():
    conteudo = gerar_relatorio_json(get_dados_relatorio_banco())
    return send_file(
        BytesIO(conteudo.encode("utf-8")),
        mimetype="application/json",
        as_attachment=True,
        download_name="relatorio_academico.json",
    )


@app.get("/relatorios/pdf")
@secretaria_required
def baixar_relatorio_pdf():
    conteudo = gerar_relatorio_pdf(get_dados_relatorio_banco())
    return send_file(
        BytesIO(conteudo),
        mimetype="application/pdf",
        as_attachment=True,
        download_name="relatorio_academico.pdf",
    )


@app.route("/alunos", methods=["GET", "POST"])
@staff_required
def alunos():
    if request.method == "POST":
        if session.get("usuario_tipo") != "secretaria":
            flash("Apenas a secretaria pode cadastrar alunos.", "warning")
            return redirect(url_for("alunos"))
        try:
            execute(
                """
                INSERT INTO alunos (nome, cpf, matricula, curso)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    request.form["nome"].strip(),
                    request.form["cpf"].strip(),
                    request.form["matricula"].strip(),
                    request.form["curso"].strip(),
                ),
            )
            flash("Aluno cadastrado com sucesso.", "success")
        except IntegrityError:
            flash("Ja existe aluno com este CPF ou matricula.", "warning")
        return redirect(url_for("alunos"))

    pesquisa = request.args.get("pesquisa", "").strip()
    filtro_nome = ""
    params = ()
    if pesquisa:
        filtro_nome = "WHERE LOWER(a.nome) LIKE LOWER(%s)"
        params = (f"%{pesquisa}%",)

    group_concat = "GROUP_CONCAT(d.nome, ', ')" if is_sqlite() else "GROUP_CONCAT(d.nome ORDER BY d.nome SEPARATOR ', ')"
    lista = fetch_all(
        f"""
        SELECT a.*,
               {group_concat} AS disciplinas
          FROM alunos a
          LEFT JOIN matriculas m ON m.aluno_id = a.id AND m.ativo = 1
          LEFT JOIN disciplinas d ON d.id = m.disciplina_id
         {filtro_nome}
         GROUP BY a.id
         ORDER BY a.nome
        """,
        params,
    )
    return render_template("alunos.html", alunos=lista, pesquisa=pesquisa)


@app.route("/alunos/<int:aluno_id>/notas")
@staff_required
def notas_aluno(aluno_id):
    aluno = fetch_one("SELECT * FROM alunos WHERE id = %s", (aluno_id,))
    if not aluno:
        flash("Aluno nao encontrado.", "warning")
        return redirect(url_for("alunos"))

    notas = fetch_all(
        """
        SELECT m.id AS matricula_id, d.nome AS disciplina, d.codigo,
               COALESCE(p.nome, 'Sem professor') AS professor,
               m.nota
          FROM matriculas m
          JOIN disciplinas d ON d.id = m.disciplina_id
          LEFT JOIN professores p ON p.id = d.professor_id
         WHERE m.aluno_id = %s AND m.ativo = 1
         ORDER BY d.nome
        """,
        (aluno_id,),
    )
    return render_template(
        "alunos.html",
        alunos=[],
        pesquisa="",
        aluno_selecionado=aluno,
        notas_aluno=notas,
    )


@app.post("/matriculas/<int:matricula_id>/nota")
@staff_required
def atualizar_nota(matricula_id):
    nota_raw = request.form.get("nota", "").strip()
    nota = None
    if nota_raw:
        try:
            nota = float(nota_raw.replace(",", "."))
        except ValueError:
            return jsonify({"success": False, "error": "Informe uma nota valida."}), 400
        if nota < 0 or nota > 10:
            return jsonify({"success": False, "error": "A nota deve estar entre 0 e 10."}), 400

    matricula = fetch_one(
        "SELECT id FROM matriculas WHERE id = %s AND ativo = 1",
        (matricula_id,),
    )
    if not matricula:
        return jsonify({"success": False, "error": "Matricula nao encontrada."}), 404

    execute("UPDATE matriculas SET nota = %s WHERE id = %s", (nota, matricula_id))
    return jsonify(
        {
            "success": True,
            "message": "Nota atualizada com sucesso.",
            "nota": nota,
            "nota_formatada": formatar_nota(nota),
        }
    )


@app.get("/api/minhas-notas")
@login_required
def api_minhas_notas():
    if session.get("usuario_tipo") != "aluno":
        return jsonify({"success": False, "error": "Acesso negado."}), 403

    notas = []
    if session.get("aluno_id"):
        notas = fetch_all(
            """
            SELECT m.id AS matricula_id, d.nome AS disciplina,
                   COALESCE(p.nome, 'Sem professor') AS professor,
                   m.nota
              FROM matriculas m
              JOIN disciplinas d ON d.id = m.disciplina_id
              LEFT JOIN professores p ON p.id = d.professor_id
             WHERE m.aluno_id = %s AND m.ativo = 1
             ORDER BY d.nome
            """,
            (session["aluno_id"],),
        )

    return jsonify(
        {
            "success": True,
            "notas": [
                {
                    "matricula_id": item["matricula_id"],
                    "disciplina": item["disciplina"],
                    "professor": item["professor"],
                    "nota": item["nota"],
                    "nota_formatada": formatar_nota(item["nota"]),
                }
                for item in notas
            ],
        }
    )


def formatar_nota(nota):
    if nota is None:
        return "Sem nota"
    return f"{float(nota):.1f}".replace(".", ",")


@app.route("/alunos/<int:aluno_id>/editar", methods=["GET", "POST"])
@secretaria_required
def editar_aluno(aluno_id):
    aluno = fetch_one("SELECT * FROM alunos WHERE id = %s", (aluno_id,))
    if not aluno:
        flash("Aluno nao encontrado.", "warning")
        return redirect(url_for("alunos"))

    if request.method == "POST":
        try:
            execute(
                """
                UPDATE alunos
                   SET nome = %s, cpf = %s, matricula = %s, curso = %s
                 WHERE id = %s
                """,
                (
                    request.form["nome"].strip(),
                    request.form["cpf"].strip(),
                    request.form["matricula"].strip(),
                    request.form["curso"].strip(),
                    aluno_id,
                ),
            )
            flash("Aluno atualizado com sucesso.", "success")
            return redirect(url_for("alunos"))
        except IntegrityError:
            flash("Ja existe aluno com este CPF ou matricula.", "warning")

    return render_template("editar_aluno.html", aluno=aluno)


@app.route("/professores", methods=["GET", "POST"])
@secretaria_required
def professores():
    if request.method == "POST":
        try:
            execute(
                """
                INSERT INTO professores (nome, cpf, registro, area)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    request.form["nome"].strip(),
                    request.form["cpf"].strip(),
                    request.form["registro"].strip(),
                    request.form["area"].strip(),
                ),
            )
            flash("Professor cadastrado com sucesso.", "success")
        except IntegrityError:
            flash("Ja existe professor com este CPF ou registro.", "warning")
        return redirect(url_for("professores"))

    group_concat = "GROUP_CONCAT(d.nome, ', ')" if is_sqlite() else "GROUP_CONCAT(d.nome ORDER BY d.nome SEPARATOR ', ')"
    lista = fetch_all(
        f"""
        SELECT p.*,
               {group_concat} AS disciplinas
          FROM professores p
          LEFT JOIN disciplinas d ON d.professor_id = p.id
         GROUP BY p.id
         ORDER BY p.nome
        """
    )
    return render_template("professores.html", professores=lista)


@app.route("/professores/<int:professor_id>/editar", methods=["GET", "POST"])
@secretaria_required
def editar_professor(professor_id):
    professor = fetch_one("SELECT * FROM professores WHERE id = %s", (professor_id,))
    if not professor:
        flash("Professor nao encontrado.", "warning")
        return redirect(url_for("professores"))

    if request.method == "POST":
        try:
            execute(
                """
                UPDATE professores
                   SET nome = %s, cpf = %s, registro = %s, area = %s
                 WHERE id = %s
                """,
                (
                    request.form["nome"].strip(),
                    request.form["cpf"].strip(),
                    request.form["registro"].strip(),
                    request.form["area"].strip(),
                    professor_id,
                ),
            )
            flash("Professor atualizado com sucesso.", "success")
            return redirect(url_for("professores"))
        except IntegrityError:
            flash("Ja existe professor com este CPF ou registro.", "warning")

    return render_template("editar_professor.html", professor=professor)


@app.route("/disciplinas", methods=["GET", "POST"])
@secretaria_required
def disciplinas():
    if request.method == "POST":
        professor_id = request.form.get("professor_id") or None
        try:
            execute(
                """
                INSERT INTO disciplinas (nome, codigo, carga_horaria, professor_id)
                VALUES (%s, %s, %s, %s)
                """,
                (
                    request.form["nome"].strip(),
                    request.form["codigo"].strip(),
                    int(request.form["carga_horaria"]),
                    professor_id,
                ),
            )
            flash("Disciplina cadastrada com sucesso.", "success")
        except IntegrityError:
            flash("Ja existe disciplina com este codigo.", "warning")
        return redirect(url_for("disciplinas"))

    professores_lista = fetch_all("SELECT id, nome FROM professores ORDER BY nome")
    lista = fetch_all(
        """
        SELECT d.*, COALESCE(p.nome, 'Sem professor') AS professor,
               COUNT(m.aluno_id) AS total_alunos
          FROM disciplinas d
          LEFT JOIN professores p ON p.id = d.professor_id
          LEFT JOIN matriculas m ON m.disciplina_id = d.id AND m.ativo = 1
         GROUP BY d.id, p.nome
         ORDER BY d.nome
        """
    )
    return render_template(
        "disciplinas.html", disciplinas=lista, professores=professores_lista
    )


@app.route("/disciplinas/<int:disciplina_id>/editar", methods=["GET", "POST"])
@secretaria_required
def editar_disciplina(disciplina_id):
    disciplina = fetch_one("SELECT * FROM disciplinas WHERE id = %s", (disciplina_id,))
    if not disciplina:
        flash("Disciplina nao encontrada.", "warning")
        return redirect(url_for("disciplinas"))

    professores_lista = fetch_all("SELECT id, nome FROM professores ORDER BY nome")

    if request.method == "POST":
        professor_id = request.form.get("professor_id") or None
        try:
            execute(
                """
                UPDATE disciplinas
                   SET nome = %s, codigo = %s, carga_horaria = %s, professor_id = %s
                 WHERE id = %s
                """,
                (
                    request.form["nome"].strip(),
                    request.form["codigo"].strip(),
                    int(request.form["carga_horaria"]),
                    professor_id,
                    disciplina_id,
                ),
            )
            flash("Disciplina atualizada com sucesso.", "success")
            return redirect(url_for("disciplinas"))
        except IntegrityError:
            flash("Ja existe disciplina com este codigo.", "warning")

    return render_template(
        "editar_disciplina.html",
        disciplina=disciplina,
        professores=professores_lista,
    )


@app.route("/matriculas", methods=["GET", "POST"])
@secretaria_required
def matriculas():
    if request.method == "POST":
        aluno_id = request.form["aluno_id"]
        disciplina_id = request.form["disciplina_id"]
        matricula_existente = fetch_one(
            """
            SELECT id, ativo
              FROM matriculas
             WHERE aluno_id = %s AND disciplina_id = %s
            """,
            (aluno_id, disciplina_id),
        )

        if matricula_existente and matricula_existente["ativo"]:
            flash("Este aluno ja esta matriculado nessa disciplina.", "warning")
        elif matricula_existente:
            execute(
                """
                UPDATE matriculas
                   SET nota = %s, ativo = 1, removido_em = NULL
                 WHERE id = %s
                """,
                (request.form.get("nota") or None, matricula_existente["id"]),
            )
            flash("Matricula reativada com sucesso.", "success")
        else:
            try:
                execute(
                    """
                    INSERT INTO matriculas (aluno_id, disciplina_id, nota, ativo)
                    VALUES (%s, %s, %s, 1)
                    """,
                    (aluno_id, disciplina_id, request.form.get("nota") or None),
                )
                flash("Aluno matriculado com sucesso.", "success")
            except IntegrityError:
                flash("Este aluno ja esta matriculado nessa disciplina.", "warning")
        return redirect(url_for("matriculas"))

    alunos_lista = fetch_all("SELECT id, nome, matricula FROM alunos ORDER BY nome")
    disciplinas_lista = fetch_all("SELECT id, nome, codigo FROM disciplinas ORDER BY nome")
    lista = fetch_all(
        """
        SELECT m.id, a.nome AS aluno, a.matricula, d.nome AS disciplina, d.codigo, m.nota
          FROM matriculas m
          JOIN alunos a ON a.id = m.aluno_id
          JOIN disciplinas d ON d.id = m.disciplina_id
         WHERE m.ativo = 1
         ORDER BY d.nome, a.nome
        """
    )
    return render_template(
        "matriculas.html",
        alunos=alunos_lista,
        disciplinas=disciplinas_lista,
        matriculas=lista,
    )


@app.route("/matriculas/<int:matricula_id>/editar", methods=["GET", "POST"])
@secretaria_required
def editar_matricula(matricula_id):
    matricula = fetch_one("SELECT * FROM matriculas WHERE id = %s", (matricula_id,))
    if not matricula:
        flash("Matricula nao encontrada.", "warning")
        return redirect(url_for("matriculas"))

    alunos_lista = fetch_all("SELECT id, nome, matricula FROM alunos ORDER BY nome")
    disciplinas_lista = fetch_all("SELECT id, nome, codigo FROM disciplinas ORDER BY nome")

    if request.method == "POST":
        try:
            execute(
                """
                UPDATE matriculas
                   SET aluno_id = %s, disciplina_id = %s, nota = %s, ativo = 1, removido_em = NULL
                 WHERE id = %s
                """,
                (
                    request.form["aluno_id"],
                    request.form["disciplina_id"],
                    request.form.get("nota") or None,
                    matricula_id,
                ),
            )
            flash("Matricula atualizada com sucesso.", "success")
            return redirect(url_for("matriculas"))
        except IntegrityError:
            flash("Este aluno ja esta matriculado nessa disciplina.", "warning")

    return render_template(
        "editar_matricula.html",
        matricula=matricula,
        alunos=alunos_lista,
        disciplinas=disciplinas_lista,
    )


@app.post("/matriculas/<int:matricula_id>/excluir")
@secretaria_required
def excluir_matricula(matricula_id):
    execute(
        """
        UPDATE matriculas
           SET ativo = 0, removido_em = CURRENT_TIMESTAMP
         WHERE id = %s
        """,
        (matricula_id,),
    )
    flash("Matricula removida da interface. O registro continua no banco.", "success")
    return redirect(url_for("matriculas"))


if __name__ == "__main__":
    app.run(debug=True)
