"""Checks on tiny made-up examples. No test trace or fitted model needed."""
import sys
from pathlib import Path
import unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ml'))
import intel_step18 as sim
import intel_step19 as v
import intel_step20 as h

class TemporalTests(unittest.TestCase):
    def test_boundaries(self):
        np.testing.assert_array_equal(sim.alerts(np.array([35.,35.01,35.,35.01]),np.array([79.9,79.9,80.,80.])),[0,1,2,3])

    def test_reset_and_prefix(self):
        sim.controls()
        first=np.array([True,False,False,True,False])
        u=np.array([0.,0.,.55,.1,.8])
        src=sim.cache(first,u,'bursty')
        np.testing.assert_array_equal(src,[0,0,0,3,4])
        t=np.array([34.,40.,40.,37.,35.])
        x=v.visible(t,np.full(5,70.),first,src)
        np.testing.assert_array_equal(x.candidate,[0,0,0,1,0])
        np.testing.assert_array_equal(x.misses_last5,[0,1,2,0,0])
        np.testing.assert_array_equal(x.last_jump_a,[0,0,0,0,2])

    def test_tie_and_tail(self):
        n=266
        tie=np.arange(n)[::-1]
        r=v.ranks(np.zeros(n),tie).astype('uint8')
        h.validate(r,n)
        self.assertEqual(np.where(r==0)[0].tolist(),[99,199,265])
        np.testing.assert_array_equal(h.hybrid(r,r,tie),r)
        reverse=np.r_[np.arange(100),np.arange(100),np.arange(66)].astype('uint8')
        np.testing.assert_array_equal(h.hybrid(r,reverse,tie),r)
        for b in h.BUDGETS:
            keep=r<b
            keep[-66:]=r[-66:]<66*b//100
            self.assertEqual(int(keep.sum()),n*b//100)

    def test_corrupt_rank(self):
        with self.assertRaises(ValueError): h.validate(np.zeros(100,dtype='uint8'),100)
