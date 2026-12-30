#!/usr/bin/env python3
"""Build nnn, then run python3 misc/test/test-batch-rename.py."""

import fcntl
import os
from pathlib import Path
import pty
import select
import shlex
import struct
import subprocess
import tempfile
import termios
import time
import unittest


NNN = Path(os.environ.get("NNN_TEST_BINARY", Path(__file__).resolve().parents[2] / "nnn")).resolve()


class BatchRenameTest(unittest.TestCase):
    def rename(self, renames, others=(), dirs=(), answer=None):
        """Rename with the native batch renamer and return {name: original name}."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = root / "files"
            files.mkdir()
            for name in (*renames, *others):
                path = files / name
                if name in dirs:
                    path.mkdir()
                    path /= "content"
                path.write_text(name)
            names = root / "names"
            names.mkdir()
            for old, new in renames.items():
                (names / old).write_text(new + "\n")
            # Replace each line of the list with the new name, if there is one
            editor = root / "editor"
            editor.write_text("#!/bin/sh\n"
                              "while IFS= read -r name; do\n"
                              f"\tcat {shlex.quote(str(names))}/\"$name\" 2>/dev/null"
                              " || printf '%s\\n' \"$name\"\n"
                              'done < "$1" > "$1.new"\n'
                              'mv "$1.new" "$1"\n')
            editor.chmod(0o755)
            env = {"HOME": directory, "TERM": "xterm", "PATH": os.defpath,
                   "EDITOR": str(editor), "VISUAL": str(editor)}
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
            screen = b""

            def wait_for(text):
                nonlocal screen
                deadline = time.monotonic() + 10
                while text not in screen:
                    self.assertLess(time.monotonic(), deadline, screen)
                    if select.select([master], [], [], 0.1)[0]:
                        screen += os.read(master, 4096)
                before, screen = screen.split(text, 1)
                return before

            def ctty():
                fcntl.ioctl(0, termios.TIOCSCTTY, 0)

            with subprocess.Popen([NNN, files], env=env, stdin=slave, stdout=slave, stderr=slave,
                                  start_new_session=True, preexec_fn=ctty) as proc:
                try:
                    status = b"1/%d " % len((*renames, *others))
                    wait_for(status)
                    os.write(master, b"r")
                    if answer:
                        wait_for(b"overwrite")
                        os.write(master, answer + b"\n")
                    self.assertNotIn(b"overwrite", wait_for(status))
                    os.write(master, b"Q")
                    # nnn may not exit until its output is read
                    deadline = time.monotonic() + 10
                    while proc.poll() is None:
                        self.assertLess(time.monotonic(), deadline)
                        if select.select([master], [], [], 0.1)[0]:
                            os.read(master, 4096)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    os.close(slave)
                    os.close(master)
            return {p.name: (p / "content" if p.is_dir() else p).read_text() for p in files.iterdir()}

    def check(self, renames, **kwargs):
        self.assertEqual(self.rename(renames, **kwargs), {new: old for old, new in renames.items()})

    def test_independent_names(self):
        self.check({"a": "x", "b": "b", "c": "with space", "d": "quote'\"$(d)&\\1"})

    def test_shift_up(self):
        self.check({"p1": "p2", "p2": "p3", "p3": "p4"})

    def test_shift_down(self):
        self.check({"p2": "p1", "p3": "p2", "p4": "p3"})

    def test_swap(self):
        self.check({"a": "b", "b": "a", "c": "c"})

    def test_cycles_and_chain(self):
        self.check({"a": "b", "b": "c", "c": "a", "d": "e", "e": "d", "f": "g", "g": "h"})

    def test_swap_directories(self):
        self.check({"a": "b", "b": "a"}, dirs=("a", "b"))

    def test_numerically_equal_names(self):
        self.check({"1": "01", "2": "2.0", "3": "3"})

    def test_existing_file_is_kept_when_declined(self):
        self.assertEqual(self.rename({"a": "z", "b": "b"}, others=("z",), answer=b"n"),
                         {"a": "a", "b": "b", "z": "z"})

    def test_duplicate_name_entering_a_swap(self):
        self.assertEqual(self.rename({"a": "b", "b": "c", "c": "b"}, answer=b"n"),
                         {"a": "a", "b": "c", "c": "b"})


if __name__ == "__main__":
    unittest.main()
