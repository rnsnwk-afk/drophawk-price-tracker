"""English strings.

Same visual language as `ru.py`, screen for screen - see its docstring for the
rules. In short: bold heading with at most one emoji, <blockquote> for grouped
facts, <i> for asides, <code> for anything the user types, short lines.

The same caveat applies: strings that end up in callback answers or on button
labels must carry NO markup, because Telegram does not parse HTML there and
would show the tags verbatim.
"""

EN: dict[str, str] = {
    # ---------------------------------------------------------------- generic
    "btn.back": "‹ Back",
    "btn.cancel": "Cancel",
    "btn.confirm": "Confirm",
    "btn.menu": "🏠 Menu",
    "error.generic": "Something went wrong. Try again in a minute.",
    "error.throttled": "Too fast - give it a couple of seconds.",
    "cancelled": "Cancelled.",

    # ------------------------------------------------------------------ start
    "start.greeting": (
        "<b>DropHawk</b> - I watch a price and ping you when it hits yours.\n\n"
        "<blockquote>Active trackers: <b>{used}</b> of <b>{limit}</b></blockquote>\n"
        "<i>You set the threshold. I don't tell you what to buy, or when.</i>"
    ),
    "start.referred": (
        "🎁 You joined through an invite - your friend gets the credit once "
        "you settle in.\n\n"
        "<i>Invite your own and earn Premium days: /invite</i>"
    ),
    "menu.title": "What next?",
    "btn.new_tracker": "➕ New tracker",
    "btn.my_trackers": "📋 My trackers",
    "btn.premium": "⭐ Premium",
    "btn.referral": "🎁 Invite a friend",
    "btn.language": "🌐 Language",

    # -------------------------------------------------------------- providers
    "provider.crypto": "💎 Crypto",
    "provider.crypto.prompt": (
        "<b>Which coin are we watching?</b>\n\n"
        "Pick one below - or send a ticker if yours isn't listed.\n\n"
        "<blockquote>For example: <code>WIF</code>, <code>SOLUSDT</code></blockquote>\n"
    ),
    "provider.gifts": "🎁 Telegram NFT gifts",
    "provider.gifts.prompt": (
        "<b>Which collection are we watching?</b>\n\n"
        "Send the collection name.\n\n"
        "<blockquote>For example: <code>plush-pepe</code></blockquote>\n"
    ),
    "provider.wb": "🛍 Wildberries",
    "provider.wb.prompt": (
        "<b>Which product are we watching?</b>\n\n"
        "Send its article number or a link.\n\n"
        "<blockquote>For example: <code>12345678</code></blockquote>\n"
    ),
    "provider.steam": "🎮 Steam",
    "provider.steam.prompt": (
        "<b>Which game are we watching?</b>\n\n"
        "Send a title, an app ID, or a Steam store link.\n\n"
        "<blockquote>For example: <code>Cyberpunk 2077</code> "
        "or <code>1091500</code></blockquote>\n"
    ),
    "provider.steam.no_price": (
        "🎮 <b>{title}</b> - the game exists, but it has no price.\n\n"
        "<blockquote>That's how free-to-play games (Dota 2, CS2) look, along "
        "with unreleased ones and anything not sold in the bot's region."
        "</blockquote>\n"
        "There's nothing to set a threshold against.\n\n"
        "<i>Send another game, or tap Cancel.</i>"
    ),
    "provider.gog": "🕹 GOG",
    "provider.gog.prompt": (
        "<b>Which game are we watching?</b>\n\n"
        "Send a title, a product ID, or a GOG store link.\n\n"
        "<blockquote>For example: <code>Cyberpunk 2077</code> "
        "or <code>2093619782</code></blockquote>\n"
    ),
    "provider.stocks": "📈 Stocks & ETFs",
    "provider.stocks.prompt": (
        "<b>Which listing are we watching?</b>\n\n"
        "Tap one below - or send a ticker or a company name.\n\n"
        "<blockquote>For example: <code>AAPL</code>, <code>SPY</code>, "
        "<code>tesla</code></blockquote>\n"
        "<i>Outside trading hours the last close stays put - that's the market "
        "being shut, not a fault. Listings priced in another currency are not "
        "taken.</i>\n"
    ),
    "provider.stocks.no_price": (
        "📈 <b>{title}</b> - the listing exists, but not in the right currency.\n\n"
        "<blockquote>That's how foreign listings look: they trade in their own "
        "currency, and thresholds here are kept in one.</blockquote>\n"
        "<i>Try the primary listing's ticker, or tap Cancel.</i>"
    ),
    "provider.moex": "🇷🇺 Moscow Exchange",
    "provider.moex.prompt": (
        "<b>Which listing are we watching?</b>\n\n"
        "Tap one below - or send a ticker or a Russian company name.\n\n"
        "<blockquote>For example: <code>SBER</code>, <code>газпром</code>, "
        "<code>YDEX</code></blockquote>\n"
        "<i>Everything here is in roubles. Outside trading hours the last close "
        "stays put - that's the market being shut, not a fault.</i>\n"
    ),
    "provider.moex.no_price": (
        "🇷🇺 <b>{title}</b> - the listing is on the board, but has no price yet.\n\n"
        "<blockquote>That happens with illiquid names: nothing traded today or "
        "in the previous session, so there is no close to show either.</blockquote>\n"
        "<i>Try another listing, or tap Cancel.</i>"
    ),
    "provider.skinport": "🔫 Skinport (CS2)",
    "provider.skinport.prompt": (
        "<b>Which item are we watching?</b>\n\n"
        "Tap one below - or send a name: <code>ak redline</code>, "
        "<code>awp asiimov</code>.\n\n"
        "<blockquote>Wear and StatTrak\u2122 are separate items at separate "
        "prices, so you'll get a choice next.</blockquote>\n"
        "<i>This is the Skinport marketplace price, not the Steam market - they "
        "disagree. The catalogue refreshes hourly.</i>\n"
    ),
    "provider.skinport.no_price": (
        "🔫 <b>{title}</b> - the item exists, but nothing is listed.\n\n"
        "<blockquote>Nobody has it up for sale right now, so there is no price. "
        "The marketplace's own estimate is not substituted for one: you cannot "
        "buy at it.</blockquote>\n"
        "<i>Try another wear, or tap Cancel.</i>"
    ),
    "provider.cbr": "💱 Bank of Russia rate",
    "provider.cbr.prompt": (
        "<b>Which currency are we watching?</b>\n\n"
        "Tap one below - or send a currency code.\n\n"
        "<blockquote>For example: <code>USD</code>, <code>CNY</code></blockquote>\n"
        "<i>This is the Bank of Russia's official rate. It changes once a day, "
        "not every minute - Premium buys you more currencies at once here, not "
        "faster checks.</i>\n"
    ),
    "provider.cbr.no_price": (
        "💱 <b>{title}</b> - that currency is not on the Bank of Russia's list.\n\n"
        "<blockquote>It publishes around fifty currencies, and the rouble is not "
        "one of them - it is the base.</blockquote>\n"
        "<i>Send another currency code, or tap Cancel.</i>"
    ),
    "provider.nbk": "💱 Bank of Kazakhstan rate",
    "provider.nbk.prompt": (
        "<b>Which currency are we watching?</b>\n\n"
        "Tap one below - or send a currency code.\n\n"
        "<blockquote>For example: <code>USD</code>, <code>RUB</code></blockquote>\n"
        "<i>This is the National Bank of Kazakhstan's official rate. It changes "
        "once a day, not every minute - Premium buys you more currencies at "
        "once here, not faster checks.</i>\n"
    ),
    "provider.nbk.no_price": (
        "💱 <b>{title}</b> - that currency is not on the National Bank's list.\n\n"
        "<blockquote>It publishes around fifty currencies, and the tenge is not "
        "one of them - it is the base.</blockquote>\n"
        "<i>Send another currency code, or tap Cancel.</i>"
    ),
    "provider.epic": "🛒 Epic Games",
    "provider.epic.prompt": (
        "<b>Which game are we watching?</b>\n\n"
        "Send a title or an Epic Games Store link.\n\n"
        "<blockquote>For example: <code>Alan Wake 2</code> or "
        "<code>store.epicgames.com/p/cyberpunk-2077</code></blockquote>\n"
    ),
    "provider.epic.no_price": (
        "🛒 <b>{title}</b> - the game exists, but it has no price.\n\n"
        "<blockquote>That's how free-to-play games look, along with unreleased "
        "ones and anything being given away this week.</blockquote>\n"
        "There's nothing to set a threshold against.\n\n"
        "<i>Send another game, or tap Cancel.</i>"
    ),
    "provider.gog.no_price": (
        "🕹 <b>{title}</b> - the game exists, but it has no price.\n\n"
        "<blockquote>That's how free games and free DLC look, along with "
        "anything not sold in the bot's currency.</blockquote>\n"
        "There's nothing to set a threshold against.\n\n"
        "<i>Send another game, or tap Cancel.</i>"
    ),

    "alert.stale": (
        "⚠️ <b>{title}</b>\n"
        "The price source stopped answering.\n\n"
        "<blockquote>The tracker is intact and will fire on its own once data "
        "comes back.</blockquote>\n"
        "<i>If it stays broken, delete it to free the slot.</i>"
    ),

    "help.body": (
        "<b>How this works</b>\n\n"
        "Pick an asset and a threshold - from there I watch the price and "
        "message you when it crosses.\n\n"
        "<blockquote>I won't repeat myself: a tracker only re-arms once the "
        "price has moved clearly back the other way.</blockquote>\n"
        "<b>Commands</b>\n"
        "<blockquote expandable>/start - menu\n"
        "/trackers - my trackers\n"
        "/invite - invite friends ({first_at}+ friends earns Premium days)\n"
        "/cancel - leave any step\n"
        "/help - this text</blockquote>\n"
        "<b>Limits</b>\n"
        "<blockquote>Free - {free} trackers, checked every 15 minutes\n"
        "Premium - {premium} trackers, checked as often as every minute, percent-drop "
        "alerts, price history, and the deals and giveaways digest</blockquote>\n"
        "<i>The source sets the pace, not the plan: crypto is a minute, stores and "
        "exchanges are minutes, FX rates and Skinport are an hour. On the slow "
        "ones Premium buys more trackers, not more speed.</i>\n"
        "<i>Stuck on a step? Hit /cancel.</i>"
    ),

    # ------------------------------------------------------------- fallback
    "fallback.text": (
        "🤔 I didn't get that.\n\n"
        "<i>Here's the main menu - everything starts there.</i>"
    ),
    "fallback.expired": "That button expired - opening the menu",

    # ----------------------------------------------------------- new tracker
    "new.choose_provider": "<b>What are we watching?</b>",
    "new.limit_reached": (
        "<b>Tracker limit reached: {limit}</b>\n\n"
        "<blockquote>Delete one, pause one - or go Premium and raise the "
        "limit.</blockquote>\n"
    ),
    "new.provider_down": (
        "😕 <b>The price source is unavailable right now</b>\n\n"
        "<i>Not your mistake. Try later, or pick another category.</i>"
    ),
    "new.asset_not_found": (
        "🔍 <b>Found nothing</b>\n\n"
        "Check the spelling and send it again.\n\n"
        "<i>Or tap Cancel.</i>"
    ),
    "new.choose_match": (
        "🔍 “{query}” matches a few things.\n\n"
        "<b>Which one are we watching?</b>\n\n"
        "<i>None of these? Send a more specific name.</i>"
    ),
    "new.did_you_mean": (
        "🔍 No exact match.\n\n"
        "<b>Did you mean one of these?</b>\n\n"
        "<i>Or send a different name.</i>"
    ),
    "new.asset_no_price": (
        "<b>{title}</b> - found it, but there's no current price.\n\n"
        "<i>Nothing to track. Send something else, or tap Cancel.</i>"
    ),
    "new.asset_found": (
        "<b>{title}</b>\n"
        "<blockquote>Now: <b>{price}</b></blockquote>\n"
        "<b>When should I ping you?</b>"
    ),
    "btn.dir.below": "📉 When it drops below",
    "btn.dir.above": "📈 When it rises above",
    "btn.dir.pct_drop": "🔻 When it drops by %",
    "new.searching": "🔍 <i>Looking up “{query}”…</i>",
    "new.ask_threshold_price": (
        "<blockquote>Now: <b>{price}</b></blockquote>\n"
        "<b>At what price should I ping you?</b>\n\n"
        "Pick one below - or send your own:\n"
        "<blockquote><code>{example}</code> - an exact price\n"
        "<code>7%</code> - your own percentage off the current price</blockquote>\n"
    ),
    "new.ask_threshold_pct": (
        "<blockquote>Measured from: <b>{price}</b></blockquote>\n"
        "<b>How far should it drop?</b>\n\n"
        "Pick one below - or send your own percentage, say <code>7%</code>.\n\n"
        "<i>From 1 to 99.</i>"
    ),
    "new.bad_number": (
        "I need a number: <code>{example}</code> for a price, "
        "<code>7%</code> for a percentage."
    ),
    "new.percent_needs_price": (
        "There's no current price for this asset, so a percentage has nothing "
        "to measure against. Send a threshold price as a number."
    ),
    "new.threshold_out_of_range": "That number is outside a sane range. Try another.",
    "new.threshold_already_met": (
        "That condition is already true - the tracker would fire instantly. "
        "Pick a different threshold."
    ),
    "new.created": (
        "✅ <b>Tracker created</b>\n\n"
        "<blockquote><b>{title}</b>\n{condition}\n"
        "Now: {price}</blockquote>\n"
        "<i>Checked every {interval}. I'll message you the moment it "
        "crosses.</i>"
    ),

    # -------------------------------------------------------------- conditions
    "cond.below": "Waiting for ≤ <b>{threshold}</b>",
    "cond.above": "Waiting for ≥ <b>{threshold}</b>",
    "cond.pct_drop": "Waiting for a <b>{threshold}%</b> drop <i>(from {base})</i>",

    # ----------------------------------------------------------------- list
    "list.empty": (
        "<b>No trackers yet</b>\n\n"
        "A tracker is a “tell me when this gets cheaper”.\n\n"
        "<blockquote>Pick a coin or a game → set a threshold → "
        "I take it from there.</blockquote>\n"
        "<i>Tap New tracker - it takes about ten seconds.</i>"
    ),
    "list.header": "<b>Your trackers</b> · {used} of {limit}",
    "list.item": (
        "<blockquote><b>{title}</b>\n{condition}\n"
        "Now: {price}{change}{distance}{armed}</blockquote>\n"
    ),
    "list.distance": " · <i>{gap}% to go</i>",
    "list.change": " <i>{arrow}{change}% today</i>",
    "list.flat": " <i>≈ flat</i>",
    "list.disarmed": "\n<i>⏳ fired, waiting for the price to come back</i>",
    "list.no_price": "<i>no data</i>",
    "btn.delete": "🗑 Delete",
    "btn.pause": "⏸ Pause",
    "btn.resume": "▶️ Resume",
    "tracker.paused": "Tracker paused",
    "tracker.resumed": "Tracker is watching again",
    "deleted": "Tracker deleted",
    "delete.not_found": "Tracker not found - it may already be gone",
    "delete.confirm": (
        "🗑 <b>Delete this tracker?</b>\n\n"
        "<blockquote>{title}</blockquote>\n"
        "<i>This can't be undone. If you just want a break, use Pause - the "
        "setup is kept.</i>"
    ),
    "btn.delete_yes": "🗑 Yes, delete",
    "btn.keep": "Keep it",

    # ---------------------------------------------------------------- alerts
    "alert.below": (
        "🔔 <b>{title}</b>\n"
        "Price dropped to <b>{price}</b>\n\n"
        "<blockquote>Your threshold: {threshold}</blockquote>\n"
    ),
    "alert.above": (
        "🔔 <b>{title}</b>\n"
        "Price rose to <b>{price}</b>\n\n"
        "<blockquote>Your threshold: {threshold}</blockquote>\n"
    ),
    "alert.pct_drop": (
        "🔔 <b>{title}</b>\n"
        "Price fell <b>{pct}%</b> - down to <b>{price}</b>\n\n"
        "<blockquote>Was: {base}</blockquote>\n"
    ),
    "alert.footer": "\n<i>It'll fire again once the price comes back.</i>",

    # --------------------------------------------------------------- premium
    "premium.pitch": (
        "⭐ <b>Premium</b>\n\n"
        "<blockquote>Trackers: <b>{premium_limit}</b> instead of {free_limit}\n"
        "Checked: <b>as often as every minute</b> instead of 15\n"
        "Percent-drop alerts\n"
        "Price history per tracker\n"
        "Daily Steam deals digest</blockquote>\n"
        "<i>Nothing checks faster than its source: FX rates and Skinport run "
        "hourly, and there Premium means trackers, not speed.</i>\n"
        "<b>{stars} ⭐ per month</b>\n"
        "<i>Paid in Telegram Stars, renews on its own.</i>"
    ),
    "premium.active": (
        "⭐ <b>Premium is active</b>\n\n"
        "<blockquote>Valid until: <b>{until}</b>\n"
        "Trackers: {used} of {limit}</blockquote>\n"
        "<i>Thanks for supporting the bot 🙏</i>"
    ),
    "btn.buy_premium": "⭐ Subscribe for {stars}",
    "premium.invoice_title": "DropHawk Premium - one month",
    "premium.invoice_desc": (
        "100 trackers, checked as often as every minute, percent-drop alerts, price "
        "history and the deals digest."
    ),
    "premium.thanks": (
        "🎉 <b>Premium activated</b>\n\n"
        "<blockquote>Valid until: <b>{until}</b>\n"
        "Your limit: <b>{limit}</b> trackers</blockquote>\n"
        "<i>Thank you! I'm checking your prices more often now - as often as each "
        "source actually updates.</i>"
    ),
    "premium.expired": (
        "⭐ <b>Premium has ended</b>\n\n"
        "<blockquote>Your limit is back to <b>{limit}</b> trackers. The extras "
        "are paused - <b>nothing was deleted</b>.</blockquote>\n"
        "<i>Renew and everything switches back on exactly as it was.</i>"
    ),
    "premium.restored": "\n\n<i>Brought back from pause: {count} tracker(s).</i>",

    # -------------------------------------------------------------- referral
    "referral.info": (
        "🎁 <b>Invite friends, trade them for Premium</b>\n\n"
        "<blockquote>Balance: <b>{balance}</b> 👤</blockquote>\n"
        "<b>Trade in</b>\n"
        "<blockquote>{shop}</blockquote>\n"
        "{goal}\n\n"
        "<i>A friend counts once they subscribe to the channel. The balance "
        "never expires - save up as long as you like.</i>\n\n"
        "Your link:\n{link}"
    ),
    "referral.price": "▫️ {cost} 👤 → <b>{days_text}</b> Premium",
    "referral.price_ok": "✅ {cost} 👤 → <b>{days_text}</b> Premium",
    "referral.to_next": "<i>Next trade in <b>{left}</b> more 👤 (+{days_text})</i>",
    "referral.all_affordable": "<i>You can afford any trade - pick one 👇</i>",
    "referral.not_enough": "You need {left} more friends",
    "referral.offer_gone": "That offer is no longer available",
    "referral.bought_toast": "Traded!",
    "referral.bought": (
        "🎉 <b>Trade complete</b>\n\n"
        "<blockquote>Credited: <b>{days_text}</b> of Premium\n"
        "Valid until: <b>{until}</b>\n"
        "Left: <b>{balance}</b> 👤</blockquote>\n"
        "<i>Your subscription is already active - nothing to do.</i>"
    ),
    "btn.ref_buy": "Trade {cost} 👤 → {days}d",
    "btn.ref_locked": "🔒 {cost} 👤 → {days}d",
    "btn.share": "📤 Share link",
    "referral.share_text": "I track prices with this bot - alerts land instantly:",

    # -------------------------------------------------------------- language
    "lang.choose": "<b>Choose a language</b>",
    "lang.set": "Done, language switched",


    # --------------------------------------------------------------- history
    "btn.history": "📈 History",
    "history.not_enough": (
        "📈 <b>{title}</b>\n\n"
        "<i>Not enough data yet - history shows up once a few price readings "
        "have accumulated.</i>"
    ),
    "history.body": (
        "📈 <b>{title}</b>\n\n"
        "<blockquote><code>{chart}</code></blockquote>\n"
        "<blockquote>Now: <b>{now}</b>  {arrow} {change}%\n"
        "Low: {low}\nHigh: {high}</blockquote>\n"
        "<i>Over {hours}h · {points} readings</i>"
    ),
    "history.premium_only": (
        "📈 <b>Price history is a Premium feature</b>\n\n"
        "<blockquote>Data is collected for everyone from the moment a tracker "
        "exists, so the chart is complete the second you subscribe.</blockquote>\n"
    ),
    "list.paused": "\n<i>⏸ paused</i>",

    # ------------------------------------------------------------------ gate
    "gate.required": (
        "🔒 <b>Channel subscription required</b>\n\n"
        "Subscribe, then tap “I subscribed” - everything opens up after that.\n\n"
        "<i>One-time check, I won't ask again.</i>"
    ),
    "gate.not_yet": "I don't see the subscription yet. Subscribe and tap again",
    "gate.ok": "All set, thanks!",
    "btn.subscribe": "📢 Subscribe",
    "btn.sub_check": "✅ I subscribed",

    # ---------------------------------------------------- referral qualification
    "referral.new_joined": (
        "🎉 <b>A new friend joined through your link!</b>\n\n"
        "<blockquote>Balance: <b>{balance}</b> 👤\n"
        "Pending: <b>{pending}</b></blockquote>\n"
        "<i>They'll count as soon as they subscribe to the channel.</i>"
    ),
    "referral.confirmed": (
        "✅ <b>Friends confirmed: +{added}</b>\n\n"
        "<blockquote>Balance: <b>{balance}</b> 👤</blockquote>\n"
        "<i>Trade them for Premium - /invite</i>"
    ),
    "referral.pending": "\n<i>Awaiting confirmation: {pending}</i>",

    # -------------------------------------------------------------- broadcast
    "bc.ask": (
        "📣 <b>Broadcast</b>\n\n"
        "Send the message - it goes out exactly as written, with formatting, "
        "photos and buttons.\n\n"
        "<i>Back out with /cancel</i>"
    ),
    "bc.preview": (
        "📣 <b>Check before sending</b>\n\n"
        "<blockquote>Recipients: <b>{count}</b>\n"
        "Rough time: ~{minutes} min</blockquote>\n"
    ),
    "bc.running": "A broadcast is already running",
    "bc.started": "📣 <b>Broadcast started…</b>",
    "bc.progress": (
        "📣 <b>Broadcasting</b>\n\n"
        "<blockquote>Sent: <b>{done}</b> of {total}\n"
        "Blocked: {blocked}</blockquote>\n"
    ),
    "bc.done": (
        "✅ <b>Broadcast finished</b>\n\n"
        "<blockquote>Delivered: <b>{sent}</b>\n"
        "Blocked: {blocked}\n"
        "Failed: {failed}\n"
        "Took: {elapsed}s</blockquote>\n"
    ),
    "bc.cancelled": "Broadcast stopped",
    "btn.bc_send": "📣 Send",
    "btn.bc_stop": "⏹ Stop",

    # ------------------------------------------------------------------ edit
    "btn.edit": "✏️ Edit threshold",
    "edit.ask_price": (
        "✏️ <b>{title}</b>\n"
        "<blockquote>Now: <b>{price}</b>\n"
        "Current threshold: {threshold}</blockquote>\n"
        "<b>New threshold?</b>\n\n"
        "<i>Pick one below, or send your own: a price as a number, or a "
        "percentage like <code>7%</code>.</i>"
    ),
    "edit.ask_pct": (
        "✏️ <b>{title}</b>\n"
        "<blockquote>Now: <b>{price}</b>\n"
        "Current threshold: {threshold}%</blockquote>\n"
        "<b>New percentage?</b>\n\n"
        "<i>Pick one below, or send your own number from 1 to 99.</i>"
    ),
    "edit.done": "✅ <b>Threshold updated:</b> {threshold}",
    "edit.failed": "Couldn't update the threshold. Try again.",

    # ---------------------------------------------------------------- digest
    "digest.header": "🔥 <b>Today's deals</b> · {store} · {count}\n\n",
    "digest.header.free": "🎁 <b>Free right now</b> · {store} · {count}\n\n",
    "digest.free": "free",
    "digest.until": "until {date}",
    "digest.item": (
        "<b><a href=\"{url}\">{name}</a></b>\n"
        "-{discount}% · <b>{price}</b>{old}"
    ),
    "digest.settings": (
        "🔥 <b>Deals digest</b>\n\n"
        "<blockquote>Status: <b>{status}</b>\n"
        "Minimum discount: <b>{min_discount}%</b></blockquote>\n"
        "<i>Once a day I'll send new Steam deals deeper than your threshold. "
        "The same game never twice.</i>"
    ),
    "digest.on": "on",
    "digest.off": "off",
    "digest.premium_only": (
        "🔥 <b>The deals digest is a Premium feature</b>\n\n"
        "<blockquote>Every morning, a roundup of new Steam deals deeper than "
        "your threshold - no repeats.</blockquote>\n"
    ),
    "btn.digest": "🔥 Deals digest",
    "btn.digest_on": "🔔 Turn on",
    "btn.digest_off": "🔕 Turn off",
    "btn.digest_min": "{value}%+",

    # ----------------------------------------------------------------- admin
    "admin.stats": (
        "📊 <b>Stats</b>\n\n"
        "<b>Users</b>\n"
        "<blockquote>Total: <b>{users}</b> · active: {active_users} · "
        "blocked: {blocked}\n"
        "New today: <b>{new_today}</b> · this week: {new_week}\n"
        "Seen in 24h: <b>{seen_day}</b> · this week: {seen_week}</blockquote>\n"
        "<b>Money</b>\n"
        "<blockquote>Subscriptions: <b>{premium}</b> · payers: {payers} "
        "({payments} payments)\n"
        "Conversion: <b>{conversion}%</b>\n"
        "Total: <b>{stars_earned} ⭐</b> ≈ ${usd_earned}\n"
        "Last 30 days: {stars_month} ⭐</blockquote>\n"
        "<b>Trackers</b>\n"
        "<blockquote>Active: <b>{trackers}</b> · paused: {trackers_paused}\n"
        "Fired in 24h: <b>{triggered_day}</b>\n"
        "Activation: <b>{activation}%</b> ({users_with_trackers} with trackers)\n"
        "Average per user: {trackers_per_user}\n"
        "Assets: {assets} · <b>no price: {assets_stale}</b></blockquote>\n"
        "<b>Referrals</b>\n"
        "<blockquote>Confirmed: <b>{referrals}</b> · "
        "pending: {referrals_pending}</blockquote>\n"
    ),
    "admin.top_assets": "\n<b>Top assets</b>\n<blockquote>{rows}</blockquote>\n",

    "admin.panel": (
        "🛠 <b>Control panel</b>\n\n"
        "<blockquote>Stats - the numbers, all time\n"
        "Health - what is happening right now\n"
        "User - profile and Premium grants\n"
        "Broadcast - a message to everyone</blockquote>\n"
    ),
    "btn.adm_stats": "📊 Stats",
    "btn.adm_health": "🩺 Health",
    "btn.adm_user": "👤 User",
    "btn.adm_bc": "📣 Broadcast",
    "btn.adm_refresh": "🔄 Refresh",
    "btn.adm_panel": "‹ Panel",
    "btn.adm_grant": "+{days}d",
    "btn.adm_revoke": "⛔ Revoke Premium",

    "admin.health": (
        "🩺 <b>System health</b>\n\n"
        "<b>Price sources</b>\n"
        "<blockquote>{providers}</blockquote>\n"
        "<b>Process</b>\n"
        "<blockquote>Uptime: <b>{uptime}</b>\n"
        "Send queue: <b>{queue}</b>\n"
        "Database: {db} MB\n"
        "Verticals: {enabled}</blockquote>\n"
        "<i>A queue above zero for long means we're hitting Telegram's limit.</i>"
    ),
    "admin.health_provider": (
        "{mark} <b>{provider}</b> - {assets} assets, {failing} without a price\n"
        "    updated: {newest}"
    ),
    "admin.health_idle": "Nothing is being watched.",

    "admin.user_ask": (
        "👤 <b>Find a user</b>\n\n"
        "Send their Telegram ID as a number.\n\n"
        "<i>The ID shows up on a payment record or in the logs.</i>"
    ),
    "admin.user_bad_id": "I need a numeric ID. For example: <code>123456789</code>",
    "admin.user_not_found": "User <code>{user_id}</code> is not in the database.",
    "admin.user_gone": "That user vanished from the database",
    "admin.user_card": (
        "👤 <b>User</b> <code>{user_id}</code>\n\n"
        "<blockquote>Status: <b>{status}</b> · language: {lang_code}\n"
        "Subscription: <b>{premium}</b></blockquote>\n"
        "<blockquote>Trackers: <b>{trackers}</b> · paused: {paused}\n"
        "Bonus slots: {bonus}</blockquote>\n"
        "<blockquote>Referrals: <b>{referrals}</b> · pending: {referrals_pending}\n"
        "Paid: <b>{stars} ⭐</b> ({payments} payments)</blockquote>\n"
    ),
    "admin.user_active": "active",
    "admin.user_blocked": "blocked the bot",
    "admin.user_free": "none",
    "admin.user_premium_until": "Premium until {until}",
    "admin.granted": "Granted {days} days of Premium",
    "admin.revoked": "Premium revoked",
    "admin.nothing_to_do": "Nothing changed",


    "premium.gifted": (
        "🎁 <b>You've been given {days} days of Premium</b>\n\n"
        "<blockquote>Valid until: <b>{until}</b></blockquote>\n"
        "<i>A gift from the bot's team - nothing for you to do.</i>"
    ),
}
