"""The clipboard of an RDP session: text, images and files, both ways. omaremote-rdp itself, between
a desktop of its own (sway, headless) with wl-copy and wl-paste, and rdp-clip-test as Windows."""
import base64
import glob
import os
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
BUILD = os.path.join(HERE, "..", "native", "build")
RDP, WINDOWS = os.path.join(BUILD, "omaremote-rdp"), os.path.join(BUILD, "rdp-clip-test")
TEXT, DIB, PNG, FILES = 13, 8, 0xC0F1, 0xC0F2


def png(w, h, pixel, alpha=False):
    rows = b"".join(b"\0" + b"".join(bytes(pixel(x, y)) for x in range(w)) for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b"")


def unpng(data):
    """Its size and RGB pixels (filters 0-4, 8 bits, no interlace: what libpng writes)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", data[:20]
    at, idat = 8, b""
    while at < len(data):
        n, t = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + n]
        if t == b"IHDR":
            w, h, _, kind = struct.unpack(">IIBB", body[:10])
        elif t == b"IDAT":
            idat += body
        at += 12 + n
    bpp = {2: 3, 6: 4}[kind]
    raw, out, last = zlib.decompress(idat), b"", bytes(w * bpp)
    for y in range(h):
        f, row = raw[y * (w * bpp + 1)], bytearray(raw[y * (w * bpp + 1) + 1:(y + 1) * (w * bpp + 1)])
        for i in range(len(row)):
            a, b, c = row[i - bpp] if i >= bpp else 0, last[i], last[i - bpp] if i >= bpp else 0
            p = a + b - c
            row[i] = (row[i] + [0, a, b, (a + b) // 2, min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]][f]) & 255
        last = bytes(row)
        out += b"".join(last[i:i + 3] for i in range(0, len(last), bpp))
    return w, h, out


def dib(w, h, pixel, bits=24, down=False, compression=0, masks=b"", palette=b"", colors=0, header=40):
    rows = []
    for y in range(h):
        row = pixel(y)
        rows.append(row + bytes(-len(row) % 4))
    if not down:
        rows.reverse()
    head = struct.pack("<IiiHHIIiiII", header, w, -h if down else h, 1, bits, compression, 0, 0, 0, colors, 0)
    return head + masks + palette + b"".join(rows)


def tool(*args, data=b""):
    return subprocess.run([WINDOWS, *args], input=data, capture_output=True, timeout=20).stdout


@unittest.skipUnless(os.path.exists(WINDOWS), "needs the native build (ninja -C native/build)")
class Conversions(unittest.TestCase):
    def test_png_to_dib(self):
        out = tool("png2dib", data=png(3, 2, lambda x, y: (x, y, 200)))
        self.assertEqual(struct.unpack("<IiiHHI", out[:20]), (40, 3, 2, 1, 24, 0))
        self.assertEqual(out[40:], bytes([200, 1, 0, 200, 1, 1, 200, 1, 2, 0, 0, 0, 200, 0, 0, 200, 0, 1, 200, 0, 2, 0, 0, 0]))

    def test_transparent_is_white_on_windows(self):
        self.assertEqual(tool("png2dib", data=png(1, 1, lambda x, y: (9, 9, 9, 0), alpha=True))[40:43], b"\xff\xff\xff")

    def test_dib_to_png(self):
        want = (2, 2, bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]))
        bgr = lambda y: [bytes([3, 2, 1, 6, 5, 4]), bytes([9, 8, 7, 12, 11, 10])][y]
        self.assertEqual(unpng(tool("dib2png", data=dib(2, 2, bgr))), want)
        self.assertEqual(unpng(tool("dib2png", data=dib(2, 2, bgr, down=True))), want)
        bgrx = lambda y: bgr(y)[:3] + b"\0" + bgr(y)[3:] + b"\0"
        self.assertEqual(unpng(tool("dib2png", data=dib(2, 2, bgrx, bits=32))), want)
        masks = struct.pack("<III", 0xFF, 0xFF00, 0xFF0000)  # R G B in memory
        rgbx = lambda y: b"".join(bgrx(y)[i:i + 3][::-1] + b"\0" for i in (0, 4))
        self.assertEqual(unpng(tool("dib2png", data=dib(2, 2, rgbx, bits=32, compression=3, masks=masks))), want)
        self.assertEqual(unpng(tool("dib2png", data=dib(2, 1, lambda y: struct.pack("<HH", 0x7C00, 0x1F), bits=16)))[2],
                         bytes([255, 0, 0, 0, 0, 255]))
        self.assertEqual(unpng(tool("dib2png", data=dib(3, 1, lambda y: b"\x01\x02", bits=4, palette=bytes([0, 0, 9, 0, 5, 6, 7, 0, 1, 1, 1, 0]), colors=3)))[2],
                         bytes([9, 0, 0, 7, 6, 5, 9, 0, 0]))

    def test_broken_images_give_nothing(self):
        good = dib(2, 2, lambda y: bytes(6))
        for bad in (b"", good[:39], good[:-1], b"\xff" * 80, struct.pack("<IiiHHIIiiII", 40, 60000, 60000, 1, 24, 0, 0, 0, 0, 0, 0) + bytes(99),
                    struct.pack("<IiiHHIIiiII", 40, 2, -2**31, 1, 24, 0, 0, 0, 0, 0, 0) + bytes(99),
                    struct.pack("<IiiHHIIiiII", 40, 2, 2, 1, 24, 0, 0, 0, 0, 2**32 - 1, 0) + bytes(99)):
            self.assertEqual(tool("dib2png", data=bad), b"")
        for bad in (b"", b"\x89PNG\r\n\x1a\n", png(2, 2, lambda x, y: (0, 0, 0))[:-30]):
            self.assertEqual(tool("png2dib", data=bad), b"")

    def test_names(self):
        self.assertEqual(tool("windows", 'a b/c:d?"e"\\f').decode(), "a b\\c_d__e__f")
        self.assertEqual(tool("unix", "a b\\c.txt"), b"a b/c.txt")
        for bad in ("..\\x", "a\\..\\..\\x", "\\x", "/etc/x", "a\\\\b", "", "a\nb", "."):
            self.assertEqual(tool("unix", bad), b"refused", bad)


@unittest.skipUnless(os.path.exists(WINDOWS) and all(map(shutil.which, ("sway", "wl-copy", "wl-paste", "openssl"))),
                     "needs the native build, sway, wl-clipboard and openssl")
class Session(unittest.TestCase):
    args = ["/clipboard:files-to:all"]
    env = {}

    @classmethod
    def setUpClass(cls):
        cls.top = tempfile.mkdtemp(prefix="rdpclip-")
        cls.addClassCleanup(shutil.rmtree, cls.top, True)
        run = os.path.join(cls.top, "run")
        os.mkdir(run, 0o700)
        conf = os.path.join(cls.top, "sway")
        with open(conf, "w") as f:
            f.write("output HEADLESS-1 resolution 640x480\nxwayland disable\n")
        cls.desk = {"HOME": cls.top, "PATH": "/usr/bin", "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": run, "WLR_BACKENDS": "headless",
                    "WLR_RENDERER": "pixman", "WLR_LIBINPUT_NO_DEVICES": "1"}
        sway = subprocess.Popen(["sway", "-c", conf], env=cls.desk, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.addClassCleanup(lambda: (sway.terminate(), sway.wait(10)))
        end = time.monotonic() + 15
        while not (found := [n for n in os.listdir(run) if re.fullmatch(r"wayland-\d+", n)]):
            assert time.monotonic() < end and sway.poll() is None, "sway did not start"
            time.sleep(.05)
        cls.desk["WAYLAND_DISPLAY"] = found[0]
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", cls.top + "/key", "-out", cls.top + "/cert",
                        "-days", "2", "-subj", "/CN=localhost"], check=True, capture_output=True)

    def setUp(self):
        self.d = tempfile.mkdtemp(dir=self.top)
        with socket.create_server(("127.0.0.1", 0)) as s:
            port = s.getsockname()[1]
        self.said, self.cond = [], threading.Condition()
        self.windows = subprocess.Popen([WINDOWS, "serve", str(port), self.top + "/cert", self.top + "/key", self.d], text=True, bufsize=1,
                                        env=dict(self.desk, **self.env), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.addCleanup(self.windows.stdout.close)
        self.addCleanup(self.windows.wait)
        self.addCleanup(self.windows.kill)
        threading.Thread(target=self.listen, args=(self.windows.stdout, "win "), daemon=True).start()
        self.heard("win listening")
        path = os.path.join(self.d, "sock")
        self.log = open(os.path.join(self.d, "log"), "w+")
        self.addCleanup(self.log.close)
        self.cache = os.path.join(self.d, "cache")
        self.rdp = subprocess.Popen([RDP], env=dict(self.desk, OMAREMOTE_SOCKET=path, XDG_CACHE_HOME=self.cache), stdin=subprocess.PIPE, text=True,
                                    stdout=self.log, stderr=self.log)
        self.addCleanup(self.rdp.wait)
        self.addCleanup(self.rdp.kill)
        self.rdp.stdin.write("\n".join([f"/v:127.0.0.1:{port}", "/u:x", "/p:x", "/sec:tls", "/cert:ignore", "/size:640x480", *self.args]) + "\n")
        self.rdp.stdin.close()
        self.ui = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.ui.close)
        end = time.monotonic() + 10
        while True:
            try:
                self.ui.connect(path)
                break
            except OSError:
                assert time.monotonic() < end, "no socket"
                time.sleep(.02)
        lines = self.ui.makefile("r")
        self.addCleanup(lambda: (self.ui.shutdown(socket.SHUT_RDWR), lines.close()) if self.rdp.poll() is None else lines.close())
        threading.Thread(target=self.listen, args=(lines, "ui "), daemon=True).start()

    def listen(self, stream, who):
        try:
            for line in stream:
                with self.cond:
                    self.said.append(who + line.rstrip("\n"))
                    self.cond.notify_all()
        except (OSError, ValueError):
            pass

    def heard(self, start, timeout=10, after=0):
        """The first line since after that starts so; and forgets the lines up to it."""
        end = time.monotonic() + timeout
        with self.cond:
            while True:
                for i, line in enumerate(self.said):
                    if line.startswith(start):
                        del self.said[:i + 1]
                        return line
                left = end - time.monotonic()
                if left <= 0:
                    self.log.flush()
                    with open(self.log.name) as f:
                        self.fail(f"never: {start}\n{self.said}\n{f.read()[-3000:]}")
                self.cond.wait(left)

    def win(self, line):
        self.windows.stdin.write(line + "\n")

    def say(self, line):
        self.ui.sendall(line.encode() + b"\n")

    def focus(self):
        self.say("focus 2")
        time.sleep(.2)

    def connected(self):
        """With the keyboard, and what this desktop held at the start out of the way."""
        subprocess.run(["wl-copy", "--clear"], env=self.desk, timeout=5)
        self.heard("win client")
        self.heard("win formats")
        self.focus()

    def copy(self, data, kind="text/plain"):
        subprocess.run(["wl-copy", "--type", kind], input=data, env=self.desk, check=True, timeout=5)

    def types(self):
        return subprocess.run(["wl-paste", "--list-types"], env=self.desk, capture_output=True, text=True, timeout=5).stdout.split("\n")

    def offered(self, kind, timeout=8):
        end = time.monotonic() + timeout
        while kind not in self.types():
            if time.monotonic() > end:
                self.log.flush()
                with open(self.log.name) as f:
                    self.fail(f"never offered here: {kind} ({self.types()})\n{f.read()[-3000:]}")
            time.sleep(.05)

    def paste(self, kind="text/plain", timeout=30):
        return subprocess.run(["wl-paste", "--no-newline", "--type", kind], env=self.desk, capture_output=True, timeout=timeout).stdout

    def got(self, what):
        self.win(f"get {what}")
        self.assertNotIn("failed", self.heard("win got", 20))
        with open(os.path.join(self.d, "got"), "rb") as f:
            return f.read()

    def there(self, name, data):
        path = os.path.join(self.d, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
        return path


class Text(Session):
    def test_both_ways(self):
        self.connected()
        self.copy("héllo\nwörld".encode())
        self.assertEqual(self.heard("win formats"), f"win formats {TEXT}")
        self.assertEqual(self.got(TEXT).decode("utf-16-le"), "héllo\nwörld\0")
        self.win("offer text=" + self.there("t", "né à\r\nWindows".encode()))
        self.offered("text/plain")
        self.assertEqual(self.paste(), "né à\r\nWindows".encode())
        big = "é".encode() * 300000
        self.win("offer text=" + self.there("t", big))
        self.heard("win asked 13")
        time.sleep(.5)
        self.assertEqual(self.paste(), big)

    def test_a_copy_from_before_connecting_is_offered(self):
        self.copy(b"before")
        self.heard("win client")
        self.focus()
        while self.heard("win formats") != f"win formats {TEXT}":
            pass
        self.assertEqual(self.got(TEXT).decode("utf-16-le"), "before\0")

    def test_away_from_the_tab(self):
        self.connected()
        self.copy(b"one")
        self.heard(f"win formats {TEXT}")
        self.say("blur")
        time.sleep(.2)
        self.copy(b"private")
        self.assertEqual(self.heard("win formats"), "win formats")  # taken back at once
        self.win("offer text=" + self.there("t", b"from windows"))
        time.sleep(.5)
        self.assertEqual(self.paste(), b"private")  # held until the tab has the keyboard
        # What Windows copied itself is not taken away by a copy here.
        self.copy(b"private 2")
        time.sleep(.5)
        self.assertFalse([l for l in self.said if l.startswith("win formats")])

    def test_text_stays_after_the_session(self):
        self.connected()
        self.win("offer text=" + self.there("t", b"keep me"))
        self.offered("text/plain")
        time.sleep(.3)
        self.say("disconnect")
        self.rdp.wait(10)
        time.sleep(.3)
        self.assertEqual(self.paste(), b"keep me")


class Reconnect(Session):
    args = ["/clipboard:files-to:all", "+auto-reconnect", "/auto-reconnect-max-retries:5"]

    def test_goes_on_after_the_line_dropped(self):
        self.connected()
        self.win("offer text=" + self.there("t", b"from before"))
        self.offered("text/plain")
        time.sleep(.3)
        self.win("drop")
        self.heard("win client gone")
        self.heard("win client", 30)
        self.assertEqual(self.paste(), b"from before")
        self.heard("win formats")
        self.copy(b"after")
        self.heard(f"win formats {TEXT}")
        self.assertEqual(self.got(TEXT).decode("utf-16-le"), "after\0")
        self.win("offer text=" + self.there("t2", b"back again"))
        self.heard("win asked 13")
        time.sleep(.3)
        self.assertEqual(self.paste(), b"back again")


class Images(Session):
    picture = staticmethod(lambda x, y: (x % 256, y % 256, (x * y) % 256))

    def test_to_windows(self):
        self.connected()
        data = png(300, 200, self.picture)
        self.copy(data, "image/png")
        self.assertEqual(self.heard("win formats"), f"win formats {PNG}:PNG {DIB}")
        self.assertEqual(self.got(PNG), data)
        self.assertEqual(self.got(DIB), tool("png2dib", data=data))

    def test_from_windows(self):
        self.connected()
        data = png(300, 200, self.picture)
        raw = tool("png2dib", data=data)
        self.win("offer dib=" + self.there("i", raw))
        self.offered("image/png")
        self.assertEqual(unpng(self.paste("image/png")), unpng(data))
        self.win(f"offer png={self.there('p', data)} dib={self.there('i', raw)} text={self.there('t', b'words')}")
        self.offered("text/plain")
        self.assertEqual(self.paste("image/png"), data)
        self.assertEqual(self.paste(), b"words")

    def test_a_large_one(self):
        """A 4K screen, both ways, without holding the session up."""
        self.connected()
        noise = os.urandom(3840 * 3)
        rows = b"".join(b"\0" + noise[y % 97:] + noise[:y % 97] for y in range(2160))
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
        data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 3840, 2160, 8, 2, 0, 0, 0)) \
            + chunk(b"IDAT", zlib.compress(rows, 0)) + chunk(b"IEND", b"")
        self.assertGreater(len(data), 24_000_000)
        self.copy(data, "image/png")
        self.heard("win formats")
        raw = self.got(DIB)
        self.assertEqual(raw, tool("png2dib", data=data))
        self.win("offer dib=" + self.there("i", raw))
        time.sleep(.5)
        back = self.paste("image/png")
        self.assertEqual(tool("png2dib", data=back), raw)

    def test_a_broken_one(self):
        self.connected()
        self.win("offer dib=" + self.there("i", b"\x28\0\0\0" + b"\xff" * 60))
        self.offered("image/png")
        self.assertEqual(self.paste("image/png"), b"")
        self.copy(b"not a picture", "image/png")
        self.heard("win formats")
        self.win(f"get {DIB}")
        self.assertEqual(self.heard("win got"), "win got failed")
        self.copy(b"still here")  # and the session goes on
        self.heard(f"win formats {TEXT}")
        self.assertEqual(self.got(TEXT).decode("utf-16-le"), "still here\0")


class Files(Session):
    def tree(self, name):
        self.big = os.urandom(3_000_017)
        self.there(name + "/Rapport été.txt", b"un")
        self.there(name + "/dossier/vide", b"")
        self.there(name + "/dossier/sous/gros.bin", self.big)
        return os.path.join(self.d, name)

    def urls(self, *paths):
        self.copy("".join(f"file://{p}\r\n" for p in paths).encode(), "text/uri-list")

    def pasted(self):
        uris = self.paste("text/uri-list").decode().split()
        from urllib.parse import unquote
        return [unquote(u.removeprefix("file://")) for u in uris]

    def test_to_windows(self):
        self.connected()
        top = self.tree("mine")
        self.urls(top + "/dossier", top + "/Rapport%20%C3%A9t%C3%A9.txt")
        self.assertEqual(self.heard("win formats"), f"win formats {FILES}:FileGroupDescriptorW {TEXT}")  # wl-copy adds text
        data = self.got(FILES)
        n = struct.unpack("<I", data[:4])[0]
        found = {}
        for i in range(n):
            d = data[4 + 592 * i:4 + 592 * (i + 1)]
            found[d[72:].decode("utf-16-le").split("\0")[0]] = (i, bool(struct.unpack("<I", d[36:40])[0] & 0x10), struct.unpack("<I", d[68:72])[0])
        self.assertEqual({k: v[1:] for k, v in found.items()}, {
            "dossier": (True, 0), "dossier\\vide": (False, 0), "dossier\\sous": (True, 0), "dossier\\sous\\gros.bin": (False, len(self.big)),
            "Rapport été.txt": (False, 2)})
        index = found["dossier\\sous\\gros.bin"][0]
        self.win(f"file 1000 {index} size")
        self.assertEqual(self.heard("win size"), f"win size 1000 {len(self.big)}")
        read = b""
        for s, at in enumerate(range(0, len(self.big) + 1, 1 << 20), 1):
            self.win(f"file {s} {index} {at} {1 << 20}")
            self.heard(f"win part {s}")
            with open(f"{self.d}/part-{s}", "rb") as f:
                read += f.read()
        self.assertEqual(read, self.big)
        # Beyond the end, a folder, and what was never offered.
        self.win(f"file 90 {index} {len(self.big) + 5} 10")
        self.assertEqual(self.heard("win part 90"), "win part 90 0")
        for s, i in ((91, found["dossier"][0]), (92, n), (93, 4_000_000_000)):
            self.win(f"file {s} {i} 0 10")
            self.assertEqual(self.heard(f"win part {s}"), f"win part {s} failed")

    def test_a_file_swapped_since_is_not_sent(self):
        self.connected()
        path = self.there("a.txt", b"offered")
        secret = self.there("secret", b"secret!")
        self.urls(path)
        self.heard("win formats")
        os.unlink(path)
        os.symlink(secret, path)
        self.win("file 1 0 0 7")
        # The file copied is still open here: that one, or nothing; never the other.
        if "failed" not in self.heard("win part 1"):
            with open(self.d + "/part-1", "rb") as f:
                self.assertEqual(f.read(), b"offered")

    def test_from_windows(self):
        self.connected()
        top = self.tree("theirs")
        self.win("offer files=" + top)
        self.offered("text/uri-list")
        self.assertIn("Rapport été.txt", self.paste().decode())  # names for whatever reads text
        time.sleep(.3)
        self.assertNotIn("win asked contents", self.said)  # nothing is fetched before a paste
        got = self.pasted()
        self.assertEqual(sorted(map(os.path.basename, got)), ["Rapport été.txt", "dossier"])
        folder = os.path.dirname(got[0])
        self.assertTrue(folder.startswith(self.cache), folder)
        self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        self.assertEqual(subprocess.run(["diff", "-r", top, folder], capture_output=True, text=True).stdout, "")
        self.assertEqual(self.pasted(), got)  # again: the same files, not fetched twice
        self.say("disconnect")
        self.rdp.wait(10)
        self.assertEqual(glob.glob(self.cache + "/omaremote/clipboard/*"), [])

    def test_sizes_left_out_and_short_answers(self):
        self.connected()
        top = self.tree("theirs")
        self.win("short 100000")
        self.win(f"offer nosize files={top}")
        self.offered("text/uri-list")
        folder = os.path.dirname(self.pasted()[0])
        self.assertEqual(subprocess.run(["diff", "-r", top, folder], capture_output=True, text=True).stdout, "")

    def test_unsafe_names_are_refused(self):
        self.connected()
        for name in ("..\\..\\.bashrc", "C:\\x\\..\\..\\y", "\\x"):
            entry = struct.pack("<I", 0x44) + bytes(32) + struct.pack("<I", 0x80) + bytes(28) + struct.pack("<I", 3) + name.encode("utf-16-le").ljust(520, b"\0")
            raw = self.there("raw", struct.pack("<I", 1) + entry)
            self.win(f"offer raw={raw} text={self.there('t', name.encode())}")
            self.heard("win asked 49409")
            self.heard("win asked 13")
            time.sleep(.3)
            self.assertNotIn("text/uri-list", self.types())

    def test_a_slow_paste_shows_and_cancels(self):
        self.connected()
        self.win("delay 400")
        self.win("offer files=" + self.tree("theirs"))
        self.offered("text/uri-list")
        out = []
        t = threading.Thread(target=lambda: out.append(self.pasted()))
        t.start()
        job, got, total, what = self.heard("ui clip-progress").split()[2:]
        self.assertEqual((int(total), base64.b64decode(what)), (len(self.big) + 2, b"3 files"))
        self.say("clip-cancel " + job)
        t.join(10)
        self.heard("ui clip-done " + job)
        self.assertEqual(out, [[]])
        self.win("delay 0")
        time.sleep(1)
        self.assertEqual(len(self.pasted()), 2)  # and works the next time


class FilesOff(Session):
    args = ["/clipboard:files-to:off"]

    def test_neither_way(self):
        self.connected()
        self.copy(f"file://{self.there('a', b'x')}\r\n".encode(), "text/uri-list")
        time.sleep(.5)
        self.assertFalse([l for l in self.said if str(FILES) in l])
        self.win(f"offer files={os.path.dirname(self.there('t/b', b'y'))} text={self.there('w', b'words')}")
        self.offered("text/plain")
        self.assertNotIn("text/uri-list", self.types())
        self.assertNotIn("win asked 49409", self.said)
        self.copy(png(2, 2, lambda x, y: (1, 2, 3)), "image/png")  # images do not need the switch
        self.heard(f"win formats {PNG}:PNG {DIB}")
        # Asked for all the same. Last: FreeRDP's refusal has no stream id, and its own server stops at that.
        self.win("file 1 0 0 1")
        time.sleep(.5)
        self.assertFalse([l for l in self.said if l.startswith("win part") and "failed" not in l])


class ServerWithoutFiles(Session):
    env = {"NO_FILES": "1"}

    def test_text_still_goes(self):
        self.connected()
        self.copy(f"file://{self.there('a', b'x')}\r\n".encode(), "text/uri-list")
        time.sleep(.3)
        self.copy(b"words")
        self.assertEqual(self.heard("win formats"), f"win formats {TEXT}")


class Off(Session):
    args = ["-clipboard"]

    def test_nothing_moves(self):
        self.heard("ui state connected")
        self.focus()
        self.copy(b"mine")
        time.sleep(.7)
        self.assertFalse([l for l in self.said if l.startswith("win client") and "gone" not in l or l.startswith("win formats")])
        with open(self.log.name) as f:
            self.assertNotIn("clipboard:", f.read())


del Session
if __name__ == "__main__":
    unittest.main()
