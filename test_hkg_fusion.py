import unittest
from hkg_fusion import merge_rows, coalesce_routes


class FusionTests(unittest.TestCase):
    def test_codeshare_and_airport_status(self):
        vf = {'flight': 'CX 100', 'date': '2026-12-17', 'code': 'LHR',
              'plan': '12:00', 'actual': '12:03', 'status': 'old'}
        hk = {'flight': 'BA100', 'aliases': ['BA100', 'CX100'],
              'date': '2026-12-17', 'code': 'LHR', 'plan': '12:00',
              'status': 'Est at 12:20', 'gate': '25'}
        rows = merge_rows([vf], [hk])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['status'], 'Est at 12:20')
        self.assertEqual(rows[0]['gate'], '25')
        self.assertEqual(rows[0]['actual'], '')
        self.assertEqual(vf['status'], 'old')

    def test_different_date_or_airport_not_matched(self):
        vf = {'flight': 'CX100', 'date': '2026-12-17', 'code': 'LHR'}
        hk = {'flight': 'CX100', 'date': '2026-12-18', 'code': 'LHR'}
        self.assertEqual(len(merge_rows([vf], [hk])), 2)
        hk.update(date='2026-12-17', code='JFK')
        self.assertEqual(len(merge_rows([vf], [hk])), 2)

    def test_official_codeshare_merges_into_one_physical_flight(self):
        vf = {'flight': 'CX100', 'date': '2026-12-17', 'code': 'LHR'}
        hk = dict(vf, aliases=['CX100', 'BA100'])
        hk['belt'] = '13'
        rows = merge_rows([vf, dict(vf, flight='BA100')], [hk])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['flight'], 'CX100')
        self.assertEqual(rows[0]['aliases'], ['CX100', 'BA100'])
        self.assertEqual(rows[0]['belt'], '13')
        self.assertEqual(len(merge_rows([vf, dict(vf, flight='XX999')], [hk])), 2)

    def test_same_flight_combines_locations(self):
        row = {'flight': 'CX564', 'date': '2026-12-17', 'plan': '08:30',
               'code': 'TPE', 'codes': ['TPE']}
        rows = coalesce_routes([row, dict(row, code='KIX', codes=['KIX']),
                                dict(row, flight='CX566', code='NRT', codes=['NRT'])])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['codes'], ['TPE', 'KIX'])

    def test_status_precedence(self):
        row = {'flight': 'CX100', 'date': '2026-12-17', 'code': 'LHR'}
        hk = dict(row, aliases=['CX100'], status='Unknown')
        vf = dict(row, status='Delayed')
        self.assertEqual(merge_rows([vf], [hk])[0]['status'], 'Delayed')
        self.assertEqual(merge_rows([], [hk])[0]['status'], 'Scheduled')
        self.assertEqual(merge_rows([dict(row, status='')], [hk])[0]['status'], 'Scheduled')
        hk['status'] = 'Dep 12:03'
        self.assertEqual(merge_rows([vf], [hk])[0]['status'], 'Dep 12:03')

    def test_intermediate_airport_matches(self):
        vf = {'flight': 'CX564', 'date': '2026-12-17', 'code': 'KIX'}
        hk = dict(vf, code='TPE', codes=['TPE', 'KIX'], status='Dep 08:36')
        rows = merge_rows([vf], [hk])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['codes'], ['TPE', 'KIX'])
        self.assertEqual(rows[0]['status'], 'Dep 08:36')


    def test_remote_hkia_only_adds_codeshares(self):
        from hkg_fusion import match_remote_hkia
        remote = [{'flight': 'CX100', 'date': '2026-12-17', 'code': 'HKG',
                   'plan': '12:00', 'status': 'Scheduled', 'terminal': 'A'}]
        hk = [{'flight': 'BA100', 'aliases': ['BA100', 'CX100'], 'date': '2026-12-17',
               'codes': ['ZUH'], 'plan': '09:00', 'status': 'Landed', 'terminal': 'T1'}]
        rows, matched = match_remote_hkia(remote, hk, 'ZUH')
        self.assertTrue(matched)
        self.assertEqual((rows[0]['plan'], rows[0]['status'], rows[0]['terminal']),
                         ('12:00', 'Scheduled', 'A'))
        self.assertFalse(match_remote_hkia(remote, hk, 'CAN')[1])
        self.assertFalse(match_remote_hkia(remote, [dict(hk[0], date='2026-12-18')], 'ZUH')[1])

if __name__ == '__main__':
    unittest.main()
