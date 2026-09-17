import base64
import io
import os
import re
import secrets
import smtplib
import ssl
from html import escape
from datetime import datetime, timedelta
from email.message import EmailMessage
from functools import wraps
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash
import mysql.connector
from mysql.connector import Error as MySQLError


BASE_DIR = Path(__file__).resolve().parent
def load_local_environment():
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


load_local_environment()

app = Flask(__name__)
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY", "troque-esta-chave-antes-de-publicar"),
    SMTP_HOST=os.environ.get("SMTP_HOST"),
    SMTP_PORT=int(os.environ.get("SMTP_PORT", "587")),
    SMTP_USERNAME=os.environ.get("SMTP_USERNAME"),
    SMTP_PASSWORD=os.environ.get("SMTP_PASSWORD"),
    SMTP_FROM=os.environ.get("SMTP_FROM"),
    MYSQL_HOST=os.environ.get("MYSQL_HOST", "127.0.0.1"),
    MYSQL_PORT=int(os.environ.get("MYSQL_PORT", "3306")),
    MYSQL_USER=os.environ.get("MYSQL_USER", "root"),
    MYSQL_PASSWORD=os.environ.get("MYSQL_PASSWORD"),
    MYSQL_DATABASE=os.environ.get("MYSQL_DATABASE", "lions_seminovos"),
)


class MySQLDatabase:
    def __enter__(self):
        self.connection = mysql.connector.connect(
            host=app.config["MYSQL_HOST"],
            port=app.config["MYSQL_PORT"],
            user=app.config["MYSQL_USER"],
            password=app.config["MYSQL_PASSWORD"],
            database=app.config["MYSQL_DATABASE"],
        )
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is None:
            self.connection.commit()
        else:
            self.connection.rollback()
        self.connection.close()

    def execute(self, query, params=()):
        cursor = self.connection.cursor(dictionary=True)
        cursor.execute(query.replace("?", "%s"), params)
        return cursor

    def executemany(self, query, params):
        cursor = self.connection.cursor()
        cursor.executemany(query.replace("?", "%s"), params)
        return cursor


def db_connection():
    return MySQLDatabase()


def init_database():
    database_name = app.config["MYSQL_DATABASE"]
    if not re.fullmatch(r"[A-Za-z0-9_]+", database_name):
        raise RuntimeError("MYSQL_DATABASE possui um nome inválido.")

    bootstrap = mysql.connector.connect(
        host=app.config["MYSQL_HOST"],
        port=app.config["MYSQL_PORT"],
        user=app.config["MYSQL_USER"],
        password=app.config["MYSQL_PASSWORD"],
    )
    bootstrap_cursor = bootstrap.cursor()
    bootstrap_cursor.execute(
        f"CREATE DATABASE IF NOT EXISTS `{database_name}` "
        "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
    )
    bootstrap_cursor.close()
    bootstrap.close()

    with db_connection() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                name VARCHAR(120) NOT NULL,
                username VARCHAR(30) NOT NULL UNIQUE,
                email VARCHAR(255) NOT NULL UNIQUE,
                password_hash VARCHAR(255) NOT NULL,
                department ENUM('operacional', 'vendas', 'administrativo', 'gerencia') NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT FALSE,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                activated_at DATETIME NULL
            ) ENGINE=InnoDB
            """
        )
        user_columns = {
            column["Field"]
            for column in connection.execute("SHOW COLUMNS FROM users").fetchall()
        }
        if "activation_code_hash" not in user_columns:
            connection.execute(
                "ALTER TABLE users ADD COLUMN activation_code_hash VARCHAR(255) NULL"
            )
        if "activation_attempts" not in user_columns:
            connection.execute("ALTER TABLE users ADD COLUMN activation_attempts INT NOT NULL DEFAULT 0")
        if "activation_code_expires_at" not in user_columns:
            connection.execute(
                "ALTER TABLE users ADD COLUMN activation_code_expires_at DATETIME NULL"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS branches (
                code VARCHAR(10) PRIMARY KEY,
                name VARCHAR(100) NOT NULL,
                city VARCHAR(100) NULL
            ) ENGINE=InnoDB
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS vehicles (
                id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                plate VARCHAR(8) NOT NULL UNIQUE,
                model VARCHAR(150) NOT NULL,
                location ENUM('frente', 'patio', 'lava') NOT NULL DEFAULT 'patio',
                branch_code VARCHAR(10) NOT NULL,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                CONSTRAINT fk_vehicle_branch FOREIGN KEY (branch_code)
                    REFERENCES branches(code) ON UPDATE CASCADE ON DELETE RESTRICT
            ) ENGINE=InnoDB
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS movements (
                id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                vehicle_id BIGINT UNSIGNED NOT NULL,
                helper_name VARCHAR(120) NOT NULL,
                movement_type ENUM('transferencia', 'delivery') NOT NULL,
                origin_branch_code VARCHAR(10) NOT NULL,
                destination_branch_code VARCHAR(10) NULL,
                client_address VARCHAR(255) NULL,
                started_at DATETIME NOT NULL,
                concluded_at DATETIME NULL,
                status ENUM('em_andamento', 'concluida', 'cancelada') NOT NULL DEFAULT 'em_andamento',
                created_by_user_id BIGINT UNSIGNED NOT NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT fk_movement_vehicle FOREIGN KEY (vehicle_id)
                    REFERENCES vehicles(id) ON UPDATE CASCADE ON DELETE RESTRICT,
                CONSTRAINT fk_movement_origin FOREIGN KEY (origin_branch_code)
                    REFERENCES branches(code) ON UPDATE CASCADE ON DELETE RESTRICT,
                CONSTRAINT fk_movement_destination FOREIGN KEY (destination_branch_code)
                    REFERENCES branches(code) ON UPDATE CASCADE ON DELETE RESTRICT,
                CONSTRAINT fk_movement_user FOREIGN KEY (created_by_user_id)
                    REFERENCES users(id) ON UPDATE CASCADE ON DELETE RESTRICT
            ) ENGINE=InnoDB
            """
        )
        connection.executemany(
            "INSERT IGNORE INTO branches (code, name, city) VALUES (?, ?, ?)",
            [
                ("IB", "IB", "IB"),
                ("SB", "SB", "SB"),
                ("LM", "LM", "LM"),
                ("PR", "PR", "PR"),
                ("OS", "OS", "OS"),
                ("SA", "SA", "SA"),
                ("VP", "VP", "VP"),
                ("VN", "VN", "VN"),
                ("BM", "BM", "BM"),
            ],
        )


