import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ml'))
import external_step27 as e
import numpy as np
import pandas as pd

class External(unittest.TestCase):
    def test_gap_reset_and_missing(self):
        d=pd.DataFrame({'Date':['01/04/2004']*6,'Time':[f'0{i}.00.00' for i in range(6)],
             'T':[1,2,-200,4,5,6],'RH':[86,85,75,60,-200,50]})
        x,first=e.clean(d)
        self.assertEqual(x['T'].tolist(),[1,2,4,6])
        self.assertEqual(first.tolist(),[True,False,True,True])
    def test_partial_and_full_batches(self):
        for n in [100,199,8991]:
            r=np.arange(n)%100
            for b in [1,2,5,10,20]:
                self.assertEqual(int(e.quota(r,b).sum()),n*b//100)
    def test_reference(self):
        d=pd.read_csv(e.ROOT/'external/reference/per_seed.csv')
        self.assertEqual(len(d),600)
        self.assertFalse(d.duplicated(['profile','seed','budget','method']).any())
        self.assertTrue((d.caught<=d.errors).all())
        self.assertTrue((d.caught<=d.checks).all())
        self.assertTrue((d.checks==8991*d.budget//100).all())
        self.assertTrue((d.groupby(['profile','seed']).errors.nunique()==1).all())
        self.assertEqual(d.loc[(d.budget==1)&(d.profile=='brief')&(d.method=='threshold'),'caught'].sum(),211)
