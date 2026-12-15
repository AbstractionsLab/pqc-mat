#!/usr/bin/env python3

import subprocess
import sys
import os
import re
import signal
import argparse
import json
import uuid
from datetime import datetime, timezone

try:  # package import (vector_network.main / tor.vector_network.main)
    from .quantashield_network_scanner import ValidationError, validate_host
except ImportError:  # executed as a plain script: python3 main.py
    from quantashield_network_scanner import ValidationError, validate_host

TESTSSL_PATH = "/home/vector/tools/testssl.sh/testssl.sh"


def _validate_target(target):
    """Return a normalized hostname / IP literal or exit(1).

    Only hostnames and IP literals are accepted, so shell metacharacters,
    whitespace and option-like values (``-oX``) never reach a command line.
    """
    try:
        return validate_host(target)
    except ValidationError as e:
        print(f"Error: Invalid target - {e}")
        sys.exit(1)


def _exec(args, input_text=None, timeout=None):
    """Run an external program with an argument list. Never uses a shell."""
    if isinstance(args, (str, bytes)) or not args or not all(
            isinstance(a, str) and "\x00" not in a for a in args):
        raise ValueError("args must be a non-empty list of strings")
    return subprocess.run(args, shell=False, check=True, capture_output=True, text=True,
                          input=input_text, timeout=timeout)


def _validate_port_range(port):
    if port < 1 or port > 65535:
        print("Error: Port must be between 1 and 65535")
        sys.exit(1)


def get_user_input_cli():
    parser = argparse.ArgumentParser(
        description="Network scanning tool for SSH and TLS protocols",
        epilog="Example: vector network --protocol ssh --target example.com --port 22"
    )
    parser.add_argument(
        "--protocol",
        choices=["ssh", "tls"],
        required=True,
        help="Protocol to scan (ssh or tls)"
    )
    parser.add_argument(
        "--target",
        required=True,
        help="Target domain or IP address"
    )
    parser.add_argument(
        "--port",
        type=int,
        required=True,
        help="Port number (1-65535)"
    )

    parser.add_argument(
        "--output-dir",
        default=None,
        help="Optional base directory. Each scan then gets its own isolated "
             "session sub-directory (see SESSION_DIR line). Default: current directory"
    )

    args = parser.parse_args()

    _validate_port_range(args.port)

    if not args.target or args.target.strip() == "":
        print("Error: Target cannot be empty")
        sys.exit(1)

    return args.protocol, args.port, _validate_target(args.target.strip()), args.output_dir


def get_user_input_interactive():
    print("Select protocol")
    print("  1. SSH (port 22)")
    print("  2. TLS (port 443)")
    print("  3. Custom ")
    
    choice = input("Choice (1/2/3) ").strip()

    if choice == "1":
        protocol = "ssh"
        port = 22
    elif choice == "2":
        protocol = "tls"
        port = 443
    elif choice == "3":
        print("\nSelect protocol")
        print("  SSH")
        print("  TLS")
        proto_choice = input("Choice (1/2) ").strip()
        
        if proto_choice == "1":
            protocol = "ssh"
        elif proto_choice == "2":
            protocol = "tls"
        else:
            print("Error: Invalid choice")
            sys.exit(1)
        
        port_input = input("Port ").strip()
        
        if not port_input.isdigit():
            print("Error: Port must be a number")
            sys.exit(1)
        
        port = int(port_input)
        _validate_port_range(port)
    else:
        print("Error: Invalid choice")
        sys.exit(1)

    target = input("Target (domain or IP): ").strip()

    if not target:
        print("Error: Target cannot be empty")
        sys.exit(1)

    return protocol, port, _validate_target(target), None


def _safe_filename(target: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]+", "_", target).strip("_")


def scan_ssh(target, port, output_dir=None):
    filename = f"{_safe_filename(target)}_ssh_scan.json"
    scan_output = os.path.join(output_dir, filename) if output_dir else filename
    target = _validate_target(target)
    _validate_port_range(port)
    # zgrab2 reads targets from stdin; the target is data, never part of a command line.
    zgrab_args = ["zgrab2", "ssh", "--port", str(port), "-o", os.path.abspath(scan_output)]

    try:
        _exec(zgrab_args, input_text=target + "\n", timeout=300)

        if not os.path.exists(scan_output):
            print(f"Error: Scan file '{scan_output}' was not created")
            sys.exit(1)

        if os.path.getsize(scan_output) == 0:
            print(f"Error: Scan file '{scan_output}' is empty")
            sys.exit(1)

        print(f"  Scan saved: {scan_output}")
        return scan_output
    except subprocess.CalledProcessError as e:
        print(f"Error: ZGrab2 scan failed - {e.stderr}")
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print("Error: ZGrab2 scan timed out after 300 seconds")
        sys.exit(1)
    except FileNotFoundError:
        print("Error: zgrab2 command not found")
        sys.exit(1)


