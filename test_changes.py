"""
Sessiyada kiritilgan uchta o'zgarish uchun izolyatsiyalangan testlar:

  1. Private chat prodleniya (find_business, bulk_block_dates) —
     endi `adjust_block_date` chaqirmaydi, foydalanuvchi tanlagan
     sana aynan qo'llanadi.

  2. `db.get_chat` — LEFT JOIN orqali `diller_name` ustunini qaytaradi.

  3. Group chat prodleniya — `Diller:` maydoni endi guruhga bog'langan
     dillerdan olinadi (`chat_row["diller_name"]`), sender emas.

  4. Retry worker — `Diller:` maydoni queued `row["diller_id"]` orqali
     olinadi, agar topilmasa sender'ga fallback qilinadi.

Ishlatish: py test_changes.py
"""

import ast
import re
import sys
import types
import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

ROOT = Path(__file__).parent

PASS = "\033[92mOK\033[0m"
FAIL = "\033[91mFAIL\033[0m"
_results = []


def check(name: str, ok: bool, detail: str = ""):
    tag = PASS if ok else FAIL
    print(f"  [{tag}] {name}" + (f" — {detail}" if detail else ""))
    _results.append(ok)


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


# ============================================================
# Test 1 — Private chat: adjust_block_date olib tashlanganligi
# ============================================================


def test_private_chat_no_adjust():
    print("\n[1] Private chat: adjust_block_date chaqirilmaydi")
    fb = _read("handlers/users/find_business.py")
    bb = _read("handlers/users/bulk_block_dates.py")

    check(
        "find_business.py da adjust_block_date importi yo'q",
        "from utils.date_utils import adjust_block_date" not in fb,
    )
    check(
        "find_business.py da adjust_block_date chaqiruvi yo'q",
        "adjust_block_date(" not in fb,
    )
    check(
        "find_business.py picked kunni to'g'ridan blocked_date qiladi",
        re.search(r"picked_date\s*=\s*picked\.date\(\)", fb) is not None
        and re.search(r'blocked_date\s*=\s*picked_date\.strftime\("%Y-%m-%d"\)', fb) is not None,
    )
    check(
        "bulk_block_dates.py da adjust_block_date importi yo'q",
        "from utils.date_utils import adjust_block_date" not in bb,
    )
    check(
        "bulk_block_dates.py da adjust_block_date chaqiruvi yo'q",
        "adjust_block_date(" not in bb,
    )
    check(
        "bulk_block_dates.py da endi holidays o'qilmaydi",
        "await db.get_holidays()" not in bb,
    )
    # Guruh oqimi ta'sirlanmagani nazorati:
    ps = _read("utils/prodleniya_service.py")
    check(
        "Group oqim (prodleniya_service.py) adjust_block_date ni saqlaydi",
        "adjust_block_date(" in ps,
    )


# ============================================================
# Test 2 — db.get_chat LEFT JOIN + diller_name
# ============================================================


def test_get_chat_sql():
    print("\n[2] db.get_chat SQL — dillers bilan LEFT JOIN qiladi")
    pg = _read("utils/db_api/postgresql.py")
    # get_chat funksiyasining tanasini ajratib olamiz.
    m = re.search(
        r"async def get_chat\(self.*?\n(.*?)(?=\n    async def|\nclass )",
        pg, re.DOTALL,
    )
    check("get_chat funksiyasi topildi", m is not None)
    if not m:
        return
    body = m.group(1)
    check("SQL LEFT JOIN dillers qiladi", "LEFT JOIN dillers" in body)
    check("d.name AS diller_name ustuni qaytariladi", "d.name AS diller_name" in body)
    check("WHERE c.chat_id = $1 bo'yicha filtrlanadi", "WHERE c.chat_id = $1" in body)


# ============================================================
# Test 3 — Group chat: Diller: maydoni chat_diller_name'dan
# ============================================================


