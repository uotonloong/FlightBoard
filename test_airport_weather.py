import unittest
from datetime import datetime, timezone
from airport_weather import normalize_weather, precipitation_periods

class WeatherTests(unittest.TestCase):
    def test_metar_and_taf(self):
        now=datetime(2026,12,19,9,30,tzinfo=timezone.utc)
        item={'latestWeather':{'rows':[{'wob':'METAR VHHH 190900Z 35017KT 9999 -RA FEW020 14/12 Q1020 NOSIG'}]},
              'airportReports':{'reports':[{'type':'taf','origin':'TAF VHHH 190800Z 1909/2015 34015KT 9999 SCT020 TEMPO 1909/1915 4000 RA PROB30 TEMPO 1916/1920 3000 TSRA'}]}}
        w=normalize_weather(item,now)
        self.assertEqual((w['wind_direction'],w['wind_speed'],w['temperature']),('350',17,14))
        self.assertEqual(len(w['precipitation']),1)
        self.assertTrue(w['precipitation'][0]['temporary'])
        p=precipitation_periods(item['airportReports']['reports'][0]['origin'],datetime(2026,12,19,15,30,tzinfo=timezone.utc))
        self.assertEqual(p[-1]['probability'],30)

    def test_year_rollover_and_missing(self):
        now=datetime(2026,12,31,23,30,tzinfo=timezone.utc)
        w=normalize_weather({'latestWeather':{'rows':[{'wob':'METAR ZBAA 312300Z VRB03KT 9999 M02/M05 Q1020'}]}},now)
        self.assertEqual(w['temperature'],-2)
        p=precipitation_periods('TAF ZBAA 312300Z 0100/0206 02005KT 9999 TEMPO 0101/0104 -SN',now)
        self.assertEqual(datetime.fromtimestamp(p[0]['start'],timezone.utc).year,2027)
        self.assertIsNone(normalize_weather({}))

if __name__=='__main__': unittest.main()
