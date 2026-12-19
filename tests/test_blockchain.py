import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.wallet import Wallet
from core.transaction import Transaction
from core.block import Block
from core.blockchain import Blockchain
from consensus.voting import VotingManager, VoteType
from network.node import Node


def test_wallet_creation():
    wallet = Wallet()
    assert wallet.address is not None
    assert len(wallet.address) == 40
    print("[PASS] Wallet creation")


def test_transaction_signing():
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="recipient_addr", amount=10.0)
    tx.sign(wallet)
    assert tx.verify() is True
    print("[PASS] Transaction signing & verification")


def test_transaction_tamper_detection():
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="recipient_addr", amount=10.0)
    tx.sign(wallet)
    tx.amount = 999
    assert tx.verify() is False
    print("[PASS] Tamper detection")


def test_blockchain_genesis():
    bc = Blockchain()
    assert len(bc.chain) == 1
    assert bc.chain[0].index == 0
    assert bc.chain[0].finalized is True
    print("[PASS] Genesis block")


def test_blockchain_add_block():
    bc = Blockchain()
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="recipient", amount=5.0)
    tx.sign(wallet)
    bc.add_transaction(tx)

    block = bc.create_block(proposer="node_1")
    assert block is not None
    block.finalize()
    assert bc.add_block(block) is True
    assert len(bc.chain) == 2
    print("[PASS] Add block to chain")


def test_chain_validation():
    bc = Blockchain()
    assert bc.validate_chain() is True

    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="r", amount=1.0)
    tx.sign(wallet)
    bc.add_transaction(tx)
    block = bc.create_block("node_1")
    block.finalize()
    bc.add_block(block)
    assert bc.validate_chain() is True
    print("[PASS] Chain validation")


def test_voting_consensus_approve():
    bc = Blockchain()
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="r", amount=1.0)
    tx.sign(wallet)
    bc.add_transaction(tx)
    block = bc.create_block("node_1")

    vm = VotingManager(total_nodes=4)
    vm.start_round(block)
    vm.vote("node_1", True)
    vm.vote("node_2", True)
    vm.vote("node_3", True)

    assert block.finalized is True
    print("[PASS] Voting consensus - approved (3/4)")


def test_voting_consensus_reject():
    bc = Blockchain()
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="r", amount=1.0)
    tx.sign(wallet)
    bc.add_transaction(tx)
    block = bc.create_block("node_1")

    vm = VotingManager(total_nodes=4)
    vm.start_round(block)
    vm.vote("node_1", True)
    vm.vote("node_2", False)
    vm.vote("node_3", False)

    assert block.finalized is False
    print("[PASS] Voting consensus - rejected (1/4 approve)")


def test_balance_tracking():
    bc = Blockchain()
    reward_tx = Transaction(sender="SYSTEM", receiver="alice", amount=100.0)
    bc.add_transaction(reward_tx)
    block = bc.create_block("node_1")
    block.finalize()
    bc.add_block(block)

    assert bc.get_balance("alice") == 100.0
    print("[PASS] Balance tracking")


def _make_network(ports=(5001, 5002, 5003, 5004)):
    nodes = []
    for p in ports:
        peers = [{"node_id": f"node_{q}", "port": q} for q in ports if q != p]
        n = Node(f"node_{p}", p, peers)
        n._broadcast = lambda *args, **kwargs: None  # khong goi mang that trong test
        nodes.append(n)
    return nodes


def test_leader_consistent_across_nodes():
    nodes = _make_network()
    assert {n.current_leader["node_id"] for n in nodes} == {"node_5001"}
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="r", amount=1.0)
    tx.sign(wallet)
    nodes[0].blockchain.add_transaction(tx)
    block = nodes[0].blockchain.create_block("node_5001")
    block.finalize()
    for n in nodes:
        assert n.blockchain.add_block(Block.from_dict(block.to_dict()))
    assert {n.current_leader["node_id"] for n in nodes} == {"node_5002"}
    assert [n.is_leader for n in nodes] == [False, True, False, False]
    print("[PASS] Leader consistent across nodes after rotation")


def test_vote_before_proposal_is_buffered():
    nodes = _make_network()
    leader, follower = nodes[0], nodes[1]
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="r", amount=1.0)
    tx.sign(wallet)
    leader.blockchain.add_transaction(tx)
    proposal = leader.propose_block()
    # phieu cua node_5003, node_5004 den follower truoc khoi de xuat
    follower.receive_vote(proposal["hash"], "node_5003", True)
    follower.receive_vote(proposal["hash"], "node_5004", True)
    assert len(follower.blockchain.chain) == 1
    follower.receive_block_proposal(proposal)
    assert len(follower.blockchain.chain) == 2
    assert follower.current_leader["node_id"] == "node_5002"
    print("[PASS] Early votes are buffered and counted")


def test_proposal_from_wrong_leader_rejected():
    nodes = _make_network()
    wallet = Wallet()
    tx = Transaction(sender=wallet.address, receiver="r", amount=1.0)
    tx.sign(wallet)
    nodes[2].blockchain.add_transaction(tx)
    fake = nodes[2].blockchain.create_block("node_5003")  # node_5003 khong phai leader
    result = nodes[1].receive_block_proposal(fake.to_dict())
    assert result["vote"] == "reject"
    print("[PASS] Proposal from non-leader rejected")


if __name__ == "__main__":
    print("\n" + "=" * 50)
    print("  Mini Blockchain - Test Suite")
    print("=" * 50 + "\n")

    test_wallet_creation()
    test_transaction_signing()
    test_transaction_tamper_detection()
    test_blockchain_genesis()
    test_blockchain_add_block()
    test_chain_validation()
    test_voting_consensus_approve()
    test_voting_consensus_reject()
    test_balance_tracking()
    test_leader_consistent_across_nodes()
    test_vote_before_proposal_is_buffered()
    test_proposal_from_wrong_leader_rejected()

    print("\n" + "=" * 50)
    print("  All tests passed!")
    print("=" * 50 + "\n")
