import getpass
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys

from admin_auth import AUTH_FILE, PBKDF2_ITERATIONS


def main():
    AUTH_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if AUTH_FILE.exists():
        confirmation = input(
            "Já existe uma senha administrativa. Substituí-la? [s/N] "
        ).strip().lower()
        if confirmation != "s":
            print("A senha existente foi mantida.")
            return

    password = getpass.getpass(
        "Crie uma senha administrativa (mínimo 12 caracteres; "
        "espaços e caracteres especiais são permitidos): "
    )
    if len(password) < 12:
        print("A senha precisa ter pelo menos 12 caracteres.", file=sys.stderr)
        raise SystemExit(1)
    confirmation = getpass.getpass("Repita a senha: ")
    if password != confirmation:
        print("As senhas não conferem.", file=sys.stderr)
        raise SystemExit(1)

    salt = secrets.token_bytes(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    serialized = json.dumps(
        {"salt": salt.hex(), "password_hash": password_hash.hex()},
        ensure_ascii=True,
    )

    temporary_path = AUTH_FILE.with_name(f".{AUTH_FILE.name}.{secrets.token_hex(8)}")
    descriptor = os.open(
        temporary_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as credentials_file:
            credentials_file.write(serialized)
        os.replace(temporary_path, AUTH_FILE)
        if os.name == "posix":
            AUTH_FILE.chmod(0o600)
            AUTH_FILE.parent.chmod(0o700)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise

    print("Senha administrativa configurada. O app não armazena a senha em texto.")


if __name__ == "__main__":
    main()
