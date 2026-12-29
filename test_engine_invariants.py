"""Pure, synthetic financial-engine regressions; no DB or market requests."""
import unittest
from copy import deepcopy
import engine

def fixture():
    keys=[(2024,4),(2025,1),(2025,2),(2025,3),(2025,4)]
    return {'quarters':{k:{'revenue':100,'op':20,'cogs':50,'ocf':10,'net':15} for k in keys},
            'qkeys':keys,'bs':{'debt':100,'equity':200,'retained':50,'asof':'synthetic'},'fs':'CFS'}

class EngineInvariantTests(unittest.TestCase):
    def test_contiguous_year_boundary_produces_twelve_month_sum(self):
        d=fixture(); d['qkeys']=d['qkeys'][:4]
        m=engine.compute(d)
        self.assertEqual(m['ttm_revenue'],400)
        self.assertEqual(m['ttm_op'],80)
        self.assertEqual(m['op_margin'],20)

    def test_missing_quarter_cannot_be_called_ttm(self):
        d=fixture(); d['qkeys'].remove((2025,2))
        self.assertIsNone(engine.compute(d))

    def test_missing_value_is_not_silently_zero_filled(self):
        d=fixture(); del d['quarters'][(2025,2)]['ocf']
        m=engine.compute(d)
        self.assertIsNone(m['ttm_ocf']); self.assertFalse(m['ttm_ocf_ok'])

    def test_nonpositive_sales_base_cannot_produce_growth_or_margin(self):
        for base in (0,-100):
            with self.subTest(base=base):
                d=fixture(); d['quarters'][(2024,4)]['revenue']=base
                self.assertIsNone(engine.compute(d)['rev_yoy'])
                for k in d['qkeys'][-4:]: d['quarters'][k]['revenue']=base
                self.assertIsNone(engine.compute(d)['op_margin'])

    def test_zero_equity_does_not_divide_by_zero_or_pass_financial_gate(self):
        d=fixture(); d['bs']['equity']=0
        m=engine.compute(d)
        self.assertIsNone(m['debt_ratio'])
        for criteria in (engine.KR_CRITERIA,engine.US_CRITERIA):
            self.assertFalse(engine.screen(m,10**12,criteria)['financial'])

    def test_negative_equity_requires_us_retained_earnings_condition(self):
        d=fixture(); d['bs']['equity']=-200
        m=engine.compute(d); m['rev_yoy']=20
        self.assertIsNone(engine.debt_ratio_display(m))
        self.assertFalse(engine.screen(m,10**12,engine.KR_CRITERIA)['financial'])
        self.assertTrue(engine.screen(m,10**12,engine.US_CRITERIA)['financial'])
        m['retained']=0
        self.assertFalse(engine.screen(m,10**12,engine.US_CRITERIA)['financial'])

    def test_invalid_valuation_denominators_are_hidden(self):
        for value in (None,0,-1):
            with self.subTest(value=value):
                m=dict.fromkeys(('ttm_net','equity','ttm_revenue','ttm_op'),value)
                engine.add_valuation(m,100)
                self.assertEqual([m[k] for k in ('per','pbr','psr','p_op')],[None]*4)

    def test_compute_does_not_mutate_inputs(self):
        d=fixture(); before=deepcopy(d)
        engine.compute(d)
        self.assertEqual(d,before)

    def _passing_metrics(self, n_q):
        m=engine.compute(fixture())
        m.update(rev_yoy=20, is_peak=True, cogs_improving=True, n_q=n_q)
        return m

    def test_kr_peak_requires_sixteen_quarters_of_history(self):
        self.assertEqual(engine.KR_CRITERIA.min_peak_quarters,16)
        self.assertFalse(engine.screen(self._passing_metrics(8),10**12,engine.KR_CRITERIA)['quality'])
        self.assertFalse(engine.screen(self._passing_metrics(15),10**12,engine.KR_CRITERIA)['quality'])
        self.assertTrue(engine.screen(self._passing_metrics(16),10**12,engine.KR_CRITERIA)['quality'])

    def test_missing_cogs_falls_back_to_operating_margin_trend(self):
        d=fixture()
        for k in d['qkeys']: d['quarters'][k].pop('cogs')
        d['quarters'][(2025,4)]['op']=30          # 최근 이익률 상승
        m=engine.compute(d)
        self.assertEqual(m['cost_basis'],'opm'); self.assertTrue(m['cogs_improving'])
        d['quarters'][(2025,4)]['op']=5           # 최근 이익률 하락
        m=engine.compute(d)
        self.assertEqual(m['cost_basis'],'opm'); self.assertFalse(m['cogs_improving'])

    def test_cogs_present_keeps_cost_ratio_rule(self):
        m=engine.compute(fixture())
        self.assertEqual(m['cost_basis'],'cogs'); self.assertTrue(m['cogs_improving'])

    def test_no_cost_or_margin_data_still_fails(self):
        d=fixture()
        for k in d['qkeys']: d['quarters'][k].pop('cogs'); d['quarters'][k].pop('op')
        m=engine.compute(d)
        self.assertIsNone(m['cost_basis']); self.assertFalse(m['cogs_improving'])

if __name__=='__main__':
    unittest.main()
