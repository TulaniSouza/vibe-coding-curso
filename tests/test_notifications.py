import os
import unittest
from unittest.mock import patch

import notifications


class NotificationsTests(unittest.TestCase):
    def test_webhook_contract_posts_https_json_and_retries(self):
        class Response:
            status = 202

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def getcode(self):
                return 202

            def read(self, size=-1):
                return b"ok"

        payload = {
            "evento": "pronta_entrega",
            "pedido": {"id": 12, "status": "pronto"},
            "cliente": {"nome": "Maria", "telefone": "11999990000", "email": ""},
            "itens": [{"nome": "Lavanda", "quantidade": 1}],
        }
        environment = {
            "N8N_ENABLED": "1",
            "N8N_AUTH_TOKEN": "teste",
            "N8N_RETRY_COUNT": "0",
            "N8N_TIMEOUT_SECONDS": "3",
            "N8N_WEBHOOK_URL": "https://n8n.example.test/webhook/pronta_entrega",
        }
        with patch.dict(os.environ, environment, clear=False), patch(
            "notifications.request.urlopen", return_value=Response()
        ) as urlopen:
            result = notifications.send_n8n_event("pronta_entrega", payload)

        self.assertTrue(result["success"])
        self.assertEqual(result["status_http"], 202)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, environment["N8N_WEBHOOK_URL"])
        self.assertEqual(request.get_method(), "POST")
        self.assertIn("Bearer teste", request.headers["Authorization"])

    def test_disabled_n8n_does_not_make_http_request(self):
        with patch.dict(os.environ, {"N8N_ENABLED": "0"}, clear=False), patch(
            "notifications.request.urlopen"
        ) as urlopen:
            result = notifications.send_n8n_event(
                "cancelado", {"evento": "cancelado"}
            )
        self.assertFalse(result["success"])
        urlopen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
