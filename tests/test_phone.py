import ipaddress
import json
from argparse import Namespace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from deploy import phone
from kutuphane.middleware import ResponseHeaders
from kutuphane.phone_access import LocalHosts, accept_phone


class PhoneSecurityTest(SimpleTestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.home = Path(workspace.name)
        self.mobile = self.home / "mobile"
        private = self.mobile / "private"
        private.mkdir(parents=True)
        self.token = "synthetic-control-token"
        (private / "relay-token").write_text(self.token)
        (self.mobile / "runtime.json").write_text(json.dumps({
            "address": "192.168.6.19", "network": "192.168.6.0/24",
            "port": 8443, "hostname": "kitaplar.local",
        }))
        self.headers = {
            "HTTP_HOST": "192.168.6.19:8443", "HTTP_X_LIBRARY_MOBILE_TOKEN": self.token,
            "HTTP_X_LIBRARY_MOBILE_CLIENT": "192.168.6.41",
        }

    def test_trusted_local_ingress_maps_to_https(self):
        environ = dict(self.headers)
        self.assertTrue(accept_phone(self.home, environ))
        self.assertEqual(environ["wsgi.url_scheme"], "https")
        self.assertEqual(environ["REMOTE_ADDR"], "192.168.6.41")
        self.assertEqual(list(LocalHosts(self.home)), ["127.0.0.1", "192.168.6.19", "kitaplar.local"])

    def test_wrong_token_host_network_and_closed_service_fail(self):
        for name, value in [
            ("HTTP_HOST", "other.local:8443"),
            ("HTTP_X_LIBRARY_MOBILE_CLIENT", "192.168.77.41"),
            ("HTTP_X_LIBRARY_MOBILE_CLIENT", "198.51.100.41"),
            ("HTTP_X_LIBRARY_MOBILE_TOKEN", "different"),
        ]:
            with self.subTest(name=name, value=value):
                self.assertFalse(accept_phone(self.home, {**self.headers, name: value}))
        (self.mobile / "stop").touch()
        self.assertFalse(accept_phone(self.home, dict(self.headers)))

    def test_hotspot_only_accepts_the_gateway_and_local_mac(self):
        runtime_path = self.mobile / "runtime.json"
        runtime = json.loads(runtime_path.read_text())
        runtime_path.write_text(json.dumps({**runtime, "kind": "hotspot", "gateway": "192.168.6.61"}))
        self.assertFalse(accept_phone(self.home, dict(self.headers)))
        for peer in ("192.168.6.61", "192.168.6.19"):
            with self.subTest(peer=peer):
                environ = {**self.headers, "HTTP_X_LIBRARY_MOBILE_CLIENT": peer}
                self.assertTrue(accept_phone(self.home, environ))
                self.assertEqual(environ["LIBRARY_PHONE_HOTSPOT"], "1")

    def test_secured_cookies_and_hsts_apply_only_for_phone(self):
        def next_view(_request):
            response = HttpResponse()
            response.set_cookie("session", "test", httponly=True)
            return response

        wrapper = ResponseHeaders(next_view)
        factory = RequestFactory()
        mobile = wrapper(factory.get("/", secure=True, LIBRARY_PHONE="1"))
        self.assertTrue(mobile.cookies["session"]["secure"])
        self.assertEqual(mobile["Strict-Transport-Security"], "max-age=86400")
        local = wrapper(factory.get("/"))
        self.assertFalse(local.cookies["session"]["secure"])
        self.assertNotIn("Strict-Transport-Security", local)


class HomeProfilesTest(SimpleTestCase):
    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.profile_file = Path(workspace.name) / "home.json"
        profile_patch = patch.object(phone, "PROFILE", self.profile_file)
        profile_patch.start()
        self.addCleanup(profile_patch.stop)
        self.upstairs = self.profile(6, "02:10:20:30:40:60")
        self.downstairs = self.profile(7, "02:10:20:30:40:70")

    @staticmethod
    def profile(subnet, router):
        return {
            "interface": "en0", "network": f"192.168.{subnet}.0/24",
            "gateway": f"192.168.{subnet}.1", "gateway_mac": router, "hostname": "kitaplar.local",
        }

    def test_upgrade_legacy_profile_and_preserve_both_approved_networks(self):
        self.profile_file.write_text(json.dumps(self.upstairs))
        self.assertEqual(phone.load_profiles(), [self.upstairs])
        args = Namespace(interface="en0", gateway=self.downstairs["gateway"], hostname="kitaplar.local",
                         ekle=False, hotspot=False, output=Path("ignored.cer"), iphone_output=None)
        with patch.object(phone, "local_network", return_value=ipaddress.IPv4Interface("192.168.7.19/24")), \
                patch.object(phone, "announce_router", return_value=self.downstairs["gateway_mac"]), \
                patch.object(phone, "ensure_root"), patch.object(phone, "publish_certificate"):
            with self.assertRaises(phone.PhoneError):
                phone.provision(args)
            self.assertEqual(phone.load_profiles(), [self.upstairs])
            args.ekle = True
            phone.provision(args)
            phone.provision(args)
        self.assertEqual(phone.load_profiles(), [self.upstairs, self.downstairs])

    def test_select_only_the_current_network_with_the_registered_router(self):
        self.profile_file.write_text(json.dumps({"profiles": [self.upstairs, self.downstairs]}))
        for subnet, expected in ((6, self.upstairs), (7, self.downstairs)):
            local = ipaddress.IPv4Interface(f"192.168.{subnet}.19/24")
            with self.subTest(network=subnet):
                with patch.object(phone, "local_network", return_value=local), \
                        patch.object(phone, "announce_router", return_value=expected["gateway_mac"]):
                    self.assertEqual(phone.matching_profile(), (expected, local))
                with patch.object(phone, "local_network", return_value=local), \
                        patch.object(phone, "announce_router", return_value="02:10:20:30:40:00"):
                    with self.assertRaises(phone.PhoneError):
                        phone.matching_profile()

    def test_hotspot_tracks_a_new_ip_range_only_with_the_saved_gateway_identity(self):
        hotspot = {**self.downstairs, "kind": "hotspot"}
        self.profile_file.write_text(json.dumps({"profiles": [self.upstairs, hotspot]}))
        network = ipaddress.IPv4Interface("10.23.58.42/24")
        with (
            patch.object(phone, "local_network", return_value=network),
            patch.object(phone, "wifi_gateway", return_value="10.23.58.61"),
            patch.object(phone, "announce_router", return_value=hotspot["gateway_mac"]),
        ):
            active, detected = phone.matching_profile()
            self.assertEqual(detected, network)
            self.assertEqual(active["network"], "10.23.58.0/24")
            self.assertEqual(active["gateway"], "10.23.58.61")
        with (
            patch.object(phone, "local_network", return_value=network),
            patch.object(phone, "wifi_gateway", return_value="10.23.58.61"),
            patch.object(phone, "announce_router", return_value=self.upstairs["gateway_mac"]),
        ):
            with self.assertRaises(phone.PhoneError):
                phone.matching_profile()

    def test_reject_trying_to_enroll_a_home_router_as_hotspot(self):
        self.profile_file.write_text(json.dumps({"profiles": [self.upstairs]}))
        args = Namespace(interface="en0", gateway=None, hostname="kitaplar.local", ekle=True,
                         hotspot=True, output=Path("ignored.cer"), iphone_output=None)
        with (
            patch.object(phone, "local_network", return_value=ipaddress.IPv4Interface("192.168.6.19/24")),
            patch.object(phone, "wifi_gateway", return_value=self.upstairs["gateway"]),
            patch.object(phone, "announce_router", return_value=self.upstairs["gateway_mac"]),
            patch.object(phone, "ensure_root") as ensure_root,
        ):
            with self.assertRaises(phone.PhoneError):
                phone.provision(args)
        ensure_root.assert_not_called()
