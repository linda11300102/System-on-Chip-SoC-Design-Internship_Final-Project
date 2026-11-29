# -*- coding: utf-8 -*-
"""
EGO-XZ7  Ubuntu 26.04 (armhf) offline package downloader
=========================================================
Run on the Windows PC (any Python 3.8+, e.g. the one inside Vitis):

    chcp 65001
    $env:PYTHONUTF8="1"
    C:\\AMDDesignTools\\2026.1\\Vitis\\bin\\vitis.bat -s E:\\get_ubuntu.py

It writes everything next to this script (= the SD card root):

    ubuntu\\ubuntu-base-26.04.x-base-armhf.tar.gz
    ubuntu\\debs\\*.deb          (every package the board needs, with dependencies)
    ubuntu\\seed.txt

Extra packages: put names (one per line) into  extra.txt  next to this script
and run it again.  Already downloaded files are verified and skipped.
"""
import gzip
import hashlib
import io
import os
import re
import sys
import tarfile
import time
import urllib.request

# ----------------------------------------------------------------- settings
RELEASE   = "26.04"
CODENAME  = "resolute"
ARCH      = os.environ.get("EGO_ARCH", "armhf")
BASE_URL  = "https://cdimage.ubuntu.com/ubuntu-base/releases/%s/release/" % RELEASE
MIRRORS   = [m for m in os.environ.get("EGO_MIRROR", "").split() if m] or \
            ["https://ports.ubuntu.com/ubuntu-ports", "http://ports.ubuntu.com/ubuntu-ports"]
SUITES    = [CODENAME, CODENAME + "-updates", CODENAME + "-security"]
COMPS     = ["main", "universe"]

SEED = """
systemd-sysv systemd-resolved systemd-timesyncd udev dbus kmod libpam-systemd
iproute2 iputils-ping netbase ca-certificates openssh-server wget curl
sudo nano less bash-completion locales tzdata
e2fsprogs dosfstools usbutils
v4l-utils fswebcam evtest fbset gpiod i2c-tools
usbmuxd libimobiledevice-utils
python3 python3-numpy python3-pil device-tree-compiler
""".split()

# ----------------------------------------------------------------- helpers
def here():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.getcwd()

def log(*a):
    print(*a)
    sys.stdout.flush()

def fetch(url, tries=4):
    last = None
    for t in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ego-xz7-get-ubuntu/1.0"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:          # noqa
            last = e
            time.sleep(2 + 3 * t)
    raise RuntimeError("download failed: %s (%s)" % (url, last))

def download_to(url, path, sha256, size=None):
    """download with resume-by-skip: keep the file if its sha256 already matches"""
    if os.path.exists(path) and (size is None or os.path.getsize(path) == size):
        if sha256_file(path) == sha256:
            return False
    tmp = path + ".part"
    for t in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ego-xz7-get-ubuntu/1.0"})
            h = hashlib.sha256()
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                while True:
                    b = r.read(1 << 16)
                    if not b:
                        break
                    h.update(b)
                    f.write(b)
            if h.hexdigest() != sha256:
                raise RuntimeError("SHA256 mismatch")
            os.replace(tmp, path)
            return True
        except Exception as e:          # noqa
            last = e
            time.sleep(2 + 3 * t)
    raise RuntimeError("download failed: %s (%s)" % (url, last))

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

# ----------------------------------------------------------------- Debian version compare
def _order(c):
    if c == "~":
        return -1
    if c.isdigit():
        return 0
    if c.isalpha():
        return ord(c)
    return ord(c) + 256

def _cmp_part(a, b):
    i = j = 0
    while i < len(a) or j < len(b):
        diff = 0
        while (i < len(a) and not a[i].isdigit()) or (j < len(b) and not b[j].isdigit()):
            ac = _order(a[i]) if i < len(a) and not a[i].isdigit() else 0
            bc = _order(b[j]) if j < len(b) and not b[j].isdigit() else 0
            if ac != bc:
                return ac - bc
            i += 1
            j += 1
        while i < len(a) and a[i] == "0":
            i += 1
        while j < len(b) and b[j] == "0":
            j += 1
        while i < len(a) and a[i].isdigit() and j < len(b) and b[j].isdigit():
            if not diff:
                diff = ord(a[i]) - ord(b[j])
            i += 1
            j += 1
        if i < len(a) and a[i].isdigit():
            return 1
        if j < len(b) and b[j].isdigit():
            return -1
        if diff:
            return diff
    return 0

