# -*- coding: utf-8 -*-
"""
IMAP4 over (optional) SOCKS/HTTP proxy.

Subclasses imaplib.IMAP4_SSL but overrides the socket-creation step
so we can route through a PySocks socket when a proxy is configured.
"""

import imaplib
import ssl

from proxy_net import make_socket, wrap_tls


class SocksIMAP4_SSL(imaplib.IMAP4_SSL):
    """
    Drop-in replacement for imaplib.IMAP4_SSL that supports proxies.

    Use:
        m = SocksIMAP4_SSL("imap.rambler.ru", 993, timeout=20,
                           proxy_cfg={"kind":"socks5","host":"...","port":1080,
                                      "user":"...","pass":"..."})
        m.login("user@rambler.ru", "password")
        m.select("INBOX")
    """

    def __init__(self, host="", port=993, keyfile=None, certfile=None,
                 ssl_context=None, timeout=30, proxy_cfg=None,
                 verify_ssl=True):
        self._timeout = timeout
        self._proxy_cfg = proxy_cfg
        self._verify_ssl = verify_ssl
        # Python 3.12 removed keyfile/certfile from imaplib.IMAP4_SSL.__init__.
        # We accept them for backwards-compat and silently drop them — they
        # are practically unused for IMAP and can be replaced via ssl_context.
        import sys
        kw = dict(host=host, port=port, ssl_context=ssl_context, timeout=timeout)
        if sys.version_info < (3, 12):
            kw["keyfile"] = keyfile
            kw["certfile"] = certfile
        super().__init__(**kw)

    # --- imaplib >= 3.9 path ---
    def _create_socket(self, timeout=None):
        t = timeout if timeout is not None else self._timeout
        raw = make_socket(self.host, self.port, timeout=t,
                          proxy_cfg=self._proxy_cfg)
        if self._verify_ssl:
            return wrap_tls(raw, self.host)
        else:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            return ctx.wrap_socket(raw, server_hostname=self.host)

    # --- imaplib <= 3.8 path: it calls self.open() directly ---
    def open(self, host="", port=993, timeout=None):
        self.host = host
        self.port = port
        self.sock = self._create_socket(timeout=timeout)
        self.file = self.sock.makefile('rb')
