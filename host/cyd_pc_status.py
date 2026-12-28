#!/usr/bin/env python3
"""Send CPU, GPU, RAM, disk and network usage of this PC and the playing media to the CYD status display.

Linux only, no dependencies beyond the Python standard library. GPU values need an
NVIDIA card with the proprietary driver.

SIGUSR1 shows the next page of the display, SIGUSR2 the previous one.
SIGRTMIN+1 starts and stops the stopwatch, or the timer while its page is shown.
"""
import argparse
import base64
import ctypes
import fcntl
import glob
import json
import math
import os
import re
import select
import signal
import socket
import struct
import subprocess
import sys
import termios
import time
import tty
import unicodedata
import urllib.parse
from pathlib import Path

GREETING = b"cyd-pc-status 1"
PORTS = "/dev/serial/by-id/usb-1a86_USB_Serial*"  # CH340, the USB chip of the CYD


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def millidegrees(path):
    value = read(path)
    return round(int(value) / 1000) if value.lstrip("-").isdigit() else None


class Cpu:
    # Sensor name -> label of the value for the whole package
    SENSORS = {"coretemp": "Package id 0", "k10temp": "Tctl", "zenpower": "Tdie"}

    def __init__(self):
        self.last = self._times()
        self.sensor = self._find_sensor()

    @staticmethod
    def _times():
        fields = [int(v) for v in read("/proc/stat").splitlines()[0].split()[1:9]]
        return sum(fields), fields[3] + fields[4]  # total, idle + iowait

    def _find_sensor(self):
        for hwmon in glob.glob("/sys/class/hwmon/hwmon*"):
            wanted = self.SENSORS.get(read(f"{hwmon}/name"))
            for label in glob.glob(f"{hwmon}/temp*_label") if wanted else ():
                if read(label) == wanted:
                    return label.replace("_label", "_input")
        return None

    def sample(self):
        total, idle = self._times()
        d_total, d_idle = total - self.last[0], idle - self.last[1]
        self.last = total, idle
        percent = round(100 * (1 - d_idle / d_total)) if d_total > 0 else 0
        return [min(max(percent, 0), 100), millidegrees(self.sensor) if self.sensor else None]


class NvidiaGpu:
    """Reads the first GPU through NVML, the library behind nvidia-smi."""

    class Utilization(ctypes.Structure):
        _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

    class ProcessUtilization(ctypes.Structure):
        _fields_ = [("pid", ctypes.c_uint), ("time", ctypes.c_ulonglong), ("gpu", ctypes.c_uint),
                    ("memory", ctypes.c_uint), ("encoder", ctypes.c_uint), ("decoder", ctypes.c_uint)]

    class ProcessMemory(ctypes.Structure):
        _fields_ = [("pid", ctypes.c_uint), ("used", ctypes.c_ulonglong),
                    ("gpu_instance", ctypes.c_uint), ("compute_instance", ctypes.c_uint)]

    class Memory(ctypes.Structure):
        _fields_ = [("version", ctypes.c_uint), ("total", ctypes.c_ulonglong), ("reserved", ctypes.c_ulonglong),
                    ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]

    UNKNOWN = 2 ** 64 - 1  # Memory of a process that the driver cannot tell

    def __init__(self):
        self.handle = None
        try:
            self.nvml = ctypes.CDLL("libnvidia-ml.so.1")
        except OSError:
            return
        handle = ctypes.c_void_p()
        if self.nvml.nvmlInit_v2() == 0 and self.nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) == 0:
            self.handle = handle

    def sample(self):
        if not self.handle:
            return [None, None]
        use, temp = self.Utilization(), ctypes.c_uint()
        use_ok = self.nvml.nvmlDeviceGetUtilizationRates(self.handle, ctypes.byref(use)) == 0
        temp_ok = self.nvml.nvmlDeviceGetTemperature(self.handle, 0, ctypes.byref(temp)) == 0
        return [use.gpu if use_ok else None, temp.value if temp_ok else None]

    def _call(self, name, *args):
        """Returns True if it worked. Older drivers do not have all functions."""
        function = getattr(self.nvml, name, None) if self.handle else None
        return function is not None and function(self.handle, *args) == 0

    def process_usage(self, seconds):
        """Returns {pid: average percent} for the processes that used the GPU within the last seconds."""
        since, count = ctypes.c_ulonglong(int((time.time() - seconds) * 1e6)), ctypes.c_uint(0)
        self._call("nvmlDeviceGetProcessUtilization", None, ctypes.byref(count), since)  # Tells the size.
        if not count.value:
            return {}
        samples = (self.ProcessUtilization * count.value)()
        if not self._call("nvmlDeviceGetProcessUtilization", samples, ctypes.byref(count), since):
            return {}  # Also if no process used it.
        return {s.pid: min(s.gpu, 100) for s in samples[:count.value]}

    def process_memory(self):
        """Returns {pid: bytes}."""
        found = {}
        for kind in ("Graphics", "Compute"):  # A process can be in both lists with the same value.
            count = ctypes.c_uint(256)
            processes = (self.ProcessMemory * count.value)()
            if self._call(f"nvmlDeviceGet{kind}RunningProcesses_v3", ctypes.byref(count), processes):
                found.update({p.pid: p.used for p in processes[:count.value] if p.used != self.UNKNOWN})
        return found

    def memory(self):
        """Returns [used, total] in GiB, or None."""
        info = self.Memory(version=ctypes.sizeof(self.Memory) | 2 << 24)
        if not self._call("nvmlDeviceGetMemoryInfo_v2", ctypes.byref(info)):
            return None
        return [round(info.used / 1024 ** 3, 1), round(info.total / 1024 ** 3, 1)]


