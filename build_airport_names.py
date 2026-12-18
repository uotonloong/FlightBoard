"""Embed reviewed airport names in the wallpaper. Run on Windows after editing the TSV."""
import ctypes
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def traditional(text):
    buf = ctypes.create_unicode_buffer(len(text) * 3 + 10)
    n = ctypes.windll.kernel32.LCMapStringEx(
        "zh-HK", 0x04000000, text, len(text), buf, len(buf), None, None, 0)
    if not n:
        raise ctypes.WinError()
    return buf.value.replace("白云", "白雲").replace("希思羅", "希斯路")


ENGLISH = {
    "TPE": "Taipei Taoyuan", "TSA": "Taipei Songshan",
    "BKK": "Bangkok Suvarnabhumi", "DMK": "Bangkok Don Mueang",
    "PVG": "Shanghai Pudong", "SHA": "Shanghai Hongqiao",
    "NRT": "Tokyo Narita", "HND": "Tokyo Haneda",
    "KIX": "Osaka Kansai", "ITM": "Osaka Itami",
    "PEK": "Beijing Capital", "PKX": "Beijing Daxing",
    "CTU": "Chengdu Shuangliu", "TFU": "Chengdu Tianfu",
    "LHR": "London Heathrow", "LGW": "London Gatwick",
    "JFK": "New York JFK", "LGA": "New York LaGuardia", "EWR": "Newark Liberty",
    "KUL": "Kuala Lumpur KLIA", "SZB": "Kuala Lumpur Subang",
    "DXB": "Dubai", "DWC": "Dubai Al Maktoum",
    "CDG": "Paris Charles de Gaulle", "ORY": "Paris Orly",
    "MXP": "Milan Malpensa", "LIN": "Milan Linate", "BGY": "Bergamo",
    "SGN": "Ho Chi Minh City", "LTH": "Long Thanh",
    "HET": "Hohhot", "XMN": "Xiamen", "NGO": "Nagoya",
    "KTI": "Phnom Penh", "TCZ": "Tengchong",
}
HK = {
    "LHR": "倫敦希斯路", "LGW": "倫敦格域", "BKK": "曼谷素萬那普",
    "DMK": "曼谷廊曼", "DXB": "迪拜", "DWC": "迪拜阿勒馬克圖姆",
    "SFO": "三藩市", "PEN": "檳城", "MNL": "馬尼拉尼諾阿基諾",
    "CEB": "宿霧麥克坦", "HKT": "布吉", "CMB": "科倫坡班達拉奈克",
    "JFK": "紐約甘迺迪", "LGA": "紐約拉瓜地亞", "EWR": "紐華克自由",
    "CDG": "巴黎戴高樂", "AMS": "阿姆斯特丹史基浦", "KUL": "吉隆坡",
    "PUS": "釜山金海", "ICN": "首爾仁川", "XMN": "廈門高崎",
}

CITY_PREFIXES = """
台北 曼谷 上海 东京 大阪 马尼拉 首尔 新加坡 福冈 吉隆坡 高雄 杭州 札幌 悉尼
洛杉矶 北京 伦敦 胡志明市 名古屋 成都 河内 墨尔本 釜山 德里 雅加达 南京 台中
冲绳 槟城 济州 温哥华 纽约 广州 海口 昆明 重庆 青岛 登巴萨 宿务 多伦多 巴黎
伊斯坦布尔 宁波 无锡 福州 温州 厦门 多哈 三亚 泗水 波士顿 加德满都
约翰内斯堡 米兰 马德里 阿姆斯特丹 阿布扎比 科伦坡 班加罗尔 海得拉巴 孟买
乌兰巴托 太原 天津 济南 哈尔滨 武汉 亚的斯亚贝巴 长沙 合肥 运城 西雅图
郑州 西安 芝加哥 呼和浩特 布鲁塞尔 慕尼黑 达卡 石家庄 长春 芽庄 揭阳 泸州
沈阳 烟台 台州 南昌 万象 盐城 西双版纳 连云港 达州 安康 大连 德宏 扬州
银川 十堰 南阳 莫尔兹比港 潍坊 东营 三明 泉州 贵阳 济宁 菏泽 临汾 长治
南通 遵义 上饶 兰州 淮安 宜昌 徐州 铜仁 常州 万州 荆州 迪拜 米兰 贝加莫
深圳 珠海 金边 乌鲁木齐
""".split()


def spaced(name, prefixes):
    for city in sorted(prefixes, key=len, reverse=True):
        if name.startswith(city) and len(name) > len(city):
            return city + " " + name[len(city):].lstrip()
    return name


def main():
    cities = json.loads((ROOT / "airports.json").read_text(encoding="utf-8"))
    cities = {r[0]: r for r in cities}
    names = {}
    hk_prefixes = [traditional(c) for c in CITY_PREFIXES] + [
        "三藩市", "紐約", "紐華克", "布吉", "亞庇", "格域", "曼徹斯特"]
    for line in (ROOT / "airport_names_reviewed.tsv").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        code, hans = line.split(maxsplit=1)
        row = cities.get(code, [])
        en = ENGLISH.get(code) or (re.sub(r"\s+[A-Z]{3}$", "", row[7]) if len(row) > 7 else code)
        en = re.sub(r"\b(?:international|intl)\b\.?", "", en, flags=re.I)
        en = re.sub(r"\s+airport\s*$", "", en, flags=re.I)
        en = " ".join(en.split())
        hant = HK.get(code) or traditional(hans)
        names[code] = [spaced(hans, CITY_PREFIXES), spaced(hant, hk_prefixes), en]
    p = ROOT / "index.html"
    html = p.read_bytes().decode("utf-8")
    marker = "/* AIRPORT_NAMES_START */"
    if marker in html:
        start = html.index(marker)
        end = html.index("/* AIRPORT_NAMES_END */", start) + len("/* AIRPORT_NAMES_END */")
        if html[end:end+2] == "\r\n":
            end += 2
        elif html[end:end+1] == "\n":
            end += 1
    else:
        start = html.index("// Hong Kong Traditional Chinese place names used on the board.")
        end = html.index("function joinPlaces(", start)
    block = "/* AIRPORT_NAMES_START */\nconst airportDisplayNames=" + json.dumps(
        names, ensure_ascii=False, separators=(",", ":")) + ";\n/* AIRPORT_NAMES_END */\n"
    html = html[:start] + block + html[end:]
    p.write_bytes(html.encode("utf-8"))
    print("Embedded", len(names), "airport names")


if __name__ == "__main__":
    main()
