"""Generate a believable decoy database for the duress mode (drs.kdbx).

Under duress the attacker sees only this database, so it has to look like a real one:
everyday services in usual folders, usernames that belong to one person, a realistic mix
of strong, memorable, reused and weak passwords, creation dates spread over years and a
few notes. Nothing in it is a real credential – every password is random.
"""

from __future__ import annotations

import datetime as dt
import random
import secrets
import string
from dataclasses import dataclass
from pathlib import Path

from . import limits, vault
from .i18n import LANG, _

# (folder key, title, url, username kind)  kind: "mail" = e-mail address, "nick" = nickname
INTERNATIONAL = [
    ("mail", "Google", "https://accounts.google.com", "mail"), ("mail", "Outlook", "https://outlook.live.com", "mail"),
    ("mail", "Proton Mail", "https://account.proton.me", "mail"), ("mail", "Yahoo Mail", "https://login.yahoo.com", "mail"),
    ("mail", "GMX", "https://www.gmx.net", "mail"),
    ("shop", "Amazon", "https://www.amazon.com", "mail"), ("shop", "eBay", "https://www.ebay.com", "nick"),
    ("shop", "AliExpress", "https://www.aliexpress.com", "mail"), ("shop", "IKEA", "https://www.ikea.com", "mail"),
    ("shop", "Zalando", "https://www.zalando.com", "mail"), ("shop", "H&M", "https://www.hm.com", "mail"),
    ("shop", "Decathlon", "https://www.decathlon.com", "mail"), ("shop", "Etsy", "https://www.etsy.com", "mail"),
    ("shop", "Temu", "https://www.temu.com", "mail"), ("shop", "Apple Store", "https://www.apple.com", "mail"),
    ("shop", "Lego", "https://www.lego.com", "mail"), ("shop", "Nike", "https://www.nike.com", "mail"),
    ("social", "Facebook", "https://www.facebook.com", "mail"), ("social", "Instagram", "https://www.instagram.com", "nick"),
    ("social", "X / Twitter", "https://x.com", "nick"), ("social", "LinkedIn", "https://www.linkedin.com", "mail"),
    ("social", "Reddit", "https://www.reddit.com", "nick"), ("social", "Pinterest", "https://www.pinterest.com", "mail"),
    ("social", "TikTok", "https://www.tiktok.com", "nick"), ("social", "Discord", "https://discord.com", "nick"),
    ("social", "Mastodon", "https://mastodon.social", "nick"), ("social", "Snapchat", "https://www.snapchat.com", "nick"),
    ("social", "Strava", "https://www.strava.com", "mail"), ("social", "Komoot", "https://www.komoot.com", "mail"),
    ("stream", "Netflix", "https://www.netflix.com", "mail"), ("stream", "Spotify", "https://www.spotify.com", "mail"),
    ("stream", "Disney+", "https://www.disneyplus.com", "mail"), ("stream", "YouTube Premium", "https://www.youtube.com", "mail"),
    ("stream", "Prime Video", "https://www.primevideo.com", "mail"), ("stream", "Apple Music", "https://music.apple.com", "mail"),
    ("stream", "Audible", "https://www.audible.com", "mail"), ("stream", "Deezer", "https://www.deezer.com", "mail"),
    ("stream", "Twitch", "https://www.twitch.tv", "nick"), ("stream", "SoundCloud", "https://soundcloud.com", "nick"),
    ("travel", "Booking.com", "https://www.booking.com", "mail"), ("travel", "Airbnb", "https://www.airbnb.com", "mail"),
    ("travel", "Expedia", "https://www.expedia.com", "mail"), ("travel", "Lufthansa Miles & More", "https://www.miles-and-more.com", "mail"),
    ("travel", "easyJet", "https://www.easyjet.com", "mail"), ("travel", "Ryanair", "https://www.ryanair.com", "mail"),
    ("travel", "Uber", "https://www.uber.com", "mail"), ("travel", "Hostelworld", "https://www.hostelworld.com", "mail"),
    ("travel", "TripAdvisor", "https://www.tripadvisor.com", "mail"), ("travel", "Swiss International Air Lines", "https://www.swiss.com", "mail"),
    ("finance", "PayPal", "https://www.paypal.com", "mail"), ("finance", "Revolut", "https://www.revolut.com", "mail"),
    ("finance", "Wise", "https://wise.com", "mail"), ("finance", "Klarna", "https://www.klarna.com", "mail"),
    ("finance", "Coinbase", "https://www.coinbase.com", "mail"),
    ("work", "Microsoft 365", "https://login.microsoftonline.com", "mail"), ("work", "Slack", "https://slack.com", "mail"),
    ("work", "Zoom", "https://zoom.us", "mail"), ("work", "Dropbox", "https://www.dropbox.com", "mail"),
    ("work", "GitHub", "https://github.com", "nick"), ("work", "GitLab", "https://gitlab.com", "nick"),
    ("work", "Atlassian", "https://id.atlassian.com", "mail"), ("work", "Notion", "https://www.notion.so", "mail"),
    ("work", "Trello", "https://trello.com", "mail"), ("work", "Canva", "https://www.canva.com", "mail"),
    ("work", "Adobe", "https://account.adobe.com", "mail"), ("work", "Miro", "https://miro.com", "mail"),
    ("work", "DeepL", "https://www.deepl.com", "mail"), ("work", "ChatGPT", "https://chatgpt.com", "mail"),
    ("game", "Steam", "https://store.steampowered.com", "nick"), ("game", "Epic Games", "https://www.epicgames.com", "nick"),
    ("game", "PlayStation Network", "https://www.playstation.com", "mail"), ("game", "Xbox", "https://www.xbox.com", "mail"),
    ("game", "Nintendo", "https://accounts.nintendo.com", "mail"), ("game", "Battle.net", "https://battle.net", "mail"),
    ("game", "GOG", "https://www.gog.com", "nick"), ("game", "Ubisoft Connect", "https://ubisoftconnect.com", "mail"),
    ("game", "Chess.com", "https://www.chess.com", "nick"), ("game", "EA App", "https://www.ea.com", "mail"),
    ("forum", "Stack Overflow", "https://stackoverflow.com", "nick"), ("forum", "Quora", "https://www.quora.com", "mail"),
    ("forum", "Goodreads", "https://www.goodreads.com", "mail"), ("forum", "Duolingo", "https://www.duolingo.com", "nick"),
    ("forum", "Meetup", "https://www.meetup.com", "mail"), ("forum", "Medium", "https://medium.com", "mail"),
    ("forum", "Wikipedia", "https://www.wikipedia.org", "nick"), ("forum", "Couchsurfing", "https://www.couchsurfing.com", "nick"),
    ("forum", "Geocaching", "https://www.geocaching.com", "nick"), ("forum", "Letterboxd", "https://letterboxd.com", "nick"),
    ("home", "Google Home", "https://home.google.com", "mail"), ("home", "Philips Hue", "https://www.philips-hue.com", "mail"),
    ("home", "Sonos", "https://www.sonos.com", "mail"), ("home", "Ring", "https://ring.com", "mail"),
    ("home", "Garmin Connect", "https://connect.garmin.com", "mail"), ("home", "Fitbit", "https://www.fitbit.com", "mail"),
    ("home", "Samsung Account", "https://account.samsung.com", "mail"), ("home", "Apple ID", "https://appleid.apple.com", "mail"),
    ("home", "Tado", "https://app.tado.com", "mail"), ("home", "Netatmo", "https://my.netatmo.com", "mail"),
    ("soft", "1Password Family", "https://my.1password.com", "mail"), ("soft", "Microsoft Account", "https://account.microsoft.com", "mail"),
    ("soft", "JetBrains", "https://account.jetbrains.com", "mail"), ("soft", "Affinity", "https://affinity.serif.com", "mail"),
    ("soft", "Synology", "https://account.synology.com", "mail"), ("soft", "Backblaze", "https://secure.backblaze.com", "mail"),
    ("soft", "Nextcloud", "https://cloud.example.org", "nick"), ("soft", "Bitdefender", "https://central.bitdefender.com", "mail"),
]

