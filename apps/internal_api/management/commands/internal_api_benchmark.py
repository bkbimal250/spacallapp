import base64
import json
import os
import statistics
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Benchmark an already running Internal API endpoint, including authentication and response encryption."

    def add_arguments(self, parser):
        parser.add_argument("url")
        parser.add_argument("--requests", type=int, default=100)
        parser.add_argument("--concurrency", type=int, default=5)

    def handle(self, *args, **options):
        url = options["url"]
        if not url.startswith("https://") and not url.startswith("http://localhost") and not url.startswith("http://127.0.0.1"):
            raise CommandError("Benchmark URL must use HTTPS")
        count, concurrency = options["requests"], options["concurrency"]
        if not 1 <= count <= 10000 or not 1 <= concurrency <= 20:
            raise CommandError("Invalid benchmark bounds")
        client_id = os.environ.get("INTERNAL_API_BENCH_CLIENT_ID", "")
        secret = os.environ.get("INTERNAL_API_BENCH_SECRET", "")
        key_b64 = os.environ.get("INTERNAL_API_BENCH_KEY_BASE64", "")
        if not client_id or not secret or not key_b64:
            raise CommandError("Set INTERNAL_API_BENCH_CLIENT_ID, INTERNAL_API_BENCH_SECRET and INTERNAL_API_BENCH_KEY_BASE64")
        try:
            key = base64.b64decode(key_b64, validate=True)
            if len(key) != 32:
                raise ValueError
        except ValueError as exc:
            raise CommandError("Invalid benchmark decryption key") from exc

        def once(_):
            request = Request(url, headers={"X-Client-ID": client_id, "X-API-Secret": secret})
            started = time.perf_counter()
            try:
                with urlopen(request, timeout=20) as response:
                    status, body = response.status, response.read()
            except HTTPError as response:
                status, body = response.code, response.read()
            latency_ms = (time.perf_counter() - started) * 1000
            try:
                envelope = json.loads(body)
                aad = f"1:{client_id}:{envelope['key_id']}:{envelope['request_id']}:{status}".encode()
                plaintext = AESGCM(key).decrypt(base64.b64decode(envelope["nonce"]), base64.b64decode(envelope["ciphertext"]) + base64.b64decode(envelope["tag"]), aad)
                payload = json.loads(plaintext)
                synced = payload.get("meta", {}).get("last_synced_at")
                lag = (datetime.now(timezone.utc) - datetime.fromisoformat(synced)).total_seconds() if synced else None
            except Exception:
                return latency_ms, status, None, False
            return latency_ms, status, lag, True

        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as pool:
            results = list(pool.map(once, range(count)))
        elapsed = time.perf_counter() - started
        durations = sorted(row[0] for row in results)
        percentile = lambda p: durations[min(len(durations) - 1, int((len(durations) - 1) * p))]
        self.stdout.write(f"Requests: {count}; concurrency: {concurrency}; throughput: {count / elapsed:.1f}/s")
        self.stdout.write(f"p50: {percentile(.50):.1f} ms; p95: {percentile(.95):.1f} ms; p99: {percentile(.99):.1f} ms")
        self.stdout.write(f"HTTP success: {sum(200 <= row[1] < 300 for row in results)}/{count}; decrypted: {sum(row[3] for row in results)}/{count}")
        lags = [row[2] for row in results if row[2] is not None]
        if lags:
            self.stdout.write(f"Median sync lag: {statistics.median(lags):.1f} s")
