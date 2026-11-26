#!/usr/bin/env bash
# Pull ECDICT + cet-word-list through a GitHub proxy (this machine cannot reach
# github.com directly) and prepare the local data set.
#
#   ./scripts/fetch_data.sh            # download missing archives, rebuild ecdict.db
#   FORCE=1 ./scripts/fetch_data.sh    # re-download even if archives exist
#
# Layout produced:
#   data/downloads/*.zip               raw archives (safe to delete)
#   data/repos/ECDICT-master/          ecdict.csv, stardict.csv, ...
#   data/repos/cet-word-list-master/   word-list.txt
#   data/ecdict.db                     SQLite built from ecdict.csv
#   data/cet/cet-words.csv             CET headwords joined with ECDICT entries
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p data/downloads data/repos data/cet data/meta

# ghproxy mirrors, tried in order.
MIRRORS=(https://gh-proxy.com https://ghfast.top https://ghproxy.net)

pick_mirror() {
  local probe="https://raw.githubusercontent.com/skywind3000/ECDICT/master/README.md"
  for m in "${MIRRORS[@]}"; do
    if curl -sfI --max-time 10 "$m/$probe" > /dev/null; then
      echo "$m"
      return 0
    fi
  done
  echo "no working ghproxy mirror found" >&2
  return 1
}

fetch() { # fetch <url-path> <dest>
  local path="$1" dest="$2"
  if [[ -s $dest && -z ${FORCE:-} ]] && unzip -tq "$dest" > /dev/null 2>&1; then
    echo "keep    $dest ($(du -h "$dest" | cut -f1))"
    return 0
  fi
  for attempt in 1 2 3; do
    echo "get     $path"
    if curl -fsSL --retry 3 --retry-delay 3 --connect-timeout 20 \
            --speed-time 30 --speed-limit 10240 \
            -o "$dest.part" "$path" && unzip -tq "$dest.part" > /dev/null; then
      mv "$dest.part" "$dest"
      return 0
    fi
    echo "retry   ($attempt/3) $path" >&2
    rm -f "$dest.part"
    sleep 3
  done
  echo "failed  $path" >&2
  return 1
}

MIRROR=$(pick_mirror)
echo "mirror: $MIRROR"

fetch "$MIRROR/https://github.com/skywind3000/ECDICT/archive/refs/heads/master.zip" \
      data/downloads/ECDICT-master.zip
fetch "$MIRROR/https://github.com/JavaProgrammerLB/cet-word-list/archive/refs/heads/master.zip" \
      data/downloads/cet-word-list-master.zip

# Extract only when missing: the extracted tree is patched by the CET merge,
# so re-unzipping would silently drop the added tags and entries.
if [[ ! -f data/repos/ECDICT-master/ecdict.csv ]]; then
  echo "unzip   data/downloads/ECDICT-master.zip"
  unzip -q -o data/downloads/ECDICT-master.zip -d data/repos/
fi
if [[ ! -f data/repos/cet-word-list-master/word-list.txt ]]; then
  echo "unzip   data/downloads/cet-word-list-master.zip"
  unzip -q -o data/downloads/cet-word-list-master.zip -d data/repos/
fi

# stardict.7z holds the full 3.4M-entry dictionary (ecdict.csv is the 770k base).
if [[ -f data/repos/ECDICT-master/stardict.7z && ! -f data/repos/ECDICT-master/stardict.csv ]]; then
  echo "7z      stardict.7z -> stardict.csv"
  7z x -y data/repos/ECDICT-master/stardict.7z -odata/repos/ECDICT-master > /dev/null
fi

# Official 2016 syllabus PDF: source of the 四级/六级 split (the repo's word list
# dropped the stars). Direct download, no proxy needed.
if [[ ! -s data/meta/cet-syllabus.pdf ]]; then
  echo "get     CET syllabus PDF"
  curl -fsSL --retry 3 -o data/meta/cet-syllabus.pdf \
    https://cet.neea.edu.cn/res/Home/1704/55b02330ac17274664f06d9d3db8249d.pdf
fi

echo "== CET levels from the syllabus PDF (needs pdftotext) =="
python3 scripts/parse_cet_levels.py

echo "== merge CET list into ECDICT =="
python3 scripts/merge_cet_into_ecdict.py --in-place

python3 scripts/build_ecdict_db.py
python3 scripts/check_cet_coverage.py --export data/cet/cet-words.csv | tee data/meta/cet-coverage.txt
