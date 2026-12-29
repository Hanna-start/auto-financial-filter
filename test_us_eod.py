"""The open session's incomplete volume must not change the EOD liquidity screen."""
import unittest
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import run_us_quarterly as us

class EODTests(unittest.TestCase):
 def data(self):
  index=pd.bdate_range(end='2026-09-30',periods=21)
  columns=pd.MultiIndex.from_product([['ONE','TWO'],['Close','Volume']])
  frame=pd.DataFrame(100.0,index=index,columns=columns)
  frame[('ONE','Close')]=10.0;frame[('TWO','Close')]=10.0
  frame.loc[index[-1],('ONE','Close')]=20.0
  frame.loc[index[-1],('ONE','Volume')]=10000.0
  return frame
 def run_at(self,hour):
  with patch.object(us,'_download_chunk',return_value=self.data()),patch.object(us,'datetime',wraps=datetime) as clock,patch('time.sleep'):
   clock.now.return_value=datetime(2026,9,30,hour,30,tzinfo=ZoneInfo('America/New_York'))
   return us.fetch_market(['ONE','TWO'])
 def test_open_session_volume_and_close_are_excluded(self):
  data,day=self.run_at(12)
  self.assertEqual(day,'2026-09-29')
  self.assertEqual(data['ONE']['close'],10.0)
  self.assertEqual(data['ONE']['amount'],1000.0)
 def test_closed_session_is_eligible(self):
  data,day=self.run_at(16)
  self.assertEqual(day,'2026-09-30')
  self.assertEqual(data['ONE']['close'],20.0)
  self.assertEqual(data['ONE']['amount'],10950.0)

if __name__=='__main__': unittest.main()
