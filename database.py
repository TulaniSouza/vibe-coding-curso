import os
import hashlib
import hmac
import shutil
import secrets
import sqlite3
import smtplib
import json
from email.message import EmailMessage
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from uuid import uuid4

from catalog_db import PUBLIC_DB_PATH, PUBLIC_DIR
from photo_storage import IMAGE_DIR
from notifications import send_n8n_event


DATA_DIR = Path(__file__).resolve().parent / "data"
PRIVATE_DIR = DATA_DIR / "private"
DB_PATH = PRIVATE_DIR / "admin.db"
LEGACY_DB_PATH = DATA_DIR / "saboaria.db"

ORDER_STATUSES = {
    "novo": "Novo",
    "separando": "Separando",
    "separacao": "Separação do produto",
    "pronto": "Pronto para envio",
    "pronta_entrega": "Pronta entrega",
    "enviado": "Enviado",
    "saiu_para_entrega": "Saiu para entrega",
    "cancelado": "Cancelado",
}
ORDER_TRANSITIONS = {
    "novo": {"separando", "separacao", "cancelado"},
    "separando": {"pronto", "pronta_entrega", "separacao", "cancelado"},
    "separacao": {"pronta_entrega", "pronto", "cancelado"},
    "pronto": {"enviado", "saiu_para_entrega", "cancelado"},
    "pronta_entrega": {"saiu_para_entrega", "enviado", "cancelado"},
    "enviado": set(),
    "saiu_para_entrega": set(),
    "cancelado": set(),
}

PAYMENT_METHODS = (
    "PIX",
    "Dinheiro",
    "Cartão de Crédito",
    "Cartão de Débito",
    "Transferência",
)


@contextmanager
def get_connection():
    PRIVATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix":
        PRIVATE_DIR.chmod(0o700)
    connection = sqlite3.connect(DB_PATH, timeout=10)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _initialize_catalog(connection):
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS saboes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome TEXT NOT NULL CHECK (length(trim(nome)) > 0),
            botanico TEXT NOT NULL CHECK (length(trim(botanico)) > 0),
            preco REAL NOT NULL CHECK (preco > 0),
            estoque INTEGER NOT NULL CHECK (estoque >= 0),
            criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(saboes)").fetchall()
    }
    if "descricao" not in columns:
        connection.execute(
            "ALTER TABLE saboes ADD COLUMN descricao TEXT NOT NULL DEFAULT ''"
        )
    if "ativo" not in columns:
        connection.execute(
            "ALTER TABLE saboes ADD COLUMN ativo INTEGER NOT NULL DEFAULT 1 "
            "CHECK (ativo IN (0, 1))"
        )
    if "categoria" not in columns:
        connection.execute(
            "ALTER TABLE saboes ADD COLUMN categoria TEXT "
            "NOT NULL DEFAULT 'Sabonete'"
        )
    if "peso_gramas" not in columns:
        connection.execute(
            "ALTER TABLE saboes ADD COLUMN peso_gramas INTEGER "
            "NOT NULL DEFAULT 0 CHECK (peso_gramas >= 0)"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS fotos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sabao_id INTEGER NOT NULL REFERENCES saboes(id) ON DELETE CASCADE,
            caminho TEXT NOT NULL UNIQUE,
            formato TEXT NOT NULL CHECK (formato IN ('JPEG', 'PNG', 'WEBP')),
            tamanho_bytes INTEGER NOT NULL CHECK (tamanho_bytes > 0),
            criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def _read_legacy_data():
    if not LEGACY_DB_PATH.is_file():
        return [], []
    connection = sqlite3.connect(LEGACY_DB_PATH.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        if "saboes" not in tables:
            return [], []
        soap_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(saboes)").fetchall()
        }
        description = "descricao" if "descricao" in soap_columns else "''"
        active = "ativo" if "ativo" in soap_columns else "1"
        created_at = "criado_em" if "criado_em" in soap_columns else "CURRENT_TIMESTAMP"
        products = connection.execute(
            f"""
            SELECT id, nome, botanico, {description} AS descricao, preco, estoque,
                   {active} AS ativo, {created_at} AS criado_em
            FROM saboes
            """
        ).fetchall()

        photos = []
        if "fotos" in tables:
            photo_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(fotos)").fetchall()
            }
            required_columns = {
                "sabao_id",
                "caminho",
                "formato",
                "tamanho_bytes",
            }
            if required_columns <= photo_columns:
                photos = connection.execute(
                    """
                    SELECT sabao_id, caminho, formato, tamanho_bytes
                    FROM fotos ORDER BY id
                    """
                ).fetchall()
        return products, photos
    finally:
        connection.close()


