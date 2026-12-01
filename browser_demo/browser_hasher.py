from django.contrib.auth.hashers import Argon2PasswordHasher


class BrowserArgon2PasswordHasher(Argon2PasswordHasher):
    """Use Argon2 with one lane because this WebAssembly runtime has no threads."""

    parallelism = 1
