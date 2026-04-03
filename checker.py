import sys
import re
import csv
import time
import logging
import argparse
import itertools
from datetime import datetime
from pathlib import Path

import requests
from eth_account import Account
from eth_account.messages import encode_defunct

BASE_URL = "https://community.alignedlayer.com"
SIGN_MSG = (
    "ALIGN Airdrop Check wants you to verify your wallet ownership."
    "\n\nAddress: {address}"
)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"

log = logging.getLogger("aligned")


# ── proxy helpers ───────────────────────────────────────────────

def load_proxies(path: str) -> list[str]:
    proxies = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Normalise: accept ip:port:user:pass, user:pass@ip:port, or full URL
            if line.startswith("http://") or line.startswith("https://") or line.startswith("socks"):
                proxies.append(line)
            elif line.count(":") == 3:
                # ip:port:user:pass
                ip, port, user, pw = line.split(":")
                proxies.append(f"http://{user}:{pw}@{ip}:{port}")
            elif "@" in line:
                # user:pass@ip:port
                proxies.append(f"http://{line}")
            else:
                # ip:port
                proxies.append(f"http://{line}")
    return proxies


def proxy_cycle(proxies: list[str] | None):
    if not proxies:
        while True:
            yield None
    else:
        for p in itertools.cycle(proxies):
            yield p


# ── core logic ──────────────────────────────────────────────────

def get_csrf(session, url):
    resp = session.get(url)
    resp.raise_for_status()
    match = re.search(r'csrf-token"\s*content="([^"]+)"', resp.text)
    if not match:
        raise RuntimeError(f"CSRF token not found on {url}")
    return match.group(1), resp


def parse_eligibility(html: str) -> dict:
    status_match = re.search(r'class="text-lg[^"]*"[^>]*>(.*?)</p>', html, re.DOTALL)
    status_text = status_match.group(1).strip() if status_match else ""

    eligible = "not eligible" not in status_text.lower() and status_text != ""

    desc_matches = re.findall(
        r'<p class="text-sm text-gray-800 mt-2">(.*?)</p>', html
    )
    descriptions = [re.sub(r"<[^>]+>", "", d).strip() for d in desc_matches]
    descriptions = [
        d
        for d in descriptions
        if d
        and "future opportunities" not in d.lower()
        and "subject to" not in d.lower()
    ]

    amount_match = re.search(
        r'(?:allocation|amount|tokens?)[:\s]*([0-9,._]+(?:\s*ALIGN)?)',
        html,
        re.IGNORECASE,
    )
    amount = amount_match.group(1).strip() if amount_match else ""

    text_only = re.sub(r"<[^>]+>", " ", html)
    waves = re.findall(
        r'((?:wave|genesis drop|zk arcade)\s*(?:\d+)?(?:\s*[-:]\s*[^.]+)?)',
        text_only,
        re.IGNORECASE,
    )
    waves = [
        w.strip()
        for w in waves
        if len(w.strip()) > 3 and "campaign" not in w.lower()
    ]

    return {
        "eligible": eligible,
        "status": status_text,
        "details": "; ".join(descriptions),
        "amount": amount,
        "waves": ", ".join(waves),
    }


def check_wallet(private_key: str, proxy: str | None = None) -> dict:
    pk = private_key.strip()
    if not pk.startswith("0x"):
        pk = "0x" + pk

    acct = Account.from_key(pk)
    address = acct.address

    session = requests.Session()
    session.headers["User-Agent"] = UA
    if proxy:
        session.proxies = {"http": proxy, "https": proxy}
        log.debug("Using proxy %s for %s", proxy.split("@")[-1], address)

    # 1. Main page → CSRF
    log.debug("[%s] Fetching CSRF...", address)
    csrf, _ = get_csrf(session, BASE_URL + "/")

    # 2. Sign verification message
    message = SIGN_MSG.format(address=address)
    msg = encode_defunct(text=message)
    signed = Account.sign_message(msg, private_key=pk)
    signature = "0x" + signed.signature.hex()

    # 3. Auth
    log.debug("[%s] Authenticating...", address)
    session.post(
        BASE_URL + "/auth/wallet",
        data={"_csrf_token": csrf, "address": address, "signature": signature},
        allow_redirects=True,
    )

    # 4. Accept terms
    log.debug("[%s] Accepting terms...", address)
    csrf2, _ = get_csrf(session, BASE_URL + "/terms")
    session.post(
        BASE_URL + "/terms/accept",
        data={"_csrf_token": csrf2},
        allow_redirects=True,
    )

    # 5. Eligibility result
    log.debug("[%s] Fetching eligibility...", address)
    resp = session.get(BASE_URL + "/search")
    result = parse_eligibility(resp.text)
    result["address"] = address
    return result


