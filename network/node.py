import logging
import threading
import requests
from typing import List, Optional
from core.blockchain import Blockchain
from core.block import Block
from core.transaction import Transaction
from core.wallet import Wallet
from consensus.voting import VotingManager

logger = logging.getLogger(__name__)


class Node:
    def __init__(self, node_id: str, port: int, peers: List[dict]):
        self.node_id = node_id
        self.port = port
        self.peers = peers
        self.wallet = Wallet()
        self.blockchain = Blockchain()
        self.voting_manager = VotingManager(total_nodes=len(peers) + 1)
        # [SỬA LỖI 1] Mọi node sắp xếp danh sách node theo cùng một thứ tự (theo cổng),
        # nên cùng một chỉ số luôn trỏ tới cùng một node trên mọi máy.
        self.all_nodes = sorted(
            [{"node_id": node_id, "port": port}] + peers, key=lambda n: n["port"]
        )
        self.known_ids = {n["node_id"] for n in self.all_nodes}
        # Phiếu đến trước khối đề xuất được giữ lại tại đây, theo block_hash.
        self.pending_votes = {}
        # Flask chạy đa luồng: khóa để các yêu cầu không sửa trạng thái cùng lúc.
        self.lock = threading.RLock()

    # [SỬA LỖI 1] Leader được tính từ độ cao chuỗi thay vì một bộ đếm riêng của mỗi node:
    # khối khởi tạo -> node đầu tiên, sau mỗi khối được chốt -> node kế tiếp.
    @property
    def leader_index(self) -> int:
        return (len(self.blockchain.chain) - 1) % len(self.all_nodes)

    @property
    def current_leader(self) -> dict:
        return self.all_nodes[self.leader_index]

    @property
    def is_leader(self) -> bool:
        return self.current_leader["node_id"] == self.node_id

    def rotate_leader(self):
        # Leader đã tự đổi theo độ dài chuỗi; hàm này chỉ ghi log.
        logger.info(f"Leader rotated to {self.current_leader['node_id']}")

    def add_transaction(self, tx_data: dict) -> bool:
        tx = Transaction.from_dict(tx_data)
        if self.blockchain.add_transaction(tx):
            logger.info(f"Transaction {tx.tx_id[:8]}... added")
            return True
        return False

    def create_transaction(self, receiver: str, amount: float) -> Optional[dict]:
        tx = Transaction(
            sender=self.wallet.address,
            receiver=receiver,
            amount=amount,
        )
        tx.sign(self.wallet)
        if self.blockchain.add_transaction(tx):
            self._broadcast_transaction(tx)
            return tx.to_dict()
        return None

    def propose_block(self) -> Optional[dict]:
        with self.lock:
            if not self.is_leader:
                logger.warning(f"Node {self.node_id} is not the leader")
                return None
            block = self.blockchain.create_block(proposer=self.node_id)
            if not block:
                logger.info("No pending transactions to create block")
                return None
            self.voting_manager.start_round(block)
            self._record_vote(block.hash, self.node_id, True)
            self._apply_buffered_votes(block.hash)
            self._broadcast_block_proposal(block)
            logger.info(f"Block {block.index} proposed with {len(block.transactions)} tx")
            return block.to_dict()

    def receive_block_proposal(self, block_data: dict) -> dict:
        with self.lock:
            block = Block.from_dict(block_data)
            is_valid = self._validate_proposed_block(block)
            self.voting_manager.start_round(block)
            # [SỬA LỖI 6] Việc leader đề xuất khối được tính là một phiếu đồng ý của leader.
            if is_valid:
                self._record_vote(block.hash, block.proposer, True)
            self._record_vote(block.hash, self.node_id, is_valid)
            self._apply_buffered_votes(block.hash)
        self._broadcast_vote(block.hash, is_valid)
        return {
            "node_id": self.node_id,
            "block_index": block.index,
            "vote": "approve" if is_valid else "reject",
        }

    def receive_vote(self, block_hash: str, voter_id: str, approve: bool) -> Optional[dict]:
        with self.lock:
            # Chỉ nhận phiếu của các node có trong mạng.
            if voter_id not in self.known_ids:
                logger.warning(f"Vote from unknown node {voter_id} ignored")
                return None
            return self._record_vote(block_hash, voter_id, approve)

    def receive_finalized_block(self, block_data: dict) -> bool:
        with self.lock:
            block = Block.from_dict(block_data)
            if any(b.hash == block.hash for b in self.blockchain.chain):
                return True  # đã có khối này (node tự chốt trước đó)
            # [SỬA LỖI 8] Không tin giá trị băm gửi kèm; khối phải có đủ phiếu đồng ý.
            if block.hash != block.calculate_hash():
                logger.warning(f"Finalized block {block.index} has a wrong hash")
                return False
            approvals = sum(1 for v in block.votes.values() if v)
            n = len(self.all_nodes)
            required = (2 * n) // 3 + (1 if (2 * n) % 3 else 0)
            if approvals < required:
                logger.warning(f"Finalized block {block.index} lacks votes ({approvals})")
                return False
            if self.blockchain.add_block(block):
                self._close_round(block.hash)
                logger.info(f"Finalized block {block.index} added to chain")
                self.rotate_leader()
                return True
            logger.warning(f"Failed to add finalized block {block.index}")
            return False

    # ---------- xử lý phiếu ----------
    def _record_vote(self, block_hash: str, voter_id: str, approve: bool) -> Optional[dict]:
        rnd = self.voting_manager.current_round
        # [SỬA LỖI 5] Phiếu phải khớp đúng khối đang bỏ phiếu.
        # [SỬA LỖI 7] Phiếu đến trước khối đề xuất được giữ lại thay vì bị bỏ.
        if rnd is None or rnd.block.hash != block_hash:
            if not any(b.hash == block_hash for b in self.blockchain.chain):
                self.pending_votes.setdefault(block_hash, []).append((voter_id, approve))
                return {"status": "buffered", "block_hash": block_hash}
            return None
        block = rnd.block
        result = self.voting_manager.vote(voter_id, approve)
        if result and result["status"] == "approved":
            if self.blockchain.add_block(block):
                logger.info(f"Block {block.index} finalized and added to chain")
                self.pending_votes.pop(block_hash, None)
                self.rotate_leader()
                self._broadcast_finalized_block(block)
                return block.to_dict()
        return result

    def _apply_buffered_votes(self, block_hash: str):
        for voter_id, approve in self.pending_votes.pop(block_hash, []):
            self._record_vote(block_hash, voter_id, approve)

    def _close_round(self, block_hash: str):
        rnd = self.voting_manager.current_round
        if rnd is not None and rnd.block.hash == block_hash:
            rnd.status = "approved"
            self.voting_manager.history.append(rnd)
            self.voting_manager.current_round = None
        self.pending_votes.pop(block_hash, None)

    def _validate_proposed_block(self, block: Block) -> bool:
        if block.previous_hash != self.blockchain.last_block.hash:
            return False
        if block.index != len(self.blockchain.chain):
            return False
        # [SỬA LỖI 8] Tự tính lại giá trị băm thay vì tin giá trị gửi kèm.
        if block.hash != block.calculate_hash():
            return False
        # Chỉ chấp nhận khối do đúng leader của độ cao này đề xuất.
        if block.proposer != self.current_leader["node_id"]:
            return False
        for tx in block.transactions:
            if tx.sender != "SYSTEM" and not tx.verify():
                return False
        return True

    # ---------- mạng ----------
    def _send_to_peer(self, peer, path, data):
        try:
            # Dùng 127.0.0.1 thay cho "localhost": tránh mất ~2 giây mỗi lần gửi
            # do Windows thử IPv6 (::1) trước trong khi Flask chỉ nghe IPv4.
            requests.post(
                f"http://127.0.0.1:{peer['port']}{path}",
                json=data,
                timeout=3,
            )
        except requests.exceptions.RequestException:
            logger.warning(f"Failed to send to {peer['node_id']}")

    def _broadcast(self, path, data):
        for peer in self.peers:
            t = threading.Thread(target=self._send_to_peer, args=(peer, path, data), daemon=True)
            t.start()

    def _broadcast_transaction(self, tx: Transaction):
        self._broadcast("/api/transaction/receive", tx.to_dict())

    def _broadcast_block_proposal(self, block: Block):
        self._broadcast("/api/block/propose", block.to_dict())

    def _broadcast_vote(self, block_hash: str, approve: bool):
        self._broadcast("/api/block/vote", {
            "block_hash": block_hash,
            "voter_id": self.node_id,
            "approve": approve,
        })

    def _broadcast_finalized_block(self, block: Block):
        self._broadcast("/api/block/finalized", block.to_dict())

    def get_status(self) -> dict:
        return {
            "node_id": self.node_id,
            "port": self.port,
            "address": self.wallet.address,
            "is_leader": self.is_leader,
            "current_leader": self.current_leader["node_id"],
            "chain_length": len(self.blockchain.chain),
            "pending_tx": len(self.blockchain.pending_transactions),
            "peers": [p["node_id"] for p in self.peers],
            "chain_valid": self.blockchain.validate_chain(),
        }
