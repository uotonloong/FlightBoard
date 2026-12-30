# FlightBoard HTML 航班大屏

## [✈️ 点击打开网页版航班大屏 / Open live FlightBoard →](https://uotonloong.github.io/FlightBoard/)

[查看网页版 HTML 源文件](./docs/index.html) · 此链接始终指向 GitHub Pages 的最新发布版本。

由用户提供的 FlightBoard-windows.zip 静态解包，提取原版 ui.html 与机场数据库，参考开源 host.py 的飞常准 MCP 请求流程、字段定义。原版 UI 是硬件设置页；原版 host.py 在串口屏连接后才请求航班，所以本版独立提供无需硬件的 HTML 航显。原版未运行或改动。原项目 https://github.com/Hacintosh-Lee/flight-board-display ，许可见 LICENSE-upstream.txt。本版复用 EXE 内的 airports.json（4008 条机场记录），用于航班目的地名称匹配。默认可选 HKG/CAN/ZUH/SZX/MFM 五个机场，均为 UTC+8。

## 启动

1. 解压到固定目录。需要 Python 3.9+，无需 pip 安装依赖。Windows 双击 Start.cmd。
2. 运行 Start.cmd --setup-key 可在本机输入飞常准和 AirLabs 密钥。留空保留原密钥。AirLabs 申请地址为 https://www.airlabs.co/signup 。也可使用同目录的 variflight_key.txt 或 VARIFLIGHT_KEY 环境变量。无需将密钥发送给 ChatGPT。
3. Start.cmd 启动本地后台服务，并将 FlightBoard HTML 壁纸应用到 Wallpaper Engine 的 0 号显示器。当前 Windows 用户的启动文件夹已配置自启，登录后自动执行。无需双击 index.html。
4. 首次启动若没有密钥，会显示本机输入框。密钥使用当前 Windows 用户的 DPAPI 加密保存至 %LOCALAPPDATA%\AirportBoardLocal。可运行 Start.cmd --setup-key 更新密钥。若原版 EXE 正在运行且使用同一密钥，建议先退出，避免重复消耗额度。

## Wallpaper Engine 与后台

launch_board.py 从原始 index.html 生成 Wallpaper Engine 网页项目，连接 127.0.0.1:8380 的本地服务。修改原始 HTML 后再次运行 Start.cmd 即可重新生成项目。服务日志位于 %LOCALAPPDATA%\AirportBoardLocal。启动文件夹中的 FlightBoard HTML 快捷方式可删除以关闭自启。浏览器调试入口为 http://127.0.0.1:8380/ ，可用 ?airport=HKG 等参数选择机场。

## 数据源与额度

HKG 每 30 分钟合并公开快照和已配置数据源，公开快照每 15 分钟更新。CAN 展示期间使用白云机场公开表格每 15 分钟更新；其他机场仅手动取数。页面每 15 秒读取本地快照，翻页、机场自动切换和语言切换不额外调用付费数据商。以计划起降时间筛选未来六小时并排序，实际及预计时间单独显示。

优先使用飞常准 1 号。失败后尝试飞常准 2 号，两者均不可用时才尝试 AirLabs。鉴权、额度等错误暂停该数据源约六小时，其他错误暂停约五分钟。AirLabs 每个方向只取一次，免费版最多返回 50 条。页面仅翻阅已取得的数据，不额外请求。两源密钥通过 Windows DPAPI 保存在当前用户目录。首次配置 AirLabs 后即可参与故障切换。离线或双源失败时保留上次缓存。

Wallpaper Engine 由 Start.cmd 启动并生成项目，服务仅监听 127.0.0.1:8380。

密钥设置使用 Start.cmd --setup-key。飞常准 2 号也使用当前 Windows 用户的 DPAPI 加密保存。


## GitHub Pages 网页版

网页版同一输入框可以识别 **AirLabs API Key** 和 **飞常准 MCP Key（cmcp.variflight.com）**，其它格式可手动选源。AirLabs 可直接在网页查询；飞常准未向浏览器开放读取必需的会话响应头，需由站主部署 `relay/variflight.mjs` 并配置网址后使用。未配置中转时，页面识别但不发送飞常准密钥。本机版不受这个限制。密钥不会提交到 GitHub。香港机场的公开快照优先补充实际状态、登机口和接机大堂；仅有排班、机场未明确播报状态时标为「计划／預定／Scheduled」。跳过密钥仍只显示香港快照。


