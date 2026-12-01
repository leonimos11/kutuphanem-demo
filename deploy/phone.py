"""Provision a one-Mac, home-LAN HTTPS endpoint for the existing catalog."""

import argparse
import contextlib
import fcntl
import ipaddress
import json
import os
import plistlib
import re
import secrets
import ssl
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

PROJECT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("LIBRARY_HOME", PROJECT / "instance")).resolve()
MOBILE = HOME / "mobile"
PRIVATE = MOBILE / "private"
PROFILE = MOBILE / "home.json"
RUNTIME = MOBILE / "runtime.json"
GATE = PRIVATE / "relay-token"
STOP = MOBILE / "stop"
ROOT = PRIVATE / "ev-koku.pem"
ROOT_KEY = PRIVATE / "ev-koku.key"
LEAF = PRIVATE / "telefon.pem"
LEAF_KEY = PRIVATE / "telefon.key"
OPENSSL = "/usr/bin/openssl"
NODE = "/Applications/ChatGPT.app/Contents/Resources/node"
PORT = 8443
NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local")
INTERFACE = re.compile(r"en[0-9]{1,3}")
MAC = re.compile(r"[0-9a-f]{1,2}(?::[0-9a-f]{1,2}){5}")
LAN_RANGES = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))


class PhoneError(Exception):
    pass


def local_network(interface):
    if not INTERFACE.fullmatch(interface):
        raise PhoneError("Geçersiz ev ağı arayüzü.")
    result = subprocess.run(["/sbin/ifconfig", interface, "inet"], capture_output=True,
                            text=True, check=False, timeout=3)
    found = re.findall(r"\binet ([0-9.]+) netmask (0x[0-9a-fA-F]+)\b", result.stdout)
    if result.returncode or len(found) != 1:
        raise PhoneError("Mac’in ev ağındaki tekil IPv4 adresi bulunamadı.")
    address, mask = found[0]
    current = ipaddress.IPv4Interface(f"{address}/{ipaddress.IPv4Address(int(mask, 16))}")
    if not any(current.network.subnet_of(network) for network in LAN_RANGES):
        raise PhoneError("Telefon erişimi özel bir IPv4 ev ağı gerektirir.")
    return current


def announce_router(gateway, interface):
    result = subprocess.run(["/usr/sbin/arp", "-n", gateway], capture_output=True,
                            text=True, check=False, timeout=3)
    for address, mac, device in re.findall(r"\(([0-9.]+)\) at ([0-9a-f:]+) on (en[0-9]+)\b", result.stdout):
        if address == gateway and device == interface and MAC.fullmatch(mac):
            return mac
    raise PhoneError("Ev router’ı doğrulanamadı. Mac’in ev Wi‑Fi bağlantısını kontrol edin.")


def local_gateway(value, network):
    gateway = ipaddress.IPv4Address(value)
    if gateway not in network.network or gateway in (network.ip, network.network.network_address,
                                                       network.network.broadcast_address):
        raise PhoneError("Router adresi Mac ile aynı alt ağda olmalı.")
    return str(gateway)


def wifi_gateway(interface, network):
    result = subprocess.run(["/sbin/route", "-n", "get", "-ifscope", interface, "default"],
                            capture_output=True, text=True, check=False, timeout=3)
    found = dict(re.findall(r"^\s*(gateway|interface):\s+(\S+)\s*$", result.stdout, re.MULTILINE))
    if result.returncode or found.get("interface") != interface or not found.get("gateway"):
        raise PhoneError("Wi‑Fi ağ geçidi doğrulanamadı.")
    return local_gateway(found["gateway"], network)


def same_network(profile):
    network = local_network(profile["interface"])
    if str(network.network) != profile["network"]:
        raise PhoneError("Mac kayıtlı ev ağında değil.")
    gateway_mac = announce_router(profile["gateway"], profile["interface"])
    if gateway_mac != profile["gateway_mac"]:
        raise PhoneError("Mac kayıtlı ev router’ına bağlı değil.")
    return network


