"""The start-up banner a phone scans to pair: the app address with the token in its fragment.

This banner is the only place the token is printed.
"""

import io
from urllib.parse import urlencode

import qrcode

from server.settings import Settings


def pairing_url(settings: Settings) -> str:
    return f"https://{settings.host_ip}:{settings.port}/#{urlencode({'token': settings.token})}"


def pairing_banner(settings: Settings) -> str:
    url = pairing_url(settings)
    code = qrcode.QRCode()
    code.add_data(url)
    code.make(fit=True)
    text = io.StringIO()
    # Inverted so the dark modules are the terminal's own dark background.
    code.print_ascii(out=text, invert=True)
    return "\n".join(["Pair a phone: scan this code, or open this address on the phone:",
                      url, text.getvalue()])


def print_pairing(settings: Settings) -> None:
    print(pairing_banner(settings), flush=True)
