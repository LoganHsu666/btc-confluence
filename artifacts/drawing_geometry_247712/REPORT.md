# 247712 趋势线与水平位隔离几何对照

## 结论

这是一次离线几何对照，只使用已审阅的 247712 BTCUSDT 永续 1 小时开发样本。截止停在最后一根已完成 K 线：开盘 2024-01-23 03:00:00 UTC，收盘 2024-01-23 03:59:59.999 UTC。开盘不早于 2024-01-23 04:00:00 UTC 的柱没有进入选点、确认、拟合或排序。

图头四价 40059.0 / 40121.2 / 39972.5 / 40000.1 在两月官方 UM 1h 里只命中这一根。工作帧 1276 根，其中可见窗口从 2024-01-11 16:00 UTC（2024-01-12 00:00 UTC+8）起有 276 根。12 月 K 线只留在 ATR 预热里，默认不作为画面上的锚点。

labels v1 把轴上高亮「2024-01-24 10:00 UTC+8」写成当时 t。data_alignment.md 覆盖这条截止：该高亮在最后一根可见 K 线右侧的空白轴上，实验没有把它当作 t，也没有把 L1 的右端当作历史锚点。

L1-A 没有解析到唯一的历史 K 线。对齐文件给出的点估计约 2024-01-16 18:20 UTC+8，不确定度 ±4 小时；在这个窗口里，高点落在映射价 43451.0 的标注地板内的 K 线有 0 根。可见窗口里离该映射价最近的高点在 2024-01-16T16:00:00+00:00，高点 43450.0，距点估计 5.6 小时，落在窗口外。实验没有把这根窗外高点改写成左锚。当前无法唯一定位左锚。

仓库 `TrendlineTracker` 在本帧发布 1 条下降线和 0 条上升线。下降方向进入保留池的线有 2 条，构造时被间距、斜率或收盘穿越丢掉的尝试有 47 次。`min_anchors` 不是 2 时构造函数拒绝初始化：True。这是把现有代码跑在截止帧上的观察。它不证明两锚点或每周期一条就是本帧画法和参考线有偏差的唯一原因。

下降池里，入选线的第二锚在 2024-01-22T13:00:00+00:00，额外触点 0。有 1 条额外触点更多、但第二锚更旧的线没有被 `keep_per_tf=1` 发布。排序键先看第二锚新旧，触点只在第二锚相同时才比较。本帧能看到这个取舍；不能把同一句话外推到其他视频。

事先指定的斜线展示组合（zigzag×3ATR、影线锚、容差 0.25 ATR、失效假设 close_cross）在参考笔画截止前区间上的最大绝对偏差是 299.6 USD。基线入选线在同一区间上是 484.0 USD。两者之差 184.4 USD，斜线误差地板 150.1 USD。两条的最大偏差都高于这块地板，所以候选和基线都不算复现。

把日期刻度平移 ±4 小时后，展示组合最大偏差为 -4小时 351.6 / +0小时 299.6 / +4小时 241.5；基线为 -4小时 530.4 / +0小时 484.0 / +4小时 437.6。主结论仍用未平移的刻度，不取平移后更小的数。
同一容差下，分形左右 3 的当前更采用线有 9 个摆动触点，最大偏差 837.4 USD；zigzag 的当前更采用线有 3 个摆动触点，最大偏差 299.6 USD。触点个数只在同一套摆动定义里排序，不能拿来跨定义宣称更接近参考线。
候选与基线都不算复现。上数只说明两条程序线相对同一条像素参考曲线的最大绝对差，以及这个差和误差地板的关系。

水平位和斜线分开生成。水平带按摆动价聚合，斜线候选允许多个触点，两点种子可以留在池里，但触点更少时排在后面。图上的线是展示组合，不是按本帧偏差挑出来的赢家。

本报告不给出复现准确率，也不给出交易盈亏。冻结验证编号 346692、887678、307859 没有获取，也没有用来调参。

## 原话证据与工程假设

候选规格 `machine_spec_candidate_v1` 把来源支持的要求留在定性层：水平位是多次停下或上不去的位置，可以是一条带；斜线按接触点连接，接触点多则更有参考价值；可以先有多条再标当前更采用的一条；起点过远时看当前这一段；跌破后还看回抽。

