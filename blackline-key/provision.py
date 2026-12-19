#!/usr/bin/env python3
"""
Blackline Key — генерация секрета и локальных конфигов.

Создаёт ОДИН общий секрет и записывает его в два места:
  - firmware/blackline_key/secret.h   (для прошивки Leonardo)
  - agent/config.ini                  (для агента на ПК)

Оба файла игнорируются git (секреты не коммитятся). Запусти один раз:
    python provision.py
Перезаписать существующие:
    python provision.py --force
"""
import argparse
import os
import secrets

BASE = os.path.dirname(os.path.abspath(__file__))
SECRET_H = os.path.join(BASE, "firmware", "blackline_key", "secret.h")
CONFIG_INI = os.path.join(BASE, "agent", "config.ini")
CONFIG_EXAMPLE = os.path.join(BASE, "agent", "config.example.ini")


def secret_h_text(raw: bytes) -> str:
    lines = []
    for i in range(0, len(raw), 8):
        chunk = ", ".join("0x{:02X}".format(b) for b in raw[i:i + 8])
        lines.append("  " + chunk + ",")
    body = "\n".join(lines).rstrip(",")
    return (
        "/* Сгенерировано provision.py. НЕ коммить этот файл. */\n"
        "#pragma once\n\n"
        "static const uint8_t BLACKLINE_SECRET[] = {\n"
        + body + "\n};\n"
        "static const unsigned int BLACKLINE_SECRET_LEN = sizeof(BLACKLINE_SECRET);\n"
    )


def write_config(secret_hex: str) -> None:
    if os.path.isfile(CONFIG_EXAMPLE):
        with open(CONFIG_EXAMPLE, encoding="utf-8") as f:
            text = f.read()
    else:
        text = "[key]\nsecret_hex = \n"
    out = []
    replaced = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("secret_hex") and "=" in line and not replaced:
            out.append("secret_hex = " + secret_hex)
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append("secret_hex = " + secret_hex)
    with open(CONFIG_INI, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="перезаписать существующие файлы")
    args = ap.parse_args()

    for path in (SECRET_H, CONFIG_INI):
        if os.path.isfile(path) and not args.force:
            print("Уже существует: {}\nЗапусти с --force, чтобы перезаписать.".format(path))
            return 1

    raw = secrets.token_bytes(32)
    secret_hex = raw.hex()

    os.makedirs(os.path.dirname(SECRET_H), exist_ok=True)
    os.makedirs(os.path.dirname(CONFIG_INI), exist_ok=True)

    with open(SECRET_H, "w", encoding="utf-8") as f:
        f.write(secret_h_text(raw))
    write_config(secret_hex)

    print("Готово. Секрет (32 байта) записан в:")
    print("  " + SECRET_H)
    print("  " + CONFIG_INI)
    print("\nДальше:")
    print("  1) Залей прошивку firmware/blackline_key на Leonardo (Arduino IDE + библиотека Crypto).")
    print("  2) Проверь agent/config.ini (длительность сессии, tailnet_cidr).")
    print("  3) pip install -r agent/requirements.txt, затем запусти агент от администратора:")
    print("       python agent/blackline_agent.py")
    print("\nОба файла с секретом не попадут в git (.gitignore).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
