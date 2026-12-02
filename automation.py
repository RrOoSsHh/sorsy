from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Awaitable, Callable
from typing import Any

from telethon import functions, types
from telethon.errors import FloodWaitError, RPCError

from .db import Database

log = logging.getLogger("business-guard-userbot")


WORDS = [
    "طيب بنيك كسم امك يابن المنيوكة وانت صيح يا ديوث يا أبن الشرموطة","قاعد احمي والله يا ورع زبي انت حمار ولا شلوننن يا أبن الشرموطة","ي ويل كسم امك يابن المنيوكة هالحين يا ديوث يا ورع وزبي وشبك","وش في كس امك هنقت وصرت بطيء كذا يابن الديوث يا ابن الزانيه يا حمار","كسم امك يابن المنيوكة ويين بتروح يا ديوث انت وش بك رد","والله يا ديوث ل اخلي كس امك عديم سمعه هنا يا ابن الزانيه يا حمار",
    "وش الاسلوب ذا يا عديم الاساليب يا ابن الزانيه يا ابن العاهره يا حمار","كس ام اهلك ياديوث والله لامستوى ولا صمله ولا سرعه يا ابن القحبه","انا داري ان كس امك هذا بيدور الفكه بعد شوي بس بتصمل يا ابن الزانيه","كسم امك يابن المنيوكة افهم يا ديوث يا خنيث ولا شلون",
    "وش فيك كذا خايف يا ديوث اهلك يا ابن القحبه يا ابن الواطيه ؟ اصمل","كس امك كل كلامك فرديات ليه يعني مافهمت يا ابن القحبه يا حمار","مادري ليه انت لاخشيت تنظيم كانك خاش غرفة امك وشاد اهلها هنا يا ابن الزانيه","وش في كس امك بطيء كذا هذا وانت ديوث يا حمار يا ابن الزانيه","كسم امك يابن المنيوكة تعال انت يا ديوث يا خنيث يا أبن الشرموطة وين بتروح","وش فيك يا ابن اليهوديه يا عديم الصمله والسرعه يا ابن العاهره","مادري ليه انت لاخشيت قروب كانك خاش بغرفة امك وشاد اهلها هنا يا ابن الزانيه","تعال كسمك بمسح الارض فوق راس اختك اليوم يا ابن القحبه","تدري عاد يا ديوث انت من اسهل الناس الي نزلت لهم هنا يعني يا ابن الزانيه","زبي عطى امك مخمس على فكره لاتسوي نفسك مو شايف يا ابن الواطيه","يدويثان كس امك لا انيك بعرضك واخش بكس امك يamنيوك","كس امك يابن السرمديه يابن الشرموطه يا ابن الحماره يابن المنيوكه تفو على امك","انا بربط امك بالسلسال وبنيكها ياديوث يا اخو الزانيه","كس امك ترا شعر امك وصخ يابن القحبه تبي احول لك تشتري شامبو تغسل شعرك فيه ياديوث","قومت على صورك كس امك ياشيخ والله قاطع تجليخ ياديوث يابن الشرموطه","كسمك يجب ان يمص زبي لانه ابن قحبه شف يابن الجاهله القحبه راح انيك كساسة أمك امك بنت زنا وانت ابن زنا وانا فحل امك وام امك وراح انيك امك بكل الحالات سواء تحب ياكسمك او لا فهمت ياديوث ولا اكرر كلامي ؟  وش عند كسمك الحين انت يابن الشرموطة","انيك امك  يا ابن المسترخصة يا ابن القحبة ياديوث امك يا جرار ياورع الشرموطه يا ابن القحبه يا ابن القحبه","اسمع ياديوث انت يبالك دعس على وجه امك زين خلني اطلع من الحمام مع امك وبرجع انيك أمك","كس امك انت راح اربي عارك من اول و جديد يا ابن الشرموطه","روح العب مع الي ب قدك يا ورع يا ابن الشرموطة لا تلعب مع الكباريه الي هنا انت اصغر من اني احطك ف راسي يا ابن القحبة ياخنيث","واستبحنا في ظلال القذاره السفليه واستبرصنا في ذرر الهيهات على كس امك景","انيك امك بزيت هندي مولع ساخن وادفق سبع دفقات بكس امك بجزء من الثانيه يولد البرغنديه يادويثان","ران أنا راح أنيك امك بـ طريقة إستثنائية راح تذكرني على الدوام فيها يا ابن العاهرة","يلا ياكسمك اصمل اصمل قد ماتقدر حتى انيك امك الحين بزبي الكبير هدا يابن الشراميط يكسمك راح اركب كسمين امك وأوسعه","الرايه اللي بترفعها لما تشوفني قاعده أنيك كس امك وانت قاعد تقول دقيقه دقيقه","انيك ام امك نيك انفض شرفك كس ام مهبل امك يا ديوث ههههه","ياممحون الدياثه انيك امك ف العلن ياولد القحبه بغيت امك تجي بغرفة ابوك عشان انيك امك ومحد يعرف بس واضح امك قحبه وانت ديوث تحب تنهان في العلن ياقحبه","تشتم يكسمك من نركب امك تضل تسوي حجج من ركبو كسمك وتاكو على كسختك","ياديوث أنا راح أنيك امك بـ طريقة إستثنائية راح تذكرني على الدوام فيها يا ابن العاهرة","يبن القحبة انيك امك واختك بخصوتي يبن الشرموكة اهز اكساسهم واسعبلهم يبن المنيوكة وانيك صرمك ياخو القحبة","قبت مع باكستان يحسبونه قصف وضرب وطايرات والسبب امك طاحت بالحمام واهتزت الارض","صحصح مع فحل امك يبن الديوثين كس امك","القحبة امك زمان , ترمي شعر عانتها على اطراف البيت يقالك تطرد الجن !","ياابن الشرموطه  يا ابن المستعربه وشفيك  يا ابن زبي من الرضاعه يا ابن الواطيه يا ابن المنغوليه","اصمل يا ابن المنيوكه وش بك ياديوث يابن القحبتين صحصح مع فحل اهلك الي بيلطش لك كس امك","يابن القحبتين صحصح مع فحل اهلك الي بيلطش لك كس امك ي كس امك اكتب معي يافحل امك ياورع المنيوكة اكتب معي لا اكسر راس امك","ياكس امك يابن المنيوكه صحصح معي يابن القحبتين صحصح مع فحل اهلك صحصح معي يا ابن المقتوله ياورع الحماره","ياكس امك يابن المنيوكه صحصح معي لا اشوت طيز الي خلفوك ياكس امك يولد الديوثات يولد المقاحب بعطي امك كف يخلي امك تنجن وتقوم تنتحر","ي كس امك اكتب معي يافحل امك ياكس امك يولد الديوثات هيه ياديوث انت مسوي قوي يابن الحرام","هيه ياديوث انت مسوي قوي يابن الحرام يابن القحبتين صحصح مع فحل اهلك","صحح ياكس امك يولد الديوثات يا ابن المنيوكة وش بك ياديوث يابن القحبتين صحصح مع فحل اهلك","ياكس امك يابن المنيوكه صحصح معي لا اشوت طيز الي خلفوك يولد القواويد صحصح معي ياديوث ياورع القحاب","يابن القحبتين صحصح مع فحل اهلك الي بيلطش لك كس امك يا ابن المنيوكه وش بك ياديوث","ياورع الممحونة المجنونة ياولد الشيتا بيتا صحصح معي يا ابن المقتوله بتصمل مع فحل اختك هنا","ياكس امك يابن المنيوكه صحصح معي يابن القحبتين صحصح مع فحل اهلك صحصح معي يا ابن المجانين","ياكس امك يابن المنيوكه صحصح معي لا اشوت طيز الي خلفوك يابن القحبتين صحصح مع فحل اهلك الي بيلطش لك كس امك","ياولد البهايم بربي اهلك تربية حسنة يا ابن الحمارة الديوثة زب بخرق اهل اهلك",
    "يا ابن الغبية يابن الشرموطة يابن المستخصية","يا ولد المتهالكة انا بنيك امك بنت الغبية","يا ابن القحبة انا افتح روح امك يا ولد الخنيث","يا ابن الغول يابن الشرموطة يابن الهطف","يابن القحبة ياخو رجولي يابن المنيوكة","يابن السلجوقية يابن الهطف يابن الفبيه","راح اجي والطش لك امك يابن الغبية","كس امك المبعوثة يولد الملعون عرضها","انا فحل امك الشرموطة يابن حشوة الاسنان","بقعد انيك لك امك يابن الهطف يابن الشرنوطه","دفقة واحدة مني تسوى شرف اهلك كلهم","انت شوية قشطة يابن الوي يابن الديوث","كس امك اليمنية الممحونة يا نغل","بسفر كس امك الى سوريا يابن القحبة","شف فيه ابوك كذا ممحون زببه يا خنيث","بتصمل معي اليوم ولا وش يابن المتهالكة","يا نغل الاستقراطية يا ابن شلالات المياه","يا ابن الزرادية المصدية بكس امك الملعونة","والله لاهين كرامتك واشوت شرف كس امك","ترا بنيك لك امك صدقني يا منبع الدياثة","يا حشرة الاستقراطية يا ابن التنشيطية","يا لقيط المباغي يا نتاج النزوات الرخيصة","يا مسخ الطبيعة يا ديوث","يا ديوث والله لاكسر شوكة امك يابن المترهله","يابن القحبة والله لاهتك شرف امك ياصلبي","والله امك ماتت ياديوث اليوم بصلي على قبر امك العاهره","حرف زياده عطيتك دقتين خلفية قلبت لك هرموناتك وخليت الاستروجين عندك دبل اللي عند امك" ,"اقصاك ولد وحده تاكله بالمتر وتقول يارب الستر جايبتك في مربع عامود النايت كلوب" ,"انا لو ادخل بيتك بلقى طاوله استقبال وعليها سستم و حجوزات مواعيد مع خواتك تبدا من ثنعش الليل كل ويكند" ,"قسم بالله اخجل اسبك وانت كنت تحط يدك على راسك وهلتاً من اساليب الي اطلعها يا ابن العاهرة" ,"ايه خلك كذا وقت م تشوف حضره جنابي م تنبت ب شفة اعشق تعابير الخوف واليأس عليك انت خص نص يا ابن العاهرة","تبغاني اركب ظهر امك واسبي خواتك على طيز ابوك او وش يا ابن العاهرة؟" ,"وش هالكلام والهاويه الي جالس تسحب فيها نفسك والكذبه الوهميه الي جالس تمشيها علينا وعلى نفسك" ,"تعال فكر خارج الصندوق وطلع لنا عذر اقبح من هالحريمه الس سويتها تعال شوف العر الي قاعد يصير والثنى والضرب في بكارة اختك يا ابن العاهرة" ,"هيا وش تبي مني اسوي فيك ؟ انيك خالتك هذيك الي قالت عنك عار القبيله ؟" ,"حتى الشباب نقدو وناكو فعرض كسمك يا ديوث  يا ابن القحبة" ,"خلاص كس امك طريق القروب مفتوح قدامك امشي منه و سجل خروج ولا تتعذر بـ سبعين عذر يا ابن العاهره" ," لما نسال امك ؟ ليه كل العيور ذي دخلت في خشم امك تصرف و تقول ذي محاليل مو غيور" ,"خل نغير مود شوي ، احس اختك تونس بندرتا عشان يصير عنده شغف ينزل" ,"لا توطوط وترفع حسك يا ابن القحبة ترا بقوم واركب عرضك قدامك الحين" ,"انت متقن دور الحمار اكثر من الحمار نفسة يا ابن القحبة يا حيوان" ,"الحقيقة و الكوميديا السوداء يوم تعرف رونالدينيو وش كان يسوي ب حريمك قبل كل مباراة" ,"تعال يا ابن القحبة يا ساكن فسطاط الدياثة ولابس لبس الدياثة على انمى معيار خلني اربيك" ,"اقعد كذا لا ادك لك نحر امك على ارخص بلاطة استربت فيها يا ابن الزانية" ,"ياراجل نذر لا امسك امك في مراقص سكاكا سامع؟" ,"امك تسب دحومي 999 وتطقع بعد ماسوت خلطه دربحه وهي تسوق سييرا برسبكت" ,"يا ابن القحبه ب انيك فكسمك بكل اسى وازدها قسى تسمع يا ابن الزنى" ,"القحبة امك زمان , ترمي شعر عانتها على اطراف البيت يقالك تطرد الجن" ,"وحق الله يا اخو العاهره كلمتين زياده و راح ارد حالك لـ حال سبيل الجزمه الي البسها يا ديوث" ,"شفت جيري يخش ف خرق امك قلت له مضيع يالأمير ؟ قال لا ؟ هذا المخبى الجديد" ,"امك هي نفسها الي تلبس احمر وتبي ثور يلحقها عشان تتلعق في قرنه وتصير المرأة الطايرة" ,"ايام بيني وبين القحبة امك وهي صغيرة مسوية نفسها كيوط تقول السمك يع" ,"يلعن لي عرض المهرة الصغيرة اختك لو ما نكتها بس صدق يا ابن كلبتي" ,"ب انيك لك شرف اختك وعرضك على نفس السرير الي خليت سائلي المنوي فيه يتذارف في احشاء امك يا ابن العاهرة يا حشؤة الجنس يا ابن الهايتة" ,"انطق بحرف هنا وراح اغتصب لك اهلك على نفس واحد ي ابن العاهره ي ديوث" ,"تدري امك إذا طفشت وش تسوي ؟ تلبس لباس المهرج و تفتح فتحتين عند ديودها و تقولك اضغط ديدي اليمين إذا ضغطت اليمين تقولك كسره واذا ضغطت اليسار تقولك قيد" ,"رح انت وامك الي تاخذ شاليه وتقفل المسبح بالمفتاح وتحطه ب ديدها" ,
]