下面这些数字都是假设，状态为 hypothesis，不称作颜驰规则：水平带宽 0.25 / 0.5 / 1.0 ATR，停滞次数 2 和 3，影线进入或收盘进入，斜线触点是否并入水平带；斜线锚用影线或实体，摆动用分形左右 3 或 ZigZag 3 ATR，容差 0.15 / 0.25 / 0.50 ATR，每方向先留 3 条，失效用收盘穿越或穿越后再回抽。排序主关键字是摆动触点个数，其次是左锚是否落在「当前段」假设里。当前段起点用可见窗口内倒数第三个已确认摆动，这也是假设。近水平的种子交给水平聚合，斜率绝对值超过 1 ATR/根的种子被排除，避免把单根插针当成趋势线。

仓库 `config.yaml` 里的 `trendline` 与 `indicators.swing_pivot` 是本仓库的工程配置。实验只读取它们来跑基线，没有改配置，也没有把它们写成颜驰规则。

## 数据与来源

- 品种与场所：BTCUSDT UM futures，1h。文件名不含 SPOT。CSV 没有品种列，身份由文件名、官方月度路径和校验和确定。
- 官方 zip SHA256 与 data_alignment.md 一致：2023-12 `5377bec9e6dc04027717836cc1c2a3789da4e4122d57e8395265a0414b766b7c`，2024-01 `bf673f3d10804a951e8bac56dd2473486f113025971d43ebe5258ec40f9bfeb3`。
- 上传 CSV 与 zip 内成员字节一致：2023-12 `d0ae55800192da8aee28b0001da12386d9797b0c42d23817cb0fd375af0eb863`，2024-01 `ac2f326bd322c623e6060233597646ba40ce609d86dc4faeabe2196dc36f20c0`。
- 两月各 744 根，间隔 1 小时，12 月最后一根与 1 月第一根连续。
- 校验时间记在 `/workspace/experiments/drawing_geometry/fixtures/SOURCE.json`：2026-11-20T08:10:00Z。

## 截止毫秒勘误

原始对齐笔记没有改。完整说明在 `/workspace/experiments/drawing_geometry/fixtures/ERRATUM_cutoff_ms.md`。

data_alignment.md 第 3.1 节把开盘毫秒写成 1705986000000、收盘毫秒写成 1705989599999。这两个整数是 2024-01-23 05:00:00 UTC 和 05:59:59.999 UTC，比同一张表里的 03:00:00 / 03:59:59.999 UTC 晚 2 小时。官方 CSV 里与钟点和图头四价一致的整数是开盘 1705978800000、收盘 1705982399999。实验每次加载都会检查：钟点 `2024-01-23 03:00:00 UTC` 与 `1705978800000` 是同一个 Timestamp，收盘钟点与 `1705982399999` 也是同一个 Timestamp。对齐笔记里的两个整数不会被拿来当作 t。

## 基线在本帧的行为

基线用仓库默认 zigzag（3 ATR）已确认摆动，调用未修改的 `TrendlineTracker`。镜像函数把发布前的池子记下来，并在测试里核对入选价与 `bands()` 一致。

- 发布 `1h:TL:down`，t 上的价格 41091.3，权重 2.00。

下降池：

- 入选 2024-01-22T06:00:00+00:00 → 2024-01-22T13:00:00+00:00，价格 41334.9 → 41253.7，额外触点 0，t 上价格 41091.3。keep_per_tf 按最新第二锚排序后入选
- 未入选 2024-01-19T20:00:00+00:00 → 2024-01-22T06:00:00+00:00，价格 42197.0 → 41334.9，额外触点 1，t 上价格 41022.8。未入选：keep_per_tf 只保留更新的第二锚（触点只在第二锚相同时比较）

仓库摆动聚类（分形 n=3、最近 10 个、0.3% 间距）是另一套水平输出，图上用紫色点线。它不是水平聚合假设。

## 候选斜线与水平带

摆动触点 3 个；左锚早于当前段假设，次关键字降权后仍可能入选；拟合 two_point；按触点个数优先，两点线若触点更少则排在后面；失效假设 close_cross，不是颜驰规则

