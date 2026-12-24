"""Opt-in Windows trust for the authorised ServiceNow origin."""
import os
import ssl
from urllib.parse import urlsplit

from requests.adapters import HTTPAdapter
from requests.exceptions import SSLError


class WindowsTrustAdapter(HTTPAdapter):
    def __init__(self, origin):
        if os.name != 'nt' or not hasattr(HTTPAdapter, 'build_connection_pool_key_attributes'):
            raise SSLError('Windows system trust requires Windows and compatible Requests')
        self.origin = urlsplit(origin).netloc.lower()
        self.context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH)
        super().__init__()

    def _validate(self, url, verify, cert):
        parsed = urlsplit(url)
        if parsed.scheme != 'https' or parsed.netloc.lower() != self.origin or verify is not True or cert:
            raise SSLError('Verified ServiceNow origin required')

    def build_connection_pool_key_attributes(self, request, verify, cert=None):
        self._validate(request.url, verify, cert)
        host, _ = super().build_connection_pool_key_attributes(request, verify, cert)
        return host, {'ssl_context': self.context, 'cert_reqs': 'CERT_REQUIRED'}

    def cert_verify(self, conn, url, verify, cert):
        self._validate(url, verify, cert)
        conn.cert_reqs = 'CERT_REQUIRED'
