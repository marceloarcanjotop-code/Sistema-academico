import hashlib
import secrets

from db import execute, fetch_one


def hash_password(password):
    salt = secrets.token_hex(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000
    ).hex()
    return password_hash, salt


def verify_password(password, password_hash, salt):
    current_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000
    ).hex()
    return secrets.compare_digest(current_hash, password_hash)


def autenticar_usuario(email, senha, tipo):
    usuario = fetch_one(
        """
        SELECT id, nome, email, tipo, aluno_id, professor_id, password_hash, password_salt
          FROM usuarios
         WHERE email = %s AND tipo = %s
        """,
        (email, tipo),
    )
    if not usuario or not verify_password(
        senha, usuario["password_hash"], usuario["password_salt"]
    ):
        return {"success": False, "error": "Login, senha ou tipo incorretos."}

    return {"success": True, "usuario": usuario}


def registrar_usuario(dados):
    email = dados["email"]
    tipo = dados["tipo"]
    existente = fetch_one("SELECT id FROM usuarios WHERE email = %s", (email,))
    if existente:
        return {"success": False, "error": "Este email ja esta cadastrado."}

    aluno_id = None
    professor_id = None

    if tipo == "aluno":
        aluno = fetch_one(
            "SELECT id FROM alunos WHERE cpf = %s OR matricula = %s",
            (dados["cpf"], dados["matricula"]),
        )
        if aluno:
            aluno_id = aluno["id"]
        else:
            aluno_id = execute(
                """
                INSERT INTO alunos (nome, cpf, matricula, curso)
                VALUES (%s, %s, %s, %s)
                """,
                (dados["nome"], dados["cpf"], dados["matricula"], dados["curso"]),
            )

    if tipo == "professor":
        professor = fetch_one(
            "SELECT id FROM professores WHERE cpf = %s OR registro = %s",
            (dados["cpf"], dados["registro"]),
        )
        if professor:
            professor_id = professor["id"]
        else:
            professor_id = execute(
                """
                INSERT INTO professores (nome, cpf, registro, area)
                VALUES (%s, %s, %s, %s)
                """,
                (dados["nome"], dados["cpf"], dados["registro"], dados["area"]),
            )

    password_hash, password_salt = hash_password(dados["senha"])
    execute(
        """
        INSERT INTO usuarios
            (nome, email, password_hash, password_salt, tipo, aluno_id, professor_id)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            dados["nome"],
            email,
            password_hash,
            password_salt,
            tipo,
            aluno_id,
            professor_id,
        ),
    )
    return {"success": True}