被标成当前更采用的下降线从 2024-01-19T20:00:00+00:00 的 42197.0 起，拟合 two_point，摆动触点 3，t 上价格 41050.5。收盘相对阻力方向穿越：False；收到线的另一侧超过缓冲：True。失效标记来自假设 H-T8，线本身仍留在图上。

画面外的已确认摆动没有当作锚点：zigzag 展示组合排除 43 个，分形展示组合排除 200 个。

只在可见窗口上重新检测摆动时，下降方向当前更采用的左端是 2024-01-19T20:00:00+00:00。用全截止帧检测、再丢掉画面外锚点时，左端是 2024-01-19T20:00:00+00:00。两套检测都写在结果里。实验没有挑选更接近参考线的那一套当作方法。

水平展示组合是带宽 0.5 ATR、影线停滞、最少 2 次、不并入斜线触点。分形和 zigzag 两种种子并列。

- fractal_3_wick 相对 H1：区间距离 0.0 USD，到中心 86.8 USD，落在水平地板内：True。 最近带 43200.0–43397.1，停滞 7，角色 resistance。
- fractal_3_wick 相对 H2：区间距离 0.0 USD，到中心 71.3 USD，落在水平地板内：True。 最近带 40604.2–40801.4，停滞 6，角色 support。
- zigzag_3atr_wick 相对 H1：区间距离 105.0 USD，到中心 203.6 USD，落在水平地板内：False。 最近带 43490.4–43687.6，停滞 2，角色 undecided。
- zigzag_3atr_wick 相对 H2：区间距离 9.5 USD，到中心 108.1 USD，落在水平地板内：True。 最近带 40567.4–40764.6，停滞 6，角色 support。

其余带宽、停滞定义、最少次数和是否并入斜线触点都在 `deviation.json` 的 `horizontal_grid` 里，按假设编号排列，不按距离排序。

## 484 与 299.6 的比较区间、误差地板和敏感性

比较区间是参考斜线 L1 的像素笔画在截止之前的那一段：从左端像素 x=293 起到截止柱开盘时刻对应的像素 x，含这两端。用的是已完成 K 线的开盘时刻，经日期刻度换成 x，再经像素方程 y=0.2537313432835821x+130.1044776119403 和价格拟合 p=a+by 得到参考价。L1 右端 x=826 在截止之后，不进入这个区间，也不当作锚点。

未平移时，这个区间有 161 根柱，第一根开盘 2024-01-16T11:00:00+00:00，最后一根开盘 2024-01-23T03:00:00+00:00。偏差是每一根上 |程序线价格 − 参考价| 的最大值。基线入选线的这个最大值是 484.0 USD（中位 371.4 USD）。展示组合的最大值是 299.6 USD（中位 179.2 USD）。484 与 299.6 就是这两个最大值，单位是美元，不是像素，也不是准确率。

基线的两个锚都在 2024-01-22，早于左锚的参考区间是把该直线向外延长。若只在它自己的左锚之后计算，有 22 根，最大绝对偏差降到 288.4 USD，仍然高于误差地板。对外报告的 484 保持全区间，不用这段更短的数替换。展示组合自己的左锚之后有 80 根，最大绝对偏差仍是 299.6 USD，最大值落在它自己的锚点之后，不是左端外推造成的。

斜线误差地板是三部分相加，不是在这帧上调出来的容差：

1. 价格轴拟合最大残差 31.3527 USD（labels v1 的 price_fit.resid_max）。
2. L1 左端笔画不确定度 3 px × |b|。b = -24.872985 USD/px，|b| = 24.872985，3 px 合 74.6190 USD。
3. 日期轴相对 OHLC 截止约 7 px 的系统差。像素斜率 m = 0.253731，|b×m| = 6.311056 USD/px，7 px 合 44.1774 USD。

合计 31.3527 + 74.6190 + 44.1774 = 150.1490 USD，报告里约作 150.1 USD。水平标签用的是另一块地板：残差加 2 px 标注误差，等于 81.1 USD。484 和 299.6 对的是斜线地板，不对水平地板。

低于地板的价格差不能解释成画法改进或锚点命中。484 和 299.6 都高于 150.1，所以两条线都不算复现参考斜线。它们彼此相差 184.4 USD，也高于地板，只说明在这帧的这个区间上两条程序线不是同一条几何线。

