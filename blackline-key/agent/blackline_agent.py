import configparser
import ctypes
import hashlib
import hmac
import logging
import os
import secrets
import subprocess
import sys
import time

import serial
import serial.tools.list_ports


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.ini")
LOG_PATH = os.path.join(BASE_DIR, "blackline_agent.log")

RULE_NAME = "Blackline-Key-RDP"
TS_KEY = "HKLM\\SYSTEM\\CurrentControlSet\\Control\\Terminal Server"
EXPECTED_ID = "BLACKLINE-KEY v1"

POLL_INTERVAL = 2
SERIAL_TIMEOUT = 2

MB_YESNO = 0x4
MB_ICONQUESTION = 0x20
IDYES = 6
IDNO = 7

ADMIN_HINT = "нужны права администратора — запусти агент от имени администратора"
DENIED_MARKERS = (
    "access is denied",
    "отказано в доступе",
    "requires elevation",
    "недостаточно прав",
)


def load_config():
    if not os.path.isfile(CONFIG_PATH):
        print(
            "config.ini не найден. Скопируй agent/config.example.ini в agent/config.ini, "
            "заполни его и запусти агент снова."
        )
        return None
    cfg = configparser.ConfigParser()
    cfg.read(CONFIG_PATH, encoding="utf-8")
    return cfg


def setup_logging():
    log = logging.getLogger("blackline")
    log.setLevel(logging.INFO)
    log.propagate = False
    for handler in list(log.handlers):
        log.removeHandler(handler)
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    log.addHandler(console)

    file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    file_handler.setFormatter(formatter)
    log.addHandler(file_handler)
    return log


def candidate_ports(cfg, log):
    configured = cfg.get("key", "serial_port", fallback="").strip()
    ports = list(serial.tools.list_ports.comports())
    if configured:
        return [configured]
    try:
        vid = int(cfg.get("key", "usb_vid").strip(), 16)
        pid = int(cfg.get("key", "usb_pid").strip(), 16)
    except (ValueError, configparser.Error):
        log.warning("Неверный usb_vid/usb_pid в config.ini — перебираем все порты")
        return [p.device for p in ports]
    matched = [p.device for p in ports if p.vid == vid and p.pid == pid]
    if matched:
        return matched
    log.debug("Ключ по VID:PID не найден — перебираем все порты")
    return [p.device for p in ports]


def write_command(ser, command):
    ser.write((command + "\n").encode("ascii"))
    ser.flush()


def read_line(ser):
    return ser.readline().decode("utf-8", errors="replace").strip()


def ping_key(ser):
    try:
        write_command(ser, "PING")
        return read_line(ser) == "PONG"
    except (serial.SerialException, OSError):
        return False


def validate_key(ser, secret):
    write_command(ser, "ID")
    if read_line(ser) != EXPECTED_ID:
        return False

    write_command(ser, "PING")
    if read_line(ser) != "PONG":
        return False

    nonce = secrets.token_bytes(16)
    write_command(ser, "C " + nonce.hex())
    reply = read_line(ser)
    if not reply.startswith("R "):
        return False

    received = reply[2:].strip().lower()
    expected = hmac.new(secret, nonce, hashlib.sha256).hexdigest().lower()
    if len(received) != len(expected) or any(c not in "0123456789abcdef" for c in received):
        return False
    return hmac.compare_digest(received, expected)


def open_key(cfg, secret, log):
    for device in candidate_ports(cfg, log):
        ser = None
        valid = False
        try:
            ser = serial.Serial(device, 115200, timeout=SERIAL_TIMEOUT)
            ser.reset_input_buffer()
            valid = validate_key(ser, secret)
        except (serial.SerialException, OSError, ValueError) as exc:
            log.debug("Порт %s: %s", device, exc)
        if valid:
            log.info("Ключ найден и авторизован на порту %s", device)
            return ser
        if ser is not None:
            try:
                ser.close()
            except (serial.SerialException, OSError):
                pass
    return None


def ask_confirmation(duration_minutes, log):
    if os.name != "nt":
        log.warning("Подтверждение на экране доступно только в Windows")
        return False
    text = "Разрешить удалённый доступ (RDP) на {} мин.?".format(duration_minutes)
    try:
        result = ctypes.windll.user32.MessageBoxW(
            0, text, "Blackline Key", MB_YESNO | MB_ICONQUESTION
        )
    except Exception as exc:
        log.warning("Не удалось показать диалог подтверждения: %s", exc)
        return False
    return result == IDYES


def wait_for_key_removal(ser, log):
    log.info("Ждём удаления ключа перед следующим запросом подтверждения")
    while ping_key(ser):
        time.sleep(POLL_INTERVAL)
    log.info("Ключ удалён")


def run_command(command, log, admin_warning=True):
    log.info("Команда: %s", " ".join(command))
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=30,
        )
    except Exception as exc:
        log.warning("Команда не выполнена: %s", exc)
        if admin_warning:
            log.warning(ADMIN_HINT)
        return False

    output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if output:
        log.info("Результат (код возврата %d): %s", proc.returncode, output)
    else:
        log.info("Результат (код возврата %d)", proc.returncode)

    lowered = output.lower()
    if proc.returncode != 0 or any(marker in lowered for marker in DENIED_MARKERS):
        log.warning("Команда завершилась с ошибкой — доступ может быть не выдан")
        if admin_warning:
            log.warning(ADMIN_HINT)
        return False
    return True


