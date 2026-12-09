import subprocess
import unittest
from unittest.mock import patch
import reservations as r


class Reservations(unittest.TestCase):
    def test_shared_nodes_acl_and_unrelated_jobs(self):
        res = ('ReservationName=a State=ACTIVE Nodes=n[1-2] Users=alice,bob StartTime=2026-12-01T00:00:00\n'
               'ReservationName=b State=INACTIVE Nodes=n1 Users=-eve Accounts=lab')
        nodes = ('NodeName=n1 State=MIXED+RESERVED CfgTRES=gres/gpu=8,gres/gpu:h800=8 AllocTRES=gres/gpu:h800=2\n'
                 'NodeName=n2 State=RESERVED CfgTRES=gres/gpu=8 AllocTRES=cpu=0')
        data = r.assemble(res, nodes, '42|alice|RUNNING|n1|a\n43|other|RUNNING|n1|(null)',
                          lambda n: ['n1', 'n2'] if n == 'n[1-2]' else [n], 123)
        a, b = data['reservations']
        self.assertEqual(a['users'], ['alice', 'bob'])
        self.assertEqual(b['users'], ['-eve'])
        self.assertEqual(a['nodes'][0]['total'], 8)  # Never double-count typed TRES.
        self.assertEqual(a['nodes'][0]['allocated'], 2)
        self.assertEqual(a['nodes'][1]['allocated'], 0)
        self.assertEqual(a['nodes'][0]['jobs'][1]['reservation'], '')

    def test_missing_jobs_not_idle_and_unknown_node_not_zero(self):
        data = r.assemble('ReservationName=a State=ACTIVE Nodes=n1', '', None, lambda _: ['n1'], 1)
        node = data['reservations'][0]['nodes'][0]
        self.assertIsNone(node['jobs'])
        self.assertIsNone(node['total'])
        self.assertIsNone(node['allocated'])
        self.assertFalse(data['jobsAvailable'])

    def test_empty_and_all_nodes(self):
        self.assertEqual(r.assemble('No reservations in the system', '', '', lambda _: [], 1)['reservations'], [])
        data = r.assemble('ReservationName=a State=ACTIVE Nodes=ALL', 'NodeName=n1 CfgTRES=gres/gpu=4', '', lambda _: [], 1)
        self.assertEqual(data['reservations'][0]['nodes'][0]['total'], 4)

    def test_failure_preserves_stale_marker_during_backoff(self):
        with patch.object(r, '_cache', {'stamp': 1, 'reservations': []}), patch.object(r, '_expires', 0), \
             patch.object(r, 'query', side_effect=subprocess.TimeoutExpired('scontrol', 6)):
            self.assertTrue(r.snapshot()['stale'])
            self.assertTrue(r.snapshot()['stale'])


if __name__ == '__main__':
    unittest.main()