class Disk:
    def __init__(self, name, path):
        self.name, self.path = name, path
        self.sensor = self._find_sensor()

    def _find_sensor(self):
        """Temperature sensor of the drive that holds the file system, if any."""
        best = ("", "")
        for line in read("/proc/self/mountinfo").splitlines():
            left, right = line.split(" - ")
            mount = left.split()[4]
            if os.path.commonpath([mount, os.path.realpath(self.path)]) == mount and len(mount) >= len(best[0]):
                best = mount, right.split()[1]
        block = os.path.realpath("/sys/class/block/" + os.path.basename(os.path.realpath(best[1])))
        while block.startswith("/sys/devices/"):
            # NVMe drives have hwmonN directly at the controller, SATA drives in device/hwmon.
            found = glob.glob(f"{block}/hwmon*/temp1_input") + glob.glob(f"{block}/hwmon/hwmon*/temp1_input")
            if found:
                return found[0]
            if os.path.basename(block).startswith("0000:"):
                break  # Reached the PCI device: anything above belongs to other hardware.
            block = os.path.dirname(block)
        return None

    def sample(self):
        try:
            s = os.statvfs(self.path)
            # Rounded up like df does.
            percent = math.ceil(100 * (1 - s.f_bavail / (s.f_blocks - s.f_bfree + s.f_bavail)))
        except (OSError, ZeroDivisionError):
            percent = None
        return [self.name, percent, millidegrees(self.sensor) if self.sensor else None]


class Network:
    """Throughput and local IPv4 address of the interface with the default route."""

    SIOCGIFADDR = 0x8915

    def __init__(self):
        self.last = None  # interface, time, received, sent

    @staticmethod
    def _interface():
        routes = [line.split() for line in read("/proc/net/route").splitlines()[1:]]
        default = [(int(r[6]), r[0]) for r in routes if r[1] == "00000000" and r[7] == "00000000"]
        return min(default)[1] if default else None

    def _address(self, interface):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            try:
                reply = fcntl.ioctl(s, self.SIOCGIFADDR, struct.pack("256s", interface.encode()[:15]))
            except OSError:
                return None
        return socket.inet_ntoa(reply[20:24])

    def sample(self):
        """Returns [download, upload, received, sent, interface, address] in bytes (per second)."""
        interface = self._interface()
        counters = [read(f"/sys/class/net/{interface}/statistics/{c}_bytes") for c in ("rx", "tx")]
        if not interface or not all(counters):
            self.last = None
            return None
        now, (received, sent) = time.monotonic(), map(int, counters)
        down = up = 0
        if self.last and self.last[0] == interface and now > self.last[1]:
            seconds = now - self.last[1]
            down, up = (max(0, round((new - old) / seconds))
                        for new, old in ((received, self.last[2]), (sent, self.last[3])))
        self.last = interface, now, received, sent
        return [down, up, received, sent, interface, self._address(interface)]