def _migrate_legacy_data():
    if not LEGACY_DB_PATH.is_file():
        return
    products, photos = _read_legacy_data()
    copied_images = []
    try:
        with get_connection() as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS migrations "
                "(nome TEXT PRIMARY KEY, concluida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            if connection.execute(
                "SELECT 1 FROM migrations WHERE nome = 'legacy_saboaria'"
            ).fetchone():
                return

            for product in products:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO saboes
                        (id, nome, botanico, descricao, preco, estoque, ativo, criado_em)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        product["id"],
                        product["nome"],
                        product["botanico"],
                        product["descricao"],
                        product["preco"],
                        product["estoque"],
                        product["ativo"],
                        product["criado_em"],
                    ),
                )
                if cursor.rowcount and product["estoque"] > 0:
                    connection.execute(
                        """
                        INSERT INTO movimentacoes_estoque
                            (sabao_id, variacao, motivo)
                        VALUES (?, ?, 'Migração do estoque existente')
                        """,
                        (product["id"], product["estoque"]),
                    )

            format_extensions = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
            old_image_dir = (DATA_DIR / "images").resolve()
            if photos:
                IMAGE_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
                if os.name == "posix":
                    IMAGE_DIR.chmod(0o755)
                for photo in photos:
                    extension = format_extensions.get(photo["formato"])
                    relative_path = Path(photo["caminho"])
                    if (
                        extension is None
                        or relative_path.is_absolute()
                        or not relative_path.parts
                        or relative_path.parts[0] != "images"
                    ):
                        continue
                    source_path = (DATA_DIR / relative_path).resolve()
                    if (
                        not source_path.is_relative_to(old_image_dir)
                        or not source_path.is_file()
                    ):
                        continue
                    filename = f"{uuid4().hex}.{extension}"
                    destination = IMAGE_DIR / filename
                    shutil.copyfile(source_path, destination)
                    if os.name == "posix":
                        destination.chmod(0o644)
                    copied_images.append(destination)
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO fotos
                            (sabao_id, caminho, formato, tamanho_bytes)
                        VALUES (?, ?, ?, ?)
                        """,
                        (
                            photo["sabao_id"],
                            f"images/{filename}",
                            photo["formato"],
                            destination.stat().st_size,
                        ),
                    )

            connection.execute(
                "INSERT INTO migrations (nome) VALUES ('legacy_saboaria')"
            )
    except Exception:
        for image_path in copied_images:
            image_path.unlink(missing_ok=True)
        raise


def publish_catalog():
    with get_connection() as connection:
        products = connection.execute(
            """
            SELECT id, nome, botanico, descricao, preco, estoque, categoria, peso_gramas
            FROM saboes
            WHERE ativo = 1
            ORDER BY id DESC
            """
        ).fetchall()
        photos = connection.execute(
            """
            SELECT f.sabao_id, f.caminho
            FROM fotos AS f
            JOIN saboes AS s ON s.id = f.sabao_id
            WHERE s.ativo = 1
            ORDER BY f.id
            """
        ).fetchall()

    PUBLIC_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
    if os.name == "posix":
        PUBLIC_DIR.chmod(0o755)
    catalog = sqlite3.connect(PUBLIC_DB_PATH, timeout=10)
    try:
        catalog.execute("PRAGMA foreign_keys = ON")
        catalog.execute("PRAGMA busy_timeout = 10000")
        catalog.execute(
            """
            CREATE TABLE IF NOT EXISTS saboes (
                id INTEGER PRIMARY KEY,
                nome TEXT NOT NULL,
                botanico TEXT NOT NULL,
                descricao TEXT NOT NULL,
                preco REAL NOT NULL,
                categoria TEXT NOT NULL DEFAULT 'Sabonete',
                peso_gramas INTEGER NOT NULL DEFAULT 0 CHECK (peso_gramas >= 0),
                estoque INTEGER NOT NULL DEFAULT 0 CHECK (estoque >= 0),
                disponivel INTEGER NOT NULL DEFAULT 0
                    CHECK (disponivel IN (0, 1))
            )
            """
        )
        public_columns = {
            row[1]
            for row in catalog.execute("PRAGMA table_info(saboes)").fetchall()
        }
        if "disponivel" not in public_columns:
            catalog.execute(
                "ALTER TABLE saboes ADD COLUMN disponivel INTEGER "
                "NOT NULL DEFAULT 0 CHECK (disponivel IN (0, 1))"
            )
        if "categoria" not in public_columns:
            catalog.execute(
                "ALTER TABLE saboes ADD COLUMN categoria TEXT "
                "NOT NULL DEFAULT 'Sabonete'"
            )
        if "peso_gramas" not in public_columns:
            catalog.execute(
                "ALTER TABLE saboes ADD COLUMN peso_gramas INTEGER "
                "NOT NULL DEFAULT 0 CHECK (peso_gramas >= 0)"
            )
        if "estoque" not in public_columns:
            catalog.execute(
                "ALTER TABLE saboes ADD COLUMN estoque INTEGER "
                "NOT NULL DEFAULT 0 CHECK (estoque >= 0)"
            )
        catalog.execute(
            """
            CREATE TABLE IF NOT EXISTS fotos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sabao_id INTEGER NOT NULL REFERENCES saboes(id) ON DELETE CASCADE,
                caminho TEXT NOT NULL
            )
            """
        )
        catalog.execute("BEGIN IMMEDIATE")
        catalog.execute("DELETE FROM fotos")
        catalog.execute("DELETE FROM saboes")
        catalog.executemany(
            """
            INSERT INTO saboes
                (id, nome, botanico, descricao, preco, categoria, peso_gramas,
                 estoque, disponivel)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["id"],
                    row["nome"],
                    row["botanico"],
                    row["descricao"],
                    row["preco"],
                    row["categoria"],
                    row["peso_gramas"],
                    row["estoque"],
                    1 if row["estoque"] > 0 else 0,
                )
                for row in products
            ],
        )
        catalog.executemany(
            "INSERT INTO fotos (sabao_id, caminho) VALUES (?, ?)",
            [(row["sabao_id"], row["caminho"]) for row in photos],
        )
        catalog.commit()
    except Exception:
        catalog.rollback()
        raise
    finally:
        catalog.close()
    if os.name == "posix":
        PUBLIC_DB_PATH.chmod(0o644)


def migrate_order_payment_columns(connection):
    payment_columns = {
        "forma_pagamento_2": "TEXT NOT NULL DEFAULT ''",
        "valor_pagamento_1": "REAL",
        "valor_pagamento_2": "REAL",
        "parcelas_cartao": (
            "INTEGER NOT NULL DEFAULT 1 "
            "CHECK (parcelas_cartao >= 1 AND parcelas_cartao <= 12)"
        ),
    }
    existing = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(pedidos)").fetchall()
    }
    for column, definition in payment_columns.items():
        if column in existing:
            continue
        try:
            connection.execute(
                f"ALTER TABLE pedidos ADD COLUMN {column} {definition}"
            )
        except sqlite3.OperationalError:
            existing = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(pedidos)"
                ).fetchall()
            }
            if column not in existing:
                raise
        existing.add(column)


def _ensure_order_status_constraint(connection):
    table = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'pedidos'"
    ).fetchone()
    if table is None:
        return
    sql = table["sql"] or ""
    if "'separacao'" in sql:
        return
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute(
        """
        CREATE TABLE pedidos_nova (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cliente TEXT NOT NULL CHECK (length(trim(cliente)) > 0),
            contato TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL CHECK (
                status IN (
                    'novo', 'separando', 'separacao', 'pronto',
                    'pronta_entrega', 'enviado', 'saiu_para_entrega',
                    'cancelado'
                )
            ),
            total REAL NOT NULL CHECK (total >= 0),
            observacao TEXT NOT NULL DEFAULT '',
            criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            endereco TEXT NOT NULL DEFAULT '',
            ponto_referencia TEXT NOT NULL DEFAULT '',
            cep TEXT NOT NULL DEFAULT '',
            forma_pagamento TEXT NOT NULL DEFAULT 'A confirmar',
            cliente_id INTEGER REFERENCES clientes(id),
            pagamento_status TEXT NOT NULL DEFAULT 'Pendente',
            parcelas INTEGER NOT NULL DEFAULT 1 CHECK (parcelas >= 1),
            forma_pagamento_2 TEXT NOT NULL DEFAULT '',
            valor_pagamento_1 REAL,
            valor_pagamento_2 REAL,
            parcelas_cartao INTEGER NOT NULL DEFAULT 1
                CHECK (parcelas_cartao >= 1 AND parcelas_cartao <= 12)
        )
        """
    )
    columns = {
        row["name"]
        for row in connection.execute("PRAGMA table_info(pedidos)").fetchall()
    }
    selectable = [
        "id", "cliente", "contato", "status", "total", "observacao", "criado_em",
        "endereco", "ponto_referencia", "cep", "forma_pagamento", "cliente_id",
        "pagamento_status", "parcelas", "forma_pagamento_2", "valor_pagamento_1",
        "valor_pagamento_2", "parcelas_cartao",
    ]
    expressions = [
        column if column in columns else {
            "endereco": "''",
            "ponto_referencia": "''",
            "cep": "''",
            "forma_pagamento": "'A confirmar'",
            "cliente_id": "NULL",
            "pagamento_status": "'Pendente'",
            "parcelas": "1",
            "forma_pagamento_2": "''",
            "valor_pagamento_1": "NULL",
            "valor_pagamento_2": "NULL",
            "parcelas_cartao": "1",
        }.get(column, "NULL")
        for column in selectable
    ]
    connection.execute(
        f"""
        INSERT INTO pedidos_nova ({", ".join(selectable)})
        SELECT {", ".join(expressions)}
        FROM pedidos
        """
    )
    connection.execute("DROP TABLE pedidos")
    connection.execute("ALTER TABLE pedidos_nova RENAME TO pedidos")
    connection.execute("PRAGMA foreign_keys = ON")


