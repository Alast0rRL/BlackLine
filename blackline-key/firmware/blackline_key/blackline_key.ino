/*
 * Blackline Key — прошивка для Arduino Leonardo (ATmega32u4)
 *
 * Флешка работает как АППАРАТНЫЙ КЛЮЧ-ТОКЕН, а не как BadUSB-инъектор нажатий.
 * Она подключается как USB CDC Serial и отвечает агенту на ПК на криптографический
 * запрос (challenge-response, HMAC-SHA256 с секретом, зашитым в secret.h).
 * Так агент убеждается, что вставлена ИМЕННО эта флешка.
 *
 * Зависимость: библиотека "Crypto" (Rhys Weatherley / arduinolibs),
 *   Arduino IDE -> Manage Libraries -> найти "Crypto" -> Install.
 *
 * Протокол (Serial, 115200, команды заканчиваются '\n'):
 *   "ID"            -> "BLACKLINE-KEY v1"
 *   "PING"          -> "PONG"                         (heartbeat, подтверждает присутствие)
 *   "C <hex-nonce>" -> "R <hex-hmac>"                 hmac = HMAC-SHA256(secret, nonce)
 *   иначе           -> "ERR"
 *
 * secret.h в репозиторий НЕ коммитится (см. .gitignore). Скопируй secret.example.h.
 */

#include <Crypto.h>
#include <SHA256.h>
#include "secret.h"   // BLACKLINE_SECRET[], BLACKLINE_SECRET_LEN

// --- Необязательная HID-помощь: запуск уже установленного агента ---
// По умолчанию ВЫКЛЮЧЕНО. Это не скрытная инъекция: при включении флешка делает
// ровно одно видимое действие (Win+R -> запуск агента), дальше всё решает
// подтверждение на экране. Включай осознанно.
#define ENABLE_HID_LAUNCH 0
#define HID_LAUNCH_COMMAND "blackline-agent"   // что ввести в "Выполнить"

#if ENABLE_HID_LAUNCH
#include <Keyboard.h>
#endif

static const char* FW_ID = "BLACKLINE-KEY v1";
static const uint8_t MAX_NONCE = 64;

SHA256 sha256;

// hex-символ -> 0..15, или 255 при ошибке
static uint8_t hexVal(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return 255;
}

// Разбор hex-строки в байты. Возвращает длину в байтах или -1 при ошибке.
static int hexToBytes(const char* hex, uint8_t* out, uint8_t maxLen) {
  int n = strlen(hex);
  if (n == 0 || (n & 1)) return -1;      // должно быть чётное число символов
  int bytes = n / 2;
  if (bytes > maxLen) return -1;
  for (int i = 0; i < bytes; i++) {
    uint8_t hi = hexVal(hex[2 * i]);
    uint8_t lo = hexVal(hex[2 * i + 1]);
    if (hi == 255 || lo == 255) return -1;
    out[i] = (hi << 4) | lo;
  }
  return bytes;
}

static void printHex(const uint8_t* buf, uint8_t len) {
  for (uint8_t i = 0; i < len; i++) {
    if (buf[i] < 0x10) Serial.print('0');
    Serial.print(buf[i], HEX);
  }
}

// Ответ на challenge: HMAC-SHA256(secret, nonce)
static void respondChallenge(const char* nonceHex) {
  uint8_t nonce[MAX_NONCE];
  int nlen = hexToBytes(nonceHex, nonce, MAX_NONCE);
  if (nlen <= 0) { Serial.println("ERR"); return; }

  uint8_t mac[32];
  sha256.resetHMAC(BLACKLINE_SECRET, BLACKLINE_SECRET_LEN);
  sha256.update(nonce, nlen);
  sha256.finalizeHMAC(BLACKLINE_SECRET, BLACKLINE_SECRET_LEN, mac, sizeof(mac));

  Serial.print("R ");
  printHex(mac, sizeof(mac));
  Serial.println();
}

static void handleLine(char* line) {
  // обрезать пробелы/CR в конце
  int len = strlen(line);
  while (len > 0 && (line[len - 1] == '\r' || line[len - 1] == ' ' || line[len - 1] == '\n')) {
    line[--len] = '\0';
  }
  if (len == 0) return;

  if (strcmp(line, "ID") == 0) {
    Serial.println(FW_ID);
  } else if (strcmp(line, "PING") == 0) {
    Serial.println("PONG");
  } else if (strncmp(line, "C ", 2) == 0) {
    respondChallenge(line + 2);
  } else {
    Serial.println("ERR");
  }
}

void setup() {
  Serial.begin(115200);

#if ENABLE_HID_LAUNCH
  Keyboard.begin();
  delay(1500);                 // дать ОС распознать устройство
  Keyboard.press(KEY_LEFT_GUI);
  Keyboard.press('r');
  Keyboard.releaseAll();
  delay(400);
  Keyboard.print(HID_LAUNCH_COMMAND);
  delay(200);
  Keyboard.press(KEY_RETURN);
  Keyboard.releaseAll();
#endif
}

void loop() {
  static char buf[160];
  static uint8_t pos = 0;

  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\n') {
      buf[pos] = '\0';
      handleLine(buf);
      pos = 0;
    } else if (pos < sizeof(buf) - 1) {
      buf[pos++] = c;
    } else {
      pos = 0;             // переполнение — сброс строки
    }
  }
}
