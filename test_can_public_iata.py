import json,unittest
from pathlib import Path
from datetime import datetime
import can_public as c
DB={a[0]:a for a in json.loads(Path(__file__).with_name("airports.json").read_text(encoding="utf8"))}
NOW=datetime.fromisoformat("2026-12-29T20:50:00+08:00").timestamp()
def official(place,flight,plan="20:55"):
    return c.normalize({"rows":[{"date":"2026-12-29","cells":[plan,place,flight,"T3","64","","到达",""]}]},"arr",DB,NOW)
def provider(flight,code,plan="20:55",date="2026-12-29"):
    return {"flight":flight,"code":code,"plan":plan,"date":date,"place":"成都"}
class TestCanIata(unittest.TestCase):
    def test_generic_city_not_guess(self):
        r=official("成都","CA4309\nZH4779\nCA4309")[0]
        self.assertEqual(r["codes"],[])
        self.assertEqual(set(r["route_candidates"][0]),{"CTU","TFU"})
        self.assertTrue(r["airport_code_pending"])
    def test_exact_flight_codeshare(self):
        o=official("成都","CA4309\nZH4779\nCA4309")
        result=c.merge([provider("CA4309","TFU"),provider("ZH4779","TFU")],o)
        self.assertEqual(len(result),1); self.assertEqual(result[0]["code"],"TFU")
        self.assertEqual(set(result[0]["aliases"]),{"CA4309","ZH4779"})
    def test_explicit_codes(self):
        self.assertEqual(official("成都双流","CZ3413")[0]["codes"],["CTU"])
        self.assertEqual(official("成都天府","CA4309")[0]["codes"],["TFU"])
    def test_no_cross_day(self):
        o=official("成都","CA4309")
        result=c.merge([provider("CA4309","TFU",date="2026-12-28")],o)
        self.assertEqual(len(result),2);self.assertEqual(result[-1]["codes"],[])
    def test_conflict_pending(self):
        o=official("成都","CA4309")
        r=c.merge([provider("CA4309","TFU"),provider("CA4309","CTU")],o)
        self.assertTrue(r[0]["airport_code_pending"]);self.assertEqual(r[0]["codes"],[])
    def test_through_city_codes(self):
        self.assertEqual(official("哈尔滨 /合肥","MU6552")[0]["codes"],["HRB","HFE"])
        self.assertEqual(official("长春 /扬州","ZH9694")[0]["codes"],["CGQ","YTY"])
    def test_partial_keeps_confirmed(self):
        o=official("成都 /合肥","AB123")
        self.assertEqual(o[0]["route_resolved"],["","HFE"])
        self.assertEqual(c.merge([provider("AB123","TFU")],o)[0]["codes"],["TFU","HFE"])
    def test_source_aliases(self):
        for text,code in [('哥达基纳巴卢','BKI'),('达克茂','KTI'),('安阳','HQQ'),('/哈尔滨','HRB')]:
            self.assertEqual(official(text,'AB123')[0]['codes'],[code])
    def test_dated_evidence_and_conflict(self):
        evidence=c.route_evidence()
        self.assertEqual(c.verified_options('2026-12-30','dep','21:00',['ZH9445'],[['CTU','TFU']],DB,evidence),[['TFU']])
        self.assertEqual(c.verified_options('2026-12-31','dep','21:00',['ZH9445'],[['CTU','TFU']],DB,evidence),[['CTU','TFU']])
        self.assertEqual(c.verified_options('2026-12-30','arr','21:00',['ZH9445'],[['CTU','TFU']],DB,evidence),[['CTU','TFU']])
        self.assertEqual(c.verified_options('2026-12-30','dep','21:00',['ZH9445'],[['CTU']],DB,evidence),[['CTU']])
if __name__=="__main__":unittest.main()