INTERNATIONAL += [
    ("shop", "Shein", "https://www.shein.com", "mail"), ("shop", "Groupon", "https://www.groupon.com", "mail"),
    ("shop", "Thomann", "https://www.thomann.de", "mail"), ("shop", "Zara", "https://www.zara.com", "mail"),
    ("shop", "Uniqlo", "https://www.uniqlo.com", "mail"), ("shop", "Adidas", "https://www.adidas.com", "mail"),
    ("shop", "Patagonia", "https://www.patagonia.com", "mail"), ("shop", "Bergfreunde", "https://www.bergfreunde.eu", "mail"),
    ("shop", "Vinted", "https://www.vinted.com", "nick"), ("shop", "Wish", "https://www.wish.com", "mail"),
    ("shop", "Banggood", "https://www.banggood.com", "mail"), ("shop", "Fairphone", "https://shop.fairphone.com", "mail"),
    ("shop", "Bookshop", "https://www.bookdepository.com", "mail"), ("shop", "G2A", "https://www.g2a.com", "mail"),
    ("social", "WhatsApp Web", "https://web.whatsapp.com", "none"), ("social", "Signal Backup", "https://signal.org", "none"),
    ("social", "Telegram", "https://web.telegram.org", "nick"), ("social", "Threads", "https://www.threads.net", "nick"),
    ("social", "Bluesky", "https://bsky.app", "nick"), ("social", "Flickr", "https://www.flickr.com", "mail"),
    ("social", "Vimeo", "https://vimeo.com", "mail"), ("social", "Xing", "https://www.xing.com", "mail"),
    ("stream", "Tidal", "https://tidal.com", "mail"), ("stream", "Crunchyroll", "https://www.crunchyroll.com", "mail"),
    ("stream", "Paramount+", "https://www.paramountplus.com", "mail"), ("stream", "Max", "https://www.max.com", "mail"),
    ("stream", "Pocket Casts", "https://pocketcasts.com", "mail"), ("stream", "Bandcamp", "https://bandcamp.com", "nick"),
    ("stream", "Kindle", "https://read.amazon.com", "mail"), ("stream", "Storytel", "https://www.storytel.com", "mail"),
    ("travel", "Google Maps Timeline", "https://maps.google.com", "mail"), ("travel", "Lime", "https://www.li.me", "mail"),
    ("travel", "Bolt", "https://bolt.eu", "mail"), ("travel", "FlixBus", "https://www.flixbus.com", "mail"),
    ("travel", "Rentalcars", "https://www.rentalcars.com", "mail"), ("travel", "Skyscanner", "https://www.skyscanner.net", "mail"),
    ("travel", "Hotels.com", "https://www.hotels.com", "mail"), ("travel", "Marriott Bonvoy", "https://www.marriott.com", "mail"),
    ("travel", "Accor ALL", "https://all.accor.com", "mail"), ("travel", "Trainline", "https://www.thetrainline.com", "mail"),
    ("finance", "Visa Online", "https://www.visa.com", "nick"), ("finance", "Mastercard ID Check", "https://www.mastercard.com", "nick"),
    ("finance", "Interactive Brokers", "https://www.interactivebrokers.com", "nick"), ("finance", "Binance", "https://www.binance.com", "mail"),
    ("finance", "N26", "https://n26.com", "mail"), ("finance", "Splitwise", "https://www.splitwise.com", "mail"),
    ("work", "Google Workspace", "https://workspace.google.com", "work"), ("work", "Jira", "https://jira.example.com", "work"),
    ("work", "Confluence", "https://confluence.example.com", "work"), ("work", "Figma", "https://www.figma.com", "mail"),
    ("work", "Asana", "https://app.asana.com", "work"), ("work", "Calendly", "https://calendly.com", "mail"),
    ("work", "DocuSign", "https://www.docusign.com", "mail"), ("work", "Webex", "https://www.webex.com", "work"),
    ("work", "Microsoft Teams", "https://teams.microsoft.com", "mail"), ("work", "Grammarly", "https://www.grammarly.com", "mail"),
    ("game", "Riot Games", "https://www.riotgames.com", "nick"), ("game", "Minecraft", "https://www.minecraft.net", "mail"),
    ("game", "Roblox", "https://www.roblox.com", "nick"), ("game", "itch.io", "https://itch.io", "nick"),
    ("game", "Humble Bundle", "https://www.humblebundle.com", "mail"), ("game", "Lichess", "https://lichess.org", "nick"),
    ("forum", "Hacker News", "https://news.ycombinator.com", "nick"), ("forum", "Product Hunt", "https://www.producthunt.com", "nick"),
    ("forum", "Kickstarter", "https://www.kickstarter.com", "mail"), ("forum", "Patreon", "https://www.patreon.com", "mail"),
    ("forum", "Coursera", "https://www.coursera.org", "mail"), ("forum", "Udemy", "https://www.udemy.com", "mail"),
    ("forum", "Khan Academy", "https://www.khanacademy.org", "mail"), ("forum", "Babbel", "https://www.babbel.com", "mail"),
    ("forum", "iNaturalist", "https://www.inaturalist.org", "nick"), ("forum", "AllTrails", "https://www.alltrails.com", "mail"),
    ("home", "Withings", "https://account.withings.com", "mail"), ("home", "Eufy", "https://www.eufy.com", "mail"),
    ("home", "Bosch Smart Home", "https://www.bosch-smarthome.com", "mail"), ("home", "Xiaomi Home", "https://account.xiaomi.com", "mail"),
    ("home", "Roborock", "https://www.roborock.com", "mail"), ("home", "Home Assistant", "http://homeassistant.local:8123", "nick"),
    ("home", "Tesla", "https://www.tesla.com", "mail"), ("home", "Polar Flow", "https://flow.polar.com", "mail"),
    ("soft", "Mozilla Account", "https://accounts.firefox.com", "mail"), ("soft", "Bitwarden", "https://vault.bitwarden.com", "mail"),
    ("soft", "Evernote", "https://www.evernote.com", "mail"), ("soft", "Todoist", "https://todoist.com", "mail"),
    ("soft", "pCloud", "https://www.pcloud.com", "mail"), ("soft", "Mega", "https://mega.nz", "mail"),
    ("soft", "WordPress", "https://wordpress.com", "nick"), ("soft", "Hostpoint", "https://admin.hostpoint.ch", "mail"),
    ("soft", "Cloudflare", "https://dash.cloudflare.com", "mail"), ("soft", "Namecheap", "https://www.namecheap.com", "nick"),
    ("soft", "Strato", "https://www.strato.de", "nick"), ("soft", "IONOS", "https://www.ionos.com", "mail"),
]