# ── CSV writer ──────────────────────────────────────────────────

CSV_FIELDS = ["address", "eligible", "status", "amount", "waves", "details"]


def init_csv(path: Path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writeheader()


def append_csv(path: Path, row: dict):
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        writer.writerow(row)


# ── main ────────────────────────────────────────────────────────

def parse_args():
    p = argparse.ArgumentParser(description="ALIGN Airdrop Eligibility Checker")
    p.add_argument("keys", help="Private key or path to file with keys (one per line)")
    p.add_argument("-p", "--proxy", help="Proxy URL or path to proxy list file")
    p.add_argument("-o", "--output", help="Output CSV path (default: results_<timestamp>.csv)")
    p.add_argument("-d", "--delay", type=float, default=1.5, help="Delay between checks in seconds (default: 1.5)")
    p.add_argument("-r", "--retries", type=int, default=2, help="Retries on error (default: 2)")
    p.add_argument("-v", "--verbose", action="store_true", help="Verbose (debug) logging")
    return p.parse_args()


def setup_logging(verbose: bool):
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "%(asctime)s | %(levelname)-5s | %(message)s"
    datefmt = "%H:%M:%S"
    logging.basicConfig(level=level, format=fmt, datefmt=datefmt)


def load_keys(arg: str) -> list[str]:
    try:
        keys = []
        with open(arg) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    keys.append(line)
        log.info("Loaded %d keys from %s", len(keys), arg)
        return keys
    except (FileNotFoundError, OSError):
        return [arg]


def load_proxy_arg(arg: str | None) -> list[str] | None:
    if not arg:
        return None
    try:
        proxies = load_proxies(arg)
        log.info("Loaded %d proxies from %s", len(proxies), arg)
        return proxies
    except (FileNotFoundError, OSError):
        log.info("Using single proxy")
        return [arg]


def main():
    args = parse_args()
    setup_logging(args.verbose)

    keys = load_keys(args.keys)
    proxies = load_proxy_arg(args.proxy)
    pcycle = proxy_cycle(proxies)

    csv_path = Path(args.output or f"results_{datetime.now():%Y%m%d_%H%M%S}.csv")
    init_csv(csv_path)
    log.info("Results will be saved to %s", csv_path)

    eligible_count = 0
    total = len(keys)

    for i, key in enumerate(keys, 1):
        proxy = next(pcycle)
        last_err = None

        for attempt in range(1, args.retries + 2):
            try:
                result = check_wallet(key, proxy)
                last_err = None
                break
            except Exception as e:
                last_err = e
                log.warning("[%d/%d] Attempt %d failed: %s", i, total, attempt, e)
                if attempt <= args.retries:
                    proxy = next(pcycle)  # rotate proxy on retry
                    time.sleep(2)

        if last_err:
            log.error("[%d/%d] FAILED after %d attempts: %s", i, total, args.retries + 1, last_err)
            row = {"address": "???", "eligible": "ERROR", "status": str(last_err), "amount": "", "waves": "", "details": ""}
            append_csv(csv_path, row)
            continue

        tag = "ELIGIBLE" if result["eligible"] else "NOT ELIGIBLE"
        if result["eligible"]:
            eligible_count += 1

        line = f"[{i}/{total}] {result['address']} | {tag}"
        if result["amount"]:
            line += f" | {result['amount']}"
        log.info(line)

        if result["details"]:
            log.info("         %s", result["details"])
        if result["waves"]:
            log.info("         Waves: %s", result["waves"])

        append_csv(csv_path, result)

        if i < total:
            time.sleep(args.delay)

    log.info("=" * 50)
    log.info("Done. %d/%d eligible. Saved to %s", eligible_count, total, csv_path)


if __name__ == "__main__":
    main()