def _install_stubs():
    """Og'ir bog'liqliklarni mock qilamiz."""
    if "aiogram" in sys.modules:
        return  # allaqachon o'rnatilgan

    for name in ("aiogram", "aiogram.utils", "aiogram.utils.exceptions",
                 "aiogram.dispatcher", "aiogram.dispatcher.filters",
                 "aiogram.dispatcher.filters.state", "aiogram.types",
                 "aiogram.utils.callback_data", "aiogram.utils.markdown"):
        m = types.ModuleType(name)
        sys.modules[name] = m

    ag = sys.modules["aiogram"]
    ag.Dispatcher = MagicMock
    ag.Bot = MagicMock
    ag.types = sys.modules["aiogram.types"]

    tp = sys.modules["aiogram.types"]
    tp.Message = MagicMock
    tp.CallbackQuery = MagicMock
    tp.ChatType = types.SimpleNamespace(
        GROUP="group", SUPERGROUP="supergroup", PRIVATE="private"
    )
    tp.ContentType = types.SimpleNamespace(TEXT="text", ANY="any", DOCUMENT="document")
    tp.InlineKeyboardButton = MagicMock
    tp.InlineKeyboardMarkup = MagicMock
    tp.ReplyKeyboardRemove = MagicMock

    exc = sys.modules["aiogram.utils.exceptions"]
    class _E(Exception): pass
    exc.RetryAfter = _E
    exc.BotBlocked = _E
    exc.ChatNotFound = _E
    # Har qanday tanish bo'lmagan exception nomi so'ralganda ham
    # placeholder klass qaytarish (handlers/errors/error_handler.py ...
    # ko'plab nomlarni tortadi).
    def _exc_getattr(name):
        cls = type(name, (Exception,), {})
        setattr(exc, name, cls)
        return cls
    exc.__getattr__ = _exc_getattr

    disp = sys.modules["aiogram.dispatcher"]
    disp.FSMContext = MagicMock

    st = sys.modules["aiogram.dispatcher.filters.state"]
    class _S: pass
    class _SG:
        def __init_subclass__(cls, **kw): pass
    st.State = _S
    st.StatesGroup = _SG

    cbd = sys.modules["aiogram.utils.callback_data"]
    class _CBD:
        def __init__(self, *a, **kw): self._a = a
        def new(self, **kw): return "cb:" + str(kw)
        def filter(self, **kw): return lambda x: True
    cbd.CallbackData = _CBD

    # aiogram_calendar
    cal = types.ModuleType("aiogram_calendar")
    class _Cal:
        async def start_calendar(self): return None
        async def process_selection(self, *a, **k): return (False, None)
    cal.SimpleCalendar = _Cal
    cal.simple_cal_callback = _CBD()
    sys.modules["aiogram_calendar"] = cal

    # data.config
    data_mod = types.ModuleType("data")
    cfg = types.ModuleType("data.config")
    cfg.EPOS_API_URL = "http://stub"
    cfg.EPOS_PHONE = ""
    cfg.EPOS_PASSWORD = ""
    cfg.EPOS_MGMT_API_URL = "https://stub"
    cfg.EPOS_MGMT_PHONE = ""
    cfg.EPOS_MGMT_PASSWORD = ""
    cfg.EPOS_MGMT_OTP = ""
    cfg.EPOS_MGMT_VERIFICATION_TOKEN = ""
    cfg.PDF_GROUP_CHAT_ID = 0
    cfg.ADMINS = []
    cfg.BOT_TOKEN = "stub"
    cfg.IP = "stub"
    data_mod.config = cfg
    sys.modules["data"] = data_mod
    sys.modules["data.config"] = cfg

    # loader
    loader = types.ModuleType("loader")
    loader.bot = MagicMock()
    loader.bot.send_message = AsyncMock()
    loader.dp = MagicMock()
    # dp.message_handler / callback_query_handler / errors_handler dekorator sifatida
    def _deco(*a, **kw):
        def _wrap(fn): return fn
        return _wrap
    loader.dp.message_handler = _deco
    loader.dp.callback_query_handler = _deco
    loader.dp.errors_handler = _deco
    loader.db = MagicMock()
    sys.modules["loader"] = loader

    # aiohttp
    aio = types.ModuleType("aiohttp")
    aio.ClientSession = MagicMock
    aio.TCPConnector = MagicMock
    aio.ContentTypeError = Exception
    aio.CookieJar = MagicMock
    sys.modules["aiohttp"] = aio

    # yarl
    yarl = types.ModuleType("yarl")
    yarl.URL = MagicMock
    sys.modules["yarl"] = yarl

    # pdfplumber
    pdf = types.ModuleType("pdfplumber")
    pdf.open = MagicMock()
    sys.modules["pdfplumber"] = pdf

    # asyncpg
    apg = types.ModuleType("asyncpg")
    apg.Connection = object
    apg_pool = types.ModuleType("asyncpg.pool")
    apg_pool.Pool = object
    apg.pool = apg_pool
    sys.modules["asyncpg"] = apg
    sys.modules["asyncpg.pool"] = apg_pool

    # environs
    env = types.ModuleType("environs")
    class _Env:
        def read_env(self): pass
        def str(self, k, d=""): return d
        def int(self, k, d=0): return d
        def list(self, k, d=None): return d or []
    env.Env = _Env
    sys.modules["environs"] = env