# invented small websites ("hobby forum", "little shop") – every real vault is full of them
SMALL_A = ["velo", "foto", "garten", "koch", "wander", "tech", "musik", "buch", "kaffee", "yoga", "angel", "modell",
           "camping", "kletter", "ski", "aquarium", "bastel", "retro", "vinyl", "brett"]
SMALL_B = [("forum", "forum"), ("shop", "shop"), ("forum", "club"), ("forum", "community"), ("shop", "store"),
           ("shop", "markt"), ("forum", "treff")]
TLD = {"de": ["ch", "de", "com"], "fr": ["ch", "fr", "com"], "it": ["ch", "it", "com"], "en": ["com", "net", "org"]}

REGIONAL = {
    "de": [
        ("shop", "Digitec", "https://www.digitec.ch", "mail"), ("shop", "Galaxus", "https://www.galaxus.ch", "mail"),
        ("shop", "Migros", "https://www.migros.ch", "mail"), ("shop", "Coop", "https://www.coop.ch", "mail"),
        ("shop", "Ricardo", "https://www.ricardo.ch", "nick"), ("shop", "Brack.ch", "https://www.brack.ch", "mail"),
        ("shop", "Interdiscount", "https://www.interdiscount.ch", "mail"), ("shop", "Otto", "https://www.otto.de", "mail"),
        ("shop", "MediaMarkt", "https://www.mediamarkt.ch", "mail"), ("shop", "Tutti.ch", "https://www.tutti.ch", "mail"),
        ("travel", "SBB", "https://www.sbb.ch", "mail"), ("travel", "SwissPass", "https://www.swisspass.ch", "mail"),
        ("travel", "Deutsche Bahn", "https://www.bahn.de", "mail"), ("travel", "Mobility Carsharing", "https://www.mobility.ch", "mail"),
        ("finance", "PostFinance", "https://www.postfinance.ch", "nick"), ("finance", "TWINT", "https://www.twint.ch", "mail"),
        ("finance", "UBS", "https://www.ubs.com", "nick"), ("finance", "Raiffeisen", "https://www.raiffeisen.ch", "nick"),
        ("finance", "Neon", "https://www.neon-free.ch", "mail"), ("finance", "Yuh", "https://www.yuh.com", "mail"),
        ("gov", "Swisscom", "https://www.swisscom.ch", "mail"), ("gov", "Sunrise", "https://www.sunrise.ch", "mail"),
        ("gov", "Salt", "https://www.salt.ch", "mail"), ("gov", "CSS Versicherung", "https://www.css.ch", "nick"),
        ("gov", "Helsana", "https://www.helsana.ch", "nick"), ("gov", "Die Post", "https://www.post.ch", "mail"),
        ("gov", "ePost", "https://www.epost.ch", "mail"), ("gov", "AGOV / Steuern", "https://www.agov.ch", "mail"),
        ("gov", "Serafe", "https://www.serafe.ch", "nick"), ("gov", "Elektrizitätswerk", "https://www.ewz.ch", "nick"),
        ("stream", "Zattoo", "https://zattoo.com", "mail"), ("stream", "Play Suisse", "https://www.playsuisse.ch", "mail"),
        ("forum", "Velofreunde Forum", "https://forum.velofreunde.ch", "nick"), ("forum", "Chefkoch", "https://www.chefkoch.de", "nick"),
        ("mail", "Bluewin", "https://www.bluewin.ch", "mail"), ("mail", "GMX Schweiz", "https://www.gmx.ch", "mail"),
    ],
    "fr": [
        ("shop", "Fnac", "https://www.fnac.com", "mail"), ("shop", "Cdiscount", "https://www.cdiscount.com", "mail"),
        ("shop", "Leboncoin", "https://www.leboncoin.fr", "mail"), ("shop", "Carrefour", "https://www.carrefour.fr", "mail"),
        ("shop", "Darty", "https://www.darty.com", "mail"), ("shop", "Manor", "https://www.manor.ch", "mail"),
        ("shop", "Digitec", "https://www.digitec.ch", "mail"), ("shop", "Galaxus", "https://www.galaxus.ch", "mail"),
        ("travel", "SNCF Connect", "https://www.sncf-connect.com", "mail"), ("travel", "CFF", "https://www.cff.ch", "mail"),
        ("travel", "BlaBlaCar", "https://www.blablacar.fr", "mail"), ("travel", "Air France", "https://www.airfrance.fr", "mail"),
        ("finance", "PostFinance", "https://www.postfinance.ch", "nick"), ("finance", "BCV", "https://www.bcv.ch", "nick"),
        ("finance", "Crédit Agricole", "https://www.credit-agricole.fr", "nick"), ("finance", "Boursorama", "https://www.boursorama.com", "nick"),
        ("gov", "Swisscom", "https://www.swisscom.ch", "mail"), ("gov", "Orange", "https://www.orange.fr", "mail"),
        ("gov", "Free", "https://www.free.fr", "mail"), ("gov", "Ameli", "https://www.ameli.fr", "nick"),
        ("gov", "impots.gouv.fr", "https://www.impots.gouv.fr", "nick"), ("gov", "La Poste", "https://www.laposte.fr", "mail"),
        ("gov", "Groupe Mutuel", "https://www.groupemutuel.ch", "nick"), ("gov", "Romande Energie", "https://www.romande-energie.ch", "nick"),
        ("stream", "Canal+", "https://www.canalplus.com", "mail"), ("stream", "Molotov", "https://www.molotov.tv", "mail"),
        ("forum", "Marmiton", "https://www.marmiton.org", "nick"), ("forum", "Doctissimo", "https://www.doctissimo.fr", "nick"),
        ("mail", "Orange Mail", "https://mail.orange.fr", "mail"), ("mail", "Laposte.net", "https://www.laposte.net", "mail"),
    ],
    "it": [
        ("shop", "Esselunga", "https://www.esselunga.it", "mail"), ("shop", "MediaWorld", "https://www.mediaworld.it", "mail"),
        ("shop", "Subito", "https://www.subito.it", "mail"), ("shop", "Unieuro", "https://www.unieuro.it", "mail"),
        ("shop", "Manor", "https://www.manor.ch", "mail"), ("shop", "Galaxus", "https://www.galaxus.ch", "mail"),
        ("travel", "Trenitalia", "https://www.trenitalia.com", "mail"), ("travel", "FFS", "https://www.ffs.ch", "mail"),
        ("travel", "Italo", "https://www.italotreno.it", "mail"), ("travel", "ITA Airways", "https://www.ita-airways.com", "mail"),
        ("finance", "PostFinance", "https://www.postfinance.ch", "nick"), ("finance", "Banca Stato", "https://www.bancastato.ch", "nick"),
        ("finance", "Intesa Sanpaolo", "https://www.intesasanpaolo.com", "nick"), ("finance", "Satispay", "https://www.satispay.com", "mail"),
        ("gov", "Swisscom", "https://www.swisscom.ch", "mail"), ("gov", "TIM", "https://www.tim.it", "mail"),
        ("gov", "Poste Italiane", "https://www.poste.it", "mail"), ("gov", "Agenzia delle Entrate", "https://www.agenziaentrate.gov.it", "nick"),
        ("gov", "Enel", "https://www.enel.it", "mail"), ("gov", "AET", "https://www.aet.ch", "nick"),
        ("stream", "RaiPlay", "https://www.raiplay.it", "mail"), ("stream", "Mediaset Infinity", "https://mediasetinfinity.it", "mail"),
        ("forum", "GialloZafferano", "https://www.giallozafferano.it", "nick"), ("forum", "Tom's Hardware Forum", "https://forum.tomshw.it", "nick"),
        ("mail", "Libero Mail", "https://login.libero.it", "mail"), ("mail", "Virgilio", "https://mail.virgilio.it", "mail"),
    ],
}

