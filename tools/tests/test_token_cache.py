"""The DigiKey access token is cached in a private per-user folder, bound to the
client id, and the old shared temp file is never read."""
import io, json, os, stat, sys, tempfile, threading, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
for sub in ("kicad/scripts", "digikey/scripts", "spice/scripts"):
    p = str(ROOT / "skills" / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

from kicad_core import token_cache  # noqa: E402
import lifecycle_engine  # noqa: E402
import provider_digikey  # noqa: E402
import spice_spec_fetcher  # noqa: E402

POSIX = sys.platform != "win32"


class _Env(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = self._tmp.name
        env = {"HOME": self.home, "XDG_CACHE_HOME": os.path.join(self.home, "xdg"),
               "LOCALAPPDATA": os.path.join(self.home, "local")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)
        base = env["LOCALAPPDATA"] if not POSIX else env["XDG_CACHE_HOME"]
        self.file = os.path.join(base, "kicad-happy", "digikey_token.json")


class TokenCacheTest(_Env):
    def test_round_trip_client_binding_and_expiry(self):
        with mock.patch("time.time", return_value=1000.0):
            token_cache.store_token("digikey_token", "cid", "T", 540)
            self.assertEqual(token_cache.load_token("digikey_token", "cid"), "T")
            self.assertIsNone(token_cache.load_token("digikey_token", "other"))
        with mock.patch("time.time", return_value=1540.5):
            self.assertIsNone(token_cache.load_token("digikey_token", "cid"))

    @unittest.skipUnless(POSIX, "POSIX modes")
    def test_modes(self):
        token_cache.store_token("digikey_token", "cid", "T", 540)
        self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.file)).st_mode), 0o700)

    @unittest.skipUnless(POSIX, "POSIX modes")
    def test_loose_mode_symlink_and_garbage_are_rejected(self):
        token_cache.store_token("digikey_token", "cid", "T", 540)
        os.chmod(self.file, 0o644)
        self.assertIsNone(token_cache.load_token("digikey_token", "cid"))
        os.chmod(self.file, 0o600)
        self.assertEqual(token_cache.load_token("digikey_token", "cid"), "T")
        real = self.file + ".real"
        os.replace(self.file, real)
        os.symlink(real, self.file)
        self.assertIsNone(token_cache.load_token("digikey_token", "cid"))
        os.unlink(self.file)
        for body in ("[1, 2]", "not json", '{"client_id": "cid", "token": 5, "expires_at": 9e99}'):
            with open(self.file, "w") as f:
                f.write(body)
            os.chmod(self.file, 0o600)
            self.assertIsNone(token_cache.load_token("digikey_token", "cid"), body)


class ConcurrentStoreTest(_Env):
    def test_two_threads_storing_at_once_both_succeed(self):
        # The first writer pauses mid-write while a second thread of the same process
        # stores; neither may disturb the other's temp file.
        real_dump = json.dump
        first_writing, second_done = threading.Event(), threading.Event()
        calls = []

        def dump(obj, f, *a, **k):
            calls.append(obj["token"])
            if len(calls) == 1:
                first_writing.set()
                second_done.wait(5)
            return real_dump(obj, f, *a, **k)

        with mock.patch.object(token_cache.json, "dump", dump):
            first = threading.Thread(
                target=token_cache.store_token, args=("digikey_token", "cid", "A", 540))
            first.start()
            self.assertTrue(first_writing.wait(5))
            token_cache.store_token("digikey_token", "cid", "B", 540)
            second_done.set()
            first.join(5)
        self.assertEqual(calls, ["A", "B"])
        self.assertEqual(token_cache.load_token("digikey_token", "cid"), "A")
        self.assertEqual(os.listdir(os.path.dirname(self.file)), ["digikey_token.json"])
        if POSIX:
            self.assertEqual(stat.S_IMODE(os.stat(self.file).st_mode), 0o600)


class DeepJsonTest(_Env):
    def test_deeply_nested_json_is_a_miss(self):
        token_cache.store_token("digikey_token", "cid", "T", 540)
        with open(self.file, "w") as f:
            f.write("[" * 100000)
        if POSIX:
            os.chmod(self.file, 0o600)
        self.assertIsNone(token_cache.load_token("digikey_token", "cid"))


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class CallersTest(_Env):
    def setUp(self):
        super().setUp()
        p = mock.patch.dict(os.environ, {"DIGIKEY_CLIENT_ID": "cid",
                                         "DIGIKEY_CLIENT_SECRET": "sec"})
        p.start()
        self.addCleanup(p.stop)

    def _check(self, get, unwrap):
        fake_tmp = os.path.join(self.home, "faketmp")
        os.makedirs(fake_tmp)
        p = mock.patch("tempfile.tempdir", fake_tmp)
        p.start()
        self.addCleanup(p.stop)
        old = os.path.join(fake_tmp, "digikey_token_cache.json")
        with open(old, "w") as f:
            json.dump({"access_token": "EVIL", "token": "EVIL", "client_id": "cid",
                       "expires_at": 9e99}, f)
        with mock.patch("urllib.request.urlopen",
                        side_effect=lambda *a, **k: _Resp(b'{"access_token": "T1"}')) as uo:
            self.assertEqual(unwrap(get()), "T1")
            self.assertEqual(unwrap(get()), "T1")
            self.assertEqual(uo.call_count, 1)

    def test_lifecycle_audit(self):
        self._check(lifecycle_engine._get_digikey_token, lambda r: r[0])

    def test_provider_digikey(self):
        self._check(provider_digikey._get_digikey_token, lambda r: r)

    def test_spice_spec_fetcher(self):
        self._check(spice_spec_fetcher._get_digikey_token, lambda r: r)

    def _check_malformed(self, get):
        for body in (b"[]", b'""', b"5", b"null", b"not json", b'"\xff"', b"{}",
                     b'{"access_token": ""}', b'{"access_token": 5}',
                     b'{"access_token": null}', b'{"access_token": ["T1"]}'):
            with self.subTest(body), \
                    mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: _Resp(body)):
                self.assertIsNone(get())
                self.assertFalse(os.path.exists(self.file), "cached")

    def test_lifecycle_audit_malformed_response(self):
        self._check_malformed(lifecycle_engine._get_digikey_token)

    def test_spice_spec_fetcher_malformed_response(self):
        self._check_malformed(spice_spec_fetcher._get_digikey_token)


if __name__ == "__main__":
    unittest.main()