def test_group_diller_name_wiring():
    print("\n[3] Group chat: diller_name display logikasi va wiring")
    src = _read("handlers/groups/business.py")

    check(
        "handle_group_prodleniya chat_row['diller_name'] ni o'qiydi",
        'chat_diller_name = chat_row.get("diller_name")' in src,
    )
    check(
        "_process_prodleniya_locked chat_diller_name argumenti bilan chaqiriladi",
        "_process_prodleniya_locked(\n            message, entries, chat_diller_id, chat_diller_name\n        )" in src,
    )
    check(
        "_process_prodleniya_locked signature'da chat_diller_name: Optional[str]",
        "chat_diller_name: Optional[str]" in src,
    )
    # Display logic: chat_diller_name OR sender OR '—'
    m = re.search(
        r"diller_name_display\s*=\s*chat_diller_name\s+or\s+await\s+get_user_diller_name\(user\.id\)\s+or\s+.—.",
        src,
    )
    check(
        "diller_name_display = chat_diller_name OR sender OR '—' fallback",
        m is not None,
    )
    # Notifikatsiya matni display'ni ishlatadi
    check(
        "notify_log_groups summary'da diller_name_display ishlatiladi",
        "<b>Diller:</b> {html.escape(str(diller_name_display))}" in src,
    )
    # Eski o'zgaruvchi diller_name_sender endi Diller: da ishlatilmaydi
    check(
        "Eski 'Diller: {diller_name_sender}' pattern qolmagan",
        "<b>Diller:</b> {html.escape(str(diller_name_sender))}" not in src,
    )


# ============================================================
# Test 4 — Fallback logikasini pure Python bilan simulyatsiya
# ============================================================


async def _resolve_display(chat_diller_name, sender_diller_name):
    """Handler ichidagi bir qatorli logikani simulyatsiya qiladi."""
    async def _get_user():
        return sender_diller_name
    return chat_diller_name or await _get_user() or "—"


def test_fallback_logic():
    print("\n[4] Fallback logikasi: chat_diller_name -> sender -> '—'")
    r1 = asyncio.run(_resolve_display("CHAT_D", "SENDER_D"))
    check("chat_diller_name bor -> CHAT_D", r1 == "CHAT_D")

    r2 = asyncio.run(_resolve_display(None, "SENDER_D"))
    check("chat_diller_name=None -> SENDER_D fallback", r2 == "SENDER_D")

    r3 = asyncio.run(_resolve_display(None, None))
    check("ikkalasi None -> '—'", r3 == "—")

    r4 = asyncio.run(_resolve_display("", "SENDER_D"))
    check("chat_diller_name bo'sh string -> SENDER_D (or chain)", r4 == "SENDER_D")


# ============================================================
# Test 5 — Retry worker: diller nomi row['diller_id']'dan
# ============================================================


def test_5xx_handling():
    print("\n[6] 5xx handling: HTML tozalash + retry logikasi")
    _install_stubs()

    # Ikkala moduldan _clean_error_body ni to'g'ridan import qilamiz.
    from utils.epos_api import (
        EposAPIError,
        EposAPIServerError,
        _clean_error_body as clean_api,
    )
    from utils.epos_management_api import (
        EposMgmtAPIError,
        EposMgmtServerError,
        _clean_error_body as clean_mgmt,
    )

    check(
        "EposAPIServerError -> EposAPIError subclass",
        issubclass(EposAPIServerError, EposAPIError),
    )
    check(
        "EposMgmtServerError -> EposMgmtAPIError subclass",
        issubclass(EposMgmtServerError, EposMgmtAPIError),
    )

    # HTML detektatsiya
    html_body = "<!doctype html><html><body>Server Error (500)</body></html>"
    cleaned = clean_api(html_body)
    check(
        "HTML javob marker'ga aylantiriladi",
        cleaned.startswith("[HTML javob,") and "bayt" in cleaned,
        detail=f"got: {cleaned!r}",
    )

    # Long text → truncated
    long_body = "x" * 500
    cleaned = clean_api(long_body)
    check(
        "Uzun matn 200 belgigacha kesiladi + jami bayt ko'rsatiladi",
        cleaned.startswith("x" * 200) and "500 bayt" in cleaned,
        detail=f"len(cleaned)={len(cleaned)}",
    )

    # Short text → as-is
    short = "not found"
    check(
        "Qisqa matn o'zgarishsiz qaytariladi",
        clean_api(short) == "not found",
    )

    # Bo'sh
    check("Bo'sh matn '' qaytaradi", clean_api("") == "")
    check("None matn '' qaytaradi", clean_api(None) == "")

    # Mgmt xuddi shu ishlaydi
    check(
        "mgmt _clean_error_body HTML detekt qiladi",
        clean_mgmt(html_body).startswith("[HTML javob,"),
    )


