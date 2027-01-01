#!/usr/bin/env python3
"""Souani Checker — bot Telegram @Arfistvbot, version GitHub Actions.

Polling court : chaque lancement GitHub Actions écoute Telegram pendant
quelques minutes (voir --duration), répond aux liens M3U/Xtream reçus,
puis se termine. Le cron du workflow relance un nouveau lancement.

Aucun fichier d'état à committer : après chaque message traité, l'offset
est confirmé auprès de Telegram (getUpdates avec offset = update_id + 1),
donc Telegram ne renverra pas ce message au lancement suivant. Pas de
commit automatique, pas de boucle de workflow.

Le token vient du secret GitHub TELEGRAM_TOKEN, jamais du code.
Les liens reçus ne sont jamais affichés dans les journaux ni renvoyés
dans les messages d'erreur. Dans un groupe, le message contenant le lien
est supprimé dès lecture (bot administrateur avec droit de supprimer).
"""
import argparse
import gzip
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

TOKEN = os.environ.get("TELEGRAM_TOKEN") or os.environ.get("TOKEN") or ""
API = f"https://api.telegram.org/bot{TOKEN}"
FOOTER = (
    "\n\n📱 Souani Player v5 — Downloader : 9325537"
    "\n⭐ SouaniPro v3 — Downloader : 1567312"
    "\n💻 Windows v8 : https://github.com/SouaniPlayer/SouaniTV/releases/download/windows/Souani-Player-v5-Installation.exe"
    "\n🌐 https://souaniweb.github.io"
    "\n🌐 https://tivione.netlify.app/"
    "\n🌐 https://itvsouani.vercel.app"
)


def tg(method, **params):
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(f"{API}/{method}", data=data)
    with urllib.request.urlopen(req, timeout=70) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def send(chat_id, text):
    try:
        tg("sendMessage", chat_id=chat_id, text=text[:4000],
           disable_web_page_preview="true")
    except Exception:
        pass


def fetch(url, ua="Mozilla/5.0", timeout=25):
    req = urllib.request.Request(
        url, headers={"User-Agent": ua, "Accept-Encoding": "gzip"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            return r.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        # Ne jamais laisser l'URL (avec identifiants) fuiter dans l'erreur
        return e.code, ""


def date_fr(ts):
    try:
        ts = int(ts)
        if ts <= 0:
            return "illimité"
        return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d/%m/%Y")
    except Exception:
        return "illimité"


def check(link):
    x = urllib.parse.urlsplit(link)
    q = urllib.parse.parse_qs(x.query)
    user = (q.get("username") or [""])[0]
    password = (q.get("password") or [""])[0]
    if not user or not password:
        raise ValueError("identifiants absents du lien")
    origin = f"{x.scheme}://{x.netloc}"

    def api(action=""):
        url = (f"{origin}/player_api.php?username={urllib.parse.quote(user)}"
               f"&password={urllib.parse.quote(password)}")
        if action:
            url += f"&action={action}"
        status, text = fetch(url)
        try:
            return json.loads(text)
        except Exception:
            raise ValueError(f"réponse serveur {status}")

    try:
        info = api()
    except Exception as first_error:
        # Repli : compter les entrées du M3U direct
        _, text = fetch(link, ua="VLC/3.0")
        if "#EXTM3U" not in text:
            raise first_error
        return (f"✅ Lien M3U actif\n📺 Entrées : {text.count('#EXTINF')}"
                f"\n⚠️ Serveur bloque les détails" + FOOTER)

    ui = info.get("user_info") or {}
    si = info.get("server_info") or {}
    if not ui.get("username"):
        raise ValueError("compte refusé par le serveur")

    def count(action):
        try:
            data = api(action)
            return len(data) if isinstance(data, list) else 0
        except Exception:
            return 0

    live = count("get_live_streams")
    vod = count("get_vod_streams")
    series = count("get_series")
    categories = ""
    try:
        cats = api("get_live_categories")
        names = [c.get("category_name") for c in cats
                 if isinstance(c, dict) and c.get("category_name")]
        categories = " , ".join(names[:60])
    except Exception:
        pass

    return (
        "👑 SOUANI CHECKER\n\n"
        f"📺 Live Channels : {live}\n"
        f"🎬 VOD : {vod}\n"
        f"📚 Series : {series}\n"
        f"🧩 Port : {x.port or si.get('port') or 80}\n"
        f"🌍 Timezone : {si.get('timezone') or '?'}\n"
        f"✅ Status : {ui.get('status') or 'Active'}\n"
        f"🎂 Created : {date_fr(ui.get('created_at'))}\n"
        f"📅 Expiry : {date_fr(ui.get('exp_date'))}\n"
        f"👥 Max Connections : {ui.get('max_connections') or '?'}\n"
        f"🔗 Active Connections : {ui.get('active_cons') or 0}\n\n"
        f"📂 LIVE CATEGORIES :\n{categories}"
        + FOOTER
    )


def handle(message):
    if (message.get("from") or {}).get("is_bot"):
        return
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    text = message.get("text") or ""
    match = re.search(r"https?://\S+", text)
    if not match:
        # En groupe, ne pas répondre à tout le monde : seulement en privé
        if chat.get("type") == "private":
            send(chat_id, "Envoie-moi un lien M3U Xtream, je te donne les détails.")
        return
    # Protéger les identifiants : supprimer le message dans les groupes
    if chat.get("type") in ("group", "supergroup"):
        try:
            tg("deleteMessage", chat_id=chat_id,
               message_id=message["message_id"])
        except Exception:
            pass
    send(chat_id, "⏳ Je vérifie…")
    try:
        send(chat_id, check(match.group(0)))
    except Exception as e:
        # Message d'erreur sans le lien ni les identifiants
        send(chat_id, f"❌ {e}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration", type=int, default=270,
                        help="secondes d'écoute Telegram par lancement")
    args = parser.parse_args()
    if not TOKEN:
        raise SystemExit(
            "Secret TELEGRAM_TOKEN manquant : "
            "Settings > Secrets and variables > Actions du dépôt.")

    # Polling et webhook sont incompatibles : retirer le webhook
    # Cloudflare. Après ça, seul ce bot répond (plus la version Cloudflare).
    try:
        tg("deleteWebhook", drop_pending_updates="false")
    except Exception:
        pass

    deadline = time.time() + args.duration
    offset = 0
    while time.time() < deadline:
        wait = max(0, min(25, int(deadline - time.time())))
        try:
            result = tg("getUpdates", offset=offset, timeout=wait)
        except Exception:
            time.sleep(3)
            continue
        for update in result.get("result", []):
            offset = update["update_id"] + 1
            try:
                if update.get("message"):
                    handle(update["message"])
            except Exception:
                pass
            # Confirmer tout de suite auprès de Telegram : ce message ne
            # sera pas retraité au lancement suivant, sans fichier d'état.
            try:
                tg("getUpdates", offset=offset, timeout=0)
            except Exception:
                pass


if __name__ == "__main__":
    main()