def _split(v):
    e = 0
    if ":" in v:
        es, v = v.split(":", 1)
        e = int(es)
    if "-" in v:
        u, r = v.rsplit("-", 1)
    else:
        u, r = v, "0"
    return e, u, r

def vcmp(a, b):
    ea, ua, ra = _split(a)
    eb, ub, rb = _split(b)
    if ea != eb:
        return ea - eb
    c = _cmp_part(ua, ub)
    if c:
        return c
    return _cmp_part(ra, rb)

def vsat(have, op, want):
    c = vcmp(have, want)
    return {"<<": c < 0, "<=": c <= 0, "=": c == 0, ">=": c >= 0, ">>": c > 0,
            "<": c <= 0, ">": c >= 0}[op]

# ----------------------------------------------------------------- parsing
def stanzas(text):
    cur, key = {}, None
    for line in text.splitlines():
        if not line.strip():
            if cur:
                yield cur
            cur, key = {}, None
            continue
        if line[0] in " \t":
            if key:
                cur[key] += "\n" + line.strip()
            continue
        k, _, v = line.partition(":")
        key = k.strip()
        cur[key] = v.strip()
    if cur:
        yield cur

DEP_RE = re.compile(r"^\s*([a-z0-9][a-z0-9+.\-]*)(?::[a-z0-9]+)?\s*(?:\(\s*(<<|<=|=|>=|>>|<|>)\s*([^)\s]+)\s*\))?\s*(?:\[[^\]]*\])?\s*(?:<[^>]*>)?\s*$")

def parse_deps(s):
    out = []
    if not s:
        return out
    for group in s.split(","):
        alts = []
        for alt in group.split("|"):
            m = DEP_RE.match(alt)
            if m:
                alts.append((m.group(1), m.group(2), m.group(3)))
        if alts:
            out.append(alts)
    return out

def parse_provides(s):
    out = []
    for p in (s or "").split(","):
        p = p.strip()
        if not p:
            continue
        m = re.match(r"([a-z0-9][a-z0-9+.\-]*)(?::[a-z0-9]+)?\s*(?:\(\s*=\s*([^)\s]+)\s*\))?", p)
        if m:
            out.append((m.group(1), m.group(2)))
    return out

# ----------------------------------------------------------------- repo
class Repo:
    def __init__(self):
        self.pkgs = {}          # name -> best stanza
        self.provides = {}      # virtual -> set(real names)

    def add(self, st, base_url):
        name, ver = st.get("Package"), st.get("Version")
        if not name or not ver or st.get("Architecture") not in (ARCH, "all"):
            return
        old = self.pkgs.get(name)
        if old is None or vcmp(ver, old["Version"]) > 0:
            st["_url"] = base_url + "/" + st["Filename"]
            st["_deps"] = parse_deps(st.get("Pre-Depends", "")) + parse_deps(st.get("Depends", ""))
            st["_prov"] = parse_provides(st.get("Provides", ""))
            self.pkgs[name] = st

    def finish(self):
        for name, st in self.pkgs.items():
            for v, _ in st["_prov"]:
                self.provides.setdefault(v, set()).add(name)

def load_repo():
    repo = Repo()
    for mirror in MIRRORS:
        try:
            for suite in SUITES:
                for comp in COMPS:
                    url = "%s/dists/%s/%s/binary-%s/Packages.gz" % (mirror, suite, comp, ARCH)
                    log("  index  %s %s/%s" % (mirror.split("//")[1].split("/")[0], suite, comp))
                    text = gzip.decompress(fetch(url)).decode("utf-8", "replace")
                    for st in stanzas(text):
                        repo.add(st, mirror)
            repo.finish()
            return repo
        except Exception as e:          # noqa
            log("  !! mirror %s failed: %s" % (mirror, e))
            repo = Repo()
    raise SystemExit("cannot read the Ubuntu package index from any mirror")