def activation_serializer():
    return URLSafeTimedSerializer(app.config["SECRET_KEY"], salt="lions-account-activation")


def send_confirmation_email(name, email, code):
    required = ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM")
    if not all(app.config[key] for key in required):
        raise RuntimeError("O servidor de e-mail ainda não foi configurado.")

    message = EmailMessage()
    message["Subject"] = "Código de confirmação | Lions Seminovos"
    message["From"] = app.config["SMTP_FROM"]
    message["To"] = email
    message.set_content(
        f"Olá, {name}!\n\n"
        "Falta apenas confirmar seu e-mail para concluir o cadastro.\n\n"
        f"Seu código de confirmação é: {code}\n\n"
        "O código expira em 10 minutos.\n\n"
        "Se você não solicitou este cadastro, ignore esta mensagem."
    )
    message.add_alternative(
        f"""\
        <html><body style="font-family:Arial,sans-serif;color:#222">
          <h2>Olá, {escape(name)}!</h2>
          <p>Falta apenas confirmar seu e-mail para concluir o cadastro.</p>
          <p>Use o código abaixo para confirmar seu e-mail:</p>
          <p style="font-size:28px;font-weight:bold;letter-spacing:6px;color:#e60000">{code}</p>
          <p>O código expira em 10 minutos. Se você não solicitou o cadastro, ignore este e-mail.</p>
        </body></html>
        """,
        subtype="html",
    )

    deliver_email(message)


