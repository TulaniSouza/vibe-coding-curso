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
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(saboes)").fetchall()
        }
        disponivel_select = "s.disponivel" if "disponivel" in columns else "1"
        categoria_select = (
            "s.categoria" if "categoria" in columns else "'Sabonete'"
        )
        peso_select = (
            "s.peso_gramas" if "peso_gramas" in columns else "0"
        )
        estoque_select = "s.estoque" if "estoque" in columns else "0"
        rows = connection.execute(
            """
            SELECT s.id, s.nome, s.botanico, s.descricao, s.preco,
                   {disponivel_select} AS disponivel,
                   {categoria_select} AS categoria,
                   {peso_select} AS peso_gramas,
                   {estoque_select} AS estoque,
                   f.caminho AS foto_caminho
            FROM saboes AS s
            LEFT JOIN fotos AS f ON f.sabao_id = s.id
            ORDER BY s.id DESC, f.id
            """.format(
                disponivel_select=disponivel_select,
                categoria_select=categoria_select,
                peso_select=peso_select,
                estoque_select=estoque_select,
            )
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
                "disponivel": bool(row["disponivel"]),
                "categoria": row["categoria"],
                "peso_gramas": int(row["peso_gramas"]),
                "estoque": int(row["estoque"]),
                "fotos": [],
            },
        )
        if row["foto_caminho"]:
            sabao["fotos"].append(row["foto_caminho"])
    return list(saboes.values())
