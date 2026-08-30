# Lions Seminovos — Controle de Estoque

Sistema web para controle de veículos, movimentações entre sedes e deliveries.

## Recursos

- Cadastro e login de usuários
- Ativação de conta por e-mail
- Leitura de placa pela câmera
- Controle de veículos por sede
- Movimentações entre sedes e delivery
- Status de auxiliares em movimentação

## Requisitos

- Python 3.10 ou superior
- MySQL Server
- Um e-mail SMTP para enviar ativações (ex.: Gmail com senha de aplicativo)

## Instalação

```powershell
pip install -r requirements.txt
```

Crie o banco `lions_seminovos` no MySQL Workbench usando o arquivo [database lions.sql](database%20lions.sql).

Crie um arquivo `.env` na raiz do projeto:

```env
SECRET_KEY=uma-chave-longa-e-aleatoria

MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=SUA_SENHA_DO_MYSQL
MYSQL_DATABASE=lions_seminovos

SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=seuemail@gmail.com
SMTP_PASSWORD=SUA_SENHA_DE_APLICATIVO
SMTP_FROM=seuemail@gmail.com
```

> Nunca envie o arquivo `.env` para o GitHub. Ele contém credenciais.

## Executar

```powershell
python server.py
```

Abra [http://127.0.0.1:5000](http://127.0.0.1:5000) no navegador. Não abra os arquivos da pasta `templates` diretamente, pois recursos como cadastro, e-mail e câmera dependem do servidor Flask.

## Estrutura

```text
server.py            Backend Flask e conexão MySQL
templates/index.html Tela de login
templates/cadastro.html Tela de cadastro
templates/app.html   Aplicação de controle de veículos
database lions.sql   Estrutura do banco MySQL
```