def initialize_db():
    with get_connection() as connection:
        _initialize_catalog(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS clientes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nome TEXT NOT NULL CHECK (length(trim(nome)) > 0),
                email TEXT NOT NULL UNIQUE,
                telefone TEXT NOT NULL DEFAULT '',
                endereco TEXT NOT NULL DEFAULT '',
                cep TEXT NOT NULL DEFAULT '',
                ponto_referencia TEXT NOT NULL DEFAULT '',
                password_salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        cliente_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(clientes)").fetchall()
        }
        if "observacoes" not in cliente_columns:
            connection.execute(
                "ALTER TABLE clientes ADD COLUMN observacoes TEXT NOT NULL DEFAULT ''"
            )
        if "consentimento_lgpd" not in cliente_columns:
            connection.execute(
                "ALTER TABLE clientes ADD COLUMN consentimento_lgpd "
                "INTEGER NOT NULL DEFAULT 0 CHECK (consentimento_lgpd IN (0, 1))"
            )
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_clientes_telefone
            ON clientes(telefone)
            WHERE telefone <> ''
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS movimentacoes_estoque (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sabao_id INTEGER NOT NULL REFERENCES saboes(id),
                variacao INTEGER NOT NULL CHECK (variacao != 0),
                motivo TEXT NOT NULL,
                pedido_id INTEGER,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS migrations (
                nome TEXT PRIMARY KEY,
                concluida_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS pedidos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cliente TEXT NOT NULL CHECK (length(trim(cliente)) > 0),
                contato TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL CHECK (
                    status IN (
                        'novo', 'separando', 'separacao', 'pronto',
                        'pronta_entrega', 'enviado', 'saiu_para_entrega',
                        'cancelado'
                    )
                ),
                total REAL NOT NULL CHECK (total >= 0),
                observacao TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        pedido_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(pedidos)").fetchall()
        }
        if "endereco" not in pedido_columns:
            connection.execute(
                "ALTER TABLE pedidos ADD COLUMN endereco TEXT NOT NULL DEFAULT ''"
            )
        if "ponto_referencia" not in pedido_columns:
            connection.execute(
                "ALTER TABLE pedidos ADD COLUMN ponto_referencia "
                "TEXT NOT NULL DEFAULT ''"
            )
        if "cep" not in pedido_columns:
            connection.execute(
                "ALTER TABLE pedidos ADD COLUMN cep TEXT NOT NULL DEFAULT ''"
            )
        if "forma_pagamento" not in pedido_columns:
            connection.execute(
                "ALTER TABLE pedidos ADD COLUMN forma_pagamento "
                "TEXT NOT NULL DEFAULT 'A confirmar'"
            )
        if "cliente_id" not in pedido_columns:
            connection.execute(
                "ALTER TABLE pedidos ADD COLUMN cliente_id INTEGER "
                "REFERENCES clientes(id)"
            )
        if "pagamento_status" not in pedido_columns:
            connection.execute(
                "ALTER TABLE pedidos ADD COLUMN pagamento_status "
                "TEXT NOT NULL DEFAULT 'Pendente'"
            )
        if "parcelas" not in pedido_columns:
            connection.execute(
                "ALTER TABLE pedidos ADD COLUMN parcelas INTEGER "
                "NOT NULL DEFAULT 1 CHECK (parcelas >= 1)"
            )
        migrate_order_payment_columns(connection)
        _ensure_order_status_constraint(connection)
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS itens_pedido (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pedido_id INTEGER NOT NULL REFERENCES pedidos(id) ON DELETE CASCADE,
                sabao_id INTEGER NOT NULL REFERENCES saboes(id),
                nome_produto TEXT NOT NULL,
                quantidade INTEGER NOT NULL CHECK (quantidade > 0),
                preco_unitario REAL NOT NULL CHECK (preco_unitario > 0)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS financeiro (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tipo TEXT NOT NULL CHECK (tipo IN ('entrada', 'saida')),
                categoria TEXT NOT NULL,
                descricao TEXT NOT NULL CHECK (length(trim(descricao)) > 0),
                valor REAL NOT NULL CHECK (valor > 0),
                data TEXT NOT NULL,
                pedido_id INTEGER REFERENCES pedidos(id),
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        finance_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(financeiro)").fetchall()
        }
        if "forma_pagamento" not in finance_columns:
            connection.execute(
                "ALTER TABLE financeiro ADD COLUMN forma_pagamento "
                "TEXT NOT NULL DEFAULT 'Não informado'"
            )
        if "parcelas" not in finance_columns:
            connection.execute(
                "ALTER TABLE financeiro ADD COLUMN parcelas INTEGER "
                "NOT NULL DEFAULT 1 CHECK (parcelas >= 1)"
            )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notificacoes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pedido_id INTEGER REFERENCES pedidos(id) ON DELETE CASCADE,
                canal TEXT NOT NULL,
                destino TEXT NOT NULL,
                assunto TEXT NOT NULL,
                mensagem TEXT NOT NULL,
                sucesso INTEGER NOT NULL DEFAULT 0 CHECK (sucesso IN (0, 1)),
                erro TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notificacoes_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pedido_id INTEGER REFERENCES pedidos(id) ON DELETE CASCADE,
                evento TEXT NOT NULL,
                canal TEXT NOT NULL DEFAULT 'n8n',
                status_http INTEGER,
                payload_resumo TEXT NOT NULL DEFAULT '',
                erro TEXT NOT NULL DEFAULT '',
                timestamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
    _migrate_legacy_data()
    publish_catalog()


def add_sabao(
    nome,
    botanico,
    descricao,
    preco,
    estoque,
    fotos,
    categoria="Sabonete",
    peso_gramas=0,
):
    if not isinstance(peso_gramas, int) or peso_gramas < 0:
        raise ValueError("O peso deve ser informado em gramas e não pode ser negativo.")
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO saboes
                (nome, botanico, descricao, preco, estoque, categoria, peso_gramas)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (nome, botanico, descricao, preco, estoque, categoria, peso_gramas),
        )
        sabao_id = cursor.lastrowid
        connection.executemany(
            """
            INSERT INTO fotos (sabao_id, caminho, formato, tamanho_bytes)
            VALUES (?, ?, ?, ?)
            """,
            [
                (sabao_id, foto.caminho, foto.formato, foto.tamanho_bytes)
                for foto in fotos
            ],
        )
        if estoque:
            connection.execute(
                """
                INSERT INTO movimentacoes_estoque (sabao_id, variacao, motivo)
                VALUES (?, ?, 'Estoque inicial')
                """,
                (sabao_id, estoque),
            )
    return sabao_id


def update_sabao(
    sabao_id,
    nome,
    botanico,
    descricao,
    preco,
    fotos=None,
    categoria="Sabonete",
    peso_gramas=None,
):
    if peso_gramas is not None and (
        not isinstance(peso_gramas, int) or peso_gramas < 0
    ):
        raise ValueError("O peso deve ser informado em gramas e não pode ser negativo.")
    peso_update = "" if peso_gramas is None else ", peso_gramas = ?"
    parameters = [nome, botanico, descricao, preco, categoria]
    if peso_gramas is not None:
        parameters.append(peso_gramas)
    parameters.append(sabao_id)
    old_photo_paths = []
    with get_connection() as connection:
        cursor = connection.execute(
            f"""
            UPDATE saboes
            SET nome = ?, botanico = ?, descricao = ?, preco = ?, categoria = ?
                {peso_update}
            WHERE id = ? AND ativo = 1
            """,
            parameters,
        )
        if cursor.rowcount == 0:
            raise ValueError("Produto não encontrado ou arquivado.")
        if fotos is not None:
            old_photo_paths = [
                row["caminho"]
                for row in connection.execute(
                    "SELECT caminho FROM fotos WHERE sabao_id = ?", (sabao_id,)
                ).fetchall()
            ]
            connection.execute("DELETE FROM fotos WHERE sabao_id = ?", (sabao_id,))
            connection.executemany(
                """
                INSERT INTO fotos (sabao_id, caminho, formato, tamanho_bytes)
                VALUES (?, ?, ?, ?)
                """,
                [
                    (sabao_id, foto.caminho, foto.formato, foto.tamanho_bytes)
                    for foto in fotos
                ],
            )
    return old_photo_paths


def archive_sabao(sabao_id):
    with get_connection() as connection:
        cursor = connection.execute(
            "UPDATE saboes SET ativo = 0 WHERE id = ? AND ativo = 1", (sabao_id,)
        )
        if cursor.rowcount == 0:
            raise ValueError("Produto não encontrado ou já arquivado.")


def restore_sabao(sabao_id):
    with get_connection() as connection:
        cursor = connection.execute(
            "UPDATE saboes SET ativo = 1 WHERE id = ? AND ativo = 0", (sabao_id,)
        )
        if cursor.rowcount == 0:
            raise ValueError("Produto não encontrado ou já ativo.")


def list_saboes(include_inactive=False, include_stock=False):
    fields = (
        "s.id, s.nome, s.botanico, s.descricao, s.preco, s.categoria, "
        "s.peso_gramas, s.ativo"
    )
    if include_stock:
        fields += ", s.estoque"
    where_clause = "" if include_inactive else "WHERE s.ativo = 1"
    with get_connection() as connection:
        rows = connection.execute(
            f"""
            SELECT {fields}, f.caminho AS foto_caminho
            FROM saboes AS s
            LEFT JOIN fotos AS f ON f.sabao_id = s.id
            {where_clause}
            ORDER BY s.id DESC, f.id
            """
        ).fetchall()

    saboes = {}
    for row in rows:
        sabao = saboes.setdefault(
            row["id"],
            {
                "id": row["id"],
                "nome": row["nome"],
                "botanico": row["botanico"],
                "descricao": row["descricao"],
                "preco": row["preco"],
                "categoria": row["categoria"],
                "peso_gramas": int(row["peso_gramas"]),
                "ativo": bool(row["ativo"]),
                "fotos": [],
            },
        )
        if include_stock:
            sabao["estoque"] = row["estoque"]
        if row["foto_caminho"]:
            sabao["fotos"].append(row["foto_caminho"])
    return list(saboes.values())


def adjust_stock(sabao_id, variacao, motivo):
    if not isinstance(variacao, int) or variacao == 0:
        raise ValueError("Informe uma alteração de estoque diferente de zero.")
    if not motivo.strip():
        raise ValueError("Informe o motivo do ajuste de estoque.")

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT estoque FROM saboes WHERE id = ? AND ativo = 1", (sabao_id,)
        ).fetchone()
        if row is None:
            raise ValueError("Produto não encontrado ou arquivado.")
        novo_estoque = row["estoque"] + variacao
        if novo_estoque < 0:
            raise ValueError("O ajuste não pode deixar o estoque negativo.")
        connection.execute(
            "UPDATE saboes SET estoque = ? WHERE id = ?", (novo_estoque, sabao_id)
        )
        connection.execute(
            """
            INSERT INTO movimentacoes_estoque (sabao_id, variacao, motivo)
            VALUES (?, ?, ?)
            """,
            (sabao_id, variacao, motivo.strip()),
        )
    return novo_estoque