def deliver_email(message):
    if not all(app.config.get(key) for key in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM")):
        raise RuntimeError("E-mail não configurado.")
    with smtplib.SMTP(app.config["SMTP_HOST"], app.config["SMTP_PORT"], timeout=15) as smtp:
        smtp.starttls(context=ssl.create_default_context())
        smtp.login(app.config["SMTP_USERNAME"], app.config["SMTP_PASSWORD"])
        smtp.send_message(message)


def send_welcome_email(name, email):
    message = EmailMessage()
    message["Subject"] = "Conta criada com sucesso! Bem-vindo à Lions Seminovos"
    message["From"] = app.config["SMTP_FROM"]
    message["To"] = email
    message.set_content(f"Olá, {name}!\n\nSua conta foi criada com sucesso e seu e-mail foi confirmado.\nBem-vindo à Lions Seminovos! Você já pode entrar com seu usuário ou e-mail e a senha cadastrada.")
    message.add_alternative(f'''<html><body style="font-family:Arial,sans-serif;background:#f4f5f7;padding:24px;color:#222">
      <div style="max-width:520px;margin:auto;background:white;padding:32px;border-radius:16px">
      <h2 style="color:#e60000">Bem-vindo à Lions Seminovos!</h2>
      <p>Olá, {escape(name)}!</p><h3>Conta criada com sucesso.</h3>
      <p>Seu e-mail foi confirmado. Tudo pronto para começar!</p>
      <p>Entre no aplicativo com seu usuário ou e-mail e a senha que cadastrou.</p>
      <p>Equipe Lions Seminovos</p></div></body></html>''', subtype="html")
    deliver_email(message)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Faça login para acessar o sistema.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.get("/")
@app.get("/index.html")
def login():
    if session.get("user_id"):
        return redirect(url_for("app_page"))
    return render_template("index.html")


@app.post("/login")
def login_post():
    username = request.form.get("usuario", "").strip()
    password = request.form.get("senha", "")

    with db_connection() as connection:
        user = connection.execute(
            "SELECT * FROM users WHERE username = ? OR email = ?", (username, username.lower())
        ).fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        return redirect(url_for("login", erro="Usuário/e-mail ou senha inválidos."))
    if not user["is_active"]:
        session["pending_email"] = user["email"]
        return redirect(url_for("confirm_email", erro="Confirme seu e-mail para entrar. Se necessário, solicite um novo código."))

    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return redirect(url_for("app_page"))


@app.get("/cadastro")
def register():
    return render_template("cadastro.html")


@app.get("/cadastro.html")
def register_legacy_url():
    return redirect(url_for("register"))


@app.get("/lions.png")
def logo():
    return send_from_directory(app.template_folder, "lions.png")


@app.post("/cadastro")
@app.post("/cadastro.html")
def register_post():
    name = request.form.get("nome", "").strip()
    username = request.form.get("usuario", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("senha", "")
    confirmation = request.form.get("confirmarSenha", "")
    department = request.form.get("setor", "").strip()

    if not all((name, username, email, password, confirmation, department)):
        return redirect(url_for("register", erro="Preencha todos os campos."))
    if len(password) < 8:
        return redirect(url_for("register", erro="A senha deve ter pelo menos 8 caracteres."))
    if len(name) > 120 or len(email) > 255 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        return redirect(url_for("register", erro="Confira o nome e informe um e-mail completo e válido."))
    if department not in ("operacional", "vendas", "administrativo", "gerencia"):
        return redirect(url_for("register", erro="Selecione um setor válido."))
    if password != confirmation:
        return redirect(url_for("register", erro="As senhas não coincidem."))
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,30}", username):
        return redirect(url_for("register", erro="Usuário inválido. Use de 3 a 30 letras, números, ponto, hífen ou sublinhado."))

    try:
        code = f"{secrets.randbelow(1_000_000):06d}"
        expires_at = datetime.utcnow() + timedelta(minutes=10)
        password_hash = generate_password_hash(password)
        code_hash = generate_password_hash(code)

        with db_connection() as connection:
            email_user = connection.execute(
                "SELECT id, username, is_active, password_hash FROM users WHERE email = ? FOR UPDATE", (email,)
            ).fetchone()
            username_user = connection.execute(
                "SELECT id FROM users WHERE username = ?", (username,)
            ).fetchone()

            if email_user and email_user["is_active"]:
                return redirect(url_for("register", erro="Já existe uma conta confirmada com esse e-mail."))
            if username_user and (not email_user or username_user["id"] != email_user["id"]):
                return redirect(url_for("register", erro="Esse usuário já está em uso. Escolha outro."))

            if email_user:
                if not check_password_hash(email_user["password_hash"], password):
                    return redirect(url_for("register", erro="Existe um cadastro pendente. Use a senha informada no primeiro cadastro para continuar."))
                session["pending_email"] = email
                return redirect(url_for("confirm_email", erro="Seu cadastro está pendente. Digite o código recebido ou clique em reenviar."))
            else:
                connection.execute(
                    """
                    INSERT INTO users (
                        name, username, email, password_hash, department, created_at,
                        activation_code_hash, activation_code_expires_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (name, username, email, password_hash, department, datetime.utcnow(), code_hash, expires_at),
                )
    except MySQLError as error:
        return redirect(url_for("register", erro="Não foi possível salvar o cadastro no banco de dados."))

    session["pending_email"] = email
    try:
        send_confirmation_email(name, email, code)
    except RuntimeError:
        return redirect(url_for("confirm_email", erro="Cadastro salvo. Não foi possível enviar o e-mail. Tente reenviar o código."))
    except (smtplib.SMTPException, OSError, TimeoutError):
        return redirect(url_for("confirm_email", erro="Cadastro salvo. Não foi possível enviar o código agora. Tente reenviar em um minuto."))

    return redirect(url_for("confirm_email", enviado="1"))


@app.get("/confirmar-email")
def confirm_email():
    return render_template("confirmar_email.html")


@app.get("/api/confirmacao")
def confirmation_context():
    response = jsonify(email=session.get("pending_email", ""))
    response.headers["Cache-Control"] = "no-store"
    return response


@app.post("/reenviar-codigo")
def resend_confirmation():
    email = session.get("pending_email")
    if not email:
        return redirect(url_for("login", erro="Entre com seu usuário e senha para continuar a confirmação."))
    with db_connection() as connection:
        user = connection.execute("SELECT * FROM users WHERE email = ? FOR UPDATE", (email,)).fetchone()
        if not user or user["is_active"]:
            return redirect(url_for("login"))
        expires = user["activation_code_expires_at"]
        if expires and datetime.utcnow() < expires - timedelta(minutes=9):
            return redirect(url_for("confirm_email", erro="Aguarde um minuto entre os envios de código."))
        code = f"{secrets.randbelow(1_000_000):06d}"
        connection.execute("UPDATE users SET activation_code_hash = ?, activation_code_expires_at = ?, activation_attempts = 0 WHERE id = ?", (generate_password_hash(code), datetime.utcnow() + timedelta(minutes=10), user["id"]))
    try:
        send_confirmation_email(user["name"], email, code)
    except (RuntimeError, smtplib.SMTPException, OSError):
        return redirect(url_for("confirm_email", erro="Não foi possível enviar agora. Tente novamente em um minuto."))
    return redirect(url_for("confirm_email", enviado="1"))


@app.post("/confirmar-email")
def confirm_email_post():
    email = session.get("pending_email")
    code = request.form.get("code", "").strip()
    if not email:
        return redirect(url_for("login", erro="Entre com seu usuário e senha para continuar a confirmação."))
    if not re.fullmatch(r"[0-9]{6}", code):
        return redirect(url_for("confirm_email", erro="Digite os seis números do código."))

    with db_connection() as connection:
        user = connection.execute(
            """
            SELECT id, name, activation_attempts, activation_code_hash, activation_code_expires_at, is_active
            FROM users WHERE email = ? FOR UPDATE
            """,
            (email,),
        ).fetchone()
        if not user or not user["activation_code_hash"]:
            return redirect(url_for("confirm_email", erro="Código indisponível. Solicite um novo código."))
        if user["is_active"]:
            return redirect(url_for("login"))
        if not user["activation_code_expires_at"] or datetime.utcnow() > user["activation_code_expires_at"]:
            return redirect(url_for("confirm_email", erro="Código expirado. Clique em reenviar para receber outro."))
        if user["activation_attempts"] >= 5:
            return redirect(url_for("confirm_email", erro="Limite de tentativas atingido. Solicite um novo código."))
        if not check_password_hash(user["activation_code_hash"], code):
            connection.execute("UPDATE users SET activation_attempts = activation_attempts + 1 WHERE id = ?", (user["id"],))
            return redirect(url_for("confirm_email", erro="Código incorreto. Confira o último e-mail recebido."))
        connection.execute(
            """
            UPDATE users
            SET is_active = 1,
                activated_at = ?,
                activation_code_hash = NULL,
                activation_code_expires_at = NULL
            WHERE id = ?
            """,
            (datetime.utcnow(), user["id"]),
        )

    session.pop("pending_email", None)
    session["account_created"] = True
    try:
        send_welcome_email(user["name"], email)
    except (RuntimeError, smtplib.SMTPException, OSError):
        app.logger.warning("Conta ativada, mas o SMTP falhou ao enviar boas-vindas.")
        session["welcome_failed"] = True
    return redirect(url_for("account_created"))


@app.get("/conta-criada")
def account_created():
    if not session.get("account_created"):
        return redirect(url_for("login"))
    return render_template("conta_criada.html", welcome_failed=session.pop("welcome_failed", False))


@app.get("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", user_name=session["user_name"])


@app.get("/app")
@login_required
def app_page():
    return render_template("app.html")


@app.post("/api/scan-plate")
@login_required
def scan_plate():
    image_data = request.json.get("image", "") if request.is_json else ""
    if not image_data.startswith("data:image/"):
        return jsonify(error="Imagem inválida."), 400

    try:
        from PIL import Image
        import easyocr
        import numpy as np
    except ImportError:
        return jsonify(error="OCR não está instalado no servidor."), 503

    try:
        encoded = image_data.split(",", 1)[1]
        image = Image.open(io.BytesIO(base64.b64decode(encoded)))
        reader = easyocr.Reader(["pt", "en"], gpu=False)
        texts = reader.readtext(np.array(image), detail=0)
        joined = " ".join(texts).upper()
        normalized = re.sub(r"[^A-Z0-9]", "", joined)
        match = re.search(r"[A-Z]{3}[0-9][A-Z0-9][0-9]{2}|[A-Z]{3}[0-9]{4}", normalized)
        if not match:
            return jsonify(error="Nenhuma placa válida foi identificada."), 422
        return jsonify(plate=match.group(0))
    except (ValueError, OSError, IndexError):
        return jsonify(error="Não foi possível processar a imagem."), 400


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    init_database()
    app.run(debug=True)
