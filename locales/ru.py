"""Русские строки.

Единый визуальный язык, чтобы экраны не выглядели собранными из разных ботов:

* Заголовок - <b>жирный</b>, максимум один эмодзи. Эмодзи метит экран, а не
  украшает каждую строку: когда их много, глаз перестаёт их различать.
* Сгруппированные факты - <blockquote>. Telegram рисует его вертикальной
  чертой, и это единственный дешёвый способ отделить блок от блока.
* Пояснения и второстепенное - <i>курсив</i>. Читается как сноска, а не как
  часть основного текста.
* То, что нужно ввести или скопировать - <code>.
* Строки короткие: всё это читают с телефона, где длинная строка переносится
  в неудобном месте.

ВАЖНО: строки, уходящие в callback-ответы (всплывающие подсказки) и в подписи
кнопок, обязаны быть БЕЗ разметки - Telegram там HTML не разбирает и покажет
теги как есть. Это все btn.*, error.*, а также короткие статусы вроде
`deleted`, `tracker.paused`, `gate.ok` и ошибки порога.
"""

RU: dict[str, str] = {
    # ---------------------------------------------------------------- generic
    # Кнопки и всплывашки - только текст, без тегов.
    "btn.back": "‹ Назад",
    "btn.cancel": "Отмена",
    "btn.confirm": "Подтвердить",
    "btn.menu": "🏠 Меню",
    "error.generic": "Что-то пошло не так. Попробуй ещё раз через минуту.",
    "error.throttled": "Слишком часто - подожди пару секунд.",
    "cancelled": "Отменено.",

    # ------------------------------------------------------------------ start
    "start.greeting": (
        "<b>DropHawk</b> - слежу за ценой и пишу, когда она дойдёт до твоей.\n\n"
        "<blockquote>Активных трекеров: <b>{used}</b> из <b>{limit}</b></blockquote>\n"
        "<i>Порог задаёшь ты. Я не советую, что покупать и когда.</i>"
    ),
    "start.referred": (
        "🎁 Ты пришёл по приглашению - друг получит за тебя награду, "
        "когда ты освоишься.\n\n"
        "<i>Позови своих - за друзей начисляются дни Premium: /invite</i>"
    ),
    "menu.title": "Что делаем?",
    "btn.new_tracker": "➕ Новый трекер",
    "btn.my_trackers": "📋 Мои трекеры",
    "btn.premium": "⭐ Premium",
    "btn.referral": "🎁 Пригласить друга",
    "btn.language": "🌐 Язык",

    # -------------------------------------------------------------- providers
    "provider.crypto": "💎 Криптовалюта",
    "provider.crypto.prompt": (
        "<b>Какую монету отслеживаем?</b>\n\n"
        "Выбери кнопкой ниже - или пришли тикер, если нужной нет в списке.\n\n"
        "<blockquote>Например: <code>WIF</code>, <code>SOLUSDT</code></blockquote>\n"
    ),
    "provider.gifts": "🎁 NFT-подарки Telegram",
    "provider.gifts.prompt": (
        "<b>Какую коллекцию отслеживаем?</b>\n\n"
        "Пришли название коллекции.\n\n"
        "<blockquote>Например: <code>plush-pepe</code></blockquote>\n"
    ),
    "provider.wb": "🛍 Wildberries",
    "provider.wb.prompt": (
        "<b>Какой товар отслеживаем?</b>\n\n"
        "Пришли артикул или ссылку на товар.\n\n"
        "<blockquote>Например: <code>12345678</code></blockquote>\n"
    ),
    "provider.steam": "🎮 Steam",
    "provider.steam.prompt": (
        "<b>Какую игру отслеживаем?</b>\n\n"
        "Пришли название, ID или ссылку на страницу в Steam.\n\n"
        "<blockquote>Например: <code>Cyberpunk 2077</code> "
        "или <code>1091500</code></blockquote>\n"
    ),
    "provider.steam.no_price": (
        "🎮 <b>{title}</b> - игра есть, но цены у неё нет.\n\n"
        "<blockquote>Так выглядят бесплатные игры (Dota 2, CS2), ещё не вышедшие "
        "и те, что не продаются в регионе бота.</blockquote>\n"
        "Порог ставить не от чего.\n\n"
        "<i>Пришли другую игру или нажми «Отмена».</i>"
    ),
    "provider.gog": "🕹 GOG",
    "provider.gog.prompt": (
        "<b>Какую игру отслеживаем?</b>\n\n"
        "Пришли название, ID или ссылку на страницу в GOG.\n\n"
        "<blockquote>Например: <code>Cyberpunk 2077</code> "
        "или <code>2093619782</code></blockquote>\n"
    ),
    "provider.stocks": "📈 Акции и ETF",
    "provider.stocks.prompt": (
        "<b>Какую бумагу отслеживаем?</b>\n\n"
        "Выбери кнопкой ниже - или пришли тикер либо название компании.\n\n"
        "<blockquote>Например: <code>AAPL</code>, <code>SPY</code>, "
        "<code>tesla</code></blockquote>\n"
        "<i>Вне торгов держится цена закрытия - это не сбой, биржа закрыта. "
        "Бумаги, которые торгуются в другой валюте, бот не возьмёт.</i>\n"
    ),
    "provider.stocks.no_price": (
        "📈 <b>{title}</b> - бумага есть, но цены в нужной валюте нет.\n\n"
        "<blockquote>Так выглядят листинги на зарубежных биржах: они торгуются "
        "в своей валюте, а пороги бот хранит в одной.</blockquote>\n"
        "<i>Попробуй тикер основного листинга или нажми «Отмена».</i>"
    ),
    "provider.moex": "🇷🇺 Мосбиржа",
    "provider.moex.prompt": (
        "<b>Какую бумагу отслеживаем?</b>\n\n"
        "Выбери кнопкой ниже - или пришли тикер либо название по-русски.\n\n"
        "<blockquote>Например: <code>SBER</code>, <code>газпром</code>, "
        "<code>YDEX</code></blockquote>\n"
        "<i>Всё в рублях. Вне торгов держится цена закрытия - это не сбой, "
        "биржа закрыта.</i>\n"
    ),
    "provider.moex.no_price": (
        "🇷🇺 <b>{title}</b> - бумага на борде есть, но цены пока нет.\n\n"
        "<blockquote>Так бывает с неликвидом: сделок не было ни сегодня, ни в "
        "прошлую сессию, поэтому и цены закрытия нет.</blockquote>\n"
        "<i>Попробуй другую бумагу или нажми «Отмена».</i>"
    ),
    "provider.skinport": "🔫 Skinport (CS2)",
    "provider.skinport.prompt": (
        "<b>Какой предмет отслеживаем?</b>\n\n"
        "Выбери кнопкой ниже - или пришли название: <code>ak redline</code>, "
        "<code>awp asiimov</code>.\n\n"
        "<blockquote>Износ и StatTrak\u2122 - это разные предметы с разной ценой, "
        "поэтому дальше будет выбор из вариантов.</blockquote>\n"
        "<i>Это цена площадки Skinport, а не Steam-маркета - числа расходятся. "
        "Каталог обновляется раз в час.</i>\n"
    ),
    "provider.skinport.no_price": (
        "🔫 <b>{title}</b> - предмет есть, но лотов сейчас нет.\n\n"
        "<blockquote>Никто не выставил его на продажу, поэтому и цены нет. "
        "Оценку площадки бот вместо цены не подставляет: купить по ней "
        "нельзя.</blockquote>\n"
        "<i>Возьми другой износ или нажми «Отмена».</i>"
    ),
    "provider.cbr": "💱 Курс ЦБ РФ",
    "provider.cbr.prompt": (
        "<b>Какую валюту отслеживаем?</b>\n\n"
        "Выбери кнопкой ниже - или пришли код валюты.\n\n"
        "<blockquote>Например: <code>USD</code>, <code>CNY</code></blockquote>\n"
        "<i>Это официальный курс ЦБ РФ. Он меняется раз в сутки, а не каждую "
        "минуту - здесь Premium даёт больше валют сразу, а не проверку чаще.</i>\n"
    ),
    "provider.cbr.no_price": (
        "💱 <b>{title}</b> - такой валюты в списке ЦБ нет.\n\n"
        "<blockquote>ЦБ публикует около полусотни валют, и рубль в этом списке "
        "не котируется - он сам база.</blockquote>\n"
        "<i>Пришли код другой валюты или нажми «Отмена».</i>"
    ),
    "provider.nbk": "💱 Курс НБ РК",
    "provider.nbk.prompt": (
        "<b>Какую валюту отслеживаем?</b>\n\n"
        "Выбери кнопкой ниже - или пришли код валюты.\n\n"
        "<blockquote>Например: <code>USD</code>, <code>RUB</code></blockquote>\n"
        "<i>Это официальный курс Нацбанка РК. Он меняется раз в сутки, а не "
        "каждую минуту - здесь Premium даёт больше валют сразу, а не проверку "
        "чаще.</i>\n"
    ),
    "provider.nbk.no_price": (
        "💱 <b>{title}</b> - такой валюты в списке Нацбанка нет.\n\n"
        "<blockquote>Нацбанк публикует около полусотни валют, и тенге в этом "
        "списке не котируется - он сам база.</blockquote>\n"
        "<i>Пришли код другой валюты или нажми «Отмена».</i>"
    ),
    "provider.epic": "🛒 Epic Games",
    "provider.epic.prompt": (
        "<b>Какую игру отслеживаем?</b>\n\n"
        "Пришли название или ссылку на страницу в Epic Games Store.\n\n"
        "<blockquote>Например: <code>Alan Wake 2</code> или ссылку "
        "<code>store.epicgames.com/p/cyberpunk-2077</code></blockquote>\n"
    ),
    "provider.epic.no_price": (
        "🛒 <b>{title}</b> - игра есть, но цены у неё нет.\n\n"
        "<blockquote>Так выглядят бесплатные игры, ещё не вышедшие и те, что "
        "прямо сейчас раздаются даром.</blockquote>\n"
        "Порог ставить не от чего.\n\n"
        "<i>Пришли другую игру или нажми «Отмена».</i>"
    ),
    "provider.gog.no_price": (
        "🕹 <b>{title}</b> - игра есть, но цены у неё нет.\n\n"
        "<blockquote>Так выглядят бесплатные игры и дополнения, а ещё те, что "
        "не продаются в валюте бота.</blockquote>\n"
        "Порог ставить не от чего.\n\n"
        "<i>Пришли другую игру или нажми «Отмена».</i>"
    ),

    "alert.stale": (
        "⚠️ <b>{title}</b>\n"
        "Источник перестал отдавать цену.\n\n"
        "<blockquote>Трекер цел и сработает сам, как только данные "
        "вернутся.</blockquote>\n"
        "<i>Если это надолго - удали его и освободи слот.</i>"
    ),

    "help.body": (
        "<b>Как это работает</b>\n\n"
        "Выбираешь актив и порог - дальше я сам слежу за ценой и пишу, когда "
        "порог перейдён.\n\n"
        "<blockquote>Об одном и том же дважды не пишу: трекер снова взводится "
        "только после того, как цена заметно ушла обратно.</blockquote>\n"
        "<b>Команды</b>\n"
        "<blockquote expandable>/start - меню\n"
        "/trackers - мои трекеры\n"
        "/invite - звать друзей (от {first_at} друзей идут дни Premium)\n"
        "/cancel - выйти из любого шага\n"
        "/help - этот текст</blockquote>\n"
        "<b>Лимиты</b>\n"
        "<blockquote>Бесплатно - {free} трекера, проверка раз в 15 минут\n"
        "Premium - {premium} трекеров, проверка до раза в минуту, падение в %, "
        "история цен, дайджест скидок и раздач</blockquote>\n"
        "<i>Темп задаёт источник, а не тариф: крипта - минута, магазины и биржи - "
        "минуты, курсы валют и Skinport - час. На медленных Premium даёт больше "
        "трекеров, а не скорость.</i>\n"
        "<i>Застрял на каком-то шаге? Жми /cancel.</i>"
    ),

    # ------------------------------------------------------------- fallback
    "fallback.text": (
        "🤔 Не понял эту команду.\n\n"
        "<i>Вот главное меню - оттуда доступно всё.</i>"
    ),
    "fallback.expired": "Кнопка устарела - открыл меню",

    # ----------------------------------------------------------- new tracker
    "new.choose_provider": "<b>За чем следим?</b>",
    "new.limit_reached": (
        "<b>Достигнут лимит трекеров: {limit}</b>\n\n"
        "<blockquote>Удали ненужный, поставь на паузу - "
        "или включи Premium и подними лимит.</blockquote>\n"
    ),
    "new.provider_down": (
        "😕 <b>Источник цен сейчас недоступен</b>\n\n"
        "<i>Это не твоя ошибка. Попробуй позже или выбери другую категорию.</i>"
    ),
    "new.asset_not_found": (
        "🔍 <b>Ничего не нашёл</b>\n\n"
        "Проверь написание и пришли ещё раз.\n\n"
        "<i>Или нажми «Отмена».</i>"
    ),
    "new.choose_match": (
        "🔍 По запросу «{query}» нашлось несколько.\n\n"
        "<b>Какую отслеживаем?</b>\n\n"
        "<i>Не та? Пришли название точнее.</i>"
    ),
    "new.did_you_mean": (
        "🔍 Точного совпадения нет.\n\n"
        "<b>Может, что-то из этого?</b>\n\n"
        "<i>Или пришли другое название.</i>"
    ),
    "new.asset_no_price": (
        "<b>{title}</b> - нашёл, но текущей цены нет.\n\n"
        "<i>Отслеживать нечего. Пришли что-нибудь другое или нажми «Отмена».</i>"
    ),
    "new.asset_found": (
        "<b>{title}</b>\n"
        "<blockquote>Сейчас: <b>{price}</b></blockquote>\n"
        "<b>Когда тебе написать?</b>"
    ),
    "btn.dir.below": "📉 Когда упадёт ниже",
    "btn.dir.above": "📈 Когда вырастет выше",
    "btn.dir.pct_drop": "🔻 Когда упадёт на %",
    "new.searching": "🔍 <i>Ищу «{query}»…</i>",
    "new.ask_threshold_price": (
        "<blockquote>Сейчас: <b>{price}</b></blockquote>\n"
        "<b>При какой цене написать?</b>\n\n"
        "Выбери кнопкой - или пришли своё:\n"
        "<blockquote><code>{example}</code> - точная цена\n"
        "<code>7%</code> - свой процент от текущей</blockquote>\n"
    ),
    "new.ask_threshold_pct": (
        "<blockquote>Отсчёт от текущей: <b>{price}</b></blockquote>\n"
        "<b>На сколько должна упасть цена?</b>\n\n"
        "Выбери кнопкой - или пришли свой процент, например <code>7%</code>.\n\n"
        "<i>От 1 до 99.</i>"
    ),
    "new.bad_number": (
        "Нужно число: <code>{example}</code> - цена, <code>7%</code> - процент."
    ),
    "new.percent_needs_price": (
        "Цена этого актива сейчас неизвестна, от неё нельзя отсчитать процент. "
        "Пришли пороговую цену числом."
    ),
    "new.threshold_out_of_range": "Число вне разумного диапазона. Попробуй другое.",
    "new.threshold_already_met": (
        "Это условие выполнено уже сейчас - трекер сработал бы мгновенно. "
        "Задай другой порог."
    ),
    "new.created": (
        "✅ <b>Трекер создан</b>\n\n"
        "<blockquote><b>{title}</b>\n{condition}\n"
        "Сейчас: {price}</blockquote>\n"
        "<i>Проверяю раз в {interval}. Напишу, как только порог будет "
        "перейдён.</i>"
    ),

    # -------------------------------------------------------------- conditions
    "cond.below": "Жду цену ≤ <b>{threshold}</b>",
    "cond.above": "Жду цену ≥ <b>{threshold}</b>",
    "cond.pct_drop": "Жду падение на <b>{threshold}%</b> <i>(от {base})</i>",

    # ----------------------------------------------------------------- list
    "list.empty": (
        "<b>Трекеров пока нет</b>\n\n"
        "Трекер - это «напиши мне, когда подешевеет».\n\n"
        "<blockquote>Выбираешь монету или игру → ставишь порог → "
        "дальше я сам.</blockquote>\n"
        "<i>Жми «Новый трекер» - это секунд десять.</i>"
    ),
    "list.header": "<b>Твои трекеры</b> · {used} из {limit}",
    # Каждый трекер в своей цитате: Telegram рисует её вертикальной чертой,
    # и это единственный дешёвый способ не дать строкам слипнуться в стену.
    "list.item": (
        "<blockquote><b>{title}</b>\n{condition}\n"
        "Сейчас: {price}{change}{distance}{armed}</blockquote>\n"
    ),
    "list.distance": " · <i>до порога {gap}%</i>",
    "list.change": " <i>{arrow}{change}% за сутки</i>",
    "list.flat": " <i>≈ без изменений</i>",
    "list.disarmed": "\n<i>⏳ сработал, ждёт возврата цены</i>",
    "list.no_price": "<i>нет данных</i>",
    "btn.delete": "🗑 Удалить",
    "btn.pause": "⏸ Пауза",
    "btn.resume": "▶️ Включить",
    "tracker.paused": "Трекер на паузе",
    "tracker.resumed": "Трекер снова следит",
    "deleted": "Трекер удалён",
    "delete.not_found": "Трекер не найден - возможно, уже удалён",
    "delete.confirm": (
        "🗑 <b>Удалить трекер?</b>\n\n"
        "<blockquote>{title}</blockquote>\n"
        "<i>Отменить это будет нельзя. Нужен перерыв - лучше «Пауза», "
        "настройки сохранятся.</i>"
    ),
    "btn.delete_yes": "🗑 Да, удалить",
    "btn.keep": "Оставить",

    # ---------------------------------------------------------------- alerts
    "alert.below": (
        "🔔 <b>{title}</b>\n"
        "Цена опустилась до <b>{price}</b>\n\n"
        "<blockquote>Твой порог: {threshold}</blockquote>\n"
    ),
    "alert.above": (
        "🔔 <b>{title}</b>\n"
        "Цена поднялась до <b>{price}</b>\n\n"
        "<blockquote>Твой порог: {threshold}</blockquote>\n"
    ),
    "alert.pct_drop": (
        "🔔 <b>{title}</b>\n"
        "Цена упала на <b>{pct}%</b> - до <b>{price}</b>\n\n"
        "<blockquote>Было: {base}</blockquote>\n"
    ),
    "alert.footer": "\n<i>Сработает снова, когда цена вернётся обратно.</i>",

    # --------------------------------------------------------------- premium
    "premium.pitch": (
        "⭐ <b>Premium</b>\n\n"
        "<blockquote>Трекеров: <b>{premium_limit}</b> вместо {free_limit}\n"
        "Проверка: <b>до раза в минуту</b> вместо 15\n"
        "Алерт на падение в <b>%</b> от цены\n"
        "История цен по каждому трекеру\n"
        "Ежедневный дайджест скидок Steam</blockquote>\n"
        "<i>Быстрее источника не проверит никто: курсы валют и Skinport идут "
        "часом, и там Premium - это трекеры, а не скорость.</i>\n"
        "<b>{stars} ⭐ в месяц</b>\n"
        "<i>Оплата звёздами Telegram, подписка продлевается сама.</i>"
    ),
    "premium.active": (
        "⭐ <b>Premium активен</b>\n\n"
        "<blockquote>Действует до: <b>{until}</b>\n"
        "Трекеров: {used} из {limit}</blockquote>\n"
        "<i>Спасибо, что поддерживаешь бота 🙏</i>"
    ),
    "btn.buy_premium": "⭐ Оформить за {stars}",
    "premium.invoice_title": "DropHawk Premium - месяц",
    "premium.invoice_desc": (
        "100 трекеров, проверка до раза в минуту, алерты на падение в %, "
        "история цен и дайджест скидок."
    ),
    "premium.thanks": (
        "🎉 <b>Premium активирован</b>\n\n"
        "<blockquote>Действует до: <b>{until}</b>\n"
        "Твой лимит: <b>{limit}</b> трекеров</blockquote>\n"
        "<i>Спасибо! Теперь проверяю твои цены чаще - настолько, насколько часто "
        "обновляется каждый источник.</i>"
    ),
    "premium.expired": (
        "⭐ <b>Premium закончился</b>\n\n"
        "<blockquote>Лимит вернулся к <b>{limit}</b> трекерам. Лишние "
        "поставлены на паузу - <b>ничего не удалено</b>.</blockquote>\n"
        "<i>Продлишь - всё включится обратно как было.</i>"
    ),
    "premium.restored": "\n\n<i>Возвращено из паузы: {count} трекер(ов).</i>",

    # -------------------------------------------------------------- referral
    "referral.info": (
        "🎁 <b>Приглашай друзей - меняй их на Premium</b>\n\n"
        "<blockquote>На балансе: <b>{balance}</b> 👤</blockquote>\n"
        "<b>Обменять</b>\n"
        "<blockquote>{shop}</blockquote>\n"
        "{goal}\n\n"
        "<i>Друг засчитывается, когда подпишется на канал. "
        "Баланс не сгорает - копи сколько нужно.</i>\n\n"
        "Твоя ссылка:\n{link}"
    ),
    "referral.price": "▫️ {cost} 👤 → <b>{days_text}</b> Premium",
    "referral.price_ok": "✅ {cost} 👤 → <b>{days_text}</b> Premium",
    "referral.to_next": "<i>До следующего обмена: ещё <b>{left}</b> 👤 (+{days_text})</i>",
    "referral.all_affordable": "<i>Хватает на любой обмен - выбирай 👇</i>",
    "referral.not_enough": "Не хватает {left} друзей",
    "referral.offer_gone": "Это предложение больше не действует",
    "referral.bought_toast": "Обменяно!",
    "referral.bought": (
        "🎉 <b>Обмен прошёл</b>\n\n"
        "<blockquote>Начислено: <b>{days_text}</b> Premium\n"
        "Действует до: <b>{until}</b>\n"
        "Остаток: <b>{balance}</b> 👤</blockquote>\n"
        "<i>Подписка уже активна - делать ничего не нужно.</i>"
    ),
    "btn.ref_buy": "Обменять {cost} 👤 → {days} дн.",
    "btn.ref_locked": "🔒 {cost} 👤 → {days} дн.",
    "btn.share": "📤 Поделиться ссылкой",
    "referral.share_text": "Слежу за ценами через этого бота - алерт приходит сразу:",

    # -------------------------------------------------------------- language
    "lang.choose": "<b>Выбери язык</b>",
    "lang.set": "Готово, язык переключён",


    # --------------------------------------------------------------- history
    "btn.history": "📈 История",
    "history.not_enough": (
        "📈 <b>{title}</b>\n\n"
        "<i>Данных пока мало - история появится, когда наберётся несколько "
        "замеров цены.</i>"
    ),
    "history.body": (
        "📈 <b>{title}</b>\n\n"
        "<blockquote><code>{chart}</code></blockquote>\n"
        "<blockquote>Сейчас: <b>{now}</b>  {arrow} {change}%\n"
        "Минимум: {low}\nМаксимум: {high}</blockquote>\n"
        "<i>За {hours} ч · {points} замеров</i>"
    ),
    "history.premium_only": (
        "📈 <b>История цен - функция Premium</b>\n\n"
        "<blockquote>Данные копятся для всех с момента создания трекера, так что "
        "график будет полным сразу после подключения.</blockquote>\n"
    ),
    "list.paused": "\n<i>⏸ на паузе</i>",

    # ------------------------------------------------------------------ gate
    "gate.required": (
        "🔒 <b>Нужна подписка на канал</b>\n\n"
        "Подпишись и нажми «Я подписался» - после этого всё откроется.\n\n"
        "<i>Это разовая проверка, больше спрашивать не буду.</i>"
    ),
    "gate.not_yet": "Пока не вижу подписки. Подпишись и нажми ещё раз",
    "gate.ok": "Готово, спасибо!",
    "btn.subscribe": "📢 Подписаться",
    "btn.sub_check": "✅ Я подписался",

    # ---------------------------------------------------- referral qualification
    "referral.new_joined": (
        "🎉 <b>Новый друг по твоей ссылке!</b>\n\n"
        "<blockquote>На балансе: <b>{balance}</b> 👤\n"
        "Ожидают: <b>{pending}</b></blockquote>\n"
        "<i>Засчитаю его, как только он подпишется на канал.</i>"
    ),
    "referral.confirmed": (
        "✅ <b>Друзей подтверждено: +{added}</b>\n\n"
        "<blockquote>На балансе: <b>{balance}</b> 👤</blockquote>\n"
        "<i>Обменять на Premium - /invite</i>"
    ),
    "referral.pending": "\n<i>Ожидают подтверждения: {pending}</i>",

    # -------------------------------------------------------------- broadcast
    "bc.ask": (
        "📣 <b>Рассылка</b>\n\n"
        "Пришли сообщение - оно уйдёт всем как есть, с форматированием, "
        "фото и кнопками.\n\n"
        "<i>Выйти - /cancel</i>"
    ),
    "bc.preview": (
        "📣 <b>Проверь перед отправкой</b>\n\n"
        "<blockquote>Получателей: <b>{count}</b>\n"
        "Примерное время: ~{minutes} мин</blockquote>\n"
    ),
    "bc.running": "Рассылка уже идёт",
    "bc.started": "📣 <b>Рассылка запущена…</b>",
    "bc.progress": (
        "📣 <b>Идёт рассылка</b>\n\n"
        "<blockquote>Отправлено: <b>{done}</b> из {total}\n"
        "Заблокировали: {blocked}</blockquote>\n"
    ),
    "bc.done": (
        "✅ <b>Рассылка завершена</b>\n\n"
        "<blockquote>Доставлено: <b>{sent}</b>\n"
        "Заблокировали: {blocked}\n"
        "Не удалось: {failed}\n"
        "Заняло: {elapsed} с</blockquote>\n"
    ),
    "bc.cancelled": "Рассылка остановлена",
    "btn.bc_send": "📣 Отправить",
    "btn.bc_stop": "⏹ Остановить",

    # ------------------------------------------------------------------ edit
    "btn.edit": "✏️ Изменить порог",
    "edit.ask_price": (
        "✏️ <b>{title}</b>\n"
        "<blockquote>Сейчас: <b>{price}</b>\n"
        "Текущий порог: {threshold}</blockquote>\n"
        "<b>Новый порог?</b>\n\n"
        "<i>Выбери кнопкой или пришли своё: цену числом либо процент "
        "вида <code>7%</code>.</i>"
    ),
    "edit.ask_pct": (
        "✏️ <b>{title}</b>\n"
        "<blockquote>Сейчас: <b>{price}</b>\n"
        "Текущий порог: {threshold}%</blockquote>\n"
        "<b>Новый процент?</b>\n\n"
        "<i>Выбери кнопкой или пришли своё число от 1 до 99.</i>"
    ),
    "edit.done": "✅ <b>Порог обновлён:</b> {threshold}",
    "edit.failed": "Не получилось обновить порог. Попробуй ещё раз.",

    # ---------------------------------------------------------------- digest
    "digest.header": "🔥 <b>Скидки дня</b> · {store} · {count} шт.\n\n",
    "digest.header.free": "🎁 <b>Раздают бесплатно</b> · {store} · {count} шт.\n\n",
    "digest.free": "бесплатно",
    "digest.until": "до {date}",
    "digest.item": (
        "<b><a href=\"{url}\">{name}</a></b>\n"
        "-{discount}% · <b>{price}</b>{old}"
    ),
    "digest.settings": (
        "🔥 <b>Дайджест скидок</b>\n\n"
        "<blockquote>Статус: <b>{status}</b>\n"
        "Порог скидки: от <b>{min_discount}%</b></blockquote>\n"
        "<i>Раз в день пришлю новые скидки Steam глубже выбранного порога. "
        "Одну и ту же игру дважды не покажу.</i>"
    ),
    "digest.on": "включён",
    "digest.off": "выключен",
    "digest.premium_only": (
        "🔥 <b>Дайджест скидок - функция Premium</b>\n\n"
        "<blockquote>Каждое утро - подборка новых скидок Steam глубже твоего "
        "порога, без повторов.</blockquote>\n"
    ),
    "btn.digest": "🔥 Дайджест скидок",
    "btn.digest_on": "🔔 Включить",
    "btn.digest_off": "🔕 Выключить",
    "btn.digest_min": "от {value}%",

    # ----------------------------------------------------------------- admin
    "admin.stats": (
        "📊 <b>Статистика</b>\n\n"
        "<b>Пользователи</b>\n"
        "<blockquote>Всего: <b>{users}</b> · активных: {active_users} · "
        "заблокировали: {blocked}\n"
        "Новых сегодня: <b>{new_today}</b> · за неделю: {new_week}\n"
        "Заходили за сутки: <b>{seen_day}</b> · за неделю: {seen_week}</blockquote>\n"
        "<b>Деньги</b>\n"
        "<blockquote>Подписок: <b>{premium}</b> · платили: {payers} "
        "({payments} платежей)\n"
        "Конверсия: <b>{conversion}%</b>\n"
        "Всего: <b>{stars_earned} ⭐</b> ≈ ${usd_earned}\n"
        "За 30 дней: {stars_month} ⭐</blockquote>\n"
        "<b>Трекеры</b>\n"
        "<blockquote>Активных: <b>{trackers}</b> · на паузе: {trackers_paused}\n"
        "Сработало за сутки: <b>{triggered_day}</b>\n"
        "Активация: <b>{activation}%</b> ({users_with_trackers} с трекерами)\n"
        "В среднем на человека: {trackers_per_user}\n"
        "Активов: {assets} · <b>без цены: {assets_stale}</b></blockquote>\n"
        "<b>Рефералы</b>\n"
        "<blockquote>Подтверждено: <b>{referrals}</b> · "
        "ожидают: {referrals_pending}</blockquote>\n"
    ),
    "admin.top_assets": "\n<b>Топ активов</b>\n<blockquote>{rows}</blockquote>\n",

    "admin.panel": (
        "🛠 <b>Панель управления</b>\n\n"
        "<blockquote>Статистика - цифры за всё время\n"
        "Здоровье - что происходит прямо сейчас\n"
        "Пользователь - карточка и выдача Premium\n"
        "Рассылка - сообщение всем</blockquote>\n"
    ),
    "btn.adm_stats": "📊 Статистика",
    "btn.adm_health": "🩺 Здоровье",
    "btn.adm_user": "👤 Пользователь",
    "btn.adm_bc": "📣 Рассылка",
    "btn.adm_refresh": "🔄 Обновить",
    "btn.adm_panel": "‹ В панель",
    "btn.adm_grant": "+{days} дн.",
    "btn.adm_revoke": "⛔ Снять Premium",

    "admin.health": (
        "🩺 <b>Здоровье системы</b>\n\n"
        "<b>Источники цен</b>\n"
        "<blockquote>{providers}</blockquote>\n"
        "<b>Процесс</b>\n"
        "<blockquote>Аптайм: <b>{uptime}</b>\n"
        "Очередь отправки: <b>{queue}</b>\n"
        "База: {db} МБ\n"
        "Вертикали: {enabled}</blockquote>\n"
        "<i>Очередь больше нуля надолго - значит упираемся в лимит Telegram.</i>"
    ),
    "admin.health_provider": (
        "{mark} <b>{provider}</b> - активов {assets}, без цены {failing}\n"
        "    обновлено: {newest}"
    ),
    "admin.health_idle": "Ни одного отслеживаемого актива.",

    "admin.user_ask": (
        "👤 <b>Поиск пользователя</b>\n\n"
        "Пришли его Telegram ID числом.\n\n"
        "<i>ID виден в карточке платежа или в логах.</i>"
    ),
    "admin.user_bad_id": "Нужен ID числом. Например: <code>123456789</code>",
    "admin.user_not_found": "Пользователь <code>{user_id}</code> в базе не найден.",
    "admin.user_gone": "Пользователь пропал из базы",
    "admin.user_card": (
        "👤 <b>Пользователь</b> <code>{user_id}</code>\n\n"
        "<blockquote>Статус: <b>{status}</b> · язык: {lang_code}\n"
        "Подписка: <b>{premium}</b></blockquote>\n"
        "<blockquote>Трекеров: <b>{trackers}</b> · на паузе: {paused}\n"
        "Бонусных слотов: {bonus}</blockquote>\n"
        "<blockquote>Рефералов: <b>{referrals}</b> · ожидают: {referrals_pending}\n"
        "Оплатил: <b>{stars} ⭐</b> ({payments} платежей)</blockquote>\n"
    ),
    "admin.user_active": "активен",
    "admin.user_blocked": "заблокировал бота",
    "admin.user_free": "нет",
    "admin.user_premium_until": "Premium до {until}",
    "admin.granted": "Начислено {days} дн. Premium",
    "admin.revoked": "Premium снят",
    "admin.nothing_to_do": "Ничего не изменилось",


    "premium.gifted": (
        "🎁 <b>Тебе начислен Premium: {days} дн.</b>\n\n"
        "<blockquote>Действует до: <b>{until}</b></blockquote>\n"
        "<i>Подарок от команды бота - делать ничего не нужно.</i>"
    ),
}