def list_stock_movements(limit=100):
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute(
                """
                SELECT m.id, s.nome AS produto, m.variacao, m.motivo, m.criado_em
                FROM movimentacoes_estoque AS m
                JOIN saboes AS s ON s.id = m.sabao_id
                ORDER BY m.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        ]


def normalize_phone(phone):
    digits = "".join(character for character in phone if character.isdigit())
    if digits.startswith("55") and len(digits) > 11:
        digits = digits[2:]
    return digits


def register_customer(
    nome,
    email,
    telefone,
    endereco,
    cep,
    ponto_referencia,
    password,
    consentimento_lgpd=True,
    observacoes="",
):
    nome = nome.strip()
    email = email.strip().casefold()
    if not nome:
        raise ValueError("Informe seu nome completo.")
    if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
        raise ValueError("Informe um e-mail válido.")
    telefone_digits = normalize_phone(telefone)
    cep_digits = "".join(character for character in cep if character.isdigit())
    if len(telefone_digits) < 10:
        raise ValueError("Informe um telefone válido.")
    if len(cep_digits) != 8:
        raise ValueError("Informe um CEP com 8 dígitos.")
    if not endereco.strip():
        raise ValueError("Informe seu endereço completo.")
    if len(password) < 8:
        raise ValueError("A senha da conta precisa ter pelo menos 8 caracteres.")
    if not isinstance(consentimento_lgpd, bool):
        raise ValueError("Informe o consentimento de uso dos dados.")
    if not consentimento_lgpd:
        raise ValueError(
            "Consentimento LGPD obrigatório: é necessário aceitar o uso dos dados."
        )

    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, 600_000
    ).hex()
    try:
        with get_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO clientes
                    (nome, email, telefone, endereco, cep, ponto_referencia,
                     password_salt, password_hash, consentimento_lgpd, observacoes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    nome,
                    email,
                    telefone_digits,
                    endereco.strip(),
                    cep_digits,
                    ponto_referencia.strip(),
                    salt.hex(),
                    password_hash,
                    1,
                    observacoes.strip(),
                ),
            )
        return cursor.lastrowid
    except sqlite3.IntegrityError as error:
        raise ValueError(
            "Já existe uma conta com este e-mail ou telefone."
        ) from error


def authenticate_customer(email, password):
    email = email.strip().casefold()
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, nome, email, telefone, endereco, cep, ponto_referencia,
                   password_salt, password_hash, consentimento_lgpd, observacoes
            FROM clientes
            WHERE email = ?
            """,
            (email,),
        ).fetchone()
    if row is None:
        raise ValueError("E-mail ou senha incorretos.")
    actual_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(row["password_salt"]), 600_000
    ).hex()
    if not hmac.compare_digest(actual_hash, row["password_hash"]):
        raise ValueError("E-mail ou senha incorretos.")
    return dict(row)


