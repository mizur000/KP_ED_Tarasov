import unittest
from engine import *

class QualityTests(unittest.TestCase):
    def test_reference(self):
        r=audit(demo(False)); self.assertEqual(r['score'],100); self.assertEqual(r['status'],'НОРМА'); self.assertEqual(r['issues'],[])
    def test_dirty_expected(self):
        r=audit(demo()); self.assertAlmostEqual(r['score'],93.1166666667); self.assertEqual((len(r['issues']),r['critical'],r['affected']),(185,64,156)); self.assertEqual(r['status'],'БЛОКИРОВКА')
        self.assertEqual([x['failed'] for x in r['rules']],[12,9,2,2,20,23,16,24,20,14,22,13,0,8])
    def test_empty(self):
        r=audit({t:[] for t in SCHEMA}); self.assertIsNone(r['score']); self.assertEqual(r['status'],'НЕТ ДАННЫХ')
    def test_duplicate_both(self):
        b=demo(False); b['clients'][0]['client_id']=b['clients'][1]['client_id']; r=audit(b); self.assertEqual(r['rules'][2]['failed'],2); self.assertEqual(r['rules'][6]['failed'],4)
    def test_missing_ledger(self):
        b=demo(False); b['ledger']=[]; r=audit(b); self.assertEqual(r['rules'][10]['failed'],180); self.assertEqual(r['status'],'БЛОКИРОВКА')
    def test_freshness_inclusive(self):
        b=demo(False); b['clients'][0]['updated_at']='2026-11-01'; b['clients'][1]['updated_at']='2026-10-31'; b['clients'][2]['updated_at']='2026-12-02'; r=audit(b); self.assertEqual(r['rules'][8]['failed'],2)
    def test_money(self):
        for v in ['NaN','Infinity','-1','1.001','1000000000001','']:
            self.assertIsNone(money(v))
        self.assertEqual(money('10.00'),money('10'))
    def test_date(self):
        self.assertIsNone(as_date('2026-02-30')); self.assertIsNone(as_date('20261201')); self.assertIsNotNone(as_date(DEMO_DATE))
    def test_schema(self):
        with self.assertRaises(ValueError): audit({'clients':[]})
        with self.assertRaises(ValueError): audit(demo(),freshness=0)
        with self.assertRaises(ValueError): parse_csv('bad,cols\n1,2','clients')
        with self.assertRaises(ValueError): parse_csv('client_id,region,email,updated_at\n1,2,3,4,5','clients')
    def test_csv_column_error_location(self):
        for invalid in ('C2,Москва', 'C2,Москва,,2026-12-01,лишнее'):
            with self.subTest(row=invalid):
                text = 'client_id,region,email,updated_at\nC1,Москва,,2026-12-01\n' + invalid
                with self.assertRaisesRegex(ValueError, r'clients\.csv, строка 3'):
                    parse_csv(text, 'clients')

    def test_csv_row_limit(self):
        row = 'K1,100\n'
        text = 'claim_id,approved_payout\n' + row * LIMIT
        self.assertEqual(len(parse_csv(text, 'ledger')), LIMIT)
        with self.assertRaisesRegex(ValueError, str(LIMIT)):
            parse_csv(text + row, 'ledger')

    def test_csv_empty_value_with_bom(self):
        rows = parse_csv('\ufeffclaim_id,approved_payout\nK1,\n', 'ledger')
        self.assertEqual(rows, [{'claim_id': 'K1', 'approved_payout': ''}])

    def test_export(self):
        b=demo(False); b['clients'][0]['client_id']='=1+1'; b['clients'][0]['email']=''; r=audit(b); self.assertIn("'=1+1",export_issues(r))
    def test_deterministic(self):
        self.assertEqual(audit(demo()),audit(demo()))
    def test_critical_gate(self):
        b=demo(False); b['claims'][0]['payout']='101'; r=audit(b); self.assertGreater(r['score'],99); self.assertEqual(r['status'],'БЛОКИРОВКА')
    def test_warning(self):
        b=demo(False)
        for x in b['clients'][:100]: x['email']=''
        r=audit(b); self.assertEqual(r['critical'],0); self.assertEqual(r['status'],'ВНИМАНИЕ')

if __name__=='__main__': unittest.main(verbosity=2)
