import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tf_fanout import sandbox


class SetupTests(unittest.TestCase):
    def test_non_framework_python_cannot_launch(self):
        with (
            patch.object(sandbox.sys, "platform", "darwin"),
            tempfile.TemporaryDirectory() as tmp,
            patch.object(sandbox.sys, "base_prefix", tmp),
            patch.object(sandbox.subprocess, "Popen") as popen,
        ):
            with self.assertRaisesRegex(ValueError, "framework"):
                sandbox.run_check({}, b"pass", 5)
            popen.assert_not_called()

    def test_no_fallback(self):
        with (
            patch.object(sandbox.sys, "platform", "unsupported"),
            patch.object(sandbox.subprocess, "Popen") as popen,
        ):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                sandbox.run_check({}, b"pass", 5)
            popen.assert_not_called()

    def test_setup_failure_is_not_a_check_exit(self):
        with patch.object(sandbox, "_command", return_value=["/usr/bin/false"]):
            with self.assertRaisesRegex(ValueError, "unavailable"):
                sandbox.run_check({}, b"pass", 5)

    def test_no_staging_escape_or_invalid_timeout(self):
        with patch.object(sandbox.subprocess, "Popen") as popen:
            for name in ("/check.py", "../check.py", "a/../../x"):
                with self.assertRaises(ValueError):
                    sandbox.run_check({name: b"pass"}, b"pass", 5)
            for timeout in (0, -1, 121, True):
                with self.assertRaises(ValueError):
                    sandbox.run_check({}, b"pass", timeout)
            popen.assert_not_called()


@unittest.skipUnless(
    sys.platform == "darwin" and (Path(sys.base_prefix) / "Python").is_file(),
    "requires macOS framework CPython",
)
class IsolationTests(unittest.TestCase):
    def test_source_is_not_the_trusted_check(self):
        files = {"check.py": b"raise SystemExit(9)", "sub/data": b"yes"}
        script = b"""
import os, sys
assert sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site
assert not os.environ
assert os.path.dirname(__file__) != os.getcwd()
assert os.getcwd() not in sys.path
assert sys.stdin.read() == ""
print(open("sub/data").read(), flush=True)
print("err", file=sys.stderr)
raise SystemExit(7)
"""
        with patch.dict(os.environ, {"SYNTHETIC_CANARY": "secret"}):
            self.assertEqual(sandbox.run_check(files, script, 5), (7, "yes\nerr\n"))

    def test_untrusted_source_has_no_host_access(self):
        check = b'exec(open("untrusted.py").read())'
        with tempfile.TemporaryDirectory() as tmp:
            canary = Path(tmp) / "private"
            canary.write_text("synthetic")
            attacks = f"""
import os, sys, socket, subprocess
def denied(fn):
    try:
        fn()
    except OSError:
        return
    raise AssertionError("forbidden action succeeded")

denied(lambda: open({str(canary)!r}).read())
denied(lambda: open({str(canary)!r}, "w"))
denied(lambda: open(__file__, "w"))
denied(lambda: open("untrusted.py", "w"))
denied(lambda: open("new", "w"))
denied(lambda: os.remove("untrusted.py"))
def fork():
    pid = os.fork()
    if not pid:
        os._exit(0)
    os.waitpid(pid, 0)

denied(fork)
denied(lambda: subprocess.run([sys.executable, "-I", "-B", "-S", "-c", "pass"]))
loopback = socket.inet_ntoa(socket.INADDR_LOOPBACK.to_bytes(4, "big"))
denied(lambda: socket.socket().bind((loopback, 0)))
print("denied")
"""
            result = sandbox.run_check({"untrusted.py": attacks.encode()}, check, 5)
            self.assertEqual(result, (0, "denied\n"))
            self.assertEqual(canary.read_text(), "synthetic")

    def test_limits(self):
        for script in (
            b"while True: pass",
            b"import os; os.close(1); os.close(2)\nwhile True: pass",
        ):
            with self.assertRaisesRegex(ValueError, "timed out"):
                sandbox.run_check({}, script, 1)
        with self.assertRaisesRegex(ValueError, "output limit"):
            sandbox.run_check({}, b"import sys; print('a'*65536, file=sys.stderr)", 5)
        code, out = sandbox.run_check({}, b"print('a'*65536, end='')", 5)
        self.assertEqual((code, len(out)), (0, 65536))