def get_customer_by_id(customer_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, nome, email, telefone, endereco, cep, ponto_referencia,
                   consentimento_lgpd, observacoes
            FROM clientes
            WHERE id = ?
            """,
            (customer_id,),
        ).fetchone()
    return dict(row) if row else None


def list_customers():
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute(
                """
                SELECT c.id, c.nome, c.email, c.telefone, c.endereco, c.cep,
                       c.ponto_referencia, c.criado_em,
                       c.consentimento_lgpd, c.observacoes,
                       COUNT(p.id) AS quantidade_pedidos,
                       COALESCE(SUM(p.total), 0) AS total_pedidos
                FROM clientes AS c
                LEFT JOIN pedidos AS p ON p.cliente_id = c.id
                GROUP BY c.id
                ORDER BY c.id DESC
                """
            ).fetchall()
        ]


def validate_payment_details(
    total,
    forma_pagamento=None,
    forma_pagamento_2="",
    valor_pagamento_1=None,
    valor_pagamento_2=None,
    parcelas_cartao=1,
    formas_pagamento=None,
):
    total = round(float(total), 2)
    if formas_pagamento is not None:
        normalized = []
        for item in formas_pagamento:
            if isinstance(item, dict):
                method = item.get("forma") or item.get("forma_pagamento")
                amount = item.get("valor") or item.get("valor_pagamento")
                installments = item.get("parcelas", parcelas_cartao)
            else:
                method = item
                amount = None
                installments = parcelas_cartao
            normalized.append((method, amount, installments))
        if len(normalized) > 2:
            raise ValueError("O pedido pode ter no máximo duas formas de pagamento.")
        if not normalized or not normalized[0][0]:
            raise ValueError("Selecione pelo menos uma forma de pagamento.")
        forma_pagamento = normalized[0][0]
        forma_pagamento_2 = normalized[1][0] if len(normalized) == 2 else ""
        valor_pagamento_1 = normalized[0][1]
        valor_pagamento_2 = normalized[1][1] if len(normalized) == 2 else None
        if len(normalized) == 1:
            parcelas_cartao = normalized[0][2]
        elif "Cartão de Crédito" in (
            normalized[0][0],
            normalized[1][0],
        ):
            parcelas_cartao = next(
                (item[2] for item in normalized if item[0] == "Cartão de Crédito"),
                parcelas_cartao,
            )

    if not forma_pagamento or forma_pagamento == "A confirmar":
        raise ValueError("Selecione pelo menos uma forma de pagamento.")
    if forma_pagamento not in PAYMENT_METHODS:
        raise ValueError("Forma de pagamento principal inválida.")
    if forma_pagamento_2:
        if forma_pagamento_2 not in PAYMENT_METHODS:
            raise ValueError("Forma de pagamento secundária inválida.")
        if forma_pagamento_2 == forma_pagamento:
            raise ValueError("As duas formas de pagamento devem ser diferentes.")
    elif valor_pagamento_2 is not None:
        raise ValueError("Informe a segunda forma antes do segundo valor.")

    if forma_pagamento_2:
        if valor_pagamento_1 is None or valor_pagamento_2 is None:
            raise ValueError("Informe o valor de cada forma de pagamento.")
        amount_1 = round(float(valor_pagamento_1), 2)
        amount_2 = round(float(valor_pagamento_2), 2)
        if amount_1 <= 0 or amount_2 <= 0:
            raise ValueError("Os valores das formas de pagamento devem ser positivos.")
        if round(amount_1 + amount_2, 2) != total:
            raise ValueError(
                f"A soma dos pagamentos deve ser R$ {total:.2f}."
            )
    else:
        amount_1 = (
            round(float(valor_pagamento_1), 2)
            if valor_pagamento_1 is not None
            else total
        )
        amount_2 = None
        if amount_1 <= 0 or round(amount_1, 2) != total:
            raise ValueError(
                f"O valor da forma de pagamento deve ser R$ {total:.2f}."
            )

    if "Cartão de Crédito" in (forma_pagamento, forma_pagamento_2):
        if not isinstance(parcelas_cartao, int) or not 1 <= parcelas_cartao <= 12:
            raise ValueError("Informe de 1 a 12 parcelas no cartão de crédito.")
    else:
        parcelas_cartao = 1

    return {
        "forma_pagamento": forma_pagamento,
        "forma_pagamento_2": forma_pagamento_2,
        "valor_pagamento_1": round(float(amount_1), 2),
        "valor_pagamento_2": (
            round(float(amount_2), 2) if amount_2 is not None else None
        ),
        "parcelas_cartao": int(parcelas_cartao),
    }


def create_order(
    cliente,
    contato,
    observacao,
    itens,
    endereco="",
    ponto_referencia="",
    cep="",
    forma_pagamento=None,
    cliente_id=None,
    pagamento_status="Pendente",
    parcelas=1,
    forma_pagamento_2="",
    valor_pagamento_1=None,
    valor_pagamento_2=None,
    parcelas_cartao=1,
    formas_pagamento=None,
):
    if not cliente.strip():
        raise ValueError("Informe o nome do cliente.")
    quantities = {}
    for sabao_id, quantidade in itens:
        if not isinstance(quantidade, int) or quantidade <= 0:
            raise ValueError("A quantidade dos itens deve ser maior que zero.")
        quantities[sabao_id] = quantities.get(sabao_id, 0) + quantidade
    if not quantities:
        raise ValueError("Adicione pelo menos um produto ao pedido.")

    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        product_lines = []
        total = 0
        for sabao_id, quantidade in quantities.items():
            product = connection.execute(
                """
                SELECT nome, preco, estoque
                FROM saboes
                WHERE id = ? AND ativo = 1
                """,
                (sabao_id,),
            ).fetchone()
            if product is None:
                raise ValueError("Um dos produtos não está mais ativo.")
            if product["estoque"] < quantidade:
                raise ValueError(
                    f'Estoque insuficiente para "{product["nome"]}". '
                    f'Disponível: {product["estoque"]}.'
                )
            total += product["preco"] * quantidade
            product_lines.append(
                (sabao_id, product["nome"], quantidade, product["preco"])
            )

        pagamento = validate_payment_details(
            total,
            forma_pagamento=forma_pagamento,
            forma_pagamento_2=forma_pagamento_2,
            valor_pagamento_1=valor_pagamento_1,
            valor_pagamento_2=valor_pagamento_2,
            parcelas_cartao=parcelas_cartao,
            formas_pagamento=formas_pagamento,
        )
        cursor = connection.execute(
            """
            INSERT INTO pedidos
                (cliente, contato, status, total, observacao, endereco,
                 ponto_referencia, cep, forma_pagamento, cliente_id,
                 pagamento_status, parcelas, forma_pagamento_2,
                 valor_pagamento_1, valor_pagamento_2, parcelas_cartao)
            VALUES (?, ?, 'novo', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cliente.strip(),
                contato.strip(),
                round(total, 2),
                observacao.strip(),
                endereco.strip(),
                ponto_referencia.strip(),
                cep.strip(),
                pagamento["forma_pagamento"],
                cliente_id,
                pagamento_status.strip() or "Pendente",
                int(parcelas),
                pagamento["forma_pagamento_2"],
                pagamento["valor_pagamento_1"],
                pagamento["valor_pagamento_2"],
                pagamento["parcelas_cartao"],
            ),
        )
        pedido_id = cursor.lastrowid
        for sabao_id, nome, quantidade, preco in product_lines:
            connection.execute(
                """
                INSERT INTO itens_pedido
                    (pedido_id, sabao_id, nome_produto, quantidade, preco_unitario)
                VALUES (?, ?, ?, ?, ?)
                """,
                (pedido_id, sabao_id, nome, quantidade, preco),
            )
            connection.execute(
                "UPDATE saboes SET estoque = estoque - ? WHERE id = ?",
                (quantidade, sabao_id),
            )
            connection.execute(
                """
                INSERT INTO movimentacoes_estoque
                    (sabao_id, variacao, motivo, pedido_id)
                VALUES (?, ?, ?, ?)
                """,
                (sabao_id, -quantidade, f"Pedido #{pedido_id}", pedido_id),
            )
    send_order_notification(
        pedido_id,
        f"Pedido #{pedido_id} recebido",
        "Seu pedido foi recebido pela Saboaria Artesanal. "
        "Use sua conta para acompanhar o andamento.",
    )
    try:
        dispatch_n8n_event(pedido_id, "pedido_confirmado")
    except Exception:
        pass
    return pedido_id


