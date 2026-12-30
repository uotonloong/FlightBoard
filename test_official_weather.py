from datetime import datetime,timezone
import unittest
import hko_weather,gz_weather
class OfficialWeather(unittest.TestCase):
 def test_hko_report(self):
  metar={'metar_decode_eng_json':{'content':{'table':{'content':'<p>METAR VHHH 301130Z 09010KT 9999 FEW015 21/17 Q1013 NOSIG=<p>'}}}}
  taf={'taf_decode_eng_json':{'content1':{'table1':{'content':'<p>TAF VHHH 301100Z 3012/3118 09010KT 9000 FEW020 TEMPO 3014/3019 4000 BR -RA=<p>'}}}}
  now=datetime(2026,12,30,12,0,tzinfo=timezone.utc)
  w=hko_weather.normalize(metar,taf,now)
  self.assertEqual(w['source'],'HKO VHHH METAR/TAF')
  self.assertEqual(w['temperature'],21)
  self.assertEqual(w['wind_speed'],10)
  self.assertTrue(w['precipitation'])
 def test_area_grouping(self):
  raw={'J':{'alramname':'森林火险','areas':['白云','花都','天河'],'areasAName':['森林火险黄色']*3}}
  w=gz_weather.group_warnings(gz_weather.parse_area(raw))
  self.assertEqual(w[0]['districts'],['白云','花都'])
  self.assertTrue(w[0]['airport_related'])
  self.assertEqual(w[0]['color'],'黄色')
  self.assertFalse(w[1]['airport_related'])
 def test_street_dedup(self):
  row={'country':'白云区','signame_cn':'暴雨','signcolor_cn':'红色'}
  w=gz_weather.group_warnings(gz_weather.parse_street({'data':{'A':[row,row]}}))
  self.assertEqual(len(w),1)
  self.assertEqual(w[0]['districts'],['白云'])
  self.assertEqual(w[0]['color'],'红色')
if __name__=='__main__':unittest.main()

