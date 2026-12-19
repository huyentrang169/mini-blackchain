import subprocess
import sys
import time
import signal
import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NUM_NODES = 4
BASE_PORT = 5001
processes = []


def start_network():
    ports = [BASE_PORT + i for i in range(NUM_NODES)]
    print(f"\n{'='*60}")
    print(f"  Mini Blockchain Network - Starting {NUM_NODES} nodes")
    print(f"{'='*60}\n")

    for i in range(NUM_NODES):
        port = ports[i]
        node_id = f"node_{port}"
        peer_ports = [p for p in ports if p != port]
        cmd = [
            sys.executable,
            os.path.join(BASE_DIR, "network", "server.py"),
            "--node-id", node_id,
            "--port", str(port),
            "--peers",
        ] + [str(p) for p in peer_ports]

        # [SỬA LỖI 2] Ghi log mỗi node ra tệp riêng thay vì PIPE không ai đọc:
        # khi bộ đệm PIPE đầy, node bị treo ở lệnh ghi log.
        log_dir = os.path.join(BASE_DIR, "logs")
        os.makedirs(log_dir, exist_ok=True)
        log_file = open(os.path.join(log_dir, f"{node_id}.log"), "w", encoding="utf-8")
        proc = subprocess.Popen(
            cmd,
            cwd=BASE_DIR,
            stdout=log_file,
            stderr=subprocess.STDOUT,
        )
        processes.append(proc)
        print(f"  [+] Node {node_id} started on port {port} (PID: {proc.pid}, log: logs/{node_id}.log)")

    print(f"\n{'='*60}")
    print(f"  Network is running!")
    print(f"  Dashboard: http://localhost:{BASE_PORT}")
    print(f"  Nodes: {', '.join(f'http://localhost:{p}' for p in ports)}")
    print(f"{'='*60}")
    print(f"\n  Press Ctrl+C to stop all nodes\n")


def stop_network():
    print(f"\n  Stopping all nodes...")
    for proc in processes:
        proc.terminate()
    for proc in processes:
        proc.wait(timeout=5)
    print(f"  All nodes stopped.\n")


def signal_handler(sig, frame):
    stop_network()
    sys.exit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    start_network()

    try:
        while True:
            for i, proc in enumerate(processes):
                if proc.poll() is not None:
                    print(f"  [!] Node on port {BASE_PORT + i} has stopped unexpectedly")
            time.sleep(2)
    except KeyboardInterrupt:
        stop_network()