def list_orders():
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT p.id, p.cliente, p.contato, p.status, p.total, p.observacao,
                   p.endereco, p.ponto_referencia, p.cep, p.forma_pagamento,
                   p.pagamento_status, p.parcelas, p.cliente_id, p.criado_em,
                   p.forma_pagamento_2, p.valor_pagamento_1,
                   p.valor_pagamento_2, p.parcelas_cartao,
                   i.sabao_id, i.nome_produto, i.quantidade,
                   i.preco_unitario
            FROM pedidos AS p
            LEFT JOIN itens_pedido AS i ON i.pedido_id = p.id
            ORDER BY p.id DESC, i.id
            """
        ).fetchall()

    pedidos = {}
    for row in rows:
        pedido = pedidos.setdefault(
            row["id"],
            {
                "id": row["id"],
                "cliente": row["cliente"],
                "contato": row["contato"],
                "status": row["status"],
                "total": row["total"],
                "observacao": row["observacao"],
                "endereco": row["endereco"],
                "ponto_referencia": row["ponto_referencia"],
                "cep": row["cep"],
                "forma_pagamento": row["forma_pagamento"],
                "pagamento_status": row["pagamento_status"],
                "parcelas": row["parcelas"],
                "forma_pagamento_2": row["forma_pagamento_2"],
                "valor_pagamento_1": row["valor_pagamento_1"],
                "valor_pagamento_2": row["valor_pagamento_2"],
                "parcelas_cartao": row["parcelas_cartao"],
                "cliente_id": row["cliente_id"],
                "criado_em": row["criado_em"],
                "forma_pagamento_2": row["forma_pagamento_2"],
                "valor_pagamento_1": row["valor_pagamento_1"],
                "valor_pagamento_2": row["valor_pagamento_2"],
                "parcelas_cartao": row["parcelas_cartao"],
                "itens": [],
            },
        )
        if row["sabao_id"] is not None:
            pedido["itens"].append(
                {
                    "sabao_id": row["sabao_id"],
                    "nome": row["nome_produto"],
                    "quantidade": row["quantidade"],
                    "preco_unitario": row["preco_unitario"],
                }
            )
    return list(pedidos.values())


def get_order_tracking(pedido_id, contato):
    if not isinstance(pedido_id, int) or pedido_id <= 0:
        raise ValueError("Informe o número do pedido.")
    if not contato.strip():
        raise ValueError("Informe o WhatsApp ou telefone usado no pedido.")

    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT id, cliente, contato, status, total, criado_em,
                   forma_pagamento, pagamento_status, parcelas,
                   forma_pagamento_2, valor_pagamento_1,
                   valor_pagamento_2, parcelas_cartao
            FROM pedidos
            WHERE id = ?
            """,
            (pedido_id,),
        ).fetchone()
        if row is None:
            raise ValueError(
                "Pedido não encontrado. Confira o número e o telefone informado."
            )
        contact_digits = normalize_phone(contato)
        row_digits = normalize_phone(row["contato"])
        if not contact_digits or contact_digits != row_digits:
            raise ValueError(
                "Pedido não encontrado. Confira o número e o telefone informado."
            )

        itens = connection.execute(
            """
            SELECT nome_produto, quantidade, preco_unitario
            FROM itens_pedido
            WHERE pedido_id = ?
            ORDER BY id
            """,
            (pedido_id,),
        ).fetchall()

    return {
        "id": row["id"],
        "cliente": row["cliente"],
        "contato": row["contato"],
        "status": row["status"],
        "total": row["total"],
        "criado_em": row["criado_em"],
        "forma_pagamento": row["forma_pagamento"],
        "pagamento_status": row["pagamento_status"],
        "parcelas": row["parcelas"],
        "itens": [dict(item) for item in itens],
    }


