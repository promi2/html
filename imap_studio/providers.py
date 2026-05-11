# -*- coding: utf-8 -*-
"""
Provider auto-detection: IMAP/SMTP host/port for popular email services.

If the user adds an account whose domain is not in this map, the app falls
back to a manual "host:port" dialog.
"""

# (imap_host, imap_port, smtp_host, smtp_port, label, notes)
# port pair convention: imap is always SSL/TLS on 993 by default
#                       smtp is SSL on 465 (preferred) — fallback to STARTTLS 587

PROVIDERS = {
    # ---------- Foreign ----------
    "gmail.com":      ("imap.gmail.com",        993, "smtp.gmail.com",      465, "Gmail",        "App Password required"),
    "googlemail.com": ("imap.gmail.com",        993, "smtp.gmail.com",      465, "Gmail",        "App Password required"),

    "outlook.com":    ("outlook.office365.com", 993, "smtp.office365.com",  587, "Outlook",      "App Password / Modern Auth"),
    "hotmail.com":    ("outlook.office365.com", 993, "smtp.office365.com",  587, "Hotmail",      "App Password / Modern Auth"),
    "live.com":       ("outlook.office365.com", 993, "smtp.office365.com",  587, "Live",         "App Password / Modern Auth"),
    "msn.com":        ("outlook.office365.com", 993, "smtp.office365.com",  587, "MSN",          "App Password / Modern Auth"),
    "office365.com":  ("outlook.office365.com", 993, "smtp.office365.com",  587, "Office 365",   "App Password / Modern Auth"),

    "yahoo.com":      ("imap.mail.yahoo.com",   993, "smtp.mail.yahoo.com", 465, "Yahoo",        "App Password required"),
    "ymail.com":      ("imap.mail.yahoo.com",   993, "smtp.mail.yahoo.com", 465, "Yahoo",        "App Password required"),
    "rocketmail.com": ("imap.mail.yahoo.com",   993, "smtp.mail.yahoo.com", 465, "Yahoo",        "App Password required"),

    "icloud.com":     ("imap.mail.me.com",      993, "smtp.mail.me.com",    587, "iCloud",       "App-Specific Password required"),
    "me.com":         ("imap.mail.me.com",      993, "smtp.mail.me.com",    587, "iCloud",       "App-Specific Password required"),
    "mac.com":        ("imap.mail.me.com",      993, "smtp.mail.me.com",    587, "iCloud",       "App-Specific Password required"),

    "aol.com":        ("imap.aol.com",          993, "smtp.aol.com",        465, "AOL",          "App Password required"),

    "protonmail.com": ("127.0.0.1",            1143, "127.0.0.1",          1025, "ProtonMail",   "Run ProtonMail Bridge locally"),
    "proton.me":      ("127.0.0.1",            1143, "127.0.0.1",          1025, "Proton",       "Run ProtonMail Bridge locally"),
    "pm.me":          ("127.0.0.1",            1143, "127.0.0.1",          1025, "Proton",       "Run ProtonMail Bridge locally"),

    "tutanota.com":   (None, None, None, None, "Tutanota",   "No IMAP — use Tutanota app"),
    "tutamail.com":   (None, None, None, None, "Tutanota",   "No IMAP — use Tutanota app"),
    "tuta.io":        (None, None, None, None, "Tutanota",   "No IMAP — use Tutanota app"),

    "zoho.com":       ("imap.zoho.com",         993, "smtp.zoho.com",       465, "Zoho",         ""),
    "zohomail.com":   ("imap.zoho.com",         993, "smtp.zoho.com",       465, "Zoho",         ""),

    "gmx.com":        ("imap.gmx.com",          993, "mail.gmx.com",        465, "GMX",          ""),
    "gmx.de":         ("imap.gmx.net",          993, "mail.gmx.net",        465, "GMX DE",       ""),
    "gmx.net":        ("imap.gmx.net",          993, "mail.gmx.net",        465, "GMX",          ""),
    "web.de":         ("imap.web.de",           993, "smtp.web.de",         587, "Web.de",       ""),
    "freenet.de":     ("mx.freenet.de",         993, "mx.freenet.de",       465, "Freenet",      ""),
    "t-online.de":    ("secureimap.t-online.de",993, "securesmtp.t-online.de",465,"T-Online",   ""),

    "fastmail.com":   ("imap.fastmail.com",     993, "smtp.fastmail.com",   465, "Fastmail",     "App Password required"),
    "fastmail.fm":    ("imap.fastmail.com",     993, "smtp.fastmail.com",   465, "Fastmail",     "App Password required"),

    "mailbox.org":    ("imap.mailbox.org",      993, "smtp.mailbox.org",    465, "Mailbox.org",  ""),
    "posteo.de":      ("posteo.de",             993, "posteo.de",           465, "Posteo",       ""),
    "runbox.com":     ("mail.runbox.com",       993, "mail.runbox.com",     465, "Runbox",       ""),
    "tutanota.de":    (None, None, None, None, "Tutanota DE", "No IMAP"),

    "yandex.com":     ("imap.yandex.com",       993, "smtp.yandex.com",     465, "Yandex EN",    "App Password recommended"),

    # ---------- Russian / CIS ----------
    "rambler.ru":     ("imap.rambler.ru",       993, "smtp.rambler.ru",     465, "Rambler",      ""),
    "lenta.ru":       ("imap.rambler.ru",       993, "smtp.rambler.ru",     465, "Lenta",        ""),
    "ro.ru":          ("imap.rambler.ru",       993, "smtp.rambler.ru",     465, "ro.ru",        ""),
    "myrambler.ru":   ("imap.rambler.ru",       993, "smtp.rambler.ru",     465, "myRambler",    ""),
    "autorambler.ru": ("imap.rambler.ru",       993, "smtp.rambler.ru",     465, "autoRambler",  ""),

    "mail.ru":        ("imap.mail.ru",          993, "smtp.mail.ru",        465, "Mail.ru",      "App Password required"),
    "list.ru":        ("imap.mail.ru",          993, "smtp.mail.ru",        465, "list.ru",      "App Password required"),
    "inbox.ru":       ("imap.mail.ru",          993, "smtp.mail.ru",        465, "inbox.ru",     "App Password required"),
    "bk.ru":          ("imap.mail.ru",          993, "smtp.mail.ru",        465, "bk.ru",        "App Password required"),
    "internet.ru":    ("imap.mail.ru",          993, "smtp.mail.ru",        465, "internet.ru",  "App Password required"),
    "mail.ua":        ("imap.mail.ru",          993, "smtp.mail.ru",        465, "mail.ua",      ""),

    "yandex.ru":      ("imap.yandex.ru",        993, "smtp.yandex.ru",      465, "Yandex",       "App Password recommended"),
    "ya.ru":          ("imap.yandex.ru",        993, "smtp.yandex.ru",      465, "Yandex (ya)",  "App Password recommended"),
    "yandex.by":      ("imap.yandex.by",        993, "smtp.yandex.by",      465, "Yandex BY",    ""),
    "yandex.kz":      ("imap.yandex.kz",        993, "smtp.yandex.kz",      465, "Yandex KZ",    ""),
    "yandex.ua":      ("imap.yandex.ua",        993, "smtp.yandex.ua",      465, "Yandex UA",    ""),
    "narod.ru":       ("imap.yandex.ru",        993, "smtp.yandex.ru",      465, "Narod",        ""),

    "ukr.net":        ("imap.ukr.net",          993, "smtp.ukr.net",        465, "Ukr.net",      ""),
    "i.ua":           ("imap.i.ua",             993, "smtp.i.ua",           465, "i.ua",         ""),
    "meta.ua":        ("imap.meta.ua",          993, "smtp.meta.ua",        465, "Meta.ua",      ""),
    "bigmir.net":     ("imap.bigmir.net",       993, "smtp.bigmir.net",     465, "Bigmir",       ""),

    "tut.by":         ("imap.tut.by",           993, "smtp.tut.by",         465, "tut.by",       ""),

    "qip.ru":         ("imap.qip.ru",           993, "smtp.qip.ru",         465, "QIP",          ""),
    "pochta.ru":      ("imap.mail.ru",          993, "smtp.mail.ru",        465, "Pochta.ru",    ""),
}


def lookup(email_addr: str):
    """Return (imap_host, imap_port, smtp_host, smtp_port, label, notes) or None."""
    if '@' not in email_addr:
        return None
    domain = email_addr.rsplit('@', 1)[-1].lower().strip()
    return PROVIDERS.get(domain)


def label_for(email_addr: str) -> str:
    info = lookup(email_addr)
    return info[4] if info else "Custom IMAP"


def all_providers():
    """Distinct list of providers, sorted by label, for the Add Account UI."""
    seen = {}
    for domain, info in PROVIDERS.items():
        if info[0] is None:
            continue
        key = info[4]
        if key not in seen:
            seen[key] = (domain, info)
    return sorted(seen.values(), key=lambda x: x[1][4].lower())