class AutomationManager:
    WORDS = WORDS

    def __init__(
        self,
        db: Database,
        default_delay: float,
        max_delay: float,
        max_roast_length: int,
    ):
        self.db = db
        self.default_delay = default_delay
        self.max_delay = max_delay
        self.max_roast_length = max_roast_length
        self._tasks: dict[tuple[str, int, str], asyncio.Task[Any]] = {}
        self._task_targets: dict[tuple[str, int, str], int | None] = {}
        self._hunters: dict[tuple[str, int], dict[int, str | None]] = {}

    def delay(self, account_id: str, automation_key: str | None = None) -> float:
        setting_key = (
            f"automation_delay_{automation_key}"
            if automation_key
            else "automation_delay"
        )
        try:
            raw_value = self.db.get_setting(account_id, setting_key, None)
            if raw_value in (None, ""):
                raw_value = self.db.get_setting(
                    account_id,
                    "automation_delay",
                    self.default_delay,
                )
            if raw_value in (None, ""):
                raw_value = self.default_delay
            raw = float(raw_value or 0)
        except (TypeError, ValueError):
            raw = self.default_delay
        return max(0.01, min(raw, self.max_delay))

    def typing_status_enabled(self, account_id: str) -> bool:
        return self.db.get_setting(account_id, "typing_status_enabled", "0") == "1"

    async def show_typing(self, account_id: str, chat_id: int, client: Any) -> None:
        if not self.typing_status_enabled(account_id):
            return
        send_chat_action = getattr(client, "send_chat_action", None)
        if callable(send_chat_action):
            try:
                await send_chat_action(chat_id, "typing")
                return
            except Exception:
                pass
        try:
            peer = await client.get_input_entity(chat_id)
            await client(
                functions.messages.SetTypingRequest(
                    peer=peer,
                    action=types.SendMessageTypingAction(),
                )
            )
            return
        except Exception as exc:
            log.debug("could not show typing status in chat %s: %s", chat_id, exc)
        send_typing = getattr(client, "send_typing", None)
        if callable(send_typing):
            try:
                await send_typing(chat_id)
            except Exception:
                pass

    def roast_length(self, account_id: str, automation_key: str | None = None) -> int:
        setting_key = (
            f"automation_roast_length_{automation_key}"
            if automation_key
            else "automation_roast_length"
        )
        try:
            raw = int(self.db.get_setting(account_id, setting_key, None) or 0)
        except (TypeError, ValueError):
            raw = 0
        if raw <= 0 and automation_key:
            try:
                raw = int(
                    self.db.get_setting(
                        account_id, "automation_roast_length", self.max_roast_length
                    )
                    or 0
                )
            except (TypeError, ValueError):
                raw = self.max_roast_length
        if raw <= 0:
            raw = self.max_roast_length
        return max(1, min(raw, self.max_roast_length))

    def available_words(self, account_id: str) -> list[str]:
        custom = [
            str(row["text"]).strip()
            for row in self.db.list_automation_texts(account_id)
            if str(row["text"]).strip()
        ]
        return [*WORDS, *custom]

    @staticmethod
    def roast(name: str | None, length: int) -> str:
        selected = random.sample(WORDS, min(max(1, length), len(WORDS)))
        text = " ".join(selected)
        return f"يا {name} {text}" if name else text

    def roast_for_account(
        self,
        account_id: str,
        name: str | None,
        length: int,
    ) -> str:
        words = self.available_words(account_id)
        selected = random.sample(words, min(max(1, length), len(words)))
        text = " ".join(selected)
        return f"يا {name} {text}" if name else text

    @staticmethod
    def _task_key(
        account_id: str,
        chat_id: int,
        automation_key: str | None,
    ) -> tuple[str, int, str]:
        return account_id, chat_id, automation_key or "__default__"

    def _stop_task_key(self, key: tuple[str, int, str]) -> None:
        task = self._tasks.pop(key, None)
        self._task_targets.pop(key, None)
        if task and not task.done():
            task.cancel()

    def stop(
        self,
        account_id: str,
        chat_id: int,
        automation_key: str | None = None,
    ) -> None:
        if automation_key:
            self._stop_task_key(self._task_key(account_id, chat_id, automation_key))
            return
        for key in list(self._tasks):
            if key[:2] == (account_id, chat_id):
                self._stop_task_key(key)
        self._hunters.pop((account_id, chat_id), None)

    def stop_for_user(self, account_id: str, chat_id: int, user_id: int) -> None:
        for key, target_user_id in list(self._task_targets.items()):
            if key[:2] == (account_id, chat_id) and target_user_id == user_id:
                self._stop_task_key(key)
        hunters = self._hunters.get((account_id, chat_id))
        if hunters:
            hunters.pop(user_id, None)
            if not hunters:
                self._hunters.pop((account_id, chat_id), None)

    def stop_all_for_account(self, account_id: str) -> None:
        for current_account_id, chat_id, _automation_key in list(self._tasks):
            if current_account_id == account_id:
                self._stop_task_key((current_account_id, chat_id, _automation_key))
        for current_account_id, chat_id in list(self._hunters):
            if current_account_id == account_id:
                self._hunters.pop((current_account_id, chat_id), None)

    def add_hunter(self, account_id: str, chat_id: int, user_id: int, name: str | None) -> None:
        self._hunters.setdefault((account_id, chat_id), {})[user_id] = name

    def hunter_name(self, account_id: str, chat_id: int, user_id: int) -> str | None:
        return self._hunters.get((account_id, chat_id), {}).get(user_id)

    def has_hunter(self, account_id: str, chat_id: int, user_id: int) -> bool:
        return user_id in self._hunters.get((account_id, chat_id), {})

    def start_text(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        text_func: Callable[[], str],
        reply_to: int | None = None,
        automation_key: str | None = None,
        target_user_id: int | None = None,
        reply_resolver: Callable[[], Awaitable[int | None]] | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            current_reply_to = reply_to
            while True:
                try:
                    if reply_resolver is not None:
                        resolved_reply_to = await reply_resolver()
                        if resolved_reply_to is not None:
                            current_reply_to = resolved_reply_to
                    await self.show_typing(account_id, chat_id, client)
                    await client.send_message(
                        chat_id,
                        text_func(),
                        reply_to=current_reply_to,
                    )
                except FloodWaitError as exc:
                    await asyncio.sleep(min(exc.seconds, 300))
                except asyncio.CancelledError:
                    raise
                except RPCError:
                    await asyncio.sleep(self.delay(account_id, automation_key))
                except Exception:
                    await asyncio.sleep(self.delay(account_id, automation_key))
                await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id

    def start_sticker(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        sticker: Any,
        reply_to: int | None = None,
        automation_key: str | None = None,
        target_user_id: int | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            while True:
                try:
                    await client.send_file(chat_id, sticker, reply_to=reply_to)
                except FloodWaitError as exc:
                    await asyncio.sleep(min(exc.seconds, 300))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    await asyncio.sleep(self.delay(account_id, automation_key))
                await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id

    def start_images(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        images_func: Callable[[], list[str]],
        reply_to: int | None = None,
        automation_key: str | None = None,
        target_user_id: int | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            while True:
                images = images_func()
                if not images:
                    return
                for image_path in images:
                    try:
                        await client.send_file(chat_id, image_path, reply_to=reply_to)
                    except FloodWaitError as exc:
                        await asyncio.sleep(min(exc.seconds, 300))
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        await asyncio.sleep(self.delay(account_id, automation_key))
                    await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id

    def start_image_edit(
        self,
        account_id: str,
        chat_id: int,
        client: Any,
        image_func: Callable[[], str | None],
        automation_key: str | None = None,
        target_user_id: int | None = None,
    ) -> None:
        self.stop(account_id, chat_id, automation_key)
        key = self._task_key(account_id, chat_id, automation_key)

        async def loop() -> None:
            while True:
                image_path = image_func()
                if not image_path:
                    return
                try:
                    carrier = await client.send_message(chat_id, "\u2063")
                    await client.edit_message(chat_id, carrier.id, file=image_path)
                except FloodWaitError as exc:
                    await asyncio.sleep(min(exc.seconds, 300))
                except asyncio.CancelledError:
                    raise
                except Exception:
                    try:
                        await client.send_file(chat_id, image_path)
                    except Exception:
                        await asyncio.sleep(self.delay(account_id, automation_key))
                await asyncio.sleep(self.delay(account_id, automation_key))

        self._tasks[key] = asyncio.create_task(loop())
        self._task_targets[key] = target_user_id