def get_customer_orders(customer_id):
    all_orders = list_orders()
    return [
        order for order in all_orders
        if order["cliente_id"] == customer_id
    ]


def update_order_payment(
    pedido_id,
    forma_pagamento,
    pagamento_status,
    parcelas,
    forma_pagamento_2="",
    valor_pagamento_1=None,
    valor_pagamento_2=None,
    parcelas_cartao=1,
):
    if forma_pagamento not in (*PAYMENT_METHODS, "Cartão"):
        raise ValueError("Forma de pagamento inválida.")
    if pagamento_status not in ("Pendente", "Pago", "Cancelado"):
        raise ValueError("Status de pagamento inválido.")
    if not isinstance(parcelas, int) or parcelas < 1 or parcelas > 24:
        raise ValueError("Informe de 1 a 24 parcelas.")
    with get_connection() as connection:
        order = connection.execute(
            "SELECT total FROM pedidos WHERE id = ?", (pedido_id,)
        ).fetchone()
        if order is None:
            raise ValueError("Pedido não encontrado.")
        if forma_pagamento == "Cartão":
            forma_pagamento = "Cartão de Crédito"
        pagamento = validate_payment_details(
            order["total"],
            forma_pagamento=forma_pagamento,
            forma_pagamento_2=forma_pagamento_2,
            valor_pagamento_1=valor_pagamento_1,
            valor_pagamento_2=valor_pagamento_2,
            parcelas_cartao=parcelas_cartao,
        )
        cursor = connection.execute(
            """
            UPDATE pedidos
            SET forma_pagamento = ?, pagamento_status = ?, parcelas = ?,
                forma_pagamento_2 = ?, valor_pagamento_1 = ?,
                valor_pagamento_2 = ?, parcelas_cartao = ?
            WHERE id = ?
            """,
            (
                pagamento["forma_pagamento"],
                pagamento_status,
                parcelas,
                pagamento["forma_pagamento_2"],
                pagamento["valor_pagamento_1"],
                pagamento["valor_pagamento_2"],
                pagamento["parcelas_cartao"],
                pedido_id,
            ),
        )
        if cursor.rowcount == 0:
            raise ValueError("Pedido não encontrado.")


def send_order_notification(pedido_id, assunto, mensagem):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT c.email, c.telefone
            FROM pedidos AS p
            LEFT JOIN clientes AS c ON c.id = p.cliente_id
            WHERE p.id = ?
            """,
            (pedido_id,),
        ).fetchone()
    email = row["email"] if row and row["email"] else ""
    phone = row["telefone"] if row and row["telefone"] else ""

    smtp_host = os.environ.get("SMTP_HOST")
    smtp_from = os.environ.get("SMTP_FROM")
    smtp_user = os.environ.get("SMTP_USER")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))

    success = 0
    error = ""
    if email and smtp_host and smtp_from:
        try:
            email_message = EmailMessage()
            email_message["Subject"] = assunto
            email_message["From"] = smtp_from
            email_message["To"] = email
            email_message.set_content(mensagem)
            with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
                if os.environ.get("SMTP_STARTTLS", "1") == "1":
                    server.starttls()
                if smtp_user:
                    server.login(smtp_user, smtp_password or "")
                server.send_message(email_message)
            success = 1
        except Exception as notification_error:
            error = str(notification_error)

    if not smtp_host or not smtp_from:
        error = "SMTP não configurado"
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO notificacoes
                (pedido_id, canal, destino, assunto, mensagem, sucesso, erro)
            VALUES (?, 'email', ?, ?, ?, ?, ?)
            """,
            (pedido_id, email or "(sem e-mail)", assunto, mensagem, success, error),
        )
    return bool(success)


def list_notifications(limit=100):
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute(
                """
                SELECT id, pedido_id, canal, destino, assunto, mensagem,
                       sucesso, erro, criado_em
                FROM notificacoes
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        ]


def _n8n_payload(pedido_id, evento):
    with get_connection() as connection:
        pedido = connection.execute(
            """
            SELECT p.id, p.cliente, p.contato, p.status, p.total,
                   p.observacao, p.criado_em, p.forma_pagamento,
                   p.forma_pagamento_2, p.valor_pagamento_1,
                   p.valor_pagamento_2, p.parcelas_cartao, c.email
            FROM pedidos AS p
            LEFT JOIN clientes AS c ON c.id = p.cliente_id
            WHERE p.id = ?
            """,
            (pedido_id,),
        ).fetchone()
        if pedido is None:
            raise ValueError("Pedido não encontrado.")
        itens = connection.execute(
            """
            SELECT nome_produto, quantidade, preco_unitario
            FROM itens_pedido
            WHERE pedido_id = ?
            ORDER BY id
            """,
            (pedido_id,),
        ).fetchall()
    return {
        "evento": evento,
        "pedido": {
            "id": pedido["id"],
            "status": pedido["status"],
            "total": pedido["total"],
            "criado_em": pedido["criado_em"],
            "observacao": pedido["observacao"],
            "pagamento": {
                "forma_1": pedido["forma_pagamento"],
                "valor_1": pedido["valor_pagamento_1"],
                "forma_2": pedido["forma_pagamento_2"] or None,
                "valor_2": pedido["valor_pagamento_2"],
                "parcelas_cartao": pedido["parcelas_cartao"],
            },
        },
        "cliente": {
            "nome": pedido["cliente"],
            "telefone": pedido["contato"],
            "email": pedido["email"] or "",
        },
        "itens": [
            {
                "nome": item["nome_produto"],
                "quantidade": item["quantidade"],
                "preco_unitario": item["preco_unitario"],
            }
            for item in itens
        ],
    }


def dispatch_n8n_event(pedido_id, evento):
    payload = _n8n_payload(pedido_id, evento)
    result = send_n8n_event(evento, payload)
    payload_resumo = json.dumps(
        {
            "evento": evento,
            "pedido_id": pedido_id,
            "cliente": payload["cliente"]["nome"],
            "itens": len(payload["itens"]),
        },
        ensure_ascii=False,
    )
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO notificacoes_log
                (pedido_id, evento, canal, status_http, payload_resumo, erro)
            VALUES (?, ?, 'n8n', ?, ?, ?)
            """,
            (
                pedido_id,
                evento,
                result.get("status_http"),
                payload_resumo,
                result.get("error", ""),
            ),
        )
    return result


def list_n8n_notifications(limit=100):
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute(
                """
                SELECT id, pedido_id, evento, canal, status_http,
                       payload_resumo, erro, timestamp
                FROM notificacoes_log
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        ]


def resend_n8n_event(log_id):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT pedido_id, evento
            FROM notificacoes_log
            WHERE id = ?
            """,
            (log_id,),
        ).fetchone()
    if row is None:
        raise ValueError("Registro de notificação não encontrado.")
    return dispatch_n8n_event(row["pedido_id"], row["evento"])