def verify_tailscale(cfg, log):
    exe = cfg.get("tailscale", "tailscale_exe", fallback="").strip() or "tailscale"
    log.info("Проверка Tailscale: %s status", exe)
    if not run_command([exe, "status"], log, admin_warning=False):
        log.warning("Tailscale недоступен — проверь, что он запущен и подключён")


def enable_rdp(cfg, log):
    if not cfg.getboolean("rdp", "enable_rdp"):
        log.info("RDP не включается по конфигурации (enable_rdp=false)")
        return True

    ok_reg = run_command(
        [
            "reg", "add", TS_KEY,
            "/v", "fDenyTSConnections", "/t", "REG_DWORD", "/d", "0", "/f",
        ],
        log,
    )
    port = cfg.getint("rdp", "port")
    cidr = cfg.get("tailscale", "tailnet_cidr", fallback="").strip()
    ok_fw = run_command(
        [
            "netsh", "advfirewall", "firewall", "add", "rule",
            "name=" + RULE_NAME,
            "dir=in", "action=allow", "protocol=TCP",
            "localport={}".format(port),
            "remoteip={}".format(cidr),
        ],
        log,
    )
    verify_tailscale(cfg, log)
    return ok_reg and ok_fw


def disable_rdp(cfg, log):
    if not cfg.getboolean("rdp", "enable_rdp"):
        return
    run_command(
        ["netsh", "advfirewall", "firewall", "delete", "rule", "name=" + RULE_NAME],
        log,
    )
    run_command(
        [
            "reg", "add", TS_KEY,
            "/v", "fDenyTSConnections", "/t", "REG_DWORD", "/d", "1", "/f",
        ],
        log,
    )


def lock_workstation(log):
    if os.name != "nt":
        return
    try:
        ctypes.windll.user32.LockWorkStation()
        log.info("Рабочий стол заблокирован")
    except Exception as exc:
        log.warning("Не удалось заблокировать рабочий стол: %s", exc)


def revoke_access(cfg, log, lock_on_revoke):
    log.info("Отзыв доступа: удаляем правило брандмауэра и закрываем RDP")
    disable_rdp(cfg, log)
    if lock_on_revoke:
        lock_workstation(log)
    log.info("Состояние: ARMED-OFF (доступ закрыт)")


def main():
    cfg = load_config()
    if cfg is None:
        return 1

    log = setup_logging()
    try:
        secret = bytes.fromhex(cfg.get("key", "secret_hex", fallback="").strip())
    except ValueError:
        log.error("secret_hex в config.ini не является корректным hex — выходим")
        return 1

    duration = cfg.getint("session", "duration_minutes")
    confirm = cfg.getboolean("session", "confirm_on_screen")
    lock_on_revoke = cfg.getboolean("session", "lock_on_revoke")

    log.info("Blackline Key запущен. Состояние: ARMED-OFF (доступ закрыт)")

    state = "ARMED-OFF"
    key = None
    key_present = False
    deadline = 0.0

    try:
        while True:
            if state == "ARMED-OFF":
                key = open_key(cfg, secret, log)
                if key is not None:
                    if not key_present:
                        log.info("Ключ подключён")
                        key_present = True
                    if confirm and not ask_confirmation(duration, log):
                        log.info("Подтверждение не получено — доступ не открывается")
                        wait_for_key_removal(key, log)
                        key.close()
                        key = None
                        key_present = False
                    else:
                        granted = enable_rdp(cfg, log)
                        if not granted:
                            log.warning("Доступ фактически не выдан: не удалось включить RDP")
                        else:
                            log.info("Доступ выдан на %d мин.", duration)
                        state = "GRANTED"
                        deadline = time.monotonic() + duration * 60
                        log.info(
                            "Состояние: GRANTED, доступ до %s",
                            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(deadline)),
                        )
                elif key_present:
                    log.info("Ключ отключён")
                    key_present = False

            else:
                if not ping_key(key):
                    log.warning("Ключ не отвечает или отключён — отзываем доступ")
                    key_present = False
                    revoke_access(cfg, log, lock_on_revoke)
                    state = "ARMED-OFF"
                    key = None
                    deadline = 0.0
                elif time.monotonic() >= deadline:
                    log.info("Время сессии истекло — отзываем доступ")
                    revoke_access(cfg, log, lock_on_revoke)
                    state = "ARMED-OFF"
                    key = None
                    deadline = 0.0
                elif not key_present:
                    log.info("Ключ подключён")
                    key_present = True

            time.sleep(POLL_INTERVAL)

    except KeyboardInterrupt:
        log.info("Получен Ctrl+C — завершаем работу")
    finally:
        if state == "GRANTED":
            log.info("Финальный отзыв доступа перед выходом")
            revoke_access(cfg, log, lock_on_revoke)
        if key is not None:
            try:
                key.close()
            except (serial.SerialException, OSError):
                pass
        log.info("Агент остановлен")

    return 0


if __name__ == "__main__":
    sys.exit(main())
