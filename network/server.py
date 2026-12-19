import sys
import os
import json
import logging
import argparse
from flask import Flask, request, jsonify, render_template

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from network.node import Node

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(
    __name__,
    template_folder=os.path.join(os.path.dirname(os.path.dirname(__file__)), "ui", "templates"),
    static_folder=os.path.join(os.path.dirname(os.path.dirname(__file__)), "ui", "static"),
)
node = None


def create_node(node_id: str, port: int, peer_ports: list):
    global node
    peers = []
    for i, p in enumerate(peer_ports):
        if p != port:
            peers.append({"node_id": f"node_{p}", "port": p})
    # Leader do Node tự tính từ độ cao chuỗi (node có cổng nhỏ nhất làm leader đầu tiên).
    node = Node(node_id=node_id, port=port, peers=peers)
    logger.info(f"Node {node_id} created on port {port}, leader={node.is_leader}")


# [SỬA LỖI 3] Cho phép dashboard ở cổng này gọi API của các node ở cổng khác (CORS).
@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response


@app.route("/")
def index():
    return render_template("dashboard.html", node_id=node.node_id, port=node.port)


@app.route("/api/status")
def status():
    return jsonify(node.get_status())


@app.route("/api/chain")
def get_chain():
    return jsonify(node.blockchain.to_dict())


@app.route("/api/balance/<address>")
def get_balance(address):
    balance = node.blockchain.get_balance(address)
    return jsonify({"address": address, "balance": balance})


@app.route("/api/wallet")
def get_wallet():
    return jsonify(node.wallet.to_dict())


@app.route("/api/transaction/create", methods=["POST"])
def create_transaction():
    data = request.get_json()
    receiver = data.get("receiver")
    amount = data.get("amount")
    if not receiver or amount is None:
        return jsonify({"error": "receiver and amount required"}), 400
    result = node.create_transaction(receiver, float(amount))
    if result:
        return jsonify({"message": "Transaction created", "transaction": result})
    return jsonify({"error": "Transaction failed"}), 400


@app.route("/api/transaction/receive", methods=["POST"])
def receive_transaction():
    data = request.get_json()
    success = node.add_transaction(data)
    return jsonify({"success": success})


@app.route("/api/block/propose", methods=["POST"])
def receive_proposal():
    data = request.get_json()
    if data:
        result = node.receive_block_proposal(data)
        return jsonify(result)
    result = node.propose_block()
    if result:
        return jsonify({"message": "Block proposed", "block": result})
    return jsonify({"error": "Cannot propose block"}), 400


@app.route("/api/block/mine", methods=["POST"])
def mine_block():
    result = node.propose_block()
    if result:
        return jsonify({"message": "Block proposed", "block": result})
    return jsonify({"error": "No pending transactions or not leader"}), 400


@app.route("/api/block/vote", methods=["POST"])
def receive_vote():
    data = request.get_json()
    result = node.receive_vote(
        block_hash=data["block_hash"],
        voter_id=data["voter_id"],
        approve=data["approve"],
    )
    if result:
        return jsonify(result)
    return jsonify({"error": "No active voting round"}), 400


@app.route("/api/block/finalized", methods=["POST"])
def receive_finalized():
    data = request.get_json()
    success = node.receive_finalized_block(data)
    return jsonify({"success": success})


@app.route("/api/voting")
def voting_status():
    return jsonify(node.voting_manager.to_dict())


@app.route("/api/peers")
def get_peers():
    return jsonify({"peers": node.peers, "all_nodes": node.all_nodes})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Blockchain Node Server")
    parser.add_argument("--node-id", required=True, help="Node identifier")
    parser.add_argument("--port", type=int, required=True, help="Port to run on")
    parser.add_argument("--peers", nargs="+", type=int, default=[], help="Peer ports")
    args = parser.parse_args()

    create_node(args.node_id, args.port, args.peers)
    app.run(host="0.0.0.0", port=args.port, debug=False, threaded=True)