FIRST = {"de": ["Lukas", "Anna", "Marco", "Sarah", "Daniel", "Laura", "Simon", "Nina", "Thomas", "Julia", "Reto", "Sandra"],
         "fr": ["Julien", "Camille", "Nicolas", "Léa", "Thomas", "Chloé", "Mathieu", "Sophie", "Antoine", "Manon"],
         "it": ["Luca", "Giulia", "Marco", "Sara", "Andrea", "Chiara", "Matteo", "Elena", "Davide", "Francesca"],
         "en": ["James", "Emma", "Oliver", "Sophie", "Daniel", "Lucy", "Thomas", "Grace", "Ben", "Hannah"]}
LAST = {"de": ["Meier", "Keller", "Brunner", "Huber", "Fischer", "Schmid", "Baumann", "Frei", "Gerber", "Steiner"],
        "fr": ["Martin", "Bernard", "Dubois", "Favre", "Rochat", "Girard", "Morel", "Perrin", "Blanc", "Rey"],
        "it": ["Rossi", "Bianchi", "Ferrari", "Colombo", "Ricci", "Marino", "Greco", "Bruno", "Galli", "Conti"],
        "en": ["Smith", "Brown", "Taylor", "Wilson", "Clarke", "Walker", "Hughes", "Evans", "Wood", "Turner"]}