def scan_tls(target, port, output_dir=None):
    filename = f"{_safe_filename(target)}_tls_scan.json"
    base_dir = output_dir if output_dir else "."
    scan_output_path = os.path.abspath(os.path.join(base_dir, filename))

    if os.path.exists(scan_output_path):
        try:
            os.remove(scan_output_path)
        except OSError as e:
            print(f"Error: Cannot remove existing file '{scan_output_path}': {e}")
            sys.exit(1)

    target = _validate_target(target)
    _validate_port_range(port)
    testssl_path = TESTSSL_PATH

    if not os.path.exists(testssl_path):
        print(f"Error: testssl.sh not found at '{testssl_path}'")
        sys.exit(1)

    host_port = f"[{target}]:{port}" if ":" in target else f"{target}:{port}"  # IPv6 literal
    testssl_args = [testssl_path, "--jsonfile", scan_output_path, host_port]

    proc = subprocess.Popen(testssl_args, shell=False, start_new_session=True)
    try:
        exit_code = proc.wait(timeout=600)
    except subprocess.TimeoutExpired:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        proc.wait()
        print("\nError: testssl.sh scan timed out after 600 seconds")
        sys.exit(1)

    if exit_code != 0:
        print(f"\nError: testssl.sh exited with code {exit_code} - target likely unreachable, refused the connection, or DNS resolution failed")
        sys.exit(1)

    if not os.path.exists(scan_output_path):
        print("Error: testssl.sh scan failed - no output file created")
        sys.exit(1)

    if os.path.getsize(scan_output_path) == 0:
        print(f"Error: Scan file '{scan_output_path}' is empty")
        sys.exit(1)

    print(f"  Scan saved: {scan_output_path}")
    return scan_output_path


def _run_cbom_converter(converter_name, scan_output):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    converter_script = os.path.join(script_dir, converter_name)

    if not os.path.exists(converter_script):
        print(f"Error: '{converter_script}' not found")
        sys.exit(1)

    if not os.path.exists(scan_output):
        print(f"Error: Scan output file '{scan_output}' not found")
        sys.exit(1)

    scan_dir = os.path.dirname(os.path.abspath(scan_output))
    scan_filename = os.path.basename(scan_output)
    
    try:
        result = subprocess.run(
            [sys.executable, converter_script, scan_filename],
            shell=False,
            check=True,
            capture_output=True,
            text=True,
            cwd=scan_dir,
        )
        print(result.stdout, end='')
    except subprocess.CalledProcessError as e:
        print("Error: CBOM generation failed. Please check the endpoint target information is correct and the network is available.")
        if e.stdout:
            print(f"Output: {e.stdout}")
        if e.stderr:
            print(f"Details: {e.stderr}")
        sys.exit(1)


def create_session_dir(base_dir, protocol, target, port):
    """Create an isolated per-scan directory under base_dir and return its path.

    Layout: <base_dir>/<UTC timestamp>_<8 hex>/ containing the raw scan, the CBOM
    and session.json (metadata). Two scans never share a directory, so results
    cannot overwrite or be mistaken for each other.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    session_id = f"{stamp}_{uuid.uuid4().hex[:8]}"
    session_dir = os.path.join(os.path.abspath(base_dir), session_id)
    os.makedirs(session_dir, mode=0o700, exist_ok=False)
    meta = {
        "session_id": session_id,
        "protocol": protocol,
        "target": target,
        "port": port,
        "started_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    with open(os.path.join(session_dir, "session.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)
    return session_dir


def run(protocol: str, port: int, target: str, output_dir: str = None, session: bool = False) -> int:
    _validate_port_range(port)
    if not target or target.strip() == "":
        print("Error: Target cannot be empty")
        return 1
    try:
        target = validate_host(target.strip())
    except ValidationError as e:
        print(f"Error: Invalid target - {e}")
        return 1
    if output_dir is not None:
        os.makedirs(output_dir, exist_ok=True)
        if session:
            output_dir = create_session_dir(output_dir, protocol, target, port)
            print(f"SESSION_DIR: {output_dir}")
    print(f"\nScanning {target}:{port} ({protocol.upper()})")
    if protocol == "ssh":
        scan_output = scan_ssh(target, port, output_dir)
        print("\nGenerating CBOM")
        _run_cbom_converter("zgrab2_to_cbom.py", scan_output)
    else:
        scan_output = scan_tls(target, port, output_dir)
        print("\nGenerating CBOM")
        _run_cbom_converter("testssl_to_cbom.py", scan_output)
    print("\nCompleted")
    return 0


def main():
    if len(sys.argv) > 1:
        protocol, port, target, output_dir = get_user_input_cli()
    else:
        protocol, port, target, output_dir = get_user_input_interactive()
    sys.exit(run(protocol, port, target, output_dir, session=output_dir is not None))


if __name__ == "__main__":
    main()
