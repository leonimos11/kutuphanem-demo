import re
import unicodedata

TURKISH_ALPHABET = "abcçdefgğhıijklmnoöprsştuüvyz"
TURKISH_LOWER = str.maketrans({"I": "ı", "İ": "i"})


def turkish_lower(value):
    return unicodedata.normalize("NFC", value).translate(TURKISH_LOWER).lower()


def search_text(value):
    value = turkish_lower(value).replace("ı", "i")
    value = unicodedata.normalize("NFKD", value)
    return " ".join("".join(char for char in value if not unicodedata.combining(char)).split())


def order_key(value):
    keys = {char: f"{index + 100:03d}" for index, char in enumerate(TURKISH_ALPHABET)}
    return "".join(keys.get(char, f"~{ord(char):06x}") for char in turkish_lower(value))


def split_names(value):
    return list(dict.fromkeys(part.strip() for part in re.split(r"[,\n]", value) if part.strip()))