MAIL_DOMAINS = {"de": ["gmail.com", "gmx.ch", "bluewin.ch", "outlook.com", "proton.me"],
                "fr": ["gmail.com", "bluewin.ch", "outlook.fr", "orange.fr", "proton.me"],
                "it": ["gmail.com", "libero.it", "bluewin.ch", "outlook.it", "proton.me"],
                "en": ["gmail.com", "outlook.com", "yahoo.com", "proton.me", "icloud.com"]}
WORDS = ["Sommer", "Sonne", "Berg", "Tiger", "Falke", "Kaffee", "Blume", "Pirat", "Velo", "Matterhorn", "Luna",
         "Rocket", "Panda", "Ocean", "Winter", "Storm", "Chili", "Mango", "Soleil", "Mare", "Stella", "Vento"]


def _folders() -> dict[str, str]:
    return {"mail": _("E-mail"), "shop": _("Shopping"), "social": _("Social media"),
            "stream": _("Streaming & music"), "travel": _("Travel & mobility"), "finance": _("Finance"),
            "work": _("Work"), "game": _("Gaming"), "forum": _("Forums & communities"), "home": _("Home & devices"),
            "gov": _("Contracts & authorities"), "soft": _("Software & licences"), "misc": _("Other")}


def _local_extras() -> list[tuple[str, str, str, str]]:
    """Entries everybody has that are not websites."""
    return [("home", _("Wi-Fi at home"), "", "none"), ("home", _("Router admin"), "http://192.168.1.1", "admin"),
            ("home", _("Wi-Fi guest network"), "", "none"), ("home", "NAS", "http://192.168.1.20:5000", "admin"),
            ("home", _("Printer web interface"), "http://192.168.1.35", "admin"),
            ("misc", _("Gym membership"), "", "mail"), ("misc", _("Library card"), "", "number"),
            ("misc", _("Parcel locker"), "", "number"), ("misc", _("Laptop login"), "", "nick"),
            ("misc", _("Old phone backup"), "", "mail"), ("misc", _("Bike lock code"), "", "none"),
            ("work", _("VPN work"), "https://vpn.example.com", "nick"), ("work", _("Work e-mail"), "https://mail.example.com", "work")]


