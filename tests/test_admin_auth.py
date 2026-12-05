import hashlib
import json
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import admin_auth


class AdminAuthTests(unittest.TestCase):
    def test_password_is_verified_against_salted_hash(self):
        password = "uma-senha-de-teste"
        salt = secrets.token_bytes(16)
        password_hash = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, admin_auth.PBKDF2_ITERATIONS
        )
        with tempfile.TemporaryDirectory() as temporary_directory:
            auth_file = Path(temporary_directory) / "credentials.json"
            auth_file.write_text(
                json.dumps(
                    {"salt": salt.hex(), "password_hash": password_hash.hex()}
                ),
                encoding="utf-8",
            )
            with patch.object(admin_auth, "AUTH_FILE", auth_file), patch.dict(
                os.environ,
                {"SABOARIA_ADMIN_SALT": "", "SABOARIA_ADMIN_HASH": ""},
            ):
                self.assertTrue(admin_auth._matches_password(password))
                self.assertFalse(admin_auth._matches_password("senha incorreta"))


if __name__ == "__main__":
    unittest.main()
