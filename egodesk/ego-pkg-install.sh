#!/bin/sh
# ego-pkg-install.sh - install Ubuntu packages offline from the SD card
#   sudo sh ego-pkg-install.sh fonts-wqy-microhei fonts-noto-cjk ...
DEBS=/boot/sd/ubuntu/debs
[ $# -gt 0 ] || { echo "usage: $0 package..."; exit 1; }
[ -d "$DEBS" ] || { echo "no $DEBS (run get_ubuntu.py on the PC first)"; exit 1; }
if [ ! -f "$DEBS/Packages" ]; then
  echo ">>> building package index (a few minutes) ..."
  : > "$DEBS/Packages"
  for f in "$DEBS"/*.deb; do
    dpkg-deb -f "$f" >> "$DEBS/Packages"
    printf 'Filename: ./%s\nSize: %s\nSHA256: %s\n\n' "$(basename "$f")" "$(stat -c %s "$f")" \
      "$(sha256sum "$f" | cut -d' ' -f1)" >> "$DEBS/Packages"
  done
fi
T=/tmp/ego-apt; rm -rf $T; mkdir -p $T/lists/partial
echo "deb [trusted=yes] file:$DEBS ./" > $T/sources.list
APT="-o Dir::Etc::sourcelist=$T/sources.list -o Dir::Etc::sourceparts=- -o Dir::State::Lists=$T/lists
     -o APT::Get::List-Cleanup=0 -o Acquire::Languages=none -o APT::Install-Recommends=false"
apt-get $APT update -q && apt-get $APT install -y "$@"
rc=$?
rm -rf $T
exit $rc
