import os
import shutil
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from uuid import uuid4

from catalog_db import PUBLIC_DB_PATH, PUBLIC_DIR
from photo_storage import IMAGE_DIR


DATA_DIR = Path(__file__).resolve().parent / "data"
PRIVATE_DIR = DATA_DIR / "private"
DB_PATH = PRIVATE_DIR / "admin.db"
LEGACY_DB_PATH = DATA_DIR / "saboaria.db"

ORDER_STATUSES = {
    "novo": "Novo",
    "separando": "Separando",
    "pronto": "Pronto para envio",
    "enviado": "Enviado",
    "cancelado": "Cancelado",
}
ORDER_TRANSITIONS = {
    "novo": {"separando", "cancelado"},
    "separando": {"pronto", "cancelado"},
    "pronto": {"enviado", "cancelado"},
    "enviado": set(),
    "cancelado": set(),
}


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
            SELECT id, nome, botanico, descricao, preco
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
                preco REAL NOT NULL
            )
            """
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
            INSERT INTO saboes (id, nome, botanico, descricao, preco)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (
                    row["id"],
                    row["nome"],
                    row["botanico"],
                    row["descricao"],
                    row["preco"],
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


def initialize_db():
    with get_connection() as connection:
        _initialize_catalog(connection)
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
                    status IN ('novo', 'separando', 'pronto', 'enviado', 'cancelado')
                ),
                total REAL NOT NULL CHECK (total >= 0),
                observacao TEXT NOT NULL DEFAULT '',
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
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
    _migrate_legacy_data()
    publish_catalog()


def add_sabao(nome, botanico, descricao, preco, estoque, fotos):
    with get_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO saboes (nome, botanico, descricao, preco, estoque)
            VALUES (?, ?, ?, ?, ?)
            """,
            (nome, botanico, descricao, preco, estoque),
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


def update_sabao(sabao_id, nome, botanico, descricao, preco, fotos=None):
    old_photo_paths = []
    with get_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE saboes
            SET nome = ?, botanico = ?, descricao = ?, preco = ?
            WHERE id = ? AND ativo = 1
            """,
            (nome, botanico, descricao, preco, sabao_id),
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
    fields = "s.id, s.nome, s.botanico, s.descricao, s.preco, s.ativo"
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


def create_order(cliente, contato, observacao, itens):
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

        cursor = connection.execute(
            """
            INSERT INTO pedidos (cliente, contato, status, total, observacao)
            VALUES (?, ?, 'novo', ?, ?)
            """,
            (cliente.strip(), contato.strip(), round(total, 2), observacao.strip()),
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
    return pedido_id


def list_orders():
    with get_connection() as connection:
        rows = connection.execute(
            """
            SELECT p.id, p.cliente, p.contato, p.status, p.total, p.observacao,
                   p.criado_em, i.sabao_id, i.nome_produto, i.quantidade,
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
                "criado_em": row["criado_em"],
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


def add_finance_entry(tipo, categoria, descricao, valor, data, pedido_id=None):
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
                (tipo, categoria, descricao, valor, data, pedido_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (tipo, categoria.strip(), descricao.strip(), valor, data, pedido_id),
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
                       f.data, f.pedido_id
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
