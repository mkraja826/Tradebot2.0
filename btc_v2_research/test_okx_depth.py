import unittest
from btc_v2_research.okx_depth import Depth

class DepthAcceptance(unittest.TestCase):
    def test_current_okx_sequence_protocol(self):
        depth=Depth()
        depth.apply("snapshot",dict(seqId=10,prevSeqId=-1,checksum=0,bids=[["99.95","2"],["99.8","1"]],asks=[["100.05","3"],["100.2","1"]]))
        depth.apply("update",dict(seqId=11,prevSeqId=10,checksum=0,bids=[["99.95","4"]],asks=[]))
        self.assertEqual(depth.seq,11)
        self.assertAlmostEqual(depth.imbalance(),1/7)
        with self.assertRaisesRegex(ValueError,"depth_sequence_gap"):
            depth.apply("update",dict(seqId=13,prevSeqId=12,checksum=0,bids=[],asks=[]))
        self.assertIsNone(depth.seq)
        self.assertIsNone(depth.imbalance())
