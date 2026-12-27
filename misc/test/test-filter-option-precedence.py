#!/usr/bin/env python3
"""Build nnn, then run python3 misc/test/test-filter-option-precedence.py."""

import fcntl
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import tempfile
import termios
import time
import unittest


NNN = Path(__file__).resolve().parents[2] / "nnn"


class FilterOptionPrecedenceTest(unittest.TestCase):
    def check_filter(self, env_opts, cli_opts, pattern, expected):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = root / "files"
            files.mkdir()
            for name in ("a_x_z", "az", "other"):
                (files / name).touch()
            output = root / "selection"
            env = {"HOME": directory, "TERM": "xterm", "PATH": os.defpath,
                   "NNN_OPTS": env_opts}
            master, slave = pty.openpty()
            screen = b""
            try:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
                with subprocess.Popen([NNN, *cli_opts, "-p", output, files], env=env,
                                      stdin=slave, stdout=slave, stderr=slave) as proc:
                    try:
                        deadline = time.monotonic() + 5
                        while b"other" not in screen:
                            remaining = deadline - time.monotonic()
                            if proc.poll() is not None:
                                self.fail(f"nnn exited at startup: {proc.returncode}, {screen!r}")
                            self.assertGreater(remaining, 0, screen)
                            if select.select([master], [], [], min(remaining, 0.1))[0]:
                                screen += os.read(master, 4096)
                        os.write(master, b"/" + pattern + b"\r")
                        self.assertEqual(proc.wait(timeout=5), 0)
                    finally:
                        if proc.poll() is None:
                            proc.kill()
            finally:
                os.close(slave)
                os.close(master)
            self.assertEqual(output.read_bytes(), os.fsencode(files / expected) + b"\n")

    def test_cli_fuzzy_overrides_env_regex(self):
        self.check_filter("-g", ["-z"], b"axz", "a_x_z")

    def test_cli_regex_overrides_env_fuzzy(self):
        self.check_filter("-z", ["-g"], b"^az$", "az")

    def test_env_filter_applies_without_cli_override(self):
        self.check_filter("-z", [], b"axz", "a_x_z")
        self.check_filter("-g", [], b"^az$", "az")

    def test_conflicts_in_one_source_still_fail(self):
        for env_opts, cli_opts in (("-gz", []), ("-zg", []), ("", ["-gz"]), ("", ["-zg"])):
            with self.subTest(env_opts=env_opts, cli_opts=cli_opts):
                result = subprocess.run([NNN, *cli_opts, "-V"], capture_output=True, timeout=5,
                                        env={"NNN_OPTS": env_opts})
                self.assertEqual(result.returncode, 1, result.stdout)


if __name__ == "__main__":
    unittest.main()
