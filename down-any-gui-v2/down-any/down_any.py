#!/usr/bin/env python3
"""
down any — Cross-platform GUI download manager matching dn-cli logic & sessions.
Features:
- Right panel: URL bar, Confirm/Inspect button, Confirm Install/Start button,
  Video Simple/Advanced picker, concurrent Downloads Box (Pause/Resume/Delete).
- Left panel: 2D Elden Ring Erdtree Canvas:
  * Folder/Torrent files hang on glowing tree branches.
  * Excluding a file snaps/breaks the branch; restoring reattaches it with a tape patch.
  * Primary file sits on the lower trunk; excluding throws an axe that embeds on the name.
  * Restoring drops the axe to the ground; subsequent dropped axes stay spaced apart.
- Shared session directory (~/.config/aria2/sessions) and language file with dn-cli.
"""
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
from html.parser import HTMLParser
from pathlib import Path
from tkinter import messagebox, ttk
import urllib.parse
import urllib.request

APP_NAME = "down any"
HOME = Path.home()
BASE_DIR = HOME / ".config" / "aria2"
SESSIONS_DIR = BASE_DIR / "sessions"
LATEST_FILE = BASE_DIR / "latest_session"
LANG_FILE = BASE_DIR / "lang"
ARIA_CONF = BASE_DIR / "aria2.conf"
OUT_DIR = HOME / "Downloads"

BASE_DIR.mkdir(parents=True, exist_ok=True)
SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
OUT_DIR.mkdir(parents=True, exist_ok=True)

# ---------------- Auto-Bootstrap Dependencies ----------------
TOOLS_DIR = BASE_DIR / "tools"
TOOLS_DIR.mkdir(parents=True, exist_ok=True)


