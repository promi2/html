# -*- coding: utf-8 -*-
"""
SMTP over (optional) SOCKS/HTTP proxy.

Supports both SMTPS (implicit TLS on 465) and STARTTLS (587).
"""

import smtplib
import ssl
import socket

from proxy_net import make_socket, wrap_tls


class SocksSMTP_SSL(smtplib.SMTP_SSL):
    """SMTP_SSL with optional proxy."""

    def __init__(self, host="", port=465, timeout=30, proxy_cfg=None,
                 verify_ssl=True):
        self._proxy_cfg = proxy_cfg
        self._verify_ssl = verify_ssl
        super().__init__(host=host, port=port, timeout=timeout)

    def _get_socket(self, host, port, timeout):
        raw = make_socket(host, port, timeout=timeout, proxy_cfg=self._proxy_cfg)
        if self._verify_ssl:
            return wrap_tls(raw, host)
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx.wrap_socket(raw, server_hostname=host)


class SocksSMTP(smtplib.SMTP):
    """Plain SMTP (then optional STARTTLS) with optional proxy."""

    def __init__(self, host="", port=587, timeout=30, proxy_cfg=None,
                 verify_ssl=True):
        self._proxy_cfg = proxy_cfg
        self._verify_ssl = verify_ssl
        super().__init__(host=host, port=port, timeout=timeout)

    def _get_socket(self, host, port, timeout):
        return make_socket(host, port, timeout=timeout, proxy_cfg=self._proxy_cfg)

    def starttls_safe(self):
        ctx = ssl.create_default_context()
        if not self._verify_ssl:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        return self.starttls(context=ctx)
