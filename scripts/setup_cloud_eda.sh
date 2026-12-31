#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

mkdir -p "$ROOT/bin" "$ROOT/data" "$ROOT/artifacts" "$ROOT/contracts" /tmp/eda-dl
trap 'rm -rf /tmp/eda-dl' EXIT

echo "=== [1/5] Checking fastroute v0.1.14 & freerouting-cli v2.5.0 ==="
if [ ! -x "$ROOT/bin/fastroute" ]; then
  gh release download v0.1.14 -R parisxmas/fastroute -p 'fastroute-*-linux-x64.tar.gz' -D /tmp/eda-dl --clobber
  mkdir -p /tmp/eda-dl/fr_rust
  tar -xzf /tmp/eda-dl/fastroute-*-linux-x64.tar.gz -C /tmp/eda-dl/fr_rust
  # Exclude macOS AppleDouble ._fastroute files
  FASTROUTE_BIN=$(find /tmp/eda-dl/fr_rust -type f -name 'fastroute' ! -name '._*' | head -n 1)
  cp "$FASTROUTE_BIN" "$ROOT/bin/fastroute"
  chmod +x "$ROOT/bin/fastroute"
fi
"$ROOT/bin/fastroute" --version || "$ROOT/bin/fastroute" --help | head -n 5

if [ ! -x "$ROOT/bin/freerouting-cli" ]; then
  gh release download v2.5.0 -R freerouting/freerouting -p 'freerouting-cli-*-linux-x64.tar.gz' -D /tmp/eda-dl --clobber
  mkdir -p /tmp/eda-dl/fr_java
  tar -xzf /tmp/eda-dl/freerouting-cli-*-linux-x64.tar.gz -C /tmp/eda-dl/fr_java
  FREEROUTING_BIN=$(find /tmp/eda-dl/fr_java -type f -name 'freerouting-cli' ! -name '._*' | head -n 1)
  cp "$FREEROUTING_BIN" "$ROOT/bin/freerouting-cli"
  chmod +x "$ROOT/bin/freerouting-cli"
fi
"$ROOT/bin/freerouting-cli" -h | head -n 5

echo "=== [2/5] Installing native dependencies (ngspice + libcairo2) ==="
# Matches .github/workflows/pcb-regression.yml on Ubuntu 24.04 (apt ngspice-42).
if ! dpkg -s ngspice libcairo2 >/dev/null 2>&1; then
  sudo apt-get update
  sudo apt-get install -y ngspice libcairo2
fi
ngspice --version | head -n 5

echo "=== [3/5] Creating Python 3.12 venv & installing pinned requirements.txt ==="
if ! command -v python3.12 >/dev/null 2>&1; then
  echo "ERROR: python3.12 is required (matches CI .github/workflows/pcb-regression.yml)." >&2
  exit 1
fi
source "$SCRIPT_DIR/env.sh"
if [ ! -x "$ROOT/.venv/bin/python" ]; then
  python3.12 -m venv "$ROOT/.venv"
fi
source "$SCRIPT_DIR/env.sh"
python -m pip install -r "$ROOT/requirements.txt"

echo "=== [4/5] Installing Node lockfile deps, Playwright Chromium & Freerouting JVM ==="
npm ci --prefix "$ROOT" --no-audit --no-fund
# Install system browser libs separately if missing (matches CI: --with-deps):
#   npx playwright install-deps chromium
npx playwright install chromium
python -m scripts.install_freerouting_jvm

echo "=== [5/5] Caching live JLCPCB Basic & Preferred parts catalog ==="
curl -fsSL "https://cdfer.github.io/jlcpcb-parts-database/jlcpcb-components-basic-preferred.csv" -o "$ROOT/data/jlcpcb-basic-preferred.csv"
wc -l "$ROOT/data/jlcpcb-basic-preferred.csv"
curl -fsSL "https://jlcsearch.tscircuit.com/voltage_regulators/list.json" -o "$ROOT/data/jlcsearch-regulators.json" || true
curl -fsSL "https://jlcsearch.tscircuit.com/resistors/list.json?resistance=5.1k" -o "$ROOT/data/jlcsearch-5k1.json" || true
echo "=== Cloud EDA Stack Installation Complete ==="