def inject_bundled_paths() -> None:
    """Expose bundled binaries from PyInstaller (_MEIPASS), AppImage (APPDIR), or local dirs."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "tools")
        candidates.append(Path(meipass))
    appdir = os.environ.get("APPDIR")
    if appdir:
        candidates.append(Path(appdir) / "usr" / "bin")
    candidates.append(TOOLS_DIR)
    candidates.append(HOME / ".local" / "bin")
    candidates.append(HOME / ".deno" / "bin")
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA", str(HOME / "AppData" / "Local")))
        candidates.append(local_app / "Microsoft" / "WinGet" / "Links")
        candidates.append(Path("C:/Program Files/Git/cmd"))

    cur = os.environ.get("PATH", "")
    parts = [p for p in cur.split(os.pathsep) if p]
    for c in candidates:
        cs = str(c)
        if c.exists() and cs not in parts:
            parts.insert(0, cs)
    os.environ["PATH"] = os.pathsep.join(parts)


inject_bundled_paths()


def find_missing_tools() -> list[str]:
    inject_bundled_paths()
    required = ["aria2c", "ffmpeg", "yt-dlp", "git"]
    if os.name != "nt":
        required.extend(["curl", "wget"])
    missing = [t for t in required if shutil.which(t) is None]
    if not any(shutil.which(rt) for rt in ("deno", "node", "bun")):
        missing.append("node")
    return missing


def auto_install_missing_tools(log_cb=None) -> tuple[bool, list[str]]:
    """
    Automatically installs missing tools with minimal/only-privilege user interaction.
    - Linux: uses pkexec (GUI permission prompt) for apt-get packages + user-local yt-dlp.
    - Windows: uses winget silently with package agreements accepted.
    Returns (all_ok, still_missing).
    """
    def log(msg: str):
        if log_cb:
            log_cb(msg)

    missing = find_missing_tools()
    if not missing:
        return True, []

    log(f"Missing tools detected: {', '.join(missing)}")

    if os.name == "nt":
        winget_map = {
            "aria2c": "aria2.aria2",
            "ffmpeg": "Gyan.FFmpeg",
            "yt-dlp": "yt-dlp.yt-dlp",
            "git": "Git.Git",
            "node": "OpenJS.NodeJS.LTS",
        }
        winget = shutil.which("winget")
        if winget:
            for tool in missing:
                pkg = winget_map.get(tool)
                if not pkg:
                    continue
                log(f"Installing {tool} ({pkg})...")
                try:
                    subprocess.run(
                        [
                            winget, "install", "--id", pkg, "-e",
                            "--silent",
                            "--accept-package-agreements",
                            "--accept-source-agreements",
                        ],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        timeout=300,
                    )
                except Exception:
                    pass
        inject_bundled_paths()
        still = find_missing_tools()
        return len(still) == 0, still

    # Linux (Ubuntu / Debian / Kali)
    apt_map = {
        "aria2c": "aria2",
        "ffmpeg": "ffmpeg",
        "git": "git",
        "curl": "curl",
        "wget": "wget",
        "node": "nodejs",
    }
    apt_pkgs = sorted({apt_map[t] for t in missing if t in apt_map})
    if apt_pkgs and shutil.which("apt-get"):
        cmd_str = f"apt-get update -qq && apt-get install -y {' '.join(apt_pkgs)}"
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            log(f"Installing system tools: {', '.join(apt_pkgs)}...")
            subprocess.run(["sh", "-c", cmd_str], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("pkexec"):
            log(f"Requesting permission to install: {', '.join(apt_pkgs)}...")
            subprocess.run(["pkexec", "sh", "-c", cmd_str], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("sudo"):
            log(f"Installing with sudo: {', '.join(apt_pkgs)}...")
            subprocess.run(["sudo", "sh", "-c", cmd_str])

    # Always fetch standalone yt-dlp into ~/.local/bin/yt-dlp if still missing
    if shutil.which("yt-dlp") is None:
        log("Downloading latest yt-dlp...")
        local_bin = HOME / ".local" / "bin"
        local_bin.mkdir(parents=True, exist_ok=True)
        yt_dest = local_bin / "yt-dlp"
        try:
            url = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                yt_dest.write_bytes(resp.read())
            os.chmod(yt_dest, 0o755)
        except Exception:
            pass

    inject_bundled_paths()
    still = find_missing_tools()
    return len(still) == 0, still



def sanitize_url(u: str) -> str:
    u = u.strip()
    if "](" in u and u.endswith(")"):
        u = u.split("](", 1)[1][:-1]
    return u.strip("[]<> \t\r\n")


def truncate_url(s: str, max_len: int = 127) -> str:
    return (s[: max_len - 3] + "...") if len(s) > max_len else s


def hash_id(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:12]


def detect_kind(url: str) -> str:
    lu = url.lower()
    if re.search(r"(youtube\.com|youtu\.be|vimeo\.com)", lu):
        return "yt"
    if re.search(r"\.git($|\?)", lu) or re.match(r"^https?://github\.com/[^/]+/[^/]+/?$", lu):
        return "git"
    if re.match(r"^https?://github\.com/[^/]+/[^/]+/tree/", lu):
        return "folder"
    if lu.startswith("magnet:") or re.search(r"\.torrent($|\?)", lu):
        return "torrent"
    if re.match(r"^https?://.*/$", lu):
        return "folder"
    return "direct"


def find_ytdlp() -> str | None:
    local_bin = HOME / ".local" / "bin" / "yt-dlp"
    if local_bin.exists() and os.access(local_bin, os.X_OK):
        return str(local_bin)
    return shutil.which("yt-dlp")


def get_yt_js_args() -> list[str]:
    deno_local = HOME / ".deno" / "bin" / "deno"
    if deno_local.exists():
        os.environ["PATH"] = f"{deno_local.parent}{os.pathsep}{os.environ.get('PATH', '')}"
    for rt in ("deno", "node", "bun"):
        if shutil.which(rt):
            return ["--js-runtimes", rt, "--remote-components", "ejs:github"]
    return []


def load_lang() -> str:
    if LANG_FILE.exists():
        v = LANG_FILE.read_text(encoding="utf-8", errors="ignore").strip().lower()
        return "en" if v in ("en", "english") else "ar"
    return "ar"


def save_lang(lang: str) -> None:
    LANG_FILE.write_text(f"{lang}\n", encoding="utf-8")


# ---------------- Tree File Inspector ----------------
class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            for k, v in attrs:
                if k.lower() == "href" and v:
                    self.links.append(v)


def fetch_folder_items(url: str) -> list[tuple[str, str, str]]:
    """Returns list of (rel_name, download_url, size_hint)."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    m = re.match(r"^https?://github\.com/([^/]+)/([^/]+)/tree/([^/]+)(?:/(.*))?$", url)
    if m:
        owner, repo, branch, subpath = m.groups()
        subpath = (subpath or "").strip("/")
        api = f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"
        with urllib.request.urlopen(urllib.request.Request(api, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        prefix = (subpath + "/") if subpath else ""
        items = []
        for entry in data.get("tree", []):
            if entry.get("type") != "blob":
                continue
            p = entry.get("path", "")
            if not prefix or p.startswith(prefix):
                raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{urllib.parse.quote(p)}"
                rel = p[len(prefix):] if prefix else p
                sz = f"{entry.get('size', 0)} B"
                items.append((rel, raw, sz))
        return items

    with urllib.request.urlopen(req, timeout=20) as resp:
        html = resp.read().decode("utf-8", errors="replace")
    parser = LinkParser()
    parser.feed(html)
    seen = set()
    items = []
    base = url.rstrip("/")
    for href in parser.links:
        if href.startswith(("?", "#")) or href in ("../", "./"):
            continue
        full = urllib.parse.urljoin(url, href)
        if full.endswith("/") or full == url:
            continue
        if full not in seen and full.startswith(base):
            seen.add(full)
            rel = urllib.parse.unquote(full[len(base) + 1:])
            items.append((rel, full, ""))
    return items


def fetch_torrent_items(url: str, sdir: Path) -> tuple[Path | None, list[tuple[str, str, str]]]:
    """Returns (torrent_path, [(idx, path, size), ...])."""
    tfile = sdir / "meta.torrent"
    sdir.mkdir(parents=True, exist_ok=True)
    if not tfile.exists() or tfile.stat().st_size == 0:
        if os.path.isfile(url):
            shutil.copy2(url, tfile)
        elif url.lower().startswith("magnet:"):
            subprocess.run(
                [
                    "aria2c",
                    "--bt-metadata-only=true",
                    "--bt-save-metadata=true",
                    "--enable-dht=true",
                    "--enable-dht6=true",
                    "--bt-enable-lpd=true",
                    "--seed-time=0",
                    f"--dir={sdir}",
                    "--",
                    url,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=90,
            )
            found = list(sdir.glob("*.torrent"))
            if found and found[0] != tfile:
                shutil.move(str(found[0]), str(tfile))
        else:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=25) as resp:
                tfile.write_bytes(resp.read())

    if not tfile.exists() or tfile.stat().st_size == 0:
        return None, []

    res = subprocess.run(["aria2c", "--show-files", str(tfile)], capture_output=True, text=True)
    items = []
    idx, path = None, None
    for line in res.stdout.splitlines():
        s = line.strip()
        m = re.match(r"^(\d+)\|(.*)$", s)
        if m:
            if idx is not None and path is not None:
                items.append((idx, path, ""))
            idx, path = m.group(1), m.group(2).strip()
        elif idx is not None and path is not None and s.startswith("|"):
            items.append((idx, path, s.lstrip("|").strip()))
            idx, path = None, None
    if idx is not None and path is not None:
        items.append((idx, path, ""))
    return tfile, items


# ---------------- Erdtree 2D Interactive Canvas ----------------
class ErdtreeCanvas(tk.Canvas):
    """Static 2D Elden Ring Erdtree with interactive breaking branches & thrown axes."""

    def __init__(self, master, width=520, height=640, on_toggle_item=None, **kwargs):
        super().__init__(master, width=width, height=height, highlightthickness=0, bd=0, **kwargs)
        self.w = width
        self.h = height
        self.on_toggle_item = on_toggle_item

        # Branch items: list of dicts {id, name, size, excluded, patched}
        self.branch_items: list[dict] = []
        # Primary trunk file: {id, name, excluded}
        self.primary_item: dict | None = None

        # Axe animation state
        self.axe_stuck = False
        self.axe_flying = False
        self.axe_pos = [0.0, 0.0, 0.0]  # x, y, angle
        self.fallen_axes: list[tuple[float, float, float]] = []  # (x, y, angle) spaced apart

        self.bind("<Configure>", self._on_resize)
        self.draw_scene()

    def _on_resize(self, event):
        if event.width > 120 and event.height > 120:
            self.w = event.width
            self.h = event.height
            self.draw_scene()

    def set_items(self, primary_name: str, branches: list[tuple[str, str, str]]):
        """
        primary_name: shown on lower trunk (axe target).
        branches: list of (item_id, display_name, size_hint).
        """
        self.primary_item = {"id": "PRIMARY", "name": primary_name, "excluded": False}
        self.branch_items = [
            {"id": iid, "name": nm, "size": sz, "excluded": False, "patched": False}
            for iid, nm, sz in branches[:12]
        ]
        self.axe_stuck = False
        self.axe_flying = False
        self.draw_scene()

    def get_excluded_branch_ids(self) -> set[str]:
        return {b["id"] for b in self.branch_items if b["excluded"]}

    def is_primary_excluded(self) -> bool:
        return bool(self.primary_item and self.primary_item["excluded"])

    def _draw_axe_shape(self, cx: float, cy: float, angle_deg: float, tag: str = "axe"):
        rad = math.radians(angle_deg)
        cos_a, sin_a = math.cos(rad), math.sin(rad)

        def rot(px, py):
            return cx + px * cos_a - py * sin_a, cy + px * sin_a + py * cos_a

        # Wooden handle
        h1 = rot(-28, 0)
        h2 = rot(18, 0)
        self.create_line(h1[0], h1[1], h2[0], h2[1], fill="#6b4423", width=5, capstyle=tk.ROUND, tags=(tag,))
        # Metallic axe head
        blade = [
            rot(10, -14),
            rot(22, -10),
            rot(24, 0),
            rot(22, 10),
            rot(10, 14),
            rot(14, 0),
        ]
        flat = [c for pt in blade for c in pt]
        self.create_polygon(flat, fill="#c9d1d9", outline="#484f58", width=1.5, tags=(tag,))

    def _trigger_throw_axe(self):
        if self.axe_flying:
            return
        self.axe_flying = True
        tx = self.w * 0.50
        ty = self.h * 0.78
        start_x = self.w * 0.92
        start_y = self.h * 0.58
        steps = 12

        def step(i=0):
            t = i / steps
            x = start_x + (tx - start_x) * t
            y = start_y + (ty - start_y) * t - math.sin(t * math.pi) * 45
            ang = 200 * (1 - t) - 25 * t
            self.axe_pos = [x, y, ang]
            self.draw_scene()
            if i < steps:
                self.after(22, lambda: step(i + 1))
            else:
                self.axe_flying = False
                self.axe_stuck = True
                self.axe_pos = [tx - 6, ty, -22]
                self.draw_scene()

        step(0)

    def _trigger_drop_axe(self):
        if not self.axe_stuck:
            return
        self.axe_stuck = False
        sx, sy, sang = self.axe_pos
        # Space each dropped axe cleanly away from previous fallen axes
        ground_y = self.h * 0.91
        base_offsets = [0.22, 0.78, 0.12, 0.88, 0.33, 0.67, 0.06, 0.94]
        idx = len(self.fallen_axes)
        if idx < len(base_offsets):
            land_x = self.w * base_offsets[idx]
        else:
            land_x = self.w * ((0.15 + (idx * 0.17)) % 0.85)
        land_ang = 155 if land_x < self.w * 0.5 else 25
        steps = 12

        def step(i=0):
            t = i / steps
            x = sx + (land_x - sx) * t
            y = sy + (ground_y - sy) * (t * t)
            ang = sang + (land_ang - sang) * t
            self.axe_pos = [x, y, ang]
            self.axe_flying = True
            self.draw_scene()
            if i < steps:
                self.after(22, lambda: step(i + 1))
            else:
                self.axe_flying = False
                self.fallen_axes.append((land_x, ground_y, land_ang))
                self.draw_scene()

        step(0)

    def _toggle_primary(self, _event=None):
        if not self.primary_item:
            return
        if not self.primary_item["excluded"]:
            self.primary_item["excluded"] = True
            self._trigger_throw_axe()
        else:
            self.primary_item["excluded"] = False
            self._trigger_drop_axe()
        if self.on_toggle_item:
            self.on_toggle_item()

    def _toggle_branch(self, idx: int):
        b = self.branch_items[idx]
        if not b["excluded"]:
            b["excluded"] = True
        else:
            b["excluded"] = False
            b["patched"] = True
        self.draw_scene()
        if self.on_toggle_item:
            self.on_toggle_item()

    def draw_scene(self):
        self.delete("all")
        w, h = self.w, self.h
        cx = w * 0.50

        # Background twilight sky gradient
        bands = 16
        for i in range(bands):
            ratio = i / bands
            r = int(14 + ratio * 28)
            g = int(12 + ratio * 20)
            b = int(26 + ratio * 18)
            y0 = int(h * i / bands)
            y1 = int(h * (i + 1) / bands) + 1
            self.create_rectangle(0, y0, w, y1, fill=f"#{r:02x}{g:02x}{b:02x}", outline="")

        # Radiant golden Erdtree aura
        for rad, col in [
            (min(w, h) * 0.44, "#2a200d"),
            (min(w, h) * 0.34, "#473511"),
            (min(w, h) * 0.24, "#6e5216"),
            (min(w, h) * 0.14, "#a37b1d"),
        ]:
            self.create_oval(cx - rad, h * 0.30 - rad * 0.85, cx + rad, h * 0.30 + rad * 0.85, fill=col, outline="")

        # Ground & distant hills
        self.create_polygon(
            0, h * 0.88, w * 0.25, h * 0.80, w * 0.55, h * 0.86, w * 0.82, h * 0.79, w, h * 0.86,
            w, h, 0, h,
            fill="#14110b", outline=""
        )
        self.create_rectangle(0, h * 0.89, w, h, fill="#0e0c08", outline="")

        # Golden canopy clusters
        canopy = [
            (cx, h * 0.24, w * 0.33, h * 0.18, "#d4a62a"),
            (cx - w * 0.14, h * 0.28, w * 0.21, h * 0.13, "#f0c850"),
            (cx + w * 0.14, h * 0.27, w * 0.22, h * 0.13, "#e6b83c"),
            (cx, h * 0.20, w * 0.23, h * 0.12, "#ffe184"),
        ]
        for x0, y0, rx, ry, color in canopy:
            self.create_oval(x0 - rx, y0 - ry, x0 + rx, y0 + ry, fill=color, outline="")

        # Trunk & roots (Elden Ring golden wood)
        trunk_pts = [
            cx - w * 0.14, h * 0.90,
            cx - w * 0.065, h * 0.72,
            cx - w * 0.055, h * 0.42,
            cx - w * 0.10, h * 0.26,
            cx + w * 0.10, h * 0.26,
            cx + w * 0.055, h * 0.42,
            cx + w * 0.065, h * 0.72,
            cx + w * 0.14, h * 0.90,
        ]
        self.create_polygon(trunk_pts, fill="#b88926", outline="#ffe08a", width=2)
        # Inner bright seam on trunk
        self.create_line(cx, h * 0.28, cx, h * 0.88, fill="#ffea9f", width=3)

        # Roots spread
        for dx in (-0.22, -0.15, 0.15, 0.22):
            self.create_line(cx, h * 0.84, cx + w * dx, h * 0.92, fill="#8a6518", width=6, smooth=True)

        # Subtle floating golden leaves
        for lx, ly in [(0.18, 0.45), (0.82, 0.42), (0.28, 0.62), (0.74, 0.58), (0.14, 0.74), (0.86, 0.70)]:
            self.create_oval(w * lx - 2, h * ly - 2, w * lx + 2, h * ly + 2, fill="#ffe694", outline="")

        # Draw interactive file branches
        for i, b in enumerate(self.branch_items):
            side = -1 if i % 2 == 0 else 1
            row = i // 2
            by = h * (0.28 + row * 0.075)
            bx_start = cx + side * w * 0.05
            bx_end = cx + side * w * 0.34
            tag = f"branch_{i}"
            short_name = b["name"]
            if len(short_name) > 22:
                short_name = short_name[:19] + "..."

            if b["excluded"]:
                # Broken stub on trunk + fallen tilted branch below
                stub_x = cx + side * w * 0.11
                self.create_line(bx_start, by, stub_x, by - 4, fill="#7c5b18", width=6, tags=(tag,))
                self.create_line(stub_x, by - 9, stub_x, by + 2, fill="#ff7b72", width=2, tags=(tag,))
                fx1 = stub_x + side * 14
                fy1 = by + 18
                fx2 = bx_end + side * 6
                fy2 = by + 34
                self.create_line(fx1, fy1, fx2, fy2, fill="#5d461c", width=5, tags=(tag,))
                self.create_text(
                    (fx1 + fx2) / 2, fy1 - 8,
                    text=f"✕ {short_name}",
                    fill="#ff9a92", font=("Segoe UI", 8, "overstrike"), tags=(tag,)
                )
            else:
                self.create_line(bx_start, by, bx_end, by - 12, fill="#e2b43b", width=6, capstyle=tk.ROUND, tags=(tag,))
                if b["patched"]:
                    # Band-aid / tape patch over healed break point!
                    px = cx + side * w * 0.13
                    py = by - 3
                    self.create_rectangle(px - 10, py - 5, px + 10, py + 5, fill="#f3e5ab", outline="#8f7540", width=1, tags=(tag,))
                    self.create_line(px - 4, py - 5, px - 4, py + 5, fill="#cbb77c", tags=(tag,))
                    self.create_line(px + 4, py - 5, px + 4, py + 5, fill="#cbb77c", tags=(tag,))
                self.create_text(
                    (bx_start + bx_end) / 2, by - 20,
                    text=short_name,
                    fill="#fff3c4", font=("Segoe UI", 8, "bold"), tags=(tag,)
                )
            self.tag_bind(tag, "<Button-1>", lambda _e, idx=i: self._toggle_branch(idx))

        # Draw primary file label on lower trunk (axe target)
        if self.primary_item:
            pname = self.primary_item["name"]
            if len(pname) > 26:
                pname = pname[:23] + "..."
            py = h * 0.78
            box_col = "#3d1e1e" if self.primary_item["excluded"] else "#2b220d"
            outline_col = "#ff7b72" if self.primary_item["excluded"] else "#ffd666"
            self.create_rectangle(cx - 88, py - 14, cx + 88, py + 14, fill=box_col, outline=outline_col, width=1.5, tags=("primary",))
            self.create_text(cx, py, text=pname, fill="#fff6d6", font=("Segoe UI", 8, "bold"), tags=("primary",))
            self.tag_bind("primary", "<Button-1>", self._toggle_primary)

        # Draw previously fallen axes resting on ground
        for fx, fy, fang in self.fallen_axes:
            self._draw_axe_shape(fx, fy, fang, tag="fallen_axe")

        # Draw active stuck or flying axe
        if self.axe_stuck or self.axe_flying:
            self._draw_axe_shape(self.axe_pos[0], self.axe_pos[1], self.axe_pos[2], tag="active_axe")


# ---------------- Main Application Window ----------------
class DownAnyApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.lang = load_lang()
        self.title(APP_NAME)
        self.geometry("1120x680")
        self.minsize(920, 560)
        self.configure(bg="#111018")

        self.active_downloads: dict[str, dict] = {}
        self.inspected_context: dict | None = None

        self._build_ui()
        self._load_existing_sessions()
        self.after(200, self._check_and_install_deps)

    def _check_and_install_deps(self):
        missing = find_missing_tools()
        if not missing:
            return
        self.status_var.set(
            self.t(
                f"جارٍ تجهيز الأدوات الأساسية تلقائياً ({', '.join(missing)})... قد يطلب النظام صلاحية التثبيت فقط.",
                f"Auto-installing essential tools ({', '.join(missing)})... You may only see a permission prompt.",
            )
        )
        def worker():
            ok, still = auto_install_missing_tools(
                log_cb=lambda m: self.after(0, lambda msg=m: self.status_var.set(msg))
            )
            if ok:
                self.after(0, lambda: self.status_var.set(
                    self.t("تم تجهيز جميع الأدوات الأساسية بنجاح.", "All essential tools are ready.")
                ))
            else:
                self.after(0, lambda s=still: self.status_var.set(
                    self.t(
                        f"بعض الأدوات لم تكتمل تلقائياً: {', '.join(s)}",
                        f"Some tools could not be installed automatically: {', '.join(s)}",
                    )
                ))
        threading.Thread(target=worker, daemon=True).start()

    def t(self, ar: str, en: str) -> str:
        return en if self.lang == "en" else ar

    def _build_ui(self):
        for w in self.winfo_children():
            w.destroy()

        # Left panel: Fixed 2D Erdtree Canvas
        left_frame = tk.Frame(self, bg="#111018", width=480)
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=False)
        left_frame.pack_propagate(False)
        self.tree = ErdtreeCanvas(left_frame, width=480, height=660, on_toggle_item=self._on_tree_toggled)
        self.tree.pack(fill=tk.BOTH, expand=True)

        # Right panel: URL bar + controls + downloads box
        right_frame = tk.Frame(self, bg="#181722", padx=14, pady=12)
        right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True)

        # Top header with language toggle
        hdr = tk.Frame(right_frame, bg="#181722")
        hdr.pack(fill=tk.X, pady=(0, 8))
        tk.Label(hdr, text=APP_NAME, fg="#ffd666", bg="#181722", font=("Segoe UI", 16, "bold")).pack(side=tk.LEFT)
        tk.Button(
            hdr,
            text=self.t("English", "العربية"),
            command=self._toggle_lang,
            bg="#2b2a3c", fg="#f0f0f5", relief=tk.FLAT, padx=10, pady=3
        ).pack(side=tk.RIGHT)

        # URL input bar + Confirm + Install buttons
        url_row = tk.Frame(right_frame, bg="#181722")
        url_row.pack(fill=tk.X, pady=(0, 6))
        self.url_var = tk.StringVar()
        self.url_entry = tk.Entry(
            url_row, textvariable=self.url_var,
            bg="#232232", fg="#f5f5f7", insertbackground="#ffd666",
            font=("Segoe UI", 10), relief=tk.FLAT
        )
        self.url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6, padx=(0, 6))

        tk.Button(
            url_row,
            text=self.t("تأكيد / فحص", "Confirm"),
            command=self._inspect_url,
            bg="#d4a62a", fg="#14110b", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, padx=12, pady=6
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.install_btn = tk.Button(
            url_row,
            text=self.t("تأكيد التثبيت", "Start Download"),
            command=self._start_inspected_download,
            bg="#2ea043", fg="#ffffff", font=("Segoe UI", 9, "bold"),
            relief=tk.FLAT, padx=12, pady=6, state=tk.DISABLED
        )
        self.install_btn.pack(side=tk.LEFT)

        # Status line
        self.status_var = tk.StringVar(
            value=self.t("أدخل الرابط ثم اضغط تأكيد / فحص.", "Enter a URL and click Confirm.")
        )
        tk.Label(
            right_frame, textvariable=self.status_var,
            fg="#b6b6c9", bg="#181722", anchor="w", justify=tk.LEFT, font=("Segoe UI", 9)
        ).pack(fill=tk.X, pady=(0, 8))

        # Downloads Box (scrollable)
        tk.Label(
            right_frame,
            text=self.t("التحميلات والجلسات", "Downloads & Sessions"),
            fg="#ffd666", bg="#181722", font=("Segoe UI", 11, "bold"), anchor="w"
        ).pack(fill=tk.X, pady=(4, 4))

        list_container = tk.Frame(right_frame, bg="#14131c", bd=1, relief=tk.SOLID)
        list_container.pack(fill=tk.BOTH, expand=True)

        self.dl_canvas = tk.Canvas(list_container, bg="#14131c", highlightthickness=0)
        sb = ttk.Scrollbar(list_container, orient=tk.VERTICAL, command=self.dl_canvas.yview)
        self.dl_inner = tk.Frame(self.dl_canvas, bg="#14131c")
        self.dl_inner.bind("<Configure>", lambda _e: self.dl_canvas.configure(scrollregion=self.dl_canvas.bbox("all")))
        self.dl_canvas.create_window((0, 0), window=self.dl_inner, anchor="nw", width=560)
        self.dl_canvas.configure(yscrollcommand=sb.set)
        self.dl_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        sb.pack(side=tk.RIGHT, fill=tk.Y)

    def _toggle_lang(self):
        self.lang = "en" if self.lang == "ar" else "ar"
        save_lang(self.lang)
        self._build_ui()
        self._refresh_download_cards()

    def _on_tree_toggled(self):
        if not self.inspected_context:
            return
        excl = self.tree.get_excluded_branch_ids()
        p_excl = self.tree.is_primary_excluded()
        msg = self.t(
            f"تم تحديث الاختيار على الشجرة (مستثنى من الأغصان: {len(excl)}" + (" | الملف الأساسي: مستثنى" if p_excl else "") + ")",
            f"Tree selection updated (excluded branches: {len(excl)}" + (" | primary: excluded" if p_excl else "") + ")",
        )
        self.status_var.set(msg)

    def _inspect_url(self):
        url = sanitize_url(self.url_var.get())
        if not url:
            messagebox.showwarning(APP_NAME, self.t("الرجاء إدخال رابط.", "Please enter a URL."))
            return
        kind = detect_kind(url)
        sid = hash_id(url)
        sdir = SESSIONS_DIR / sid
        sdir.mkdir(parents=True, exist_ok=True)
        self.status_var.set(self.t("جارٍ فحص الرابط...", "Inspecting URL..."))
        self.install_btn.config(state=tk.DISABLED)

        def worker():
            try:
                if kind == "yt":
                    self.after(0, lambda: self._prompt_video_mode(sid, url))
                elif kind == "folder":
                    items = fetch_folder_items(url)
                    if not items:
                        raise RuntimeError(self.t("لم يتم العثور على ملفات في المجلد.", "No files found in folder."))
                    primary = items[0]
                    branches = [(str(i + 1), it[0], it[2]) for i, it in enumerate(items[1:])]
                    self.inspected_context = {"sid": sid, "kind": kind, "url": url, "items": items}
                    self.after(0, lambda: self._apply_tree_inspection(primary[0], branches))
                elif kind == "torrent":
                    tfile, items = fetch_torrent_items(url, sdir)
                    if not items:
                        raise RuntimeError(self.t("تعذّر جلب ملفات التورنت.", "Could not load torrent files."))
                    primary = items[0]
                    branches = [(it[0], it[1], it[2]) for it in items[1:]]
                    self.inspected_context = {"sid": sid, "kind": kind, "url": url, "items": items, "tfile": str(tfile)}
                    self.after(0, lambda: self._apply_tree_inspection(primary[1], branches))
                else:
                    fname = os.path.basename(url.split("?", 1)[0]) or url
                    self.inspected_context = {"sid": sid, "kind": kind, "url": url, "fmt": ""}
                    self.after(0, lambda: self._apply_tree_inspection(fname, []))
            except Exception as exc:
                self.after(0, lambda e=str(exc): self.status_var.set(f"{self.t('خطأ:', 'Error:')} {e}"))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_tree_inspection(self, primary_name: str, branches: list[tuple[str, str, str]]):
        self.tree.set_items(primary_name, branches)
        self.install_btn.config(state=tk.NORMAL)
        self.status_var.set(
            self.t(
                "اضغط على الأغصان أو الملف الأساسي لتعطيل/إعادة أي ملف، ثم اضغط تأكيد التثبيت.",
                "Click branches or the trunk file to exclude/restore, then click Start Download.",
            )
        )

    def _prompt_video_mode(self, sid: str, url: str):
        ytdlp = find_ytdlp()
        if not ytdlp:
            self.status_var.set(self.t("لم يتم العثور على yt-dlp.", "yt-dlp not found."))
            return

        win = tk.Toplevel(self)
        win.title(self.t("اختر وضع عرض الدقات", "Choose format list mode"))
        win.configure(bg="#1d1c2a")
        win.geometry("560x420")

        tk.Label(
            win,
            text=self.t("اختر عرض الدقات (بسيط أو متقدم):", "Choose format display mode:"),
            bg="#1d1c2a", fg="#ffd666", font=("Segoe UI", 11, "bold")
        ).pack(pady=8)

        mode_var = tk.StringVar(value="simple")
        mf = tk.Frame(win, bg="#1d1c2a")
        mf.pack()
        tk.Radiobutton(mf, text=self.t("بسيط (دقات معروفة وID فقط)", "Simple (common res + ID)"), variable=mode_var, value="simple", bg="#1d1c2a", fg="#f0f0f5", selectcolor="#2d2b40").pack(side=tk.LEFT, padx=8)
        tk.Radiobutton(mf, text=self.t("متقدم (كل الصيغ)", "Advanced (all formats)"), variable=mode_var, value="advanced", bg="#1d1c2a", fg="#f0f0f5", selectcolor="#2d2b40").pack(side=tk.LEFT, padx=8)

        lb = tk.Listbox(win, bg="#14131c", fg="#f0f0f5", font=("Consolas", 9), selectmode=tk.SINGLE)
        lb.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)

        def load_formats():
            lb.delete(0, tk.END)
            lb.insert(tk.END, self.t("جارٍ الجلب...", "Loading..."))
            def fwork():
                cmd = [ytdlp] + get_yt_js_args() + ["-F", "--", url]
                r = subprocess.run(cmd, capture_output=True, text=True)
                lines = []
                if mode_var.get() == "simple":
                    best = {}
                    common = {144, 240, 360, 480, 720, 1080, 1440, 2160, 4320}
                    for ln in r.stdout.splitlines():
                        s = ln.strip()
                        if "audio only" in s or "storyboard" in s:
                            continue
                        m = re.match(r"^(\S+)\s+(\S+)\s+(\d+)x(\d+)", s)
                        if m and int(m.group(4)) in common:
                            h = int(m.group(4))
                            sc = (1 if "https" in s else 0, 1 if m.group(2) == "mp4" else 0)
                            if h not in best or sc > best[h][0]:
                                best[h] = (sc, f"{h}p  |  ID: {m.group(1)}  |  {m.group(2)}  |  {m.group(3)}x{h}")
                    lines = [best[h][1] for h in sorted(best)]
                else:
                    lines = [ln for ln in r.stdout.splitlines() if ln.strip() and not ln.startswith("[")]
                self.after(0, lambda: (lb.delete(0, tk.END), [lb.insert(tk.END, l) for l in lines]))
            threading.Thread(target=fwork, daemon=True).start()

        tk.Button(win, text=self.t("عرض الدقات", "Load Formats"), command=load_formats, bg="#d4a62a", fg="#14110b", relief=tk.FLAT, padx=12).pack()
        load_formats()

        def confirm_fmt():
            sel = lb.curselection()
            fmt = "bv*+ba/b"
            if sel:
                txt = lb.get(sel[0])
                m = re.search(r"ID:\s*(\S+)", txt)
                if m:
                    fmt = f"{m.group(1)}+ba/{m.group(1)}"
                else:
                    tok = txt.strip().split()[0]
                    fmt = f"{tok}+ba/{tok}"
            self.inspected_context = {"sid": sid, "kind": "yt", "url": url, "fmt": fmt}
            self._apply_tree_inspection(f"Video [{fmt}]", [])
            win.destroy()

        tk.Button(win, text=self.t("اعتماد الجودة", "Use Format"), command=confirm_fmt, bg="#2ea043", fg="#fff", relief=tk.FLAT, padx=14, pady=5).pack(pady=8)

    def _start_inspected_download(self):
        ctx = self.inspected_context
        if not ctx:
            return
        sid, kind, url = ctx["sid"], ctx["kind"], ctx["url"]
        sdir = SESSIONS_DIR / sid
        sdir.mkdir(parents=True, exist_ok=True)
        excl = self.tree.get_excluded_branch_ids()
        p_excl = self.tree.is_primary_excluded()

        # Persist meta matching dn-cli format
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        extra = ctx.get("fmt", "")
        (sdir / "meta").write_text(f"{kind}\n{url}\n{ts}\n{extra}\n", encoding="utf-8")
        LATEST_FILE.write_text(f"{sid}\n", encoding="utf-8")

        if kind == "folder":
            sel_items = []
            for i, it in enumerate(ctx["items"]):
                if i == 0 and not p_excl:
                    sel_items.append(it)
                elif i > 0 and str(i) not in excl:
                    sel_items.append(it)
            (sdir / "folder_selection.tsv").write_text(
                "\n".join(f"{it[0]}\t{it[1]}" for it in sel_items) + "\n", encoding="utf-8"
            )
        elif kind == "torrent":
            real_ids = []
            for i, it in enumerate(ctx["items"]):
                if i == 0 and not p_excl:
                    real_ids.append(it[0])
                elif i > 0 and it[0] not in excl:
                    real_ids.append(it[0])
            (sdir / "torrent_selection").write_text(",".join(real_ids) + "\n", encoding="utf-8")

        self.install_btn.config(state=tk.DISABLED)
        self._launch_download(sid, kind, url, extra)

    def _launch_download(self, sid: str, kind: str, url: str, fmt: str = ""):
        sdir = SESSIONS_DIR / sid
        entry = self.active_downloads.setdefault(sid, {"kind": kind, "url": url, "status": "running", "proc": None, "fmt": fmt})
        entry["status"] = "running"
        self._refresh_download_cards()

        def worker():
            rc = 0
            try:
                if kind == "yt":
                    ytdlp = find_ytdlp()
                    if not ytdlp:
                        raise RuntimeError("yt-dlp not found")
                    cmd = [
                        ytdlp, *get_yt_js_args(),
                        "-f", fmt or "bv*+ba/b",
                        "--merge-output-format", "mp4",
                        "--continue", "--part",
                        "--paths", f"temp:{sdir}",
                        "-P", str(OUT_DIR),
                        "--", url,
                    ]
                    p = subprocess.Popen(cmd)
                    entry["proc"] = p
                    rc = p.wait()
                elif kind == "torrent":
                    sel = ""
                    if (sdir / "torrent_selection").exists():
                        sel = (sdir / "torrent_selection").read_text(encoding="utf-8").strip()
                    cmd = [
                        "aria2c",
                        f"--dir={OUT_DIR}",
                        "--file-allocation=none",
                        "--bt-remove-unselected-file=true",
                        "--check-integrity=true",
                        "--continue=true",
                        f"--save-session={sdir / 'aria2.session'}",
                        "--save-session-interval=10",
                        "--seed-time=0",
                        "--enable-dht=true", "--enable-dht6=true", "--bt-enable-lpd=true",
                    ]
                    if sel:
                        cmd.append(f"--select-file={sel}")
                    if (sdir / "aria2.session").exists() and (sdir / "aria2.session").stat().st_size > 0:
                        cmd.append(f"--input-file={sdir / 'aria2.session'}")
                    elif (sdir / "meta.torrent").exists():
                        cmd.extend(["--", str(sdir / "meta.torrent")])
                    else:
                        cmd.extend(["--follow-torrent=mem", "--", url])
                    p = subprocess.Popen(cmd)
                    entry["proc"] = p
                    rc = p.wait()
                elif kind == "folder":
                    sel_tsv = sdir / "folder_selection.tsv"
                    if sel_tsv.exists():
                        for line in sel_tsv.read_text(encoding="utf-8").splitlines():
                            if entry["status"] == "paused":
                                rc = 130
                                break
                            if "\t" not in line:
                                continue
                            rel, u = line.split("\t", 1)
                            dest = OUT_DIR / rel
                            dest.parent.mkdir(parents=True, exist_ok=True)
                            p = subprocess.Popen(["curl", "-L", "-C", "-", "--fail", "-o", str(dest), "--", u])
                            entry["proc"] = p
                            rc = p.wait()
                            if rc != 0:
                                break
                elif kind == "git":
                    repo_url = url.rstrip("/")
                    if not repo_url.endswith(".git"):
                        repo_url += ".git"
                    repo_dir = OUT_DIR / Path(repo_url).stem
                    cmd = ["git", "-C", str(repo_dir), "pull", "--ff-only"] if (repo_dir / ".git").exists() else ["git", "clone", "--", repo_url, str(repo_dir)]
                    p = subprocess.Popen(cmd)
                    entry["proc"] = p
                    rc = p.wait()
                else:
                    cmd = [
                        "aria2c",
                        f"--dir={OUT_DIR}",
                        "--check-integrity=true", "--continue=true",
                        f"--save-session={sdir / 'aria2.session'}",
                        "--save-session-interval=10",
                        "-x", "16", "-s", "16", "--", url,
                    ]
                    p = subprocess.Popen(cmd)
                    entry["proc"] = p
                    rc = p.wait()
            except Exception:
                rc = 1

            entry["proc"] = None
            if entry["status"] == "paused":
                pass
            elif rc == 0:
                entry["status"] = "done"
                shutil.rmtree(sdir, ignore_errors=True)
            else:
                entry["status"] = "paused"
            self.after(0, self._refresh_download_cards)

        threading.Thread(target=worker, daemon=True).start()

    def _pause_download(self, sid: str):
        e = self.active_downloads.get(sid)
        if not e:
            return
        e["status"] = "paused"
        p = e.get("proc")
        if p and p.poll() is None:
            p.terminate()
        self._refresh_download_cards()

    def _resume_download(self, sid: str):
        e = self.active_downloads.get(sid)
        if not e:
            return
        self._launch_download(sid, e["kind"], e["url"], e.get("fmt", ""))

    def _delete_download(self, sid: str):
        e = self.active_downloads.get(sid)
        choice = messagebox.askyesnocancel(
            APP_NAME,
            self.t(
                "هل تريد حذف الجلسة مع الملفات المحمّلة؟\n• نعم = حذف الجلسة والملفات\n• لا = حذف الجلسة فقط (إبقاء الملفات)\n• إلغاء = تراجع",
                "Delete session WITH downloaded files?\n• Yes = Delete session AND files\n• No = Delete session ONLY (keep files)\n• Cancel = Abort",
            ),
        )
        if choice is None:
            return
        if e and e.get("proc") and e["proc"].poll() is None:
            e["status"] = "paused"
            e["proc"].terminate()
        sdir = SESSIONS_DIR / sid
        if choice is True and e:
            # Remove direct/folder/torrent downloaded files associated with session
            if (sdir / "folder_selection.tsv").exists():
                for ln in (sdir / "folder_selection.tsv").read_text(encoding="utf-8").splitlines():
                    if "\t" in ln:
                        rel = ln.split("\t", 1)[0]
                        (OUT_DIR / rel).unlink(missing_ok=True)
            elif e["kind"] == "direct":
                fn = os.path.basename(e["url"].split("?", 1)[0])
                if fn:
                    (OUT_DIR / fn).unlink(missing_ok=True)
                    (OUT_DIR / f"{fn}.aria2").unlink(missing_ok=True)
        shutil.rmtree(sdir, ignore_errors=True)
        self.active_downloads.pop(sid, None)
        self._refresh_download_cards()

    def _load_existing_sessions(self):
        for d in sorted(SESSIONS_DIR.iterdir()):
            meta = d / "meta"
            if meta.is_file():
                lines = meta.read_text(encoding="utf-8", errors="ignore").splitlines()
                if len(lines) >= 2:
                    self.active_downloads[d.name] = {
                        "kind": lines[0],
                        "url": lines[1],
                        "status": "paused",
                        "proc": None,
                        "fmt": lines[3] if len(lines) >= 4 else "",
                    }
        self._refresh_download_cards()

    def _refresh_download_cards(self):
        for w in self.dl_inner.winfo_children():
            w.destroy()
        if not self.active_downloads:
            tk.Label(
                self.dl_inner,
                text=self.t("لا توجد تحميلات حالياً.", "No downloads yet."),
                fg="#7a7a90", bg="#14131c", pady=20
            ).pack(fill=tk.X)
            return

        for sid, e in self.active_downloads.items():
            card = tk.Frame(self.dl_inner, bg="#212030", padx=10, pady=8, bd=1, relief=tk.FLAT)
            card.pack(fill=tk.X, padx=6, pady=4)
            st_map = {
                "running": (self.t("قيد التحميل", "Downloading"), "#3fb950"),
                "paused": (self.t("متوقف / انتظار", "Paused / Pending"), "#d29922"),
                "done": (self.t("مكتمل", "Completed"), "#58a6ff"),
            }
            st_txt, st_col = st_map.get(e["status"], (e["status"], "#aaaaaa"))
            top = tk.Frame(card, bg="#212030")
            top.pack(fill=tk.X)
            tk.Label(top, text=f"[{e['kind']}] {st_txt}", fg=st_col, bg="#212030", font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT)
            tk.Label(card, text=truncate_url(e["url"], 127), fg="#e6e6f0", bg="#212030", font=("Segoe UI", 8), anchor="w", wraplength=510, justify=tk.LEFT).pack(fill=tk.X, pady=(2, 6))

            btns = tk.Frame(card, bg="#212030")
            btns.pack(fill=tk.X)
            if e["status"] == "running":
                tk.Button(btns, text=self.t("إيقاف", "Pause"), command=lambda s=sid: self._pause_download(s), bg="#9e6a03", fg="#fff", relief=tk.FLAT, padx=10).pack(side=tk.LEFT, padx=(0, 6))
            elif e["status"] == "paused":
                tk.Button(btns, text=self.t("استئناف", "Resume"), command=lambda s=sid: self._resume_download(s), bg="#238636", fg="#fff", relief=tk.FLAT, padx=10).pack(side=tk.LEFT, padx=(0, 6))
            tk.Button(btns, text=self.t("حذف", "Delete"), command=lambda s=sid: self._delete_download(s), bg="#da3633", fg="#fff", relief=tk.FLAT, padx=10).pack(side=tk.LEFT)


if __name__ == "__main__":
    app = DownAnyApp()
    app.mainloop()
