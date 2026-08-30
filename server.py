import base64
import io
import os
import re
import smtplib
from datetime import datetime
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


def activation_token(user_id, email):
    return activation_serializer().dumps({"user_id": user_id, "email": email})


def send_activation_email(name, email, token):
    required = ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD", "SMTP_FROM")
    if not all(app.config[key] for key in required):
        raise RuntimeError("O servidor de e-mail ainda não foi configurado.")

    activation_url = url_for("activate_account", token=token, _external=True)
    message = EmailMessage()
    message["Subject"] = "Ative sua conta | Lions Seminovos"
    message["From"] = app.config["SMTP_FROM"]
    message["To"] = email
    message.set_content(
        f"Olá, {name}!\n\n"
        "Sua conta no sistema Lions Seminovos foi criada. "
        "Para ativá-la, abra o link abaixo em até 24 horas:\n\n"
        f"{activation_url}\n\n"
        "Se você não solicitou este cadastro, ignore esta mensagem."
    )
    message.add_alternative(
        f"""\
        <html><body style="font-family:Arial,sans-serif;color:#222">
          <h2>Olá, {name}!</h2>
          <p>Sua conta no sistema Lions Seminovos foi criada.</p>
          <p><a href="{activation_url}" style="display:inline-block;background:#e60000;color:#fff;padding:12px 18px;border-radius:6px;text-decoration:none">Ativar conta</a></p>
          <p>Este link expira em 24 horas. Se você não solicitou o cadastro, ignore este e-mail.</p>
        </body></html>
        """,
        subtype="html",
    )

    with smtplib.SMTP(app.config["SMTP_HOST"], app.config["SMTP_PORT"], timeout=15) as smtp:
        smtp.starttls()
        smtp.login(app.config["SMTP_USERNAME"], app.config["SMTP_PASSWORD"])
        smtp.send_message(message)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Faça login para acessar o sistema.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.get("/")
def login():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.post("/login")
def login_post():
    username = request.form.get("usuario", "").strip()
    password = request.form.get("senha", "")

    with db_connection() as connection:
        user = connection.execute(
            "SELECT * FROM users WHERE username = ?", (username,)
        ).fetchone()

    if not user or not check_password_hash(user["password_hash"], password):
        flash("Usuário ou senha inválidos.", "error")
        return redirect(url_for("login"))
    if not user["is_active"]:
        flash("Ative sua conta pelo link enviado ao seu e-mail antes de entrar.", "error")
        return redirect(url_for("login"))

    session.clear()
    session["user_id"] = user["id"]
    session["user_name"] = user["name"]
    return redirect(url_for("app_page"))


@app.get("/cadastro")
def register():
    return render_template(
        "cadastro.html",
        form_data=session.pop("register_form_data", {}),
    )


@app.get("/cadastro.html")
def register_legacy_url():
    return redirect(url_for("register"))


@app.get("/lions.png")
def logo():
    return send_from_directory(app.template_folder, "lions.png")


@app.post("/cadastro")
def register_post():
    name = request.form.get("nome", "").strip()
    username = request.form.get("usuario", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("senha", "")
    confirmation = request.form.get("confirmarSenha", "")
    department = request.form.get("setor", "").strip()

    session["register_form_data"] = {
        "nome": name,
        "usuario": username,
        "email": email,
        "setor": department,
    }

    if not all((name, username, email, password, confirmation, department)):
        flash("Preencha todos os campos.", "error")
        return redirect(url_for("register"))
    if len(password) < 8:
        flash("A senha deve ter pelo menos 8 caracteres.", "error")
        return redirect(url_for("register"))
    if password != confirmation:
        flash("As senhas não coincidem.", "error")
        return redirect(url_for("register"))
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,30}", username):
        flash("Usuário: use 3 a 30 letras, números, ponto, hífen ou sublinhado.", "error")
        return redirect(url_for("register"))

    try:
        with db_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO users (name, username, email, password_hash, department, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (name, username, email, generate_password_hash(password), department, datetime.utcnow().isoformat()),
            )
            token = activation_token(cursor.lastrowid, email)
            send_activation_email(name, email, token)
    except MySQLError as error:
        if error.errno == 1062:
            flash("Já existe uma conta com esse usuário ou e-mail.", "error")
        else:
            flash("Não foi possível salvar o cadastro no banco de dados.", "error")
        return redirect(url_for("register"))
    except RuntimeError:
        flash("Não foi possível enviar o e-mail de ativação. Contate o administrador.", "error")
        return redirect(url_for("register"))
    except (smtplib.SMTPException, OSError, TimeoutError):
        flash("Não foi possível enviar o e-mail de ativação. Tente novamente mais tarde.", "error")
        return redirect(url_for("register"))

    flash("Cadastro realizado. Verifique seu e-mail e ative a conta para entrar.", "success")
    session.pop("register_form_data", None)
    return redirect(url_for("login"))


@app.get("/ativar/<token>")
def activate_account(token):
    try:
        payload = activation_serializer().loads(token, max_age=60 * 60 * 24)
    except SignatureExpired:
        flash("O link de ativação expirou. Solicite um novo link.", "error")
        return redirect(url_for("login"))
    except BadSignature:
        flash("Link de ativação inválido.", "error")
        return redirect(url_for("login"))

    with db_connection() as connection:
        user = connection.execute(
            "SELECT id FROM users WHERE id = ? AND email = ?",
            (payload["user_id"], payload["email"]),
        ).fetchone()
        if not user:
            flash("Conta não encontrada.", "error")
            return redirect(url_for("login"))
        connection.execute("UPDATE users SET is_active = 1 WHERE id = ?", (user["id"],))

    flash("Conta ativada com sucesso. Você já pode entrar.", "success")
    return redirect(url_for("login"))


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