保留密钥弹窗。点「跳过 · 只看香港快照」后，仅香港机场（HKG）可用，不请求 AirLabs、飞常准或本机服务，也不需要密钥。数据来自机场管理局经 [DATA.GOV.HK](https://data.gov.hk/en-data/dataset/aahk-team1-flight-info) 公布的资料，网页读取 [Milleleaf 的公开快照](https://huggingface.co/datasets/milleleaf/hk-airport-flights)，遵循 [DATA.GOV.HK 使用条款](https://data.gov.hk/en/terms-and-conditions)。前端每 5 分钟最多检查一次新快照，保留源数据时间；上游异常时回退到最近一次缓存，过旧标为历史快照，可用缓存超过 72 小时则提示不可用。它不保证实时，出行请核对航空公司或机场。



网页入口位于 `docs/index.html`。GitHub Pages 使用 `main` 分支的 `docs` 目录。开屏弹窗可输入自己的密钥，也可跳过。已填写的密钥仅保存在当前页面内存，关闭或锁定页面后需重新输入。

网页版使用 AirLabs 航班计划接口，数据字段和额度取决于账户权限。香港航班在页面打开期间按半小时检查，其他机场在选择时查询。手动刷新有五分钟冷却。香港时间 00:00 至 07:00 暂停自动查询。网页版不运行 Python。香港快照只在足够新时与密钥来源数据合并，不会把过旧快照当作当前机场状态。

字体和航司 SVG 随 `docs` 自托管。IBM Plex 使用 SIL Open Font License，授权文件位于 `docs/fonts`。航司标识来源见 `docs/airline-logos/SOURCES.md`，商标归各权利人所有。Frutiger、Myriad 等商业字体不会随项目分发，网页使用 IBM Plex 替代。

网页输入框用于提供访问者自己的数据服务密钥。静态页面无法隐藏公开源码或充当服务端身份认证。请勿把密钥提交到仓库。


## 香港机场共享航班与行李带（2026-12-29）
- 本机使用香港机场官网公开航班快照 https://www.hongkongairport.com/flightinfo-rest/rest/flights ，开机登录后读取近期缓存或立即获取公开快照，之后沿用15分钟采集；不增加付费数据源请求。
- 按官方同一组航班号、日期及途经机场唯一匹配后合并，一架航班只占一行，航司图标与航班号同步渐隐渐显，整个中英繁页面周期根据共享航班数量分配显示时长。未确认关联的航班不凭同一时间猜测合并。
- 香港到达屏增加行李带，来自官方 baggage 字段，位于接机大堂右侧，与出发登机口列宽和位置一致；未知显示 —。
- GitHub Pages 继续使用既有 HKIA 公共镜像数据；官网直连缺少跨域授权，不通过浏览器绕过。


## 香港／广州轮播及机场名称（2026-12-29）
- 本机 HKG 和 CAN 自动交替：等当前机场全部可见页完成简中、繁中、英文及共享航班号轮播，再切换另一机场。竖屏两侧页数不同，较短一侧保留末页；手选其他机场继续独立显示。
- 单机场名称以城市粗体、机场专名常规字重显示；联程仅显示各城市并在下行保留对应 IATA 代码。白云官网城市名存在多机场歧义时按同日、计划时间、共享航班号及兼容路线匹配既有本地快照；未确认的机场代码不猜测。
- 本机 CAN 展示时使用官方公开可见表格，15 分钟间隔、每方向最多五批、六小时窗口、部分覆盖明确标识；失败暂停，保留缓存。自动切换不调用额外付费接口。仅用户明确手动刷新、官网失败且无可用缓存时尝试既有后备源。可选本地浏览器读取器需 Chrome、Node 和 Playwright（可用 FLIGHTBOARD_NODE 与 FLIGHTBOARD_PLAYWRIGHT 指定已安装路径）；打包不包含任何个性化缓存或密钥。不会绕过访问限制、验证码或重放私有 API。
- GitHub Pages 不能直接运行本机浏览器读取器。跳过密钥仍只显示香港公开快照；使用自己的已授权数据密钥、手动选择 CAN 取得广州快照后，网页版支持 HKG/CAN 自动交替，不因切换额外调用广州付费接口。未取得广州数据时继续展示香港，不假造广州航班。

## 2026-12-30：机场名称与联网恢复
- CAN 官网城市别名补充：哥达基纳巴卢对应 BKI 亚庇，达克茂对应 KTI 金边德崇，安阳对应 HQQ 红旗渠。对多机场城市仍以日期、方向、计划分钟、航班编号及可核对来源确定三字码。can_route_evidence.json 仅为2026-12-30逐航班的公开时刻表核验，不跨日强行复用。
- Windows Network List Manager 检测断网后的联网边沿，每次恢复只触发一轮 HKIA 官方快照和 CAN 官网可见表；与定期采集合并、保留网站访问失败冷却，离线失败无需等待整个冷却。不会自动调用飞常准或 AirLabs。HKG 正常更新也使用官方快照，只有用户手动刷新且官方不可用时才进入原后备逻辑。
- 本机服务启动时如有网络，启动一次公开获取（最近60秒内数据复用），保持后台无窗口。其他显示器不变。

HKG 天气使用天文台航空气象公开 METAR/SPECI 与 TAF（VHHH），随机场快照及网络恢复更新，且保留气象报告真实观测时刻。超过2小时标为数据过期；不将其显示为气象预警。失败时保留上次有效观测，不调用付费天气接口。

CAN 天气：广州天气官网公开花都59284站逐小时实况（明确表示附近地面气象站，不是机场跑道观测）和区级预警；区级源失败才尝试街镇。白云、花都优先，其余广州市预警按类型、等级合并轮播；更新时间独立，过期明确提示。活动中预警60秒、实况5分钟，网络恢复/航班刷新协调请求。公开 HTTPS GitHub Pages 无法跨域读取 HTTP 官方广州站点或 HKO 航空气象 JSON；完整官方源由本地服务提供，代码保留在仓库，公开网页不冒充或伪造数据。
