/*
 * Скопируй этот файл в secret.h (он игнорируется git) и вставь свой секрет.
 *
 * Секрет — общий для флешки и агента на ПК. Сгенерируй, например:
 *   python -c "import secrets; print(secrets.token_hex(32))"
 * и запиши те же байты сюда и в agent/config.ini.
 *
 * Ниже секрет задан как массив байт. 32 байта (256 бит) достаточно.
 * Пример ниже — ПЛЕЙСХОЛДЕР, обязательно замени.
 */
#pragma once

static const uint8_t BLACKLINE_SECRET[] = {
  0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77,
  0x88, 0x99, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF,
  0x00, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77,
  0x88, 0x99, 0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF
};
static const unsigned int BLACKLINE_SECRET_LEN = sizeof(BLACKLINE_SECRET);
