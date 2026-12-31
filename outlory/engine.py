"""Deterministic local checks; no model calls or network access."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import signal
import stat
import subprocess
import time
import uuid
from pathlib import Path
from datetime import datetime

MAX_BYTES = 8 * 1024 * 1024
MAX_CONTRACT_BYTES = 512 * 1024
MAX_RULE_KEYS = 128


def _reject_nonfinite(value):
    raise ValueError("non-finite JSON number")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        _reject_nonfinite(value)
    return number


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _load_json(data):
    # Do not silently let a later field replace an earlier check or finding.
    return json.loads(data, parse_constant=_reject_nonfinite, parse_float=_finite_float,
                      object_pairs_hook=_unique_object)


def load_contract(path: Path) -> dict:
    resolved = path.resolve()
    info = resolved.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_CONTRACT_BYTES:
        raise ValueError("contract must be a regular file no larger than 512 KiB")
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(resolved, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError("contract must be a regular file")
        raw = stream.read(MAX_CONTRACT_BYTES + 1)
    if len(raw) > MAX_CONTRACT_BYTES:
        raise ValueError("contract must be no larger than 512 KiB")
    try:
        return validate_contract(_load_json(raw.decode("utf-8")))
    except (UnicodeError, RecursionError):
        raise ValueError("contract must be a bounded UTF-8 JSON object") from None


def _valid_key(key):
    return isinstance(key, str) and 1 <= len(key) <= 256 and "\x00" not in key


def _valid_expected(value):
    # Restrict contracts to bounded scalar claims. Never retain observed values.
    return (value is None or type(value) is bool
            or type(value) is int and -(2**53 - 1) <= value <= 2**53 - 1
            or type(value) is float and math.isfinite(value)
            or type(value) is str and len(value) <= 1024)


def validate_contract(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ValueError("Contract must be a JSON object")
    if set(spec) - {"job", "timeout_seconds", "checks"}:
        raise ValueError("Unsupported contract field")
    job = spec.get("job")
    timeout = spec.get("timeout_seconds", 60)
    checks = spec.get("checks")
    if not isinstance(job, str) or not job.strip() or len(job) > 100:
        raise ValueError("job must be a nonempty string (max 100 characters)")
    if type(timeout) not in (int, float) or not 0 < timeout <= 86400:
        raise ValueError("timeout_seconds must be between 0 and 86400")
    if not isinstance(checks, list) or not 1 <= len(checks) <= 50:
        raise ValueError("checks must contain 1 to 50 file checks")
    for check in checks:
        if not isinstance(check, dict) or set(check) - {"path", "fresh", "nonempty", "required_keys", "content_changed", "min_items", "timestamp_max_age_seconds", "mtime_max_age_seconds", "min_markdown_headings", "expected_values", "array_count_matches"}:
            raise ValueError("Unsupported file check")
        name = check.get("path")
        if not isinstance(name, str) or not 1 <= len(name) <= 1024 or "\x00" in name or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("check path must be relative, without '..'")
        for flag in ("fresh", "nonempty", "content_changed"):
            if flag in check and type(check[flag]) is not bool:
                raise ValueError(flag + " must be boolean")
        keys = check.get("required_keys", [])
        if not isinstance(keys, list) or len(keys) > MAX_RULE_KEYS or not all(_valid_key(k) for k in keys):
            raise ValueError("required_keys must be a list of nonempty strings")
        mins = check.get("min_items", {})
        if not isinstance(mins, dict) or len(mins) > MAX_RULE_KEYS or not all(_valid_key(k) and type(v) is int and 0 <= v <= 1000000 for k, v in mins.items()):
            raise ValueError("min_items must map JSON array keys to nonnegative integer minimums")
        expected = check.get("expected_values", {})
        if not isinstance(expected, dict) or len(expected) > MAX_RULE_KEYS or not all(
                _valid_key(k) and _valid_expected(v) for k, v in expected.items()):
            raise ValueError("expected_values must map JSON keys to bounded scalar values")
        counts = check.get("array_count_matches", {})
        if not isinstance(counts, dict) or len(counts) > MAX_RULE_KEYS or not all(
                _valid_key(k) and _valid_key(v) and k != v for k, v in counts.items()):
            raise ValueError("array_count_matches must map array keys to distinct integer count keys")
        ages = check.get("timestamp_max_age_seconds", {})
        if not isinstance(ages, dict) or len(ages) > MAX_RULE_KEYS or not all(_valid_key(k) and type(v) in (int, float)
                    and 0 < v <= 366 * 86400 and math.isfinite(v) for k, v in ages.items()):
            raise ValueError("timestamp_max_age_seconds must map JSON timestamp keys to finite positive seconds")
        if "mtime_max_age_seconds" in check:
            age = check["mtime_max_age_seconds"]
            if type(age) not in (int, float) or not 0 < age <= 366 * 86400 or not math.isfinite(age):
                raise ValueError("mtime_max_age_seconds must be finite positive seconds")
        if "min_markdown_headings" in check:
            minimum = check["min_markdown_headings"]
            if type(minimum) is not int or not 1 <= minimum <= 100000:
                raise ValueError("min_markdown_headings must be an integer between 1 and 100000")
    return spec


def _timestamp(value):
    # fromisoformat permits arbitrary date/time separators and can normalize
    # out-of-range offset minutes or seconds (e.g. +00:60 becomes +01:00).
    if not isinstance(value, str) or not re.fullmatch(
            r"[0-9W-]+[Tt ][0-9:.,]+(?:Z|[+-](?:[01][0-9]|2[0-3])"
            r"(?::?[0-5][0-9](?::?[0-5][0-9](?:[.,][0-9]+)?)?)?)", value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return None
        return parsed.timestamp()
    except (ValueError, OverflowError, OSError):
        return None


def _markdown_headings(data):
    """Conservative ATX-heading count outside fenced code; not a full parser."""
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeError:
        return None
    headings, fence, width = 0, None, 0
    for line in lines:
        marker = re.match(r"^ {0,3}([`~]{3,})(.*)$", line)
        if marker and len(set(marker[1])) == 1:
            symbol = marker[1][0]
            if fence is None:
                fence, width = symbol, len(marker[1])
                continue
            if symbol == fence and len(marker[1]) >= width and not marker[2].strip():
                fence, width = None, 0
                continue
        if fence is not None:
            continue
        if re.match(r"^ {0,3}#{1,6}[ \t]+\S", line):
            headings += 1
    return headings


def snapshot(root: Path, name: str, inspect_json: bool = False, timestamp_keys=(), inspect_markdown=False,
             expected_values=None, array_count_matches=None) -> dict:
    """Read only bounded regular files within the contract directory.

    The caller's local environment is trusted. This is not an OS sandbox.
    """
    target = root / name
    st = None
    try:
        resolved = target.resolve()
        if not resolved.is_relative_to(root.resolve()):
            return {"state": "unknown", "reason": "path_outside_root"}
        st = resolved.stat()
        if not stat.S_ISREG(st.st_mode):
            return {"state": "unknown", "reason": "not_regular_file"}
        if st.st_size > MAX_BYTES:
            return {"state": "unknown", "reason": "file_too_large"}
        # On POSIX, refuse a final symlink swap and avoid blocking if a FIFO
        # replaces the regular file. Parent-directory races are not sandboxed.
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(resolved, flags)
        with os.fdopen(fd, "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode):
                return {"state": "unknown", "reason": "not_regular_file"}
            data = stream.read(MAX_BYTES + 1)
            closed = os.fstat(stream.fileno())
        current = target.stat()
        identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
        if len(data) != st.st_size or not (identity(st) == identity(opened) == identity(closed) == identity(current)):
            return {"state": "unknown", "reason": "file_changed_during_read"}
        result = {"state": "present", "size": len(data), "mtime_ns": st.st_mtime_ns,
                  "sha256": hashlib.sha256(data).hexdigest()}
        if inspect_markdown:
            result["markdown_headings"] = _markdown_headings(data)
        if inspect_json:
            try:
                parsed = _load_json(data)
                result["json_keys"] = set(parsed) if isinstance(parsed, dict) else None
                result["json_array_lengths"] = ({k: len(v) for k, v in parsed.items() if isinstance(v, list)}
                                                if isinstance(parsed, dict) else {})
                result["json_timestamps"] = ({k: _timestamp(parsed.get(k)) for k in timestamp_keys}
                                             if isinstance(parsed, dict) else {})
                if isinstance(parsed, dict):
                    result["expected_values_ok"] = all(
                        k in parsed and type(parsed[k]) is type(v) and parsed[k] == v
                        for k, v in (expected_values or {}).items())
                    result["array_counts_ok"] = all(
                        isinstance(parsed.get(k), list) and type(parsed.get(v)) is int
                        and parsed[v] == len(parsed[k])
                        for k, v in (array_count_matches or {}).items())
            except (ValueError, UnicodeError, RecursionError):
                result["json_keys"] = None
        return result
    except FileNotFoundError:
        # A disappearing baseline cannot prove the file was originally absent.
        if st is not None:
            return {"state": "unknown", "reason": "file_changed_during_read"}
        return {"state": "missing"}
    except (OSError, RuntimeError, ValueError):
        return {"state": "unknown", "reason": "read_unavailable"}


def _observation_time(now=None):
    current = time.time() if now is None else now
    if type(current) not in (int, float) or not math.isfinite(current):
        raise ValueError("invalid observation time")
    return current


def verify(root: Path, check: dict, before: dict, now=None) -> dict:
    keys = check.get("required_keys", [])
    mins = check.get("min_items", {})
    ages = check.get("timestamp_max_age_seconds", {})
    expected = check.get("expected_values", {})
    counts = check.get("array_count_matches", {})
    heading_minimum = check.get("min_markdown_headings")
    mtime_age = check.get("mtime_max_age_seconds")
    after = snapshot(root, check["path"], bool(keys or mins or ages or expected or counts),
                     ages.keys(), heading_minimum is not None, expected, counts)
    result = {"path": check["path"], "status": "VERIFIED", "reasons": []}
    reasons = result["reasons"]
    if after["state"] == "unknown":
        return {**result, "status": "UNKNOWN", "reasons": [after["reason"]]}
    if after["state"] == "missing":
        return {**result, "status": "FAILED", "reasons": ["missing_file"]}
    result["evidence"] = {k: after[k] for k in ("size", "mtime_ns", "sha256")}
    if check.get("nonempty", True) and not after["size"]:
        reasons.append("empty_file")
    observed_at = _observation_time(now)
    if mtime_age is not None:
        modified = after["mtime_ns"] / 1e9
        if modified > observed_at + 5:
            reasons.append("mtime_in_future")
        elif observed_at - modified > mtime_age:
            reasons.append("mtime_too_old")
    if heading_minimum is not None:
        headings = after.get("markdown_headings")
        if headings is None:
            reasons.append("invalid_utf8_markdown")
        else:
            result["evidence"]["markdown_headings"] = headings
            if headings < heading_minimum:
                reasons.append("minimum_markdown_headings_not_met")
    if keys or mins or ages or expected or counts:
        observed = after.get("json_keys")
        if observed is None:
            reasons.append("not_json_object")
        else:
            if not set(keys).issubset(observed):
                reasons.append("required_keys_missing")
            if any(after["json_array_lengths"].get(k, -1) < minimum for k, minimum in mins.items()):
                reasons.append("minimum_items_not_met")
            if expected and not after.get("expected_values_ok"):
                reasons.append("json_expected_values_not_met")
            if counts and not after.get("array_counts_ok"):
                reasons.append("json_array_count_mismatch")
            stamps = after["json_timestamps"]
            if any(stamps.get(key) is None for key in ages):
                reasons.append("invalid_json_timestamp")
            if any(stamps.get(key) is not None and stamps[key] > observed_at + 5 for key in ages):
                reasons.append("json_timestamp_in_future")
            if any(stamps.get(key) is not None and observed_at - stamps[key] > limit for key, limit in ages.items()):
                reasons.append("json_timestamp_too_old")
    freshness_unknown = False
    if check.get("fresh", True) or check.get("content_changed", False):
        if before["state"] == "unknown":
            freshness_unknown = True
        elif before["state"] == "present":
            if check.get("fresh", True) and (before["mtime_ns"], before["sha256"]) == (after["mtime_ns"], after["sha256"]):
                reasons.append("unchanged_since_start")
            if check.get("content_changed", False) and before["sha256"] == after["sha256"]:
                reasons.append("content_unchanged_since_start")
    if reasons:
        result["status"] = "FAILED"
    elif freshness_unknown:
        result["status"] = "UNKNOWN"
        reasons.append("baseline_unavailable")
    else:
        reasons.append("configured_checks_passed")
    return result


def audit_contract(spec: dict, root: Path, now=None) -> dict:
    """Read-only snapshot of static rules. Never write a verified task receipt."""
    spec = validate_contract(spec)
    current = _observation_time(now)
    checks = []
    for check in spec["checks"]:
        static = {**check, "fresh": False, "content_changed": False}
        observation = verify(root, static, {"state": "unknown"}, now=current)
        omitted = [name for name in ("fresh", "content_changed")
                   if check.get(name, name == "fresh")]
        observation["status"] = "OBSERVED_PASS" if observation["status"] == "VERIFIED" else observation["status"]
        observation["unassessed"] = omitted
        checks.append(observation)
    states = {c["status"] for c in checks}
    verdict = "FAILED" if "FAILED" in states else "UNKNOWN" if "UNKNOWN" in states else "OBSERVED_PASS"
    return {"schema_version": 1, "job": spec["job"], "observed_at": current,
            "verdict": verdict, "checks": checks,
            "scope": "static_snapshot_only_no_execution_or_delivery"}


def execute_command(root: Path, command: list[str], timeout: float) -> tuple[str, int | None]:
    """Execute a trusted argv locally; no shell interpolation or output retention."""
    if not command:
        raise ValueError("A trusted command must follow --")
    try:
        process = subprocess.Popen(command, cwd=str(root), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=(os.name == "posix"))
    except OSError:
        return "START_ERROR", None

    def stop():
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except ProcessLookupError:
            pass
        return process.wait()

    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        return "TIMED_OUT", stop()
    except KeyboardInterrupt:
        stop()
        raise
    return ("EXIT_ERROR" if returncode else "COMPLETED"), returncode


def run_contract(spec: dict, root: Path, command: list[str]) -> dict:
    if not command:
        raise ValueError("A trusted command must follow --")
    spec = validate_contract(spec)
    run_id = str(uuid.uuid4())
    start = _observation_time()
    before = [snapshot(root, c["path"]) for c in spec["checks"]]
    execution, returncode = execute_command(root, command, spec.get("timeout_seconds", 60))
    observed = _observation_time()
    checks = [verify(root, check, baseline, now=observed) for check, baseline in zip(spec["checks"], before)]
    finished = _observation_time()
    if not start <= observed <= finished:
        # Preserve the command outcome and failed evidence, but do not certify
        # a run with inconsistent observer timestamps.
        for check in checks:
            if check["status"] == "VERIFIED":
                check.update(status="UNKNOWN", reasons=["observer_clock_regressed"])
    statuses = {c["status"] for c in checks}
    if execution != "COMPLETED":
        verdict = execution
    elif "FAILED" in statuses:
        verdict = "FAILED"
    elif "UNKNOWN" in statuses:
        verdict = "UNKNOWN"
    else:
        verdict = "VERIFIED"
    return {"schema_version": 1, "run_id": run_id, "job": spec["job"],
            "started_at": start, "finished_at": finished, "execution": execution,
            "exit_code": returncode, "verdict": verdict, "checks": checks,
            "scope": "local_file_checks_only"}
