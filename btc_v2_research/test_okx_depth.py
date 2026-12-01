import unittest
from btc_v2_research.okx_depth import Depth

class DepthAcceptance(unittest.TestCase):
    def test_current_okx_sequence_protocol(self):
        depth=Depth()
        depth.apply("snapshot",dict(seqId=10,prevSeqId=-1,checksum=0,bids=[["99","2"]],asks=[["101","3"]]))
        depth.apply("update",dict(seqId=11,prevSeqId=10,checksum=0,bids=[["99","4"]],asks=[]))
        self.assertEqual(depth.seq,11)
        self.assertAlmostEqual(depth.imbalance(),1/7)
        with self.assertRaisesRegex(ValueError,"depth_sequence_gap"):
            depth.apply("update",dict(seqId=13,prevSeqId=12,checksum=0,bids=[],asks=[]))
        self.assertIsNone(depth.seq)
        self.assertIsNone(depth.imbalance())
