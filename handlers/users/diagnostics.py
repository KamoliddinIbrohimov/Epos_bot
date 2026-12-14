"""Admin diagnostikasi — serverga kirmasdan bot ichidan.

  /log [so'z]  — oxirgi log qatorlari (so'z berilsa, shu bo'yicha filtrlangan)
  /mgmt        — management token holati + shu zahoti login tekshiruvi
"""
import html
import time
from datetime import datetime, timezone

from aiogram import types

from data.config import ADMINS
from loader import db, dp
from utils.epos_management_api import TOKEN_KEY, epos_mgmt_api, jwt_exp
from utils.misc.logging import RECENT_LOGS

MESSAGE_LIMIT = 3900
LINE_LIMIT = 500


def render_log(lines, query: str = "", limit: int = MESSAGE_LIMIT) -> str:
    """Oxiridan boshlab Telegram xabariga sig'adigan qatorlarni HTML ko'rinishida qaytaradi."""
    q = query.strip().lower()
    picked = [ln for ln in lines if q in ln.lower()] if q else list(lines)
    if not picked:
        return f"📋 '{html.escape(query)}' bo'yicha log topilmadi." if q else "📋 Log hozircha bo'sh."
    out, size = [], 0
    for ln in reversed(picked):
        esc = html.escape(ln if len(ln) <= LINE_LIMIT else ln[:LINE_LIMIT] + "…")
        if out and size + len(esc) + 1 > limit:
            break
        out.append(esc)
        size += len(esc) + 1
    out.reverse()
    head = f"📋 Oxirgi {len(out)} ta qator"
    if q:
        head += f" ('{html.escape(query)}' bo'yicha, jami {len(picked)})"
    return f"{head}\n<pre>{chr(10).join(out)}</pre>"


def describe_token(token) -> str:
    exp = jwt_exp(token)
    if not token:
        return "bazada yo'q"
    if exp is None:
        return "bazada bor, lekin muddati o'qilmadi (buzuq)"
    left = exp - time.time()
    until = datetime.fromtimestamp(exp, timezone.utc).strftime("%d.%m %H:%M UTC")
    if left <= 0:
        return f"muddati o'tgan ({until})"
    return f"{until} gacha, {left / 3600:.1f} soat qoldi"


def _is_admin(message: types.Message) -> bool:
    return str(message.from_user.id) in ADMINS


@dp.message_handler(_is_admin, commands=["log"], chat_type=types.ChatType.PRIVATE, state="*")
async def show_log(message: types.Message):
    await message.answer(render_log(RECENT_LOGS, message.get_args() or ""))


@dp.message_handler(_is_admin, commands=["mgmt"], chat_type=types.ChatType.PRIVATE, state="*")
async def mgmt_status(message: types.Message):
    before = describe_token(await db.get_setting(TOKEN_KEY))
    try:
        await epos_mgmt_api.refresh_token()
        check = "✅ Login ishlayapti, token yangilandi"
    except Exception as e:
        check = f"❌ Login yiqildi:\n<code>{html.escape(str(e)[:600])}</code>"
    after = describe_token(await db.get_setting(TOKEN_KEY))

    errors = [ln for ln in RECENT_LOGS
              if "mgmt" in ln.lower() and (" ERROR " in ln or " WARNING " in ln)][-5:]
    err_block = ("\n\n<b>Oxirgi management xatolari:</b>\n<pre>"
                 + html.escape("\n".join(e[:300] for e in errors)) + "</pre>") if errors else ""

    await message.answer(
        "🔐 <b>Management API</b>\n"
        f"<b>Token (oldin):</b> {html.escape(before)}\n"
        f"<b>Tekshiruv:</b> {check}\n"
        f"<b>Token (hozir):</b> {html.escape(after)}"
        f"{err_block}\n\n"
        "To'liq log: /log mgmt"
    )
