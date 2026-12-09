import unittest
from gpu_efficiency import summarize, WINDOW


class ReservationTrends(unittest.TestCase):
    def test_bins_physical_card_dedup_zero_and_missing(self):
        end = WINDOW + 3000
        start = end - WINDOW
        def series(ordinal, values, job='a'):
            return dict(metric=dict(node='n1', ordinal=str(ordinal), jobid=job), values=values)
        data = summarize([
            series(0, [[start, '10'], [start+30, '0'], [start+300, '100']]),
            series(0, [[start+1, '90']], 'b'),  # newer job series, same physical sample bin
            series(1, [[start, '50'], [start+30, '0']]),
            series(1, [[start+60, 'NaN'], [start+90, '101']]),
        ], {'n1': 2, 'n2': 1}, end)
        node = data['nodes'][0]
        self.assertEqual(len(node['trend']), 288)
        self.assertEqual(node['trend'][0]['mean'], 35)
        self.assertEqual(node['trend'][0]['coverage'], 4/20)
        self.assertEqual(node['trend'][1]['mean'], 100)
        self.assertIsNone(node['trend'][2]['mean'])
        self.assertEqual(node['mean'], 48)
        self.assertEqual(node['lowFraction'], 2/5)
        self.assertIsNone(data['nodes'][1]['mean'])
        self.assertEqual(data['nodes'][1]['coverage'], 0)
        self.assertEqual(data['trendStep'], 300)
        self.assertEqual(len(node['hours']), 24)


if __name__ == '__main__':
    unittest.main()