把日期刻度平移 ±4 小时后，展示组合最大偏差为 -4小时 351.6 / +0小时 299.6 / +4小时 241.5；基线为 -4小时 530.4 / +0小时 484.0 / +4小时 437.6。主结论仍用未平移的刻度，不取平移后更小的数。
平移 −4 小时会少掉几根最左侧的柱，+4 小时的根数与未平移相同。四个平移结果都仍高于 150.1 USD。主数继续用 0 小时平移的 484 和 299.6，不改用平移后更小的那个。

## 失败点与不确定度

- L1-A 的时间窗和映射价不能同时落到唯一一根已完成 K 线。实验停止在这个不确定度上，没有改锚。
- L1 右端映射到 2024-01-27T04:57:22.391406271+00:00，晚于截止。它只画成射线延长，不进入候选锚点。
- 轴上高亮 2024-01-24 10:00 UTC+8 位于未来空白，实验使用的 t 是 2024-01-23 03:00 UTC 开盘的已完成柱。
- 展示组合和基线相对参考曲线的最大偏差之差大于映射地板。这只记录本帧几何差，没有据此改参数，也不能写成画法已改进。
- fractal_3_wick 对 H1 的区间距离落在水平标注地板内。地板内的重合不能写成已经复现该水平线。
- fractal_3_wick 对 H2 的区间距离落在水平标注地板内。地板内的重合不能写成已经复现该水平线。
- zigzag_3atr_wick 在事先指定的 0.5 ATR 影线假设下，H1 轴标签距最近带 105.0 USD，超出水平地板。实验没有为了盖住这个标签去改带宽。
- zigzag_3atr_wick 对 H2 的区间距离落在水平标注地板内。地板内的重合不能写成已经复现该水平线。
- data_alignment.md 第 3 节把开盘毫秒写成 1705986000000、收盘毫秒写成 1705989599999，比同一格里的 03:00 / 03:59:59.999 UTC 以及官方 K 线各晚 2 小时。实验采用钟点和官方 OHLC 命中的那根，没有改用那两个整数。
- 冻结验证编号 346692、887678、307859 未获取、未打开、未调参。
- 当前无法唯一定位左锚。候选与基线在参考笔画截止前的比较区间上，最大绝对偏差都高于斜线误差地板，两者都不算复现。
- 本实验不报告复现准确率，也不报告交易是否有效。pytest 的通过数只表示列出的测试函数没有抛错。

## 重复运行

```bash
cd /workspace
PYTHONPATH=/workspace python3 -m experiments.drawing_geometry.run --out artifacts/drawing_geometry_247712
PYTHONPATH=/workspace python3 -m pytest tests/experiments/test_drawing_geometry_247712.py -q
```

两次运行应得到相同的线段 JSON。命令不连接交易所下单接口，不跑盈亏回测，不改 `TrendlineTracker`。

## 测试

日志里的 15 passed 不表示画法成功，也不表示 484 或 299.6 落在误差地板内。它只表示当时收集到的 15 个测试项没有抛错。

其中 9 项在 `tests/experiments/test_drawing_geometry_247712.py`：

1. `test_frozen_and_other_cases_are_refused`：冻结编号 346692 / 887678 / 307859 以及其他案例被拒绝。
2. `test_source_name_and_hash_and_cutoff`：文件名必须是 BTCUSDT 1h，现货名被拒绝，截止后的柱被丢掉。
3. `test_alignment_milliseconds_disagree_with_the_clock_by_two_hours`：钟点与官方毫秒 1705978800000 / 1705982399999 构成同一个 UTC 截止；对齐笔记里的 1705986000000 / 1705989599999 晚 2 小时，对不上图头四价，不能用作 t。原始 data_alignment.md 仍保留这两个整数。
4. `test_reference_overrides_labels_playhead_and_ray`：轴上高亮不是 t，L1 右端晚于截止且不是锚点。
5. `test_baseline_matches_tracker_and_keep_rule`：镜像出来的入选价与未修改的 TrendlineTracker.bands 一致，并看到 keep_per_tf 留下较新的第二锚。
6. `test_future_perturbation_does_not_change_geometry`：改写截止后的行情不改变 t 及之前的线段和水平带；改写截止前的一根高点则会改变。
7. `test_fractal_and_zigzag_confirmation_delay`：分形和 zigzag 的确认柱晚于枢轴柱，确认前不可用。
8. `test_more_touches_rank_ahead_of_two_point_seed`：同一假设池里，触点更多的线排在两点种子前面。
9. `test_payload_scope_and_report_language`：输出范围、勘误措辞，以及「都不算复现」这句话还在。