# ----------------------------------------------------------------- base tarball
def get_base(outdir):
    log("[1/4] Ubuntu Base %s %s" % (RELEASE, ARCH))
    idx = fetch(BASE_URL).decode("utf-8", "replace")
    names = sorted(set(re.findall(r"ubuntu-base-%s(?:\.\d+)*-base-%s\.tar\.gz" % (re.escape(RELEASE), ARCH), idx)),
                   key=lambda n: [int(x) for x in re.findall(r"\d+", n.split("-base-")[0])])
    if not names:
        raise SystemExit("no ubuntu-base %s tarball found at %s" % (ARCH, BASE_URL))
    name = names[-1]
    sums = fetch(BASE_URL + "SHA256SUMS").decode()
    sha = None
    for line in sums.splitlines():
        p = line.split()
        if len(p) == 2 and p[1].lstrip("*") == name:
            sha = p[0]
    if not sha:
        raise SystemExit("no SHA256 for " + name)
    path = os.path.join(outdir, name)
    for old in os.listdir(outdir):
        if old.startswith("ubuntu-base-") and old.endswith(".tar.gz") and old != name:
            os.remove(os.path.join(outdir, old))
    new = download_to(BASE_URL + name, path, sha)
    log("      %s  %s  (%.1f MB)" % (name, "downloaded" if new else "already OK", os.path.getsize(path) / 1e6))
    return path

def base_status(tarpath):
    with tarfile.open(tarpath, "r:gz") as t:
        for m in t.getmembers():
            if m.name.lstrip("./") == "var/lib/dpkg/status":
                text = t.extractfile(m).read().decode("utf-8", "replace")
                break
        else:
            raise SystemExit("var/lib/dpkg/status not found in base tarball")
    inst = {}
    prov = {}
    for st in stanzas(text):
        if "installed" in st.get("Status", "") and "not-installed" not in st.get("Status", ""):
            inst[st["Package"]] = st["Version"]
            for v, pv in parse_provides(st.get("Provides", "")):
                prov.setdefault(v, []).append((st["Package"], pv))
    return inst, prov

# ----------------------------------------------------------------- resolver
def resolve(repo, installed, inst_prov, seed):
    chosen = {}                     # name -> stanza (to download)
    missing = []

    def cur_version(n):
        if n in chosen:
            return chosen[n]["Version"]
        return installed.get(n)

    def satisfied(name, op, ver):
        v = cur_version(name)
        if v is not None and (op is None or vsat(v, op, ver)):
            return True
        # virtual packages
        for real in repo.provides.get(name, ()):
            if real in chosen:
                for pn, pv in chosen[real]["_prov"]:
                    if pn == name and (op is None or (pv and vsat(pv, op, ver))):
                        return True
        for real, pv in inst_prov.get(name, ()):
            if real in chosen:
                continue
            if op is None or (pv and vsat(pv, op, ver)):
                return True
        return False

    def candidate(name, op, ver):
        st = repo.pkgs.get(name)
        if st and (op is None or vsat(st["Version"], op, ver)):
            return st
        provs = sorted(repo.provides.get(name, ()))
        for real in provs:
            for pn, pv in repo.pkgs[real]["_prov"]:
                if pn == name and (op is None or (pv and vsat(pv, op, ver))):
                    return repo.pkgs[real]
        return None

    queue = []

    def choose(st):
        if st["Package"] in chosen:
            return
        chosen[st["Package"]] = st
        queue.append(st)

    # 1) upgrades for everything already in the base image (security/updates)
    for n, v in installed.items():
        st = repo.pkgs.get(n)
        if st and vcmp(st["Version"], v) > 0:
            choose(st)
    # 2) seed packages
    for n in seed:
        if n in installed and n not in chosen:
            continue
        st = candidate(n, None, None)
        if st is None:
            missing.append(n)
        else:
            choose(st)
    # 3) dependencies
    while queue:
        st = queue.pop()
        for alts in st["_deps"]:
            if any(satisfied(*a) for a in alts):
                continue
            pick = None
            for a in alts:
                pick = candidate(*a)
                if pick:
                    break
            if pick is None:
                missing.append("%s (needed by %s)" % (" | ".join(a[0] for a in alts), st["Package"]))
                continue
            if pick["Package"] in chosen and not vsat(chosen[pick["Package"]]["Version"], alts[0][1] or ">=", alts[0][2] or "0"):
                missing.append("%s version conflict" % pick["Package"])
            choose(pick)
            # an upgraded package may break installed reverse deps -> keep simple: upgrades already taken
    return chosen, missing

