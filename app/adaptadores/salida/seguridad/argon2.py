"""Hash de contraseñas con Argon2id (argon2-cffi).

Argon2id ganó la Password Hashing Competition (2015) y es el algoritmo que recomienda
OWASP. Es lento y usa mucha memoria a propósito: probar millones de contraseñas
contra un hash robado cuesta demasiado. Los parámetros por defecto de argon2-cffi
siguen la recomendación del RFC 9106 (3 pasadas, 64 MiB, 4 hilos).
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError


class HashArgon2:
    def __init__(self, hasher: PasswordHasher | None = None):
        self.hasher = hasher or PasswordHasher()

    def calcular(self, contrasena: str) -> str:
        return self.hasher.hash(contrasena)

    def verificar(self, hash_guardado: str, contrasena: str) -> bool:
        try:
            return self.hasher.verify(hash_guardado, contrasena)
        except (VerificationError, InvalidHashError):
            return False

    def necesita_actualizarse(self, hash_guardado: str) -> bool:
        return self.hasher.check_needs_rehash(hash_guardado)