def write_json(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
        staged = Path(file.name)
        json.dump(value, file)
        file.flush()
        os.fsync(file.fileno())
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def command(*args):
    result = subprocess.run([OPENSSL, *map(str, args)], capture_output=True, check=False, timeout=30)
    if result.returncode:
        raise PhoneError("Yerel HTTPS sertifikası hazırlanamadı.")
    return result.stdout


def ensure_root():
    if ROOT.exists() and ROOT_KEY.exists():
        return
    if ROOT.exists() or ROOT_KEY.exists():
        raise PhoneError("Yerel sertifika anahtarı veya sertifika eksik. Mevcut güven zinciri korunuyor.")
    with tempfile.TemporaryDirectory(dir=PRIVATE) as path:
        certificate, key = Path(path) / "ca.pem", Path(path) / "ca.key"
        command("req", "-x509", "-newkey", "rsa:3072", "-nodes", "-sha256", "-days", 1825,
                "-subj", "/CN=Kutuphanem Ev Kok Sertifikasi",
                "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash",
                "-out", certificate, "-keyout", key)
        os.replace(key, ROOT_KEY)
        os.replace(certificate, ROOT)


def ensure_leaf(address, hostname):
    state = PRIVATE / "leaf.json"
    wanted = {"ip": address, "host": hostname}
    try:
        saved = json.loads(state.read_text())
    except (OSError, ValueError):
        saved = None
    if saved == wanted and LEAF.exists() and LEAF_KEY.exists():
        valid = subprocess.run([OPENSSL, "x509", "-in", LEAF, "-checkend", "604800", "-noout"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
        if valid.returncode == 0:
            return
    with tempfile.TemporaryDirectory(dir=PRIVATE) as path:
        staging = Path(path)
        ext = staging / "extensions"
        names = "IP:" + address + ((",DNS:" + hostname) if hostname else "")
        ext.write_text("basicConstraints=critical,CA:FALSE\n"
                       "keyUsage=critical,digitalSignature,keyEncipherment\n"
                       "extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\n"
                       "authorityKeyIdentifier=keyid,issuer\nsubjectAltName=" + names + "\n")
        certificate, key, csr = (staging / item for item in ("leaf.pem", "leaf.key", "leaf.csr"))
        command("req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256",
                "-subj", "/CN=" + (hostname or address), "-out", csr, "-keyout", key)
        command("x509", "-req", "-in", csr, "-CA", ROOT, "-CAkey", ROOT_KEY,
                "-set_serial", "0x01" + secrets.token_hex(16), "-days", 90, "-sha256",
                "-extfile", ext, "-out", certificate)
        command("verify", "-purpose", "sslserver", "-CAfile", ROOT, certificate)
        os.replace(key, LEAF_KEY)
        os.replace(certificate, LEAF)
        write_json(state, wanted)


def load_profiles():
    try:
        entries = json.loads(PROFILE.read_text())
    except (OSError, ValueError) as exc:
        raise PhoneError("Önce ev router’ını tanımlayın.") from exc
    if isinstance(entries, dict) and "profiles" not in entries:
        entries = {"profiles": [entries]}
    profiles = entries.get("profiles") if isinstance(entries, dict) else None
    if not isinstance(profiles, list) or not profiles:
        raise PhoneError("Ev ağı yapılandırması okunamadı.")
    for profile in profiles:
        if not isinstance(profile, dict) or any(
            not isinstance(profile.get(field), str)
            for field in ("interface", "network", "gateway", "gateway_mac", "hostname")
        ) or profile.get("kind", "home") not in {"home", "hotspot"}:
            raise PhoneError("Ev ağı kaydı geçersiz.")
    return profiles


def matching_profile():
    for registered in load_profiles():
        try:
            if registered.get("kind") == "hotspot":
                interface = registered["interface"]
                network = local_network(interface)
                gateway = wifi_gateway(interface, network)
                if announce_router(gateway, interface) != registered["gateway_mac"]:
                    continue
                return {**registered, "gateway": gateway, "network": str(network.network)}, network
            return registered, same_network(registered)
        except (PhoneError, OSError, ValueError, subprocess.TimeoutExpired):
            continue
    raise PhoneError("Mac izinli bir ev ağına veya Galaxy hotspot’una bağlı değil.")


def provision(args):
    network = local_network(args.interface)
    if args.hotspot:
        gateway = wifi_gateway(args.interface, network)
        if args.gateway and args.gateway != gateway:
            raise PhoneError("Girilen adres etkin hotspot ağ geçidiyle eşleşmiyor.")
    else:
        if not args.gateway:
            raise PhoneError("Ev ağını kaydederken router adresini belirtin.")
        gateway = local_gateway(args.gateway, network)
    hostname = args.hostname.lower()
    if hostname and not NAME.fullmatch(hostname):
        raise PhoneError("Geçersiz Bonjour adı.")
    profile = {"interface": args.interface, "network": str(network.network), "gateway": gateway,
               "gateway_mac": announce_router(gateway, args.interface), "hostname": hostname}
    profiles = load_profiles() if PROFILE.exists() else []
    if args.hotspot:
        profile["kind"] = "hotspot"
        same_router = [saved for saved in profiles if saved["interface"] == args.interface
                       and saved["gateway_mac"] == profile["gateway_mac"]]
        if any(saved.get("kind") != "hotspot" for saved in same_router):
            raise PhoneError("Mac kayıtlı bir ev ağına bağlı. Önce Galaxy hotspot’una geçin.")
        if same_router:
            profile = same_router[0]
    if profiles and profile not in profiles and not args.ekle:
        raise PhoneError("Yeni bir ağ eklemek için açık onay gerekir. Kurulumda --ekle kullanın.")
    ensure_root()
    publish_certificate(args.output, args.iphone_output)
    if profile not in profiles:
        write_json(PROFILE, {"profiles": [*profiles, profile]})


def write_public_file(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise PhoneError("Bu adda farklı bir sertifika dosyası zaten var.")
    else:
        with path.open("xb") as file:
            file.write(data)
        path.chmod(0o644)
    print(path)


def publish_certificate(path, iphone_path=None):
    certificate = command("x509", "-in", ROOT, "-outform", "DER")
    write_public_file(path, certificate)
    if iphone_path:
        ident = "local.kutuphanem.ev"
        certificate_id = uuid.uuid5(uuid.NAMESPACE_OID, certificate.hex())
        profile_id = uuid.uuid5(certificate_id, ident)
        profile = {
            "PayloadType": "Configuration", "PayloadVersion": 1, "PayloadIdentifier": ident,
            "PayloadUUID": str(profile_id).upper(), "PayloadDisplayName": "Kütüphanem Ev Sertifikası",
            "PayloadDescription": "Evdeki Kütüphanem uygulamasının HTTPS sertifikasına güvenmek için.",
            "PayloadRemovalDisallowed": False,
            "PayloadContent": [{
                "PayloadType": "com.apple.security.root", "PayloadVersion": 1,
                "PayloadIdentifier": ident + ".ca", "PayloadUUID": str(certificate_id).upper(),
                "PayloadDisplayName": "Kütüphanem Ev Kök Sertifikası", "PayloadContent": certificate,
                "PayloadCertificateFileName": "Kutuphanem-Ev.cer",
            }],
        }
        write_public_file(iphone_path, plistlib.dumps(profile))
    print(command("x509", "-in", ROOT, "-noout", "-fingerprint", "-sha256").decode().strip())


def addresses(profile):
    return [f"https://{host}:{profile['port']}" for host in profile["hosts"]]


def is_ready(profile):
    numeric = addresses(profile)[0]
    try:
        context = ssl.create_default_context(cafile=str(ROOT))
        with urlopen(numeric + "/telefon-durum/", timeout=2, context=context) as response:
            return response.status == 204
    except (OSError, URLError, ValueError):
        return False


def begin():
    profile, network = matching_profile()
    address = str(network.ip)
    if RUNTIME.exists():
        active = json.loads(RUNTIME.read_text())
        if (active.get("address") == address and active.get("network") == profile["network"]
                and active.get("gateway_mac") == profile["gateway_mac"] and active.get("gateway") == profile["gateway"]
                and active.get("kind", "home") == profile.get("kind", "home") and is_ready(active)):
            print("\n".join(addresses(active)))
            return
    backend_port = int(os.environ.get("LIBRARY_PORT", "8766"))
    with urlopen(f"http://127.0.0.1:{backend_port}/yerel-api/canli/", timeout=3) as response:
        if response.status != 204 or response.headers.get("Server") != "Kutuphane":
            raise PhoneError("Önce Mac’te Kütüphanem’i açın.")
    ensure_root()
    ensure_leaf(address, profile["hostname"])
    if not GATE.exists():
        with GATE.open("x") as file:
            file.write(secrets.token_urlsafe(48))
    hosts = [address] + ([profile["hostname"]] if profile["hostname"] else [])
    runtime = {**profile, "hosts": hosts, "backend_port": backend_port, "address": address,
               "netmask": str(network.netmask), "port": PORT, "gate": str(GATE), "stop": str(STOP),
               "leaf": str(LEAF), "leaf_key": str(LEAF_KEY)}
    write_json(RUNTIME, runtime)
    STOP.unlink(missing_ok=True)
    with (MOBILE / "telefon.log").open("a") as log:
        child = subprocess.Popen([NODE, str(PROJECT / "deploy" / "phone.js"), str(RUNTIME)],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    for _ in range(25):
        if is_ready(runtime):
            print("\n".join(addresses(runtime)))
            return
        if child.poll() is not None:
            break
        time.sleep(0.2)
    STOP.touch(mode=0o600)
    raise PhoneError("Ev ağı HTTPS erişimi başlatılamadı. Telefon bağlantısı kapalı kaldı.")


def main():
    parser = argparse.ArgumentParser(description="Ev ağına özel telefon bağlantısı")
    actions = parser.add_subparsers(dest="action", required=True)
    setup = actions.add_parser("kur")
    setup.add_argument("--interface", required=True)
    setup.add_argument("--gateway")
    setup.add_argument("--hotspot", action="store_true", help="Etkin Galaxy hotspot’unu doğrular.")
    setup.add_argument("--hostname", default="")
    setup.add_argument("--output", type=Path, required=True)
    setup.add_argument("--iphone-output", type=Path)
    setup.add_argument("--ekle", action="store_true", help="Mevcut ev ağlarını koruyup onaylı bir ağ ekler.")
    actions.add_parser("ac")
    actions.add_parser("durum")
    actions.add_parser("kapat")
    args = parser.parse_args()
    os.umask(0o077)
    MOBILE.mkdir(parents=True, exist_ok=True, mode=0o700)
    PRIVATE.mkdir(exist_ok=True, mode=0o700)
    with (MOBILE / "control.lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        try:
            if args.action == "kur":
                provision(args)
            elif args.action == "ac":
                begin()
            elif args.action == "kapat":
                STOP.touch(mode=0o600)
                print("Telefon bağlantısı kapatılıyor.")
            elif RUNTIME.is_file() and is_ready(json.loads(RUNTIME.read_text())):
                print("\n".join(addresses(json.loads(RUNTIME.read_text()))))
            else:
                parser.exit(1, "Telefon bağlantısı kapalı.\n")
        except (PhoneError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