另外 6 项是仓库原有 `tests/levels/test_trendline.py`，检查的是 TrendlineTracker 的既有行为，不是这帧画法：

1. `test_confirmation_projection_prefix_and_selection`
2. `test_permanent_close_invalidation_and_confirmation_delay`
3. `test_slope_bounds`：两组参数，pytest 计为 2 项
4. `test_downtrend_mirror_gap_and_atr_anchor`
5. `test_touches_and_current_atr_band_width`

9 + 6 = 15。这 15 项通过，只说明上述函数没有抛错。

最近一次把这两份测试一起跑的输出如下。其中的 passed 行和上面的 15 项是同一件事。

```
============================= test session starts ==============================
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0 -- /usr/bin/python3
cachedir: .pytest_cache
rootdir: /workspace
configfile: pytest.ini
collecting ... collected 15 items

tests/experiments/test_drawing_geometry_247712.py::test_frozen_and_other_cases_are_refused PASSED [  6%]
tests/experiments/test_drawing_geometry_247712.py::test_source_name_and_hash_and_cutoff PASSED [ 13%]
tests/experiments/test_drawing_geometry_247712.py::test_alignment_milliseconds_disagree_with_the_clock_by_two_hours PASSED [ 20%]
tests/experiments/test_drawing_geometry_247712.py::test_reference_overrides_labels_playhead_and_ray PASSED [ 26%]
tests/experiments/test_drawing_geometry_247712.py::test_baseline_matches_tracker_and_keep_rule PASSED [ 33%]
tests/experiments/test_drawing_geometry_247712.py::test_future_perturbation_does_not_change_geometry PASSED [ 40%]
tests/experiments/test_drawing_geometry_247712.py::test_fractal_and_zigzag_confirmation_delay PASSED [ 46%]
tests/experiments/test_drawing_geometry_247712.py::test_more_touches_rank_ahead_of_two_point_seed PASSED [ 53%]
tests/experiments/test_drawing_geometry_247712.py::test_payload_scope_and_report_language PASSED [ 60%]
tests/levels/test_trendline.py::test_confirmation_projection_prefix_and_selection PASSED [ 66%]
tests/levels/test_trendline.py::test_permanent_close_invalidation_and_confirmation_delay PASSED [ 73%]
tests/levels/test_trendline.py::test_slope_bounds[0.0-0.49] PASSED       [ 80%]
tests/levels/test_trendline.py::test_slope_bounds[0.51-1.0] PASSED       [ 86%]
tests/levels/test_trendline.py::test_downtrend_mirror_gap_and_atr_anchor PASSED [ 93%]
tests/levels/test_trendline.py::test_touches_and_current_atr_band_width PASSED [100%]

============================= 15 passed in 17.53s ==============================
```

## 产物

- report: `/workspace/artifacts/drawing_geometry_247712/REPORT.md`
- segments: `/workspace/artifacts/drawing_geometry_247712/segments.json`
- deviation: `/workspace/artifacts/drawing_geometry_247712/deviation.json`
- baseline: `/workspace/artifacts/drawing_geometry_247712/baseline.json`
- candidates: `/workspace/artifacts/drawing_geometry_247712/candidates.json`
- slope_plot: `/workspace/artifacts/drawing_geometry_247712/slope_compare.png`
- horizontal_plot: `/workspace/artifacts/drawing_geometry_247712/horizontal_compare.png`
- deviation_plot: `/workspace/artifacts/drawing_geometry_247712/deviation_grid.png`

## 未做

- 未改策略、风控、调度和 `TrendlineTracker`。
- 未接实盘，未跑盈亏回测，未合并主分支。
- 未打开或下载冻结清单 346692 / 887678 / 307859。
- 未用本帧挑选假设，未把开发样本的几何差写成可外推的准确率。