# ----------------------------------------------------------------- local apt index
def write_packages_index(chosen, debdir):
    """ubuntu/debs/Packages : lets the board use the folder as an offline apt repository"""
    with open(os.path.join(debdir, "Packages"), "w", encoding="utf-8", newline="\n") as f:
        for name in sorted(chosen):
            st = chosen[name]
            for k, v in st.items():
                if k.startswith("_"):
                    continue
                if k == "Filename":
                    v = "./" + os.path.basename(v)
                lines = v.split("\n")
                f.write("%s: %s\n" % (k, lines[0]))
                for extra in lines[1:]:
                    f.write(" %s\n" % extra)
            f.write("\n")

# ----------------------------------------------------------------- main
def main():
    root = here()
    out = os.path.join(root, "ubuntu")
    debdir = os.path.join(out, "debs")
    os.makedirs(debdir, exist_ok=True)
    log("=" * 64)
    log(" EGO-XZ7 : Ubuntu %s %s offline downloader" % (RELEASE, ARCH))
    log(" output  : %s" % out)
    if not os.path.exists(os.path.join(root, "BOOT.BIN")):
        log(" (note: BOOT.BIN is not next to this script - is this really the SD card?)")
    log("=" * 64)

    seed = list(SEED)
    extra = os.path.join(root, "extra.txt")
    if os.path.exists(extra):
        with open(extra, encoding="utf-8") as f:
            seed += [w for line in f for w in line.split("#")[0].split()]

    if os.environ.get("EGO_FAKE_BASE"):            # test hook
        base = None
        installed, inst_prov = {}, {}
    else:
        base = get_base(out)
        installed, inst_prov = base_status(base)
    log("      base image contains %d packages" % len(installed))

    log("[2/4] reading the package index (about 1 minute) ...")
    repo = load_repo()
    log("      %d packages in the index" % len(repo.pkgs))
    if os.environ.get("EGO_FAKE_BASE"):
        for n, st in repo.pkgs.items():
            if st.get("Essential") == "yes" or st.get("Priority") == "required":
                installed[n] = st["Version"]
                for v, pv in st["_prov"]:
                    inst_prov.setdefault(v, []).append((n, pv))

    log("[3/4] resolving dependencies ...")
    chosen, missing = resolve(repo, installed, inst_prov, seed)
    total = sum(int(st.get("Size", 0)) for st in chosen.values())
    log("      %d packages, %.1f MB" % (len(chosen), total / 1e6))
    if missing:
        log("      !! not found: " + ", ".join(sorted(set(missing))))

    log("[4/4] downloading packages ...")
    wanted = set()
    done = 0
    limit = int(os.environ.get("EGO_LIMIT", "0") or 0)
    for i, name in enumerate(sorted(chosen)):
        st = chosen[name]
        fn = os.path.basename(st["Filename"])
        wanted.add(fn)
        if limit and i >= limit:
            continue
        new = download_to(st["_url"], os.path.join(debdir, fn), st["SHA256"], int(st.get("Size", 0)) or None)
        done += int(st.get("Size", 0))
        log("  %4d/%d %3d%%  %s %s" % (i + 1, len(chosen), done * 100 // max(total, 1), fn, "" if new else "(ok)"))
    for fn in os.listdir(debdir):
        if fn not in wanted:
            os.remove(os.path.join(debdir, fn))
    write_packages_index(chosen, debdir)
    with open(os.path.join(out, "seed.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(seed) + "\n")
    log("=" * 64)
    log(" DONE.  %d packages in %s" % (len(wanted), debdir))
    if missing:
        log(" WARNING: some packages were not found (see above).")
    log(" Next: safely eject the SD card and put it into the board (J15).")
    log("=" * 64)

if __name__ == "__main__" or True:
    main()
