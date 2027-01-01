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

from ui import format_description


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

    def test_public_catalog_does_not_show_archived_products_and_returns_available_stock(self):
        product_id = self.add_product()

        public_products = catalog_db.list_public_saboes()
        self.assertEqual(len(public_products), 1)
        self.assertEqual(public_products[0]["estoque"], 5)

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
        self.assertIn("estoque", soap_columns)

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
        self.assertEqual(public_product["estoque"], 5)

    def test_public_catalog_marks_zero_stock_as_unavailable(self):
        product_id = self.add_product(stock=0)

        public_product = catalog_db.list_public_saboes()[0]
        self.assertFalse(public_product["disponivel"])

        database.adjust_stock(product_id, 2, "Reposição")
        database.publish_catalog()

        public_product = catalog_db.list_public_saboes()[0]
        self.assertTrue(public_product["disponivel"])

    def test_public_catalog_exposes_exact_available_stock(self):
        product_id = self.add_product(stock=3)

        public_product = catalog_db.list_public_saboes()[0]
        self.assertEqual(public_product["estoque"], 3)

        database.adjust_stock(product_id, 5, "Reposição")
        database.publish_catalog()

        public_product = catalog_db.list_public_saboes()[0]
        self.assertEqual(public_product["estoque"], 8)

    def test_customer_can_track_order_by_number_and_phone(self):
        product_id = self.add_product(stock=3)
        order_id = database.create_order(
            "Cliente",
            "(11) 99999-0000",
            "",
            [(product_id, 2)],
            forma_pagamento="PIX",
        )

        tracked = database.get_order_tracking(
            order_id,
            "11 99999 0000",
        )
        self.assertEqual(tracked["status"], "novo")
        self.assertEqual(tracked["forma_pagamento"], "PIX")
        self.assertEqual(tracked["itens"][0]["quantidade"], 2)

        database.update_order_status(order_id, "separando")
        tracked = database.get_order_tracking(
            order_id,
            "(11) 99999-0000",
        )
        self.assertEqual(tracked["status"], "separando")

    def test_tracking_accepts_phone_with_country_code_and_hyphens(self):
        product_id = self.add_product(stock=2)
        order_id = database.create_order(
            "Cliente",
            "(11) 99999-0000",
            "",
            [(product_id, 1)],
            forma_pagamento="PIX",
        )
        tracked = database.get_order_tracking(order_id, "+55 (11) 99999-0000")
        self.assertEqual(tracked["id"], order_id)

    def test_customer_account_is_linked_to_orders(self):
        product_id = self.add_product(stock=3)
        customer_id = database.register_customer(
            "Maria da Silva",
            "maria@example.com",
            "(11) 99999-0000",
            "Rua das Flores, 123",
            "12345-678",
            "Ao lado da praça",
            "senha forte",
        )
        order_id = database.create_order(
            "Maria da Silva",
            "(11) 99999-0000",
            "",
            [(product_id, 1)],
            cliente_id=customer_id,
            forma_pagamento="PIX",
            pagamento_status="Pago",
            parcelas=1,
        )
        customer_orders = database.get_customer_orders(customer_id)
        self.assertEqual(customer_orders[0]["id"], order_id)
        self.assertEqual(customer_orders[0]["forma_pagamento"], "PIX")
        self.assertEqual(customer_orders[0]["pagamento_status"], "Pago")

    def test_customer_rejects_duplicate_phone_and_requires_consent(self):
        database.register_customer(
            "Maria",
            "maria@example.com",
            "(11) 98888-7777",
            "Rua A, 1",
            "01001000",
            "",
            "senha forte",
        )
        with self.assertRaisesRegex(ValueError, "e-mail ou telefone"):
            database.register_customer(
                "Outra Maria",
                "outra@example.com",
                "+55 (11) 98888-7777",
                "Rua B, 2",
                "01001000",
                "",
                "senha forte",
            )
        with self.assertRaisesRegex(ValueError, "[Cc]onsentimento"):
            database.register_customer(
                "Sem consentimento",
                "sem@example.com",
                "11977776666",
                "Rua C, 3",
                "01001000",
                "",
                "senha forte",
                consentimento_lgpd=False,
            )

    def test_order_requires_payment_and_rejects_wrong_mixed_total(self):
        product_id = self.add_product(stock=3)
        with self.assertRaisesRegex(ValueError, "forma de pagamento"):
            database.create_order(
                "Sem pagamento",
                "11999990000",
                "",
                [(product_id, 1)],
                forma_pagamento=None,
            )
        with self.assertRaisesRegex(ValueError, "soma dos pagamentos"):
            database.create_order(
                "Pagamento errado",
                "11999990000",
                "",
                [(product_id, 1)],
                forma_pagamento="PIX",
                forma_pagamento_2="Dinheiro",
                valor_pagamento_1=10,
                valor_pagamento_2=5,
            )

    def test_order_accepts_two_payments_credit_installments(self):
        product_id = self.add_product(stock=3)
        order_id = database.create_order(
            "Pagamento misto",
            "11999990000",
            "",
            [(product_id, 1)],
            forma_pagamento="PIX",
            forma_pagamento_2="Cartão de Crédito",
            valor_pagamento_1=8,
            valor_pagamento_2=10,
            parcelas_cartao=6,
        )
        order = database.list_orders()[0]
        self.assertEqual(order["id"], order_id)
        self.assertEqual(order["forma_pagamento"], "PIX")
        self.assertEqual(order["forma_pagamento_2"], "Cartão de Crédito")
        self.assertEqual(order["valor_pagamento_1"], 8)
        self.assertEqual(order["valor_pagamento_2"], 10)
        self.assertEqual(order["parcelas_cartao"], 6)

    def test_initialization_migrates_missing_payment_columns(self):
        old_db_path = self.data_directory / "private" / "legacy-admin.db"
        old_db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(old_db_path)) as connection:
            connection.execute(
                """
                CREATE TABLE pedidos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cliente TEXT NOT NULL,
                    contato TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    total REAL NOT NULL,
                    observacao TEXT NOT NULL DEFAULT '',
                    criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    endereco TEXT NOT NULL DEFAULT '',
                    ponto_referencia TEXT NOT NULL DEFAULT '',
                    cep TEXT NOT NULL DEFAULT '',
                    forma_pagamento TEXT NOT NULL DEFAULT 'A confirmar',
                    pagamento_status TEXT NOT NULL DEFAULT 'Pendente',
                    parcelas INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            connection.commit()

        with patch.object(database, "DB_PATH", old_db_path):
            database.initialize_db()
            with closing(sqlite3.connect(old_db_path)) as connection:
                columns = {
                    row[1]
                    for row in connection.execute(
                        "PRAGMA table_info(pedidos)"
                    ).fetchall()
                }

        self.assertIn("forma_pagamento_2", columns)
        self.assertIn("valor_pagamento_1", columns)
        self.assertIn("valor_pagamento_2", columns)
        self.assertIn("parcelas_cartao", columns)

    def test_n8n_event_is_logged_and_status_update_does_not_fail(self):
        product_id = self.add_product(stock=2)
        customer_id = database.register_customer(
            "Ana",
            "ana@example.com",
            "11966665555",
            "Rua D, 4",
            "01001000",
            "",
            "senha forte",
            observacoes="Preferir a tarde",
        )
        with patch.object(
            database,
            "send_n8n_event",
            return_value={"success": True, "status_http": 202, "error": ""},
        ):
            order_id = database.create_order(
                "Ana",
                "11966665555",
                "",
                [(product_id, 1)],
                cliente_id=customer_id,
                forma_pagamento="PIX",
            )
            database.update_order_status(order_id, "separacao")
            database.update_order_status(order_id, "pronta_entrega")
            database.update_order_status(order_id, "saiu_para_entrega")
        logs = database.list_n8n_notifications()
        events = {log["evento"] for log in logs}
        self.assertIn("pedido_confirmado", events)
        self.assertIn("separacao", events)
        self.assertIn("pronta_entrega", events)
        self.assertIn("saiu_para_entrega", events)
        self.assertTrue(all(log["status_http"] == 202 for log in logs))

    def test_customer_list_and_notification_attempt_are_available(self):
        customer_id = database.register_customer(
            "Joana",
            "joana@example.com",
            "11999990000",
            "Rua Central, 10",
            "01001000",
            "Mercado",
            "senha forte",
        )
        product_id = database.add_sabao(
            "Teste", "Erva", "Descrição", 10.0, 2, [],
        )
        order_id = database.create_order(
            "Joana",
            "11999990000",
            "",
            [(product_id, 1)],
            cliente_id=customer_id,
            forma_pagamento="PIX",
        )
        customers = database.list_customers()
        self.assertEqual(customers[0]["id"], customer_id)
        notifications = database.list_notifications()
        self.assertTrue(notifications)
        self.assertEqual(notifications[0]["pedido_id"], order_id)

    def test_product_category_is_saved_published_and_updated(self):
        product_id = database.add_sabao(
            "Kit Lavanda",
            "Lavanda",
            "Kit para cuidado",
            55.0,
            3,
            [],
            categoria="Kit",
        )
        database.publish_catalog()

        public_product = catalog_db.list_public_saboes()[0]
        self.assertEqual(public_product["categoria"], "Kit")

        database.update_sabao(
            product_id,
            "Lavanda em vaso",
            "Lavanda",
            "Muda aromática",
            20.0,
            categoria="Muda de planta",
        )
        database.publish_catalog()

        public_product = catalog_db.list_public_saboes()[0]
        self.assertEqual(public_product["categoria"], "Muda de planta")

    def test_product_weight_is_saved_published_and_updated(self):
        product_id = database.add_sabao(
            "Sabonete leve",
            "Aveia",
            "Descrição",
            18.0,
            2,
            [],
            peso_gramas=85,
        )
        database.publish_catalog()

        public_product = catalog_db.list_public_saboes()[0]
        self.assertEqual(public_product["peso_gramas"], 85)

        database.update_sabao(
            product_id,
            "Sabonete pesado",
            "Aveia",
            "Descrição atualizada",
            20.0,
            peso_gramas=120,
        )
        database.publish_catalog()
        self.assertEqual(
            catalog_db.list_public_saboes()[0]["peso_gramas"], 120
        )

    def test_product_description_preserves_internal_line_breaks(self):
        description = "Primeira linha\nSegunda linha\r\nTerceira linha"
        formatted = format_description(description)
        self.assertIn("Primeira linha  \nSegunda linha", formatted)
        self.assertIn("Segunda linha  \nTerceira linha", formatted)

    def test_confirmed_order_reserves_stock_and_cancellation_returns_it(self):
        product_id = self.add_product(stock=5)

        order_id = database.create_order(
            "Cliente",
            "contato",
            "Separar com cuidado",
            [(product_id, 2)],
            endereco="Rua das Flores, 123",
            ponto_referencia="Ao lado da praça",
            cep="12345-678",
            forma_pagamento="PIX",
        )
        self.assertEqual(
            database.list_saboes(include_stock=True)[0]["estoque"], 3
        )
        order = database.list_orders()[0]
        self.assertEqual(order["id"], order_id)
        self.assertEqual(order["endereco"], "Rua das Flores, 123")
        self.assertEqual(order["ponto_referencia"], "Ao lado da praça")
        self.assertEqual(order["cep"], "12345-678")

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
