import sqlite3
from contextlib import contextmanager
from pathlib import Path


PUBLIC_DIR = Path(__file__).resolve().parent / "data" / "public"
PUBLIC_DB_PATH = PUBLIC_DIR / "catalogo.db"


@contextmanager
def _read_connection():
    if not PUBLIC_DB_PATH.is_file():
        yield None
        return
    connection = sqlite3.connect(PUBLIC_DB_PATH.as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def list_public_saboes():
    with _read_connection() as connection:
        if connection is None:
            return []
        rows = connection.execute(
            """
            SELECT s.id, s.nome, s.botanico, s.descricao, s.preco,
                   f.caminho AS foto_caminho
            FROM saboes AS s
            LEFT JOIN fotos AS f ON f.sabao_id = s.id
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
                "fotos": [],
            },
        )
        if row["foto_caminho"]:
            sabao["fotos"].append(row["foto_caminho"])
    return list(saboes.values())