@dataclass
class Persona:
    first: str
    last: str
    email: str
    nick: str
    work_mail: str


def make_persona(name: str = "", email: str = "", lang: str = LANG, rnd: random.Random | None = None) -> Persona:
    rnd = rnd or random.SystemRandom()
    key = lang if lang in FIRST else "en"
    parts = name.split()
    first = parts[0] if parts else rnd.choice(FIRST[key])
    last = parts[-1] if len(parts) > 1 else rnd.choice(LAST[key])
    base = _ascii(f"{first}.{last}").lower()
    year = rnd.randint(70, 99)
    if not email:
        email = f"{base}{rnd.choice(['', str(year), str(rnd.randint(1, 9))])}@{rnd.choice(MAIL_DOMAINS[key])}"
    nick = rnd.choice([f"{_ascii(first).lower()}{year}", f"{_ascii(first)[:3].lower()}{_ascii(last).lower()}",
                       f"{_ascii(last).lower()}_{rnd.randint(1, 999)}", f"{_ascii(first).lower()}_{_ascii(last)[0].lower()}"])
    return Persona(first, last, email, nick, f"{base}@example.com")


def _ascii(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFKD", s) if c.isascii() and (c.isalnum() or c in "._-"))


def _password(rnd: random.Random, favourites: list[str]) -> str:
    """A realistic mix – like a real person's vault, not a generator's."""
    r = rnd.random()
    if r < 0.50:                                                    # generated by a password manager
        alphabet = string.ascii_letters + string.digits + rnd.choice(["", "!#$%&*+-=?@_", "-_."])
        return "".join(secrets.choice(alphabet) for _i in range(rnd.choice([12, 14, 16, 16, 20, 24, 32])))
    if r < 0.72:                                                    # memorable pattern
        w = rnd.choice(WORDS)
        return rnd.choice([f"{w}{rnd.randint(1, 99)}!", f"{w}{rnd.choice(WORDS)}{rnd.randint(1980, 2024)}",
                           f"{w.lower()}-{rnd.choice(WORDS).lower()}-{rnd.randint(10, 999)}", f"{w}#{rnd.randint(100, 9999)}"])
    if r < 0.90:                                                    # reused
        return rnd.choice(favourites)
    return rnd.choice([f"{rnd.choice(WORDS).lower()}{rnd.randint(1, 99)}", str(rnd.randint(100000, 99999999)),
                       f"{rnd.choice(WORDS)}{rnd.randint(1, 9)}"])  # weak, old accounts


def _username(kind: str, p: Persona, rnd: random.Random) -> str:
    if kind == "mail":
        return p.email
    if kind == "nick":
        return p.nick if rnd.random() < 0.8 else p.email
    if kind == "admin":
        return "admin"
    if kind == "work":
        return p.work_mail
    if kind == "number":
        return str(rnd.randint(10_000_000, 99_999_999))
    return ""


def _notes(rnd: random.Random) -> str:
    if rnd.random() > 0.12:
        return ""
    return rnd.choice([
        _("Customer number {n}").format(n=rnd.randint(100000, 9999999)),
        _("Security question: name of first pet – {w}").format(w=rnd.choice(WORDS)),
        _("Old password before the change: see paper notebook"),
        _("Contract number {n}").format(n=f"{rnd.randint(10, 99)}-{rnd.randint(100000, 999999)}"),
        _("Recovery codes printed"), _("Shared with family"), _("Cancel before renewal!"),
    ])


def generate(path: Path, password: str, count: int, name: str = "", email: str = "", lang: str = LANG,
             seed: int | None = None) -> int:
    """Create the decoy database at `path` (firmware v2 profile). Returns the number of entries."""
    count = max(20, min(int(count), 1000))
    rnd = random.Random(seed) if seed is not None else random.SystemRandom()
    p = make_persona(name, email, lang, rnd)
    pool = INTERNATIONAL + REGIONAL.get(lang, []) + _local_extras()
    rnd.shuffle(pool)
    chosen = pool[:count]
    tlds = TLD.get(lang, TLD["en"])
    small = [(g, f"{a}{b}.{rnd.choice(tlds)}", "", "") for a in SMALL_A for g, b in SMALL_B]
    rnd.shuffle(small)
    while len(chosen) < count * 0.9 and small:      # mostly distinct sites, only a few second accounts
        g, title, _u, _k = small.pop()
        chosen.append((g, title.capitalize(), f"https://www.{title}", rnd.choice(["mail", "nick"])))
    variants = [_("old"), _("second account"), _("work"), _("family"), _("2019"), _("test")]
    while len(chosen) < count:                     # more entries than services: extra accounts, as people have
        g, title, url, kind = rnd.choice(pool)
        chosen.append((g, f"{title} ({rnd.choice(variants)})", url, kind))
    favourites = [_password(rnd, ["x"]) for _i in range(3)]
    favourites = [f for f in favourites if f != "x"] or ["Sommer2019!"]
    kp = vault.create(path, password)
    folders, groups = _folders(), {}
    now = dt.datetime.now(dt.timezone.utc)
    seen: set[str] = set()
    for g, title, url, kind in chosen:
        title = vault.truncate_utf8(title, limits.MAX_TITLE_BYTES)
        while title in seen:                       # titles stay unique like in a hand-made vault
            title = vault.truncate_utf8(f"{title} {rnd.randint(2, 9)}", limits.MAX_TITLE_BYTES)
        seen.add(title)
        if g not in groups:
            groups[g] = kp.add_group(kp.root_group, folders.get(g, folders["misc"]))
        user = vault.truncate_utf8(_username(kind, p, rnd), limits.MAX_USERNAME_BYTES)
        pw = _password(rnd, favourites)[:limits.MAX_PASSWORD_BYTES]
        e = kp.add_entry(groups[g], title, user, pw, url=url or None, notes=_notes(rnd) or None,
                         force_creation=True)
        created = now - dt.timedelta(days=rnd.randint(30, 9 * 365), seconds=rnd.randint(0, 86400))
        e.ctime = created
        e.mtime = min(now, created + dt.timedelta(days=rnd.randint(0, 900)))
        e.atime = min(now, e.mtime + dt.timedelta(days=rnd.randint(0, 200)))
    kp.save()
    return len(chosen)
