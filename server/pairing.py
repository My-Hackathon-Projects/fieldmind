"""The start-up banner a phone scans to pair: the app address with the token in its fragment.

This banner is the only place the token is printed.
"""

import io
import socket
from collections.abc import Callable
from urllib.parse import urlencode

import qrcode

from server.settings import Settings

# Any private address works: connecting a UDP socket sends nothing, it only picks the interface.
PROBE_ADDRESS = ("10.255.255.255", 1)
NO_NETWORK = "localhost"


def lan_address() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(PROBE_ADDRESS)
        except OSError:
            return NO_NETWORK
        return str(probe.getsockname()[0])


def pairing_url(settings: Settings, lan_address: Callable[[], str] = lan_address) -> str:
    host = settings.host_ip or lan_address()
    return f"https://{host}:{settings.port}/#{urlencode({'token': settings.token})}"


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
