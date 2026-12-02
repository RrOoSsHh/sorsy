from __future__ import annotations

import logging
from dataclasses import dataclass

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

from .account_manager import AccountManager, TwoFactorRequired
from .broadcast import send_broadcast
from .db import Database

log = logging.getLogger("business-guard-userbot")

@dataclass
class PendingFlow:
    stage: str
    account_id: str | None = None
    label: str | None = None


class ControlBot:
    def __init__(self, token: str, owner_ids: tuple[int, ...], db: Database, manager: AccountManager):
        self.bot = Bot(token=token)
        self.dispatcher = Dispatcher()
        self.router = Router()
        self.owner_ids = set(owner_ids)
        self.db = db
        self.manager = manager
        self.pending: dict[int, PendingFlow] = {}
        self._register_handlers()
        self.dispatcher.include_router(self.router)

    def _allowed(self, message: Message) -> bool:
        return bool(message.from_user and message.from_user.id in self.owner_ids)

    def _owned_account(self, owner_id: int, account_id: str) -> dict | None:
        account = self.db.get_account(account_id)
        return account if account and int(account["owner_id"]) == owner_id else None

    async def _require_account(self, message: Message, account_id: str) -> dict | None:
        account = self._owned_account(message.from_user.id, account_id)
        if not account:
            await message.answer("الحساب غير موجود أو لا تملك صلاحية التحكم به.")
        return account

    async def _record_subscription(
        self, message: Message, account_id: str, days_text: str
    ) -> None:
        account = await self._require_account(message, account_id)
        if not account:
            return
        try:
            days = int(days_text)
        except ValueError:
            await message.answer("استخدم: اشتراك <معرّف الحساب> <عدد الأيام> مثل: اشتراك abc123 30")
            return
        if days <= 0:
            await message.answer("عدد الأيام يجب أن يكون رقمًا صحيحًا أكبر من صفر.")
            return
        existing = self.db.get_subscription(account_id)
        if existing and existing["root_account_id"] != account_id:
            await message.answer("هذا حساب إضافي؛ جدد اشتراك الحساب الأساسي.")
            return
        plan_name = f"{days} يوم"
        subscription = self.db.activate_subscription(
            account_id, plan_name, days, message.from_user.id, 0
        )
        if account_id not in self.manager.clients:
            try:
                await self.manager.connect_saved(account_id)
            except Exception as exc:
                log.warning("subscription account reconnect failed: %s", exc)
        expiry = subscription.get("expires_at")
        expiry_text = "للأبد" if not expiry else expiry[:10]
        await message.answer(
            f"تم تسجيل اشتراك لمدة {days} يوم للحساب.\n"
            f"ينتهي: {expiry_text}"
        )

    def _register_handlers(self) -> None:
        @self.router.message(CommandStart())
        async def start(message: Message) -> None:
            if not self._allowed(message):
                return
            await message.answer(
                "Userbot جاهز.\n\n"
                "الأوامر:\n"
                "• حساباتي\n"
                "• إضافة حساب\n"
                "• حذف حساب <المعرّف>\n"
                "• إيقاف حساب <المعرّف>\n"
                "• تشغيل حساب <المعرّف>\n"
                "• اشتراك <المعرّف> <عدد الأيام>\n"
                "• إضافة تابع <الأساسي> <الإضافي>"
            )

        @self.router.message(Command("accounts"))
        @self.router.message(F.chat.type == "private", F.text == "حساباتي")
        async def accounts(message: Message) -> None:
            if not self._allowed(message):
                return
            rows = self.db.list_accounts(message.from_user.id)
            if not rows:
                await message.answer("لا توجد حسابات محفوظة.")
                return
            lines = []
            for row in rows:
                state = "متصل" if row["account_id"] in self.manager.clients else "غير متصل"
                subscription = self.db.get_subscription(row["account_id"])
                if not subscription:
                    subscription_text = "بدون اشتراك"
                elif not subscription["root_active"]:
                    subscription_text = "اشتراك موقوف"
                elif not subscription["root_expires_at"]:
                    subscription_text = "للأبد"
                else:
                    subscription_text = f"ينتهي {subscription['root_expires_at'][:10]}"
                lines.append(
                    f"• {row['account_id']} — {row['label']} — "
                    f"{state} — {subscription_text}"
                )
            await message.answer("\n".join(lines))

        @self.router.message(F.chat.type == "private", F.text == "إضافة حساب")
        async def add_account(message: Message) -> None:
            if not self._allowed(message):
                return
            self.pending[message.from_user.id] = PendingFlow(stage="label")
            await message.answer("أرسل اسمًا مختصرًا للحساب.")

        @self.router.message(F.chat.type == "private", F.text == "مساعدة")
        async def help_message(message: Message) -> None:
            if not self._allowed(message):
                return
            await message.answer(
                "الأوامر الإدارية:\n"
                "حساباتي\nإضافة حساب\n"
                "المحادثات <معرّف الحساب>\n"
                "تفعيل التدمير <معرّف الحساب>\n"
                "تعطيل التدمير <معرّف الحساب>\n"
                "تفعيل المراقبة <معرّف الحساب>\n"
                "تعطيل المراقبة <معرّف الحساب>\n"
                "حالة المراقبة <معرّف الحساب>\n"
                "تفعيل رفض الملكية <معرّف الحساب>\n"
                "تعطيل رفض الملكية <معرّف الحساب>\n"
                "حالة رفض الملكية <معرّف الحساب>\n"
                "تفعيل الأرشفة <معرّف الحساب>\n"
                "تعطيل الأرشفة <معرّف الحساب>\n"
                "تفعيل حفظ الوسائط <معرّف الحساب>\n"
                "تعطيل حفظ الوسائط <معرّف الحساب>\n"
                "تفعيل المميز <معرّف الحساب>\n"
                "تعطيل المميز <معرّف الحساب>\n"
                "تأخير <معرّف الحساب> <ثواني>\n"
                "طول الرد <معرّف الحساب> <1-6>\n"
                "إذاعة <معرّف الحساب> <النص>\n"
                "إضافة اختصار <الحساب> <الاسم> | <النص>\n"
                "الاختصارات <الحساب>\n"
                "اشتراك <الحساب> <عدد الأيام>\n"
                "إضافة تابع <الأساسي> <الإضافي>\n"
                "حالة الاشتراك <الحساب>\n"
                "الاشتراكات\n"
                "إلغاء اشتراك <الحساب>\n"
                "تفعيل الاشتراك الإجباري <الحساب>\n"
                "تفعيل الترحيب الخاص/العام <الحساب>"
            )

        @self.router.message(Command("cancel"))
        @self.router.message(F.chat.type == "private", F.text == "إلغاء")
        async def cancel(message: Message) -> None:
            if self._allowed(message):
                self.pending.pop(message.from_user.id, None)
                await message.answer("تم إلغاء العملية.")

        @self.router.message(F.reply_to_message, F.text == "كشف")
        async def reveal_user_info(message: Message) -> None:
            if not self._allowed(message):
                return
            user = message.reply_to_message.from_user if message.reply_to_message else None
            if not user:
                await message.answer("لا يوجد مستخدم في هذه الرسالة.")
                return
            username = user.username or "غير متوفر"
            name = user.full_name or "غير متوفر"
            await message.answer(
                f"الأيدي : {user.id}\n"
                f"الأسم : {name}\n"
                f"اليوزر : {'@' + username if username != 'غير متوفر' else username}"
            )

        @self.router.message(F.chat.type == "private")
        async def flow_or_admin_command(message: Message) -> None:
            if not self._allowed(message) or not message.text:
                return
            user_id = message.from_user.id
            text = message.text.strip()
            flow = self.pending.get(user_id)
            if flow:
                await self._handle_flow(message, flow, text)
                return
            parts = text.split()
            if len(parts) == 3 and parts[:2] == ["حذف", "حساب"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                await self.manager.delete_account(parts[2])
                await message.answer("تم حذف الحساب وملف جلسته.")
                return
            if len(parts) == 3 and parts[:2] == ["إيقاف", "حساب"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                await self.manager.stop_account(parts[2])
                self.db.set_account_enabled(parts[2], False)
                await message.answer("تم إيقاف الحساب.")
                return
            if len(parts) == 3 and parts[:2] == ["تشغيل", "حساب"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                self.db.set_account_enabled(parts[2], True)
                try:
                    await self.manager.prepare_login(parts[2])
                except RuntimeError as exc:
                    await message.answer(str(exc))
                    return
                await message.answer("تم تشغيل الحساب أو إرسال رمز تحقق جديد.")
                return
            if len(parts) == 1 and parts[0] in {"اشتراكات", "الاشتراكات"}:
                rows = self.db.list_subscriptions(message.from_user.id)
                if not rows:
                    await message.answer("لا توجد اشتراكات مسجلة.")
                    return
                lines = []
                for row in rows:
                    if not row["root_active"]:
                        state = "موقوف"
                    elif not row["root_expires_at"]:
                        state = "للأبد"
                    else:
                        state = f"ينتهي {row['root_expires_at'][:10]}"
                    kind = "أساسي" if row["account_id"] == row["root_account_id"] else "إضافي"
                    plan_text = "تابع" if kind == "إضافي" else row["root_plan_key"]
                    lines.append(
                        f"• {row['account_id']} — {row['label']} — {kind} — "
                        f"{plan_text} — {state}"
                    )
                await message.answer("\n".join(lines))
                return
            if len(parts) == 3 and parts[0] in {"اشتراك", "تجديد"}:
                await self._record_subscription(message, parts[1], parts[2])
                return
            if len(parts) == 3 and parts[:2] == ["حالة", "الاشتراك"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                subscription = self.db.get_subscription(parts[2])
                if not subscription:
                    await message.answer("لا يوجد اشتراك لهذا الحساب.")
                elif not subscription["root_active"]:
                    await message.answer("الاشتراك موقوف.")
                elif not subscription["root_expires_at"]:
                    await message.answer("الاشتراك: للأبد.")
                else:
                    await message.answer(
                        f"الاشتراك: {subscription['root_plan_key']}\n"
                        f"ينتهي: {subscription['root_expires_at']}"
                    )
                return
            if len(parts) == 4 and parts[:2] == ["إضافة", "تابع"]:
                primary = await self._require_account(message, parts[2])
                child = await self._require_account(message, parts[3])
                if not primary or not child:
                    return
                try:
                    self.db.add_subscription_account(
                        parts[3], parts[2], message.from_user.id
                    )
                    if parts[3] not in self.manager.clients:
                        try:
                            await self.manager.connect_saved(parts[3])
                        except Exception as exc:
                            log.warning("additional account reconnect failed: %s", exc)
                except ValueError as exc:
                    await message.answer(str(exc))
                    return
                await message.answer(
                    "تم ربط الحساب الإضافي بالحساب الأساسي. "
                    "ينتهي اشتراكه مع انتهاء الأساسي، والقيمة المسجلة 50 نجمة."
                )
                return
            if len(parts) == 3 and parts[:2] == ["إلغاء", "اشتراك"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                if self.db.deactivate_subscription(parts[2]):
                    await self.manager.stop_account(parts[2])
                    await message.answer("تم إيقاف الاشتراك والحساب.")
                else:
                    await message.answer("لا يوجد اشتراك لهذا الحساب.")
                return
            if len(parts) == 3 and parts[:2] in (
                ["تفعيل", "التدمير"],
                ["تعطيل", "التدمير"],
                ["تفعيل", "المراقبة"],
                ["تعطيل", "المراقبة"],
                ["تفعيل", "الأرشفة"],
                ["تعطيل", "الأرشفة"],
                ["تفعيل", "المميز"],
                ["تعطيل", "المميز"],
            ):
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                if parts[1] == "الأرشفة":
                    key = "archive_media"
                elif parts[1] == "المميز":
                    key = "featured_enabled"
                elif parts[1] == "المراقبة":
                    key = "monitor_enabled"
                else:
                    key = "destroy_enabled"
                value = parts[0] == "تفعيل"
                self.db.set_setting(parts[2], key, "1" if value else "0")
                await message.answer(
                    f"تم {'تفعيل' if value else 'تعطيل'} "
                    f"{parts[1]}."
                )
                return
            if len(parts) == 3 and parts[:2] == ["حالة", "المراقبة"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                enabled = self.db.get_setting(parts[2], "monitor_enabled", "0") == "1"
                await message.answer(
                    f"المراقبة {'مفعلة' if enabled else 'معطلة'} للحساب."
                )
                return
            if len(parts) == 4 and parts[:3] in (
                ["تفعيل", "رفض", "الملكية"],
                ["تعطيل", "رفض", "الملكية"],
            ):
                account = await self._require_account(message, parts[3])
                if not account:
                    return
                enabled = parts[0] == "تفعيل"
                self.db.set_setting(
                    parts[3],
                    "ownership_guard_enabled",
                    "1" if enabled else "0",
                )
                await message.answer(
                    f"تم {'تفعيل' if enabled else 'تعطيل'} رفض الملكية التلقائي."
                )
                return
            if len(parts) == 4 and parts[:3] == ["حالة", "رفض", "الملكية"]:
                account = await self._require_account(message, parts[3])
                if not account:
                    return
                enabled = self.db.get_setting(
                    parts[3],
                    "ownership_guard_enabled",
                    "0",
                ) == "1"
                count = self.db.ownership_rejection_count(parts[3])
                await message.answer(
                    f"رفض الملكية التلقائي {'مفعل' if enabled else 'معطل'} للحساب.\n"
                    f"عدد الملكيات المرفوضة: {count}"
                )
                return
            if len(parts) == 2 and parts[0] == "المحادثات":
                account = await self._require_account(message, parts[1])
                if not account:
                    return
                chats = self.db.list_chats(parts[1])
                if not chats:
                    await message.answer("لا توجد محادثات مسجلة لهذا الحساب.")
                    return
                await message.answer(
                    "\n".join(
                        f"• {row['chat_title'] or '(بدون اسم)'} — {row['chat_id']}"
                        for row in chats
                    )
                )
                return
            if len(parts) == 3 and parts[0] == "تأخير":
                account = await self._require_account(message, parts[1])
                if not account:
                    return
                try:
                    value = max(
                        0.01,
                        min(
                            float(parts[2].replace(",", ".")),
                            self.manager.settings.max_delay_seconds,
                        ),
                    )
                except ValueError:
                    await message.answer("عدد الثواني غير صحيح.")
                    return
                self.db.set_setting(parts[1], "automation_delay", value)
                await message.answer(f"تم ضبط التأخير على {value:.2f} ثانية.")
                return
            if len(parts) == 3 and parts[0] == "طول" and parts[1] == "الرد":
                await message.answer("استخدم: طول الرد <معرّف الحساب> <1-6>")
                return
            if len(parts) == 4 and parts[:2] == ["طول", "الرد"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                try:
                    value = max(1, min(int(parts[3]), self.manager.settings.max_roast_length))
                except ValueError:
                    await message.answer("طول الرد ��ير صحيح.")
                    return
                self.db.set_setting(parts[2], "automation_roast_length", value)
                await message.answer(f"تم ضبط طول الرد على {value} جمل.")
                return
            if len(parts) == 3 and parts[0] == "طريقة" and parts[1] == "التدمير":
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                await message.answer(
                    "استخدم: طريقة التدمير <معرّف الحساب> حذف أو تعديل"
                )
                return
            if len(parts) == 4 and parts[:2] == ["طريقة", "التدمير"]:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                if parts[3] not in {"حذف", "تعديل"}:
                    await message.answer("الطريقة يجب أن تكون حذف أو تعديل.")
                    return
                self.db.set_setting(
                    parts[2], "destroy_method", "delete" if parts[3] == "حذف" else "edit"
                )
                await message.answer("تم حفظ طريقة التدمير.")
                return
            if (
                len(parts) == 4
                and parts[0] in {"استثناء", "الغاء", "إلغاء"}
                and parts[1] in {"اذاعة", "تدمير"}
            ) or (
                len(parts) == 5
                and parts[0] in {"الغاء", "إلغاء"}
                and parts[1] == "استثناء"
            ):
                if len(parts) == 4:
                    action, kind, account_id = parts[:3]
                    chat_id_text = parts[3]
                else:
                    action, kind, account_id = parts[0], parts[2], parts[3]
                    chat_id_text = parts[4]
                account = await self._require_account(message, account_id)
                if not account:
                    return
                try:
                    chat_id = int(chat_id_text)
                except ValueError:
                    await message.answer("معرّف المحادثة يجب أن يكون رقمًا.")
                    return
                if kind == "اذاعة":
                    if action in {"الغاء", "إلغاء"}:
                        self.db.remove_broadcast_exception(account_id, chat_id)
                    else:
                        self.db.add_broadcast_exception(account_id, chat_id)
                elif kind == "تدمير":
                    self.db.set_destroy_exception(account_id, chat_id, action == "استثناء")
                else:
                    await message.answer("نوع الاستثناء غير معروف.")
                    return
                await message.answer("تم حفظ الاستثناء.")
                return
            if len(parts) == 3 and parts[0] in {"مستثنيين", "المستثنين"}:
                account = await self._require_account(message, parts[2])
                if not account:
                    return
                if parts[1] == "الاذاعة":
                    values = self.db.list_broadcast_exceptions(parts[2])
                elif parts[1] == "التدمير":
                    values = self.db.list_destroy_exceptions(parts[2])
                else:
                    await message.answer("نوع الاستثناء غير معروف.")
                    return
                await message.answer("\n".join(map(str, values)) if values else "لا توجد استثناءات.")
                return
            if len(parts) == 4 and parts[:2] in (
                ["استثناء", "اجباري"],
                ["الغاء", "استثناء"],
                ["إلغاء", "استثناء"],
            ):
                if parts[:2] == ["استثناء", "اجباري"]:
                    account_id, user_id_text = parts[2], parts[3]
                    add = True
                else:
                    account_id, user_id_text = parts[3], parts[2]
                    add = False
                if not await self._require_account(message, account_id):
                    return
                try:
                    user_id = int(user_id_text)
                except ValueError:
                    await message.answer("معرّف المستخدم يجب أن يكون رقمًا.")
                    return
                if add:
                    self.db.add_mandatory_exception(account_id, user_id)
                else:
                    self.db.remove_mandatory_exception(account_id, user_id)
                await message.answer("تم تحديث استثناء الاشتراك الإجباري.")
                return
            if len(parts) == 3 and parts[0] == "مسح" and parts[1] in {
                "مستثنيين",
                "استثناءات",
            }:
                account = await self._require_account(message, parts[2])
                if account:
                    self.db.clear_broadcast_exceptions(parts[2])
                    self.db.clear_destroy_exceptions(parts[2])
                    await message.answer("تم مسح استثناءات الإذاعة والتدمير.")
                return
            if len(parts) == 4 and parts[:2] == ["تفعيل", "تنبيه"]:
                account = await self._require_account(message, parts[3])
                if not account:
                    return
                key = {"الحذف": "notify_deleted", "التعديل": "notify_edited"}.get(parts[2])
                if not key:
                    await message.answer("استخدم الحذف أو التعديل.")
                    return
                self.db.set_setting(parts[3], key, "1")
                await message.answer("تم تفعيل التنبيه.")
                return
            if len(parts) == 4 and parts[:2] == ["تعطيل", "تنبيه"]:
                account = await self._require_account(message, parts[3])
                if not account:
                    return
                key = {"الحذف": "notify_deleted", "التعديل": "notify_edited"}.get(parts[2])
                if not key:
                    await message.answer("استخدم الحذف أو التعديل.")
                    return
                self.db.set_setting(parts[3], key, "0")
                await message.answer("تم تعطيل التنبيه.")
                return
            if text.startswith("تفعيل حفظ الوسائط عند الرد "):
                account_id = text.rsplit(" ", 1)[-1]
                if await self._require_account(message, account_id):
                    self.db.set_setting(account_id, "save_replied_media", "1")
                    await message.answer("تم تفعيل حفظ الوسائط عند الرد.")
                return
            if text.startswith("تعطيل حفظ الوسائط عند الرد "):
                account_id = text.rsplit(" ", 1)[-1]
                if await self._require_account(message, account_id):
                    self.db.set_setting(account_id, "save_replied_media", "0")
                    await message.answer("تم تعطيل حفظ الوسائط عند الرد.")
                return
            if len(parts) == 4 and parts[:3] in (
                ["تفعيل", "حفظ", "الوسائط"],
                ["تعطيل", "حفظ", "الوسائط"],
            ):
                account_id = parts[3]
                if await self._require_account(message, account_id):
                    enabled = parts[0] == "تفعيل"
                    self.db.set_setting(
                        account_id,
                        "save_replied_media",
                        "1" if enabled else "0",
                    )
                    await message.answer(
                        f"تم {'تفعيل' if enabled else 'تعطيل'} حفظ الوسائط."
                    )
                return
            if len(parts) == 4 and parts[:2] == ["تفعيل", "الاشتراك"]:
                account_id = parts[3]
                if await self._require_account(message, account_id):
                    self.db.set_setting(account_id, "mandatory_enabled", "1")
                    await message.answer("تم تفعيل الاشتراك الإجباري.")
                return
            if len(parts) == 4 and parts[:2] == ["تعطيل", "الاشتراك"]:
                account_id = parts[3]
                if await self._require_account(message, account_id):
                    self.db.set_setting(account_id, "mandatory_enabled", "0")
                    await message.answer("تم تعطيل الاشتراك الإجباري.")
                return
            if len(parts) == 4 and parts[:2] == ["تعيين", "اجباري"]:
                account_id, target = parts[2], parts[3]
                if await self._require_account(message, account_id):
                    self.db.set_setting(account_id, "mandatory_chat", target)
                    await message.answer("تم تعيين قناة/مجموعة الاشتراك الإجباري.")
                return
            if len(parts) >= 4 and parts[:2] == ["رسالة", "الاجباري"]:
                account_id = parts[2]
                if await self._require_account(message, account_id):
                    self.db.set_setting(account_id, "mandatory_message", text.split(None, 3)[3])
                    await message.answer("تم تحديث رسالة الاشتراك الإجباري.")
                return
            if len(parts) == 4 and parts[:2] in (
                ["��فعيل", "الترحيب"],
                ["تعطيل", "الترحيب"],
            ):
                scope, account_id = parts[2], parts[3]
                if scope not in {"الخاص", "العام"}:
                    await message.answer("استخدم الخاص أو العام.")
                    return
                if await self._require_account(message, account_id):
                    key = "welcome_private_enabled" if scope == "الخاص" else "welcome_group_enabled"
                    self.db.set_setting(account_id, key, "1" if parts[0] == "تفعيل" else "0")
                    await message.answer("تم حفظ إعداد الترحيب.")
                return
            if len(parts) >= 5 and parts[:2] == ["رسالة", "الترحيب"]:
                scope, account_id = parts[2], parts[3]
                if scope not in {"الخاص", "العام"}:
                    await message.answer("استخدم الخاص أو العام.")
                    return
                if await self._require_account(message, account_id):
                    key = "welcome_private_text" if scope == "الخاص" else "welcome_group_text"
                    self.db.set_setting(account_id, key, text.split(None, 4)[4])
                    await message.answer("تم تحديث رسالة الترحيب.")
                return
            if len(parts) >= 5 and parts[0] == "إضافة" and parts[1] == "اختصار":
                account_id, name = parts[2], parts[3]
                if not await self._require_account(message, account_id):
                    return
                payload = text.split("|", 1)
                if len(payload) != 2 or not payload[1].strip():
                    await message.answer("استخدم: إضافة اختصار <الحساب> <الاسم> | <النص>")
                    return
                self.db.save_shortcut(account_id, name, "text", payload[1].strip())
                await message.answer("تم حفظ الاختصار.")
                return
            if len(parts) == 2 and parts[0] == "الاختصارات":
                account_id = parts[1]
                if await self._require_account(message, account_id):
                    names = [row["name"] for row in self.db.list_shortcuts(account_id)]
                    await message.answer("\n".join(names) if names else "لا توجد اختصارات.")
                return
            if len(parts) == 3 and parts[:2] == ["حذف", "اختصار"]:
                account_id = parts[2]
                await message.answer("استخدم: حذف اختصار <الحساب> <الاسم>")
                return
            if len(parts) == 4 and parts[:2] == ["حذف", "اختصار"]:
                account_id, name = parts[2], parts[3]
                if await self._require_account(message, account_id):
                    self.db.delete_shortcut(account_id, name)
                    await message.answer("تم حذف الاختصار.")
                return
            if len(parts) == 3 and parts[:2] == ["مسح", "الاختصارات"]:
                account_id = parts[2]
                if await self._require_account(message, account_id):
                    removed = self.db.clear_shortcuts(account_id)
                    await message.answer(f"تم مسح {removed} اختصار.")
                return
            if len(parts) >= 3 and parts[0] == "إذاعة":
                account_id = parts[1]
                account = await self._require_account(message, account_id)
                client = self.manager.clients.get(account_id) if account else None
                if not client:
                    await message.answer("الحساب غير متصل.")
                    return
                text_body = text.split(None, 2)[2].strip()
                total, sent, failed = await send_broadcast(
                    client,
                    self.db,
                    account_id,
                    int(account["telegram_user_id"]),
                    text_body,
                    delay_seconds=self.manager.settings.broadcast_delay_seconds,
                )
                await message.answer(
                    f"انتهت الإذاعة.\nالمستهدفون: {total}\nنجح: {sent}\nفشل: {failed}"
                )
                return

    async def _handle_flow(self, message: Message, flow: PendingFlow, text: str) -> None:
        user_id = message.from_user.id
        if flow.stage == "label":
            flow.label = text[:80]
            flow.stage = "phone"
            await message.answer("أرسل رقم الهاتف بالصيغة الدولية، مثل +966...")
            return
        if flow.stage == "phone":
            account = self.db.add_account(user_id, flow.label or "حساب", text)
            try:
                await self.manager.prepare_login(account["account_id"])
            except Exception as exc:
                await self.manager.stop_account(account["account_id"])
                self.db.delete_account(account["account_id"])
                log.error(
                    "could not start login for account %s (%s)",
                    account["account_id"],
                    type(exc).__name__,
                )
                await message.answer(
                    f"تعذر بدء تسجيل الدخول ({type(exc).__name__}). "
                    "راجع طرفية السيرفر لمعرفة الخطأ الكامل."
                )
                self.pending.pop(user_id, None)
                return
            flow.stage = "code"
            flow.account_id = account["account_id"]
            await message.answer("أرسل رمز Telegram. يمكنك كتابته مع أو بدون مسافات.")
            return
        if flow.stage == "code":
            try:
                await self.manager.finish_login(flow.account_id or "", text)
            except TwoFactorRequired:
                flow.stage = "password"
                await message.answer("الحساب محمي بكلمة مرور إضافية. أرسلها الآن، ولن يتم تخزينها.")
                return
            except Exception:
                log.exception("login failed")
                await message.answer("فشل تسجيل الدخول. أرسل إلغاء وابدأ العملية من جديد.")
                return
            self.pending.pop(user_id, None)
            await message.answer("تم ربط الحساب وتشغيله. الجلد يعمل من داخل محادثات الحساب.")
            return
        if flow.stage == "password":
            try:
                await self.manager.finish_two_factor_login(flow.account_id or "", text)
            except Exception:
                log.exception("two-factor login failed")
                await message.answer("فشلت كلمة المرور الإضافية. أرسل إلغاء وأعد المحاولة.")
                return
            self.pending.pop(user_id, None)
            await message.answer("تم ربط الحساب وتشغيله.")

    async def run(self) -> None:
        await self.dispatcher.start_polling(self.bot, allowed_updates=["message"])

    async def close(self) -> None:
        await self.bot.session.close()