def update_order_status(pedido_id, novo_status):
    if novo_status not in ORDER_STATUSES:
        raise ValueError("Status de pedido inválido.")
    with get_connection() as connection:
        connection.execute("BEGIN IMMEDIATE")
        pedido = connection.execute(
            "SELECT status FROM pedidos WHERE id = ?", (pedido_id,)
        ).fetchone()
        if pedido is None:
            raise ValueError("Pedido não encontrado.")
        status_atual = pedido["status"]
        if novo_status not in ORDER_TRANSITIONS[status_atual]:
            raise ValueError(
                f"Não é permitido alterar o pedido de "
                f'"{ORDER_STATUSES[status_atual]}" para '
                f'"{ORDER_STATUSES[novo_status]}".'
            )

        if novo_status == "cancelado":
            itens = connection.execute(
                """
                SELECT sabao_id, quantidade
                FROM itens_pedido
                WHERE pedido_id = ?
                """,
                (pedido_id,),
            ).fetchall()
            for item in itens:
                connection.execute(
                    "UPDATE saboes SET estoque = estoque + ? WHERE id = ?",
                    (item["quantidade"], item["sabao_id"]),
                )
                connection.execute(
                    """
                    INSERT INTO movimentacoes_estoque
                        (sabao_id, variacao, motivo, pedido_id)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        item["sabao_id"],
                        item["quantidade"],
                        f"Cancelamento do pedido #{pedido_id}",
                        pedido_id,
                    ),
                )
        connection.execute(
            "UPDATE pedidos SET status = ? WHERE id = ?", (novo_status, pedido_id)
        )
    status_messages = {
        "separando": "Seu pedido está sendo separado.",
        "separacao": "Seu pedido está na separação do produto.",
        "pronto": "Seu pedido está pronto para envio.",
        "pronta_entrega": "Seu pedido está pronto para entrega.",
        "enviado": "Seu pedido foi enviado.",
        "saiu_para_entrega": "Seu pedido saiu para entrega.",
        "cancelado": "Seu pedido foi cancelado.",
    }
    send_order_notification(
        pedido_id,
        f"Pedido #{pedido_id}: {ORDER_STATUSES[novo_status]}",
        status_messages.get(novo_status, "O status do seu pedido foi atualizado."),
    )
    n8n_event = {
        "separando": "separacao",
        "separacao": "separacao",
        "pronto": "pronta_entrega",
        "pronta_entrega": "pronta_entrega",
        "enviado": "saiu_para_entrega",
        "saiu_para_entrega": "saiu_para_entrega",
        "cancelado": "cancelado",
    }.get(novo_status)
    if n8n_event:
        try:
            dispatch_n8n_event(pedido_id, n8n_event)
        except Exception:
            pass


def add_finance_entry(
    tipo,
    categoria,
    descricao,
    valor,
    data,
    pedido_id=None,
    forma_pagamento="Não informado",
    parcelas=1,
):
    if tipo not in ("entrada", "saida"):
        raise ValueError("Tipo de lançamento financeiro inválido.")
    if not descricao.strip() or not categoria.strip():
        raise ValueError("Preencha a categoria e a descrição.")
    try:
        date.fromisoformat(data)
    except ValueError as error:
        raise ValueError("Informe uma data válida.") from error
    if valor <= 0:
        raise ValueError("O valor deve ser maior que zero.")
    with get_connection() as connection:
        connection.execute(
            """
            INSERT INTO financeiro
                (tipo, categoria, descricao, valor, data, pedido_id,
                 forma_pagamento, parcelas)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tipo,
                categoria.strip(),
                descricao.strip(),
                valor,
                data,
                pedido_id,
                forma_pagamento,
                int(parcelas),
            ),
        )


def list_finance_entries(start_date=None, end_date=None):
    conditions = []
    parameters = []
    if start_date is not None:
        conditions.append("f.data >= ?")
        parameters.append(start_date)
    if end_date is not None:
        conditions.append("f.data < ?")
        parameters.append(end_date)
    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with get_connection() as connection:
        return [
            dict(row)
            for row in connection.execute(
                f"""
                SELECT f.id, f.tipo, f.categoria, f.descricao, f.valor,
                       f.data, f.pedido_id, f.forma_pagamento, f.parcelas
                FROM financeiro AS f
                {where_clause}
                ORDER BY f.data DESC, f.id DESC
                """,
                parameters,
            ).fetchall()
        ]


def get_monthly_finance(year):
    if not isinstance(year, int) or not 1 <= year <= 9999:
        raise ValueError("Informe um ano válido.")
    start_date = f"{year:04d}-01-01"
    end_date = f"{year + 1:04d}-01-01" if year < 9999 else "9999-12-32"
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT substr(data, 6, 2) AS mes,
                   COALESCE(SUM(CASE WHEN tipo = 'entrada' THEN valor ELSE 0 END), 0)
                       AS entradas,
                   COALESCE(SUM(CASE WHEN tipo = 'saida' THEN valor ELSE 0 END), 0)
                       AS saidas,
                   COUNT(*) AS quantidade_lancamentos
            FROM financeiro
            WHERE data >= ? AND data < ?
            GROUP BY substr(data, 6, 2)
            """,
            (start_date, end_date),
        ).fetchall()

    totals = {
        int(row["mes"]): {
            "entradas": row["entradas"],
            "saidas": row["saidas"],
            "quantidade_lancamentos": row["quantidade_lancamentos"],
        }
        for row in rows
    }
    return [
        {
            "mes": month,
            "entradas": totals.get(month, {}).get("entradas", 0),
            "saidas": totals.get(month, {}).get("saidas", 0),
            "resultado": (
                totals.get(month, {}).get("entradas", 0)
                - totals.get(month, {}).get("saidas", 0)
            ),
            "quantidade_lancamentos": totals.get(month, {}).get(
                "quantidade_lancamentos", 0
            ),
        }
        for month in range(1, 13)
    ]


def list_finance_years():
    with get_connection() as connection:
        return [
            row["ano"]
            for row in connection.execute(
                """
                SELECT DISTINCT CAST(substr(data, 1, 4) AS INTEGER) AS ano
                FROM financeiro
                ORDER BY ano DESC
                """
            ).fetchall()
        ]


def get_finance_summary(start_date, end_date):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT
                COALESCE(SUM(CASE WHEN tipo = 'entrada' THEN valor ELSE 0 END), 0)
                    AS entradas,
                COALESCE(SUM(CASE WHEN tipo = 'saida' THEN valor ELSE 0 END), 0)
                    AS saidas
            FROM financeiro
            WHERE data >= ? AND data < ?
            """,
            (start_date, end_date),
        ).fetchone()
    return {
        "entradas": row["entradas"],
        "saidas": row["saidas"],
        "saldo": row["entradas"] - row["saidas"],
    }