class Media:
    """Reads media players over D-Bus (MPRIS)."""

    PREFIX = "org.mpris.MediaPlayer2."

    def __init__(self):
        self.player = None
        self.names = {}
        self.picture = None  # Path or address of a picture or media file, seconds to skip

    @staticmethod
    def _call(service, path, interface, method, *args):
        """Returns the first value of the reply, or None if the call fails."""
        try:
            reply = subprocess.run(["busctl", "--user", "--json=short", "--timeout=1", "call", service, path,
                                    interface, method, *args], capture_output=True, timeout=2)
            return json.loads(reply.stdout)["data"][0] if reply.returncode == 0 and reply.stdout.strip() else None
        except (OSError, ValueError, LookupError, TypeError, subprocess.TimeoutExpired):
            return None

    def _properties(self, service, interface):
        values = self._call(service, "/org/mpris/MediaPlayer2", "org.freedesktop.DBus.Properties",
                            "GetAll", "s", interface) or {}
        return {k: v.get("data") for k, v in values.items()}

    @staticmethod
    def _clean(text, length):
        """Keeps the characters that the fonts of the display contain, see tools/generate_fonts.py."""
        def printable(c):
            return " " <= c <= "~" or "\xa1" <= c <= "\u017f" or "\u0386" <= c <= "\u03ce" \
                or "\u0401" <= c <= "\u045f" or c in "–—‘’‚“”„•…€"
        text = unicodedata.normalize("NFC", str(text or ""))
        text = "".join(c if printable(c) else " " if c.isspace()
                       else "".join(filter(printable, unicodedata.normalize("NFKD", c))) for c in text)
        text = " ".join(text.split())
        return text if len(text) <= length else text[:length - 1].rstrip() + "…"

    # Spotify offers its covers only as web addresses, some versions with a host that does not serve them.
    SPOTIFY_COVER = re.compile(r"https://(?:i\.scdn\.co|open\.spotify\.com)/image/([0-9A-Za-z]+)")

    @classmethod
    def _picture(cls, meta, length):
        """Prefers the cover of the player, otherwise the media file itself. Only local files and Spotify covers are used."""
        if spotify := cls.SPOTIFY_COVER.fullmatch(str(meta.get("mpris:artUrl") or "")):
            return "https://i.scdn.co/image/" + spotify[1], 0
        for key, skip in (("mpris:artUrl", 0), ("xesam:url", length // 10)):  # Videos often start black.
            url = urllib.parse.urlsplit(str(meta.get(key) or ""))
            path = urllib.parse.unquote(url.path)
            if url.scheme == "file" and url.netloc in ("", "localhost") and os.path.isfile(path):
                return path, skip
        return None

    def sample(self):
        """Returns [player, title, artist, position, length, playing], times in seconds."""
        services = self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames")
        best, best_rank = None, 0
        for service in sorted(services or []):
            # playerctld only repeats the values of other players.
            if not service.startswith(self.PREFIX) or service == self.PREFIX + "playerctld":
                continue
            values = self._properties(service, "org.mpris.MediaPlayer2.Player")
            rank = {"Playing": 4, "Paused": 2}.get(values.get("PlaybackStatus"), 0)
            if rank and service == self.player:
                rank += 1
            if rank > best_rank:
                best, best_rank = (service, values), rank
        if not best:
            self.player = self.picture = None
            return None
        self.player, values = best
        if self.player not in self.names:
            identity = self._properties(self.player, "org.mpris.MediaPlayer2").get("Identity")
            self.names[self.player] = self._clean(identity, 24) or "Player"
        meta = {k: v.get("data") for k, v in (values.get("Metadata") or {}).items()}
        name = os.path.basename(urllib.parse.unquote(urllib.parse.urlsplit(str(meta.get("xesam:url") or "")).path))
        title = self._clean(meta.get("xesam:title"), 80) or self._clean(os.path.splitext(name)[0], 80)
        artist = meta.get("xesam:artist") or ""
        if isinstance(artist, list):
            artist = ", ".join(map(str, artist))
        position, length = (max(0, int(v or 0) // 1000000) for v in (values.get("Position"), meta.get("mpris:length")))
        self.picture = self._picture(meta, length)
        return [self.names[self.player], title or "Unknown title", self._clean(artist, 50), position, length,
                values.get("PlaybackStatus") == "Playing"]


class Cover:
    """Shrinks the picture of the playing media with ffmpeg, without waiting for it."""

    SIZE = 96  # Pixels, as in the firmware
    TIMEOUT = 15

    def __init__(self):
        self.source, self.process, self.started = None, None, 0
        self.attempts = []
        self.lines = [b"cover"]  # To be sent to the display
        self.rows = []

    def _start(self):
        """Runs the next attempt, if there is one left."""
        self.process = None
        if not self.attempts:
            return
        size, skip, source = self.SIZE, self.attempts.pop(0), self.source[0]
        remote = source.startswith("https:")
        try:
            self.process = subprocess.Popen(
                ["ffmpeg", "-v", "quiet", "-nostdin", "-protocol_whitelist", "https,tls,tcp" if remote else "file",
                 "-threads", "1",
                 *(["-ss", str(skip)] if skip else []), "-i", source if remote else "file:" + source,
                 "-frames:v", "1", "-an", "-sn", "-vf",
                 f"scale={size}:{size}:force_original_aspect_ratio=increase:flags=area,crop={size}:{size}",
                 "-f", "rawvideo", "-pix_fmt", "rgb565be", "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            fcntl.fcntl(self.process.stdout, fcntl.F_SETPIPE_SZ, 65536)  # Holds the whole picture.
        except OSError:
            self.attempts = []  # Without ffmpeg there are no pictures.
        self.started = time.monotonic()

    def _stop(self):
        if self.process:
            self.process.kill()
            self.process.communicate()
            self.process = None

    def update(self, source):
        """Call this regularly with the current Media.picture."""
        if source != self.source:
            self._stop()
            self.source, self.rows, self.lines = source, [], [b"cover"]
            # Covers inside of music files cannot be found after skipping.
            self.attempts = list(dict.fromkeys((source[1], 0))) if source else []
            self._start()
        elif self.process and self.process.poll() is not None:
            pixels, width = self.process.communicate()[0], self.SIZE * 2
            if len(pixels) == width * self.SIZE:
                self.process = None
                self.rows = [b"cover %d %s" % (y, base64.b64encode(pixels[y * width:(y + 1) * width]))
                             for y in range(self.SIZE)]
                self.lines = self.rows
            else:
                self._start()
        elif self.process and time.monotonic() - self.started > self.TIMEOUT:
            self._stop()

    def resend(self):
        self.lines = [b"cover"] + self.rows

    def send(self, display):
        if self.lines:
            display.send(b"\n".join(self.lines))
            self.lines = []


class Processes:
    """Finds the programs that use the most CPU time and memory. All processes of a program are added up."""

    ROWS = 4  # As many as the display shows
    MEMORY_SECONDS = 10  # Reading the memory takes longer, so it is done less often.
    TICKS = os.sysconf("SC_CLK_TCK") * os.cpu_count()  # Per second, all threads of the CPU together
    PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")
    INTERPRETERS = ("python", "node", "perl", "ruby", "bash", "sh", "electron")
    HELPERS = ("QtWebEngineProcess", "WebKitWebProcess", "WebKitNetworkProcess", "WebKitGPUProcess")

    def __init__(self):
        self.last = None  # time, {(pid, start): CPU ticks}
        self.memory = None  # time, rows
        self.result = None

    def _name(self, pid, comm):
        try:
            name = os.path.basename(os.readlink(f"/proc/{pid}/exe")).removesuffix(" (deleted)")
        except OSError:
            return comm
        # Scripts carry their own name only in comm, and some programs are stored under their version number.
        if not name[:1].isalpha() or name.rstrip("0123456789.") in self.INTERPRETERS:
            return comm
        return name

    def _scan(self):
        """Returns {pid: (name, start, CPU ticks, resident bytes)}."""
        found = {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                stat = Path(f"/proc/{pid}/stat").read_text(errors="replace")
            except OSError:
                continue  # Ended in the meantime.
            comm, fields = stat[stat.index("(") + 1:stat.rindex(")")], stat[stat.rindex(")") + 2:].split()
            kernel = "2" in (pid, fields[1])
            found[pid] = ("kernel" if kernel else self._name(pid, comm), fields[1], fields[19],
                          int(fields[11]) + int(fields[12]), int(fields[21]) * self.PAGE_SIZE)

        def program(pid):
            # Helpers of web views belong to the program that started them.
            while found[pid][0] in self.HELPERS and found[pid][1] in found:
                pid = found[pid][1]
            return found[pid][0]
        return {pid: (program(pid), *values[2:]) for pid, values in found.items()}

    @staticmethod
    def _memory(pid, resident):
        """Shared memory is split among its users. That is not readable for processes of other users."""
        try:
            for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024
        except OSError:
            pass
        return resident

    @classmethod
    def top(cls, values, digits):
        """Adds up the values of each name and returns the highest ones."""
        sums = {}
        for name, value in values:
            sums[name] = sums.get(name, 0) + value
        rows = sorted(sums.items(), key=lambda item: -item[1])[:cls.ROWS]
        return [[Media._clean(name, 32), round(value, digits)] for name, value in rows if round(value, digits) > 0]

    def sample(self):
        """Returns [[[name, percent of the whole CPU], ...], [[name, GiB], ...]], highest first."""
        now = time.monotonic()
        if self.result and now - self.last[0] < 1:
            return self.result  # Too short for a useful measurement.
        if not self.last or now - self.last[0] > 5:
            self.last = now, {(pid, p[1]): p[2] for pid, p in self._scan().items()}
            time.sleep(0.5)
        processes, now = self._scan(), time.monotonic()
        ticks = (now - self.last[0]) * self.TICKS
        cpu = self.top(((name, 100 * (used - self.last[1].get((pid, start), 0)) / ticks)
                         for pid, (name, start, used, _) in processes.items()
                         if (pid, start) in self.last[1]), 1)
        self.last = now, {(pid, p[1]): p[2] for pid, p in processes.items()}
        if not self.memory or now - self.memory[0] >= self.MEMORY_SECONDS:
            self.memory = now, self.top(((p[0], self._memory(pid, p[3]) / 1024 ** 3)
                                          for pid, p in processes.items()), 2)
        self.result = [cpu, self.memory[1]]
        return self.result

    def names(self):
        """Returns {pid: program}."""
        return {int(pid): p[0] for pid, p in self._scan().items()}


class GpuProcesses:
    """Finds the programs that use the GPU and its memory the most."""

    SECONDS = 10  # Averaging. The driver sometimes measures nothing for some seconds, and short values jump a lot.

    def __init__(self, gpu, processes):
        self.gpu, self.processes = gpu, processes
        self.last, self.result = None, None

    def sample(self):
        """Returns [[[name, percent], ...], [[name, GiB], ...], [used, total] in GiB], highest first."""
        now = time.monotonic()
        if self.result and now - self.last < 1:
            return self.result
        self.last, names = now, self.processes.names()

        def named(values, scale=1.0):
            return [(names[pid], value * scale) for pid, value in values.items() if pid in names]
        self.result = [Processes.top(named(self.gpu.process_usage(self.SECONDS)), 1),
                       Processes.top(named(self.gpu.process_memory(), 1 / 1024 ** 3), 3), self.gpu.memory()]
        return self.result


class Stopwatch:
    """Measures times and remembers the last ones, also while the program is not running."""

    PAGE = b"stopwatch"
    RUNS = 4  # As many as the display shows

    def __init__(self):
        state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
        self.path = Path(state) / "cyd-pc-status" / "stopwatch.json"
        self.start, self.runs = None, []  # Runs: [end, duration] in seconds, newest first
        try:
            data = json.loads(self.path.read_text())
            self.start = float(data["start"]) if data["start"] else None
            self.runs = [[float(end), float(duration)] for end, duration in data["runs"]][:self.RUNS]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, LookupError, TypeError) as e:
            print(f"{self.path}: {e}", file=sys.stderr, flush=True)

    def toggle(self, now):
        """Starts or stops, returns True if it is running afterwards."""
        if self.start is None:
            self.start = now
        else:
            self.runs = [[now, max(0.0, now - self.start)]] + self.runs[:self.RUNS - 1]
            self.start = None
        self._save()
        return self.start is not None

    def reset(self):
        """Back to zero, also forgets all runs."""
        self.start, self.runs = None, []
        self._save()

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = self.path.with_suffix(".tmp")
            new.write_text(json.dumps({"start": self.start, "runs": self.runs}))
            new.replace(self.path)
        except OSError as e:
            print(f"{self.path}: {e}", file=sys.stderr, flush=True)

    def message(self):
        return to_json({"timer": self.sample()})

    def sample(self):
        """Returns [running, time, average, [[time, end as HH:MM], ...]], times in milliseconds."""
        if self.start is not None:
            current = max(0.0, time.time() - self.start)
        else:
            current = self.runs[0][1] if self.runs else 0
        average = sum(duration for _, duration in self.runs) / len(self.runs) if self.runs else 0
        return [self.start is not None, int(current * 1000), int(average * 1000),
                [[int(duration * 1000), time.strftime("%H:%M", time.localtime(end))] for end, duration in self.runs]]


class Countdown:
    """Timer with fixed durations. The display counts down and sounds the alarm on its own."""

    PAGE = b"countdown"
    MINUTES = [1, 2, 3, 5, 10, 15, 30, 60]  # The display has room for 8
    CHOOSING = 2.5   # Seconds after the start in which another press selects the next duration
    FORGET = 3600    # Seconds after which an alarm that nobody confirmed is dropped at the next start

    def __init__(self):
        state = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
        self.path = Path(state) / "cyd-pc-status" / "countdown.json"
        self.minutes = 3
        self.end = None      # Time of the alarm while running
        self.started = None  # Time of the start while the duration can still be changed
        try:
            data = json.loads(self.path.read_text())
            if data["minutes"] in self.MINUTES:
                self.minutes = data["minutes"]
                self.end = float(data["end"]) if data["end"] else None
            if self.end is not None and time.time() > self.end + self.FORGET:
                self.end = None
        except FileNotFoundError:
            pass
        except (OSError, ValueError, LookupError, TypeError) as e:
            print(f"{self.path}: {e}", file=sys.stderr, flush=True)

    def choosing(self, now):
        """Seconds left to select another duration."""
        if self.started is None or not 0 <= now - self.started < self.CHOOSING:
            return 0.0
        return self.CHOOSING - (now - self.started)

    def toggle(self, now):
        """Starts, selects the next duration, resets or confirms the alarm. Returns True if running."""
        if self.end is None:
            self.begin(self.minutes, now)
        elif now < self.end and self.choosing(now):
            following = (self.MINUTES.index(self.minutes) + 1) % len(self.MINUTES)
            self.begin(self.MINUTES[following], now)
        else:
            self.reset()
        return self.end is not None

    def begin(self, minutes, now, choosing=True):
        self.minutes = minutes
        self.end = now + minutes * 60
        self.started = now if choosing else None
        self._save()

    def reset(self):
        """Back to the full duration."""
        self.end = self.started = None
        self._save()

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = self.path.with_suffix(".tmp")
            new.write_text(json.dumps({"minutes": self.minutes, "end": self.end}))
            new.replace(self.path)
        except OSError as e:
            print(f"{self.path}: {e}", file=sys.stderr, flush=True)

    def message(self):
        return to_json({"countdown": self.sample(time.time())})

    def sample(self, now):
        """Returns [running, time left, time left to select, selected index, end as HH:MM, durations in minutes].

        Times are in milliseconds. The time left is negative after the alarm.
        """
        left = self.minutes * 60 if self.end is None else self.end - now
        end = time.strftime("%H:%M", time.localtime(self.end)) if self.end is not None else ""
        return [self.end is not None, int(left * 1000), int(self.choosing(now) * 1000),
                self.MINUTES.index(self.minutes), end, self.MINUTES]


def clock():
    """Returns [time, year, month, day, minutes since boot, time or date of the boot]."""
    now = time.localtime()
    boot = next((int(line.split()[1]) for line in read("/proc/stat").splitlines() if line.startswith("btime ")), 0)
    booted = time.localtime(boot)
    since = time.strftime("%H:%M" if booted[:3] == now[:3] else "%d %b", booted)
    return [time.strftime("%H:%M", now), *now[:3], int(time.time() - boot) // 60, since]


def ram():
    info = dict(line.split(":") for line in read("/proc/meminfo").splitlines())
    total, free = (int(info[k].split()[0]) / 1024 ** 2 for k in ("MemTotal", "MemAvailable"))
    return [round(total - free, 1), round(total, 1)]


class Display:
    """Serial connection to the display."""

    def __init__(self, port):
        self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            fcntl.ioctl(self.fd, termios.TIOCEXCL)
            tty.setraw(self.fd)
            attrs = termios.tcgetattr(self.fd)
            attrs[2] = (attrs[2] | termios.CLOCAL | termios.CREAD) & ~(termios.CRTSCTS | termios.HUPCL)
            attrs[4] = attrs[5] = termios.B921600
            termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
            self._greet()
        except BaseException:
            self.close()
            raise
        self.pending = b""
        self.page = b""  # Shown page, reported by the display

    def _greet(self):
        """Makes sure that this is our display and not some other device with the same USB chip."""
        received = b""
        for _ in range(12):
            self.send(b"\n?")
            end = time.monotonic() + 0.5
            while (left := end - time.monotonic()) > 0:
                if select.select([self.fd], [], [], left)[0]:
                    data = os.read(self.fd, 4096)
                    if not data:
                        raise OSError("device disconnected")
                    received += data
                    if GREETING in received:
                        return
        raise LookupError("no answer from a CYD status display")

    def send(self, line):
        data = line + b"\n"
        while data:
            if not select.select([], [self.fd], [], 2)[1]:
                raise OSError("display does not accept data")
            data = data[os.write(self.fd, data):]

    def receive(self):
        """Returns the complete lines that have arrived."""
        try:
            data = os.read(self.fd, 4096)
        except BlockingIOError:
            return []
        if not data:
            raise OSError("device disconnected")
        *lines, self.pending = (self.pending + data).split(b"\n")
        self.pending = self.pending[-100:]
        return [line.strip() for line in lines]

    def close(self):
        os.close(self.fd)


def candidates(port):
    """Ports to try, with an identity that changes when a device is plugged in again."""
    for path in [port] if port else sorted(glob.glob(PORTS)):
        try:
            yield path, (path, os.stat(path).st_ino, os.stat(path).st_ctime_ns)
        except OSError:
            pass


def connect(port, rejected, wait=True):
    """Returns the display. Devices that do not answer are left alone until replugged.

    Without wait, returns None as soon as there is no device left that could be the display.
    """
    while True:
        untried = [c for c in candidates(port) if c[1] not in rejected]
        if not untried and not wait:
            return None
        for path, identity in untried:
            try:
                display = Display(path)
                print(f"connected to {path}", flush=True)
                return display
            except LookupError as e:
                rejected.add(identity)
                print(f"{path}: {e}", file=sys.stderr, flush=True)
            except OSError as e:
                print(f"{path}: {e}", file=sys.stderr, flush=True)
                time.sleep(8)  # Busy, for example while flashing.
        time.sleep(2)


PAGE_COMMANDS = {signal.SIGUSR1: b"next", signal.SIGUSR2: b"prev"}
STOPWATCH_SIGNAL = signal.SIGRTMIN + 1


class Signals:
    """Collects signals together with the time at which they arrived."""

    def __init__(self):
        self.received = []
        self.reader, writer = os.pipe()
        os.set_blocking(writer, False)
        signal.set_wakeup_fd(writer)
        for number in (*PAGE_COMMANDS, STOPWATCH_SIGNAL):
            signal.signal(number, lambda number, _: self.received.append((number, time.time())))

    def fileno(self):
        return self.reader

    def fetch(self):
        os.read(self.reader, 64)
        received, self.received = self.received, []
        return received


class KdeKey:
    """Ctrl + Volume Mute in KDE Plasma 6. Unlike shortcuts that run a command, this also tells when it is released."""

    COMPONENT, ACTION = "cyd-pc-status", "stopwatch"
    KEY = 0x05000071
    HOLD = 0.8  # Seconds
    RETRY = 5   # Seconds between attempts to register the key

    def __init__(self):
        self.pressed = None         # Time at which the key went down
        self.target = None          # What the pressed key controls
        self.reports_release = False
        self.monitor, self.buffer = None, b""
        self.next_attempt = 0.0
        self.error = None           # Last reported error
        self.connect()

    def connect(self):
        """Registers the key if necessary. At login, KDE may not be ready until some time after this program."""
        if self.monitor or time.monotonic() < self.next_attempt:
            return
        self._listen()
        self.next_attempt = time.monotonic() + self.RETRY

    def _listen(self):
        def call(method, *args):
            return subprocess.run(["busctl", "--user", "--json=short", "call", "org.kde.kglobalaccel", "/kglobalaccel",
                                   "org.kde.KGlobalAccel", method, *args], capture_output=True, timeout=5, check=True)
        action = ["4", self.COMPONENT, self.ACTION, "CYD PC status", "Stopwatch and timer: press to start or stop, hold to reset"]
        try:
            call("doRegister", "as", *action)
            # Flag 2 = active. A key that was changed in the system settings is kept.
            call("setShortcutKeys", "asa(ai)u", *action, "1", "4", str(self.KEY), "0", "0", "0", "2")
            path = json.loads(call("getComponent", "s", self.COMPONENT).stdout)["data"][0]
            self.monitor = subprocess.Popen(["busctl", "--user", "--json=short", "monitor",
                                             f"--match=type='signal',path='{path}'"],
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.buffer = b""
            self.error = None
            print("KDE shortcut: registered", flush=True)
        except (OSError, ValueError, LookupError, subprocess.SubprocessError) as e:
            if str(e) != self.error:  # Do not repeat it with every attempt.
                self.error = str(e)
                print(f"KDE shortcut: {e}", file=sys.stderr, flush=True)

    def fileno(self):
        return self.monitor.stdout.fileno()

    def fetch(self):
        """Returns the new events: "Pressed" or "Released"."""
        data = os.read(self.fileno(), 65536)
        if not data:
            print("KDE shortcut: connection lost", file=sys.stderr, flush=True)
            self.monitor.wait()
            self.monitor = None
            return []
        *lines, self.buffer = (self.buffer + data).split(b"\n")
        events = []
        for line in lines:
            try:
                message = json.loads(line)
                name, action = message["member"], message["payload"]["data"][1]
            except (ValueError, LookupError, TypeError):
                continue
            if action == self.ACTION and name in ("globalShortcutPressed", "globalShortcutReleased"):
                events.append(name[len("globalShortcut"):])
        return events

    def time_left(self):
        """Seconds until the pressed key counts as held, None if there is nothing to wait for."""
        # Without a release every press would look like a long one.
        if self.pressed is None or not self.reports_release:
            return None
        return max(0.0, self.pressed + self.HOLD - time.monotonic())


def handle_key(display, stopwatch, countdown, key):
    for event in key.fetch():
        if event == "Pressed" and key.pressed is None:
            press_key(display, stopwatch, countdown, key)
        elif event == "Released" or not key.reports_release:
            held = key.pressed is not None and time.monotonic() - key.pressed >= key.HOLD
            key.reports_release |= event == "Released"
            key.pressed = None
            if event == "Pressed":  # The release of the previous press was not reported.
                press_key(display, stopwatch, countdown, key)
            elif held:
                reset(display, key.target)


def press_key(display, stopwatch, countdown, key):
    key.pressed = time.monotonic()
    key.target = shortcut_target(display, stopwatch, countdown)
    toggle(display, key.target, time.time())


def shortcut_target(display, stopwatch, countdown):
    """The shortcut belongs to the timer while its page is shown, otherwise to the stopwatch."""
    return countdown if display and display.page == countdown.PAGE else stopwatch


def reset(display, target):
    target.reset()
    if display:
        display.send(target.message())


def toggle(display, target, now):
    if target.toggle(now) and display:
        display.send(b"show " + target.PAGE)
    if display:
        display.send(target.message())


def handle_requests(display, cover, processes, gpu_processes, stopwatch, countdown, signals, key, seconds):
    """Waits and meanwhile reacts to signals and to touches on the display."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        sources = [signals] + ([display.fd] if display else [])
        if key and key.monitor:
            sources.append(key)
            if (hold := key.time_left()) is not None:
                left = min(left, hold)
        ready = select.select(sources, [], [], left)[0]
        if key in ready:
            handle_key(display, stopwatch, countdown, key)
        if key and key.time_left() == 0:
            key.pressed = None
            reset(display, key.target)
        if signals in ready:
            for number, now in signals.fetch():
                if number == STOPWATCH_SIGNAL:
                    toggle(display, shortcut_target(display, stopwatch, countdown), now)
                elif display:
                    display.send(PAGE_COMMANDS[number])
        if display and display.fd in ready:
            for line in display.receive():
                if line == b"timer toggle":
                    toggle(display, stopwatch, time.time())
                elif line == b"countdown toggle":
                    toggle(display, countdown, time.time())
                elif line.startswith(b"countdown start "):
                    index = line.rpartition(b" ")[2]
                    if index.isdigit() and int(index) < len(countdown.MINUTES):
                        countdown.begin(countdown.MINUTES[int(index)], time.time(), choosing=False)
                        display.send(countdown.message())
                elif line.startswith(b"page "):
                    display.page = line[len(b"page "):]
                elif line == b"processes":  # Repeated by the display while it shows them.
                    display.send(to_json({"processes": processes.sample()}))
                elif line == b"gpu processes":
                    display.send(to_json({"gpu_processes": gpu_processes.sample()}))
                elif line == GREETING:  # The display was restarted.
                    cover.resend()
                    display.send(to_json({"clock": clock()}))
                    display.send(stopwatch.message())
                    display.send(countdown.message())
                    display.send(b"page?")


def to_json(values):
    return json.dumps(values, separators=(",", ":"), ensure_ascii=False).encode()


def disk_argument(value):
    name, sep, path = value.partition("=")
    if not sep or not os.path.isabs(path):
        raise argparse.ArgumentTypeError("expected NAME=/path")
    return name[:10], path


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", help="serial port (default: find the display automatically)")
    p.add_argument("--disk", action="append", type=disk_argument, metavar="NAME=/path",
                   help="drive to show, at most two (default: System=/)")
    p.add_argument("--brightness", type=int, default=100, metavar="PERCENT")
    p.add_argument("--exit-on-unplug", action="store_true",
                   help="exit instead of waiting when no display is connected")
    p.add_argument("--kde-stopwatch-key", action="store_true",
                   help="use Ctrl + Volume Mute in KDE Plasma for the stopwatch and the timer, holding it resets")
    p.add_argument("--print", action="store_true", help="print the values instead of sending them")
    args = p.parse_args()
    signals = Signals()
    key = KdeKey() if args.kde_stopwatch_key else None
    if args.disk and len(args.disk) > 2:
        p.error("the display has room for two disks")

    cpu, gpu, network = Cpu(), NvidiaGpu(), Network()
    media, processes, stopwatch, countdown = Media(), Processes(), Stopwatch(), Countdown()
    gpu_processes, cover = GpuProcesses(gpu, processes), Cover()
    network.sample()
    disks = [Disk(*d) for d in args.disk or [("System", "/")]]
    display, rejected = None, set()
    try:
        while True:
            if not display and not args.print:
                display = connect(args.port, rejected, wait=not args.exit_on_unplug)
                if not display:
                    print("no display connected, exiting", flush=True)
                    return
                fresh, shown_clock = True, None
                cover.resend()
                cpu.sample()  # Start a new measuring interval.
                network.sample()
            if key:
                key.connect()
            try:
                handle_requests(display, cover, processes, gpu_processes, stopwatch, countdown, signals, key, 1)
            except (OSError, termios.error):
                pass  # Sending the values fails as well and handles it.
            line = to_json({"cpu": cpu.sample(), "gpu": gpu.sample(), "ram": ram(),
                               "disks": [d.sample() for d in disks], "net": network.sample(),
                               "brightness": args.brightness})
            media_line = to_json({"media": media.sample()})
            cover.update(media.picture)
            if args.print:
                print(line.decode(), media_line.decode(), to_json({"processes": processes.sample()}).decode(),
                      to_json({"gpu_processes": gpu_processes.sample()}).decode(), sep="\n", flush=True)
                continue
            try:
                cover.send(display)  # First, because the display is not busy with drawing now.
                display.send(line)
                display.send(media_line)
                if fresh or clock() != shown_clock:
                    shown_clock = clock()
                    display.send(to_json({"clock": shown_clock}))
                if fresh:
                    display.send(stopwatch.message())
                    display.send(countdown.message())
                    display.send(b"page?")
                    fresh = False
            except (OSError, termios.error) as e:
                print(f"connection lost: {e}", file=sys.stderr, flush=True)
                display.close()
                display = None
                time.sleep(2)  # Let the device disappear, or come back after a suspend.
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