def test_retry_worker_diller_name():
    print("\n[5] Retry worker: get_diller_name_by_id(diller_id) ishlatiladi")
    _install_stubs()

    from utils.diller import get_diller_name_by_id
    from loader import db

    # Case A: diller topildi
    db.get_diller = AsyncMock(return_value={"id": 7, "name": "MGMT_DILLER"})
    name = asyncio.run(get_diller_name_by_id(7))
    check("get_diller_name_by_id(7) -> 'MGMT_DILLER'", name == "MGMT_DILLER")

    # Case B: None uzatilsa
    name = asyncio.run(get_diller_name_by_id(None))
    check("get_diller_name_by_id(None) -> None", name is None)

    # Case C: DB'da yo'q
    db.get_diller = AsyncMock(return_value=None)
    name = asyncio.run(get_diller_name_by_id(999))
    check("Diller DB'da bo'lmasa -> None", name is None)


# ============================================================
# Runner
# ============================================================


def test_enqueue_prodleniya_date():
    print("\n[7] enqueue_prodleniya: target_iso matni DATE uchun date ga aylanadi")
    _install_stubs()
    from datetime import date
    from utils.db_api.postgresql import Database

    captured = {}

    async def fake_execute(self, sql, *args, **kw):
        captured["args"] = args
        return 1

    Database.execute = fake_execute
    db_ = Database()
    asyncio.run(db_.enqueue_prodleniya(
        chat_id=-100, message_id=1, user_id=2, diller_id=3,
        fiscal_id="YZ231006044472", target_iso="2027-02-02", error="x",
    ))
    arg = captured["args"][5]
    check("6-argument date obyekti (str emas)", isinstance(arg, date), detail=repr(arg))
    check("sana qiymati saqlangan", arg == date(2027, 2, 2))
    check("date da toordinal bor (asyncpg date_encode shuni chaqiradi)", hasattr(arg, "toordinal"))


def test_diagnostics():
    print("\n[8] /log va /mgmt: log buferi, render_log, describe_token")
    _install_stubs()
    import base64, importlib.util, json, logging, time
    from utils.misc.logging import RECENT_LOGS

    RECENT_LOGS.clear()
    logging.getLogger("test").error("mgmt auth failed [400]: <parol noto'g'ri>")
    logging.getLogger("aiogram.dispatcher").info("Update id=1 is handled")
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("test").exception("enqueue failed")
    check("ERROR yozuvi buferga tushadi", any("mgmt auth failed" in ln for ln in RECENT_LOGS))
    check("aiogram INFO shovqini buferga tushmaydi", not any("Update id=1" in ln for ln in RECENT_LOGS))
    check("exception turi qatorga qo'shiladi", any("ValueError: boom" in ln for ln in RECENT_LOGS))

    spec = importlib.util.spec_from_file_location(
        "diag_under_test", ROOT / "handlers" / "users" / "diagnostics.py")
    diag = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(diag)

    out = diag.render_log(RECENT_LOGS, "MGMT")
    check("filtr katta-kichik harfga qaramaydi", "mgmt auth failed" in out and "enqueue" not in out)
    check("HTML escape qilinadi", "&lt;parol" in out and "<parol" not in out)
    check("bo'sh natija xabari", "topilmadi" in diag.render_log(RECENT_LOGS, "yoq-narsa"))
    many = [f"qator {i} " + "x" * 200 for i in range(300)]
    big = diag.render_log(many)
    check("uzun log Telegram chegarasiga sig'adi", len(big) < 4096, detail=f"len={len(big)}")
    check("eng oxirgi qatorlar ko'rsatiladi", "qator 299" in big and "qator 0 " not in big)

    def jwt(exp):
        enc = lambda o: base64.urlsafe_b64encode(json.dumps(o).encode()).decode().rstrip("=")
        return f"{enc({'alg': 'x'})}.{enc({'exp': int(exp)})}.s"
    check("token yo'q", diag.describe_token(None) == "bazada yo'q")
    check("buzuq token", "buzuq" in diag.describe_token("ESKI-TOKEN"))
    check("muddati o'tgan token", "muddati o'tgan" in diag.describe_token(jwt(time.time() - 60)))
    check("amaldagi token", "soat qoldi" in diag.describe_token(jwt(time.time() + 5 * 3600)))


def main():
    tests = [
        test_private_chat_no_adjust,
        test_get_chat_sql,
        test_group_diller_name_wiring,
        test_fallback_logic,
        test_5xx_handling,
        test_retry_worker_diller_name,
        test_enqueue_prodleniya_date,
        test_diagnostics,
    ]
    for t in tests:
        try:
            t()
        except Exception as e:
            check(f"test {t.__name__} exception", False, detail=str(e))
            import traceback
            traceback.print_exc()

    ok = sum(_results)
    total = len(_results)
    print(f"\n--- {ok}/{total} passed ---")
    sys.exit(0 if ok == total else 1)


if __name__ == "__main__":
    main()
