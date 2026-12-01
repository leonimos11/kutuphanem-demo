import ipaddress
import json
import re
import secrets

LOCAL_NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local")
LOCAL_NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


def phone_address(value):
    try:
        address = ipaddress.IPv4Address(value)
    except (ipaddress.AddressValueError, TypeError):
        return False
    return any(address in network for network in LOCAL_NETWORKS)


def runtime(home):
    try:
        data = json.loads((home / "mobile" / "runtime.json").read_text())
        address, network, port = data["address"], ipaddress.IPv4Network(data["network"]), data["port"]
        if not phone_address(address) or ipaddress.IPv4Address(address) not in network or port != 8443:
            return None
        if data["hostname"] and not LOCAL_NAME.fullmatch(data["hostname"]):
            return None
        kind = data.get("kind", "home")
        if kind not in {"home", "hotspot"}:
            return None
        hotspot_gateway = None
        if kind == "hotspot":
            hotspot_gateway = data["gateway"]
            gateway = ipaddress.IPv4Address(hotspot_gateway)
            if gateway not in network or gateway in (network.network_address, network.broadcast_address) or hotspot_gateway == address:
                return None
        return address, network, port, data["hostname"], hotspot_gateway
    except (OSError, ValueError, KeyError, TypeError):
        return None


class LocalHosts(list):
    def __init__(self, home):
        super().__init__(["127.0.0.1"])
        self.home = home

    def __iter__(self):
        yield from super().__iter__()
        state = runtime(self.home)
        if state:
            address, _, _, hostname, _ = state
            yield address
            if hostname:
                yield hostname


def accept_phone(home, environ):
    supplied = environ.get("HTTP_X_LIBRARY_MOBILE_TOKEN", "")
    client = environ.get("HTTP_X_LIBRARY_MOBILE_CLIENT", "")
    if not supplied or not phone_address(client) or (home / "mobile" / "stop").exists():
        return False
    state = runtime(home)
    if state is None:
        return False
    address, network, port, hostname, hotspot_gateway = state
    hosts = {f"{address}:{port}"}
    if hostname:
        hosts.add(f"{hostname}:{port}")
    if environ.get("HTTP_HOST") not in hosts or ipaddress.IPv4Address(client) not in network:
        return False
    if hotspot_gateway and client not in {address, hotspot_gateway}:
        return False
    try:
        secret = (home / "mobile" / "private" / "relay-token").read_bytes().strip()
    except OSError:
        return False
    if not secret or not secrets.compare_digest(supplied.encode(), secret):
        return False
    environ["REMOTE_ADDR"] = client
    environ["wsgi.url_scheme"] = "https"
    environ["LIBRARY_PHONE"] = "1"
    if hotspot_gateway:
        environ["LIBRARY_PHONE_HOTSPOT"] = "1"
    return True
