import sqlite3
import tempfile
import unittest
from contextlib import closing
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import catalog_db
import database
from PIL import Image


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.data_directory = Path(self.temporary_directory.name) / "data"
        self.public_directory = self.data_directory / "public"
        self.public_db_path = self.public_directory / "catalogo.db"
        self.patches = [
            patch.object(database, "DATA_DIR", self.data_directory),
            patch.object(database, "PRIVATE_DIR", self.data_directory / "private"),
            patch.object(database, "DB_PATH", self.data_directory / "private" / "admin.db"),
            patch.object(
                database, "LEGACY_DB_PATH", self.data_directory / "saboaria.db"
            ),
            patch.object(database, "PUBLIC_DIR", self.public_directory),
            patch.object(database, "PUBLIC_DB_PATH", self.public_db_path),
            patch.object(database, "IMAGE_DIR", self.public_directory / "images"),
            patch.object(catalog_db, "PUBLIC_DB_PATH", self.public_db_path),
        ]
        for item in self.patches:
            item.start()
        database.initialize_db()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()
        self.temporary_directory.cleanup()

    def add_product(self, stock=5):
        product_id = database.add_sabao(
            "Sabonete de Lavanda", "Lavanda", "Feito à mão", 18.0, stock, []
        )
        database.publish_catalog()
        return product_id

    def test_public_catalog_does_not_return_stock_or_archived_products(self):
        product_id = self.add_product()

        public_products = catalog_db.list_public_saboes()
        self.assertEqual(len(public_products), 1)
        self.assertNotIn("estoque", public_products[0])

        database.archive_sabao(product_id)
        database.publish_catalog()
        self.assertEqual(catalog_db.list_public_saboes(), [])
        self.assertFalse(database.list_saboes(include_inactive=True)[0]["ativo"])

        database.restore_sabao(product_id)
        database.publish_catalog()
        self.assertEqual(len(catalog_db.list_public_saboes()), 1)
        with closing(sqlite3.connect(self.public_db_path)) as connection:
            public_tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            soap_columns = {
                row[1] for row in connection.execute("PRAGMA table_info(saboes)")
            }
        self.assertNotIn("pedidos", public_tables)
        self.assertNotIn("financeiro", public_tables)
        self.assertNotIn("estoque", soap_columns)

    def test_product_updates_are_published_to_the_public_catalog(self):
        product_id = self.add_product()

        database.update_sabao(
            product_id,
            "Sabonete novo",
            "Camomila",
            "Descrição atualizada",
            22.0,
        )
        database.publish_catalog()

        public_product = catalog_db.list_public_saboes()[0]
        self.assertEqual(public_product["nome"], "Sabonete novo")
        self.assertEqual(public_product["botanico"], "Camomila")
        self.assertEqual(public_product["preco"], 22.0)
        self.assertNotIn("estoque", public_product)

    def test_confirmed_order_reserves_stock_and_cancellation_returns_it(self):
        product_id = self.add_product(stock=5)

        order_id = database.create_order(
            "Cliente", "contato", "Separar com cuidado", [(product_id, 2)]
        )
        self.assertEqual(
            database.list_saboes(include_stock=True)[0]["estoque"], 3
        )
        self.assertEqual(database.list_orders()[0]["id"], order_id)

        database.update_order_status(order_id, "cancelado")
        self.assertEqual(
            database.list_saboes(include_stock=True)[0]["estoque"], 5
        )
        with self.assertRaisesRegex(ValueError, "Não é permitido"):
            database.update_order_status(order_id, "cancelado")

    def test_order_with_insufficient_stock_rolls_back(self):
        product_id = self.add_product(stock=1)

        with self.assertRaisesRegex(ValueError, "Estoque insuficiente"):
            database.create_order("Cliente", "", "", [(product_id, 2)])

        self.assertEqual(
            database.list_saboes(include_stock=True)[0]["estoque"], 1
        )
        self.assertEqual(database.list_orders(), [])

    def test_stock_adjustment_rejects_negative_balance(self):
        product_id = self.add_product(stock=2)

        with self.assertRaisesRegex(ValueError, "estoque negativo"):
            database.adjust_stock(product_id, -3, "Correção")
        self.assertEqual(
            database.list_saboes(include_stock=True)[0]["estoque"], 2
        )

    def test_finance_summary_uses_the_selected_date_range(self):
        database.add_finance_entry(
            "entrada", "Venda", "Pedido", 50.0, "2026-12-01"
        )
        database.add_finance_entry(
            "saida", "Embalagem", "Caixas", 12.5, "2026-12-03"
        )
        database.add_finance_entry(
            "entrada", "Venda", "Outro mês", 30.0, "2026-11-30"
        )

        summary = database.get_finance_summary("2026-12-01", "2027-01-01")
        self.assertEqual(summary, {"entradas": 50.0, "saidas": 12.5, "saldo": 37.5})

    def test_monthly_finance_returns_all_months_and_separates_net_result(self):
        database.add_finance_entry(
            "entrada", "Venda", "Janeiro", 100.0, "2026-01-10"
        )
        database.add_finance_entry(
            "saida", "Embalagem", "Caixa de janeiro", 25.0, "2026-01-15"
        )
        database.add_finance_entry(
            "entrada", "Venda", "Fevereiro", 60.0, "2026-02-01"
        )
        database.add_finance_entry(
            "entrada", "Venda", "Outro ano", 500.0, "2025-01-01"
        )

        monthly = database.get_monthly_finance(2026)
        self.assertEqual(len(monthly), 12)
        self.assertEqual(
            monthly[0],
            {
                "mes": 1,
                "entradas": 100.0,
                "saidas": 25.0,
                "resultado": 75.0,
                "quantidade_lancamentos": 2,
            },
        )
        self.assertEqual(monthly[1]["resultado"], 60.0)
        self.assertEqual(monthly[2]["quantidade_lancamentos"], 0)
        january_entries = database.list_finance_entries(
            "2026-01-01", "2026-02-01"
        )
        self.assertEqual(len(january_entries), 2)
        self.assertEqual(
            {entry["descricao"] for entry in january_entries},
            {"Janeiro", "Caixa de janeiro"},
        )

    def test_invalid_product_is_rejected_by_database(self):
        with self.assertRaises(sqlite3.IntegrityError):
            database.add_sabao("", "Lavanda", "Descrição", 18.0, 4, [])
        self.assertEqual(database.list_saboes(), [])

    def test_existing_database_is_migrated_without_losing_products_or_stock(self):
        legacy_path = self.data_directory / "saboaria.db"
        old_image_dir = self.data_directory / "images"
        old_image_dir.mkdir(parents=True)
        image_buffer = BytesIO()
        Image.new("RGB", (3, 2), "green").save(image_buffer, format="PNG")
        (old_image_dir / "foto.png").write_bytes(image_buffer.getvalue())

        with closing(sqlite3.connect(legacy_path)) as connection:
            connection.execute(
                """
                CREATE TABLE saboes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nome TEXT NOT NULL,
                    botanico TEXT NOT NULL,
                    preco REAL NOT NULL,
                    estoque INTEGER NOT NULL,
                    criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE fotos (
                    id INTEGER PRIMARY KEY,
                    sabao_id INTEGER NOT NULL,
                    caminho TEXT NOT NULL,
                    formato TEXT NOT NULL,
                    tamanho_bytes INTEGER NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO saboes (nome, botanico, preco, estoque)
                VALUES ('Sabonete antigo', 'Calêndula', 20.0, 7)
                """
            )
            connection.execute(
                """
                INSERT INTO fotos (sabao_id, caminho, formato, tamanho_bytes)
                VALUES (1, 'images/foto.png', 'PNG', ?)
                """,
                (len(image_buffer.getvalue()),),
            )
            connection.commit()

        with patch.object(database, "LEGACY_DB_PATH", legacy_path):
            database.initialize_db()
            products = database.list_saboes(include_stock=True)

        self.assertEqual(products[0]["nome"], "Sabonete antigo")
        self.assertEqual(products[0]["estoque"], 7)
        self.assertTrue(products[0]["ativo"])
        public_product = catalog_db.list_public_saboes()[0]
        self.assertEqual(len(public_product["fotos"]), 1)
        copied_image = database.IMAGE_DIR / Path(public_product["fotos"][0]).name
        self.assertEqual(copied_image.read_bytes(), image_buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
