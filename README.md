# 授权续配供应

项目资料模拟联盟内供给。物品是无具体药物含义的合成代码，覆盖日数由发放人填写。

项目使用 Python 3.11.2 标准库。资料按来源表以 UTF-8 JSON Lines 保存，每行是一条记录。缺失值写作 `null`，其业务含义见资料约定。列名见 `data/manifest.json`，编号由各资料表原样保留。

[资料约定](docs/materials.md)说明各表的来源、时间及关联语义。从项目根目录可检查资料能否读取  

```sh
python3 inspect_inputs.py
python3 -m unittest discover -s tests -v
```

## 供应工具

[规则约定](docs/rules.md)登记工具执行的业务口径。从项目根目录：

```sh
python3 -m supply run                            # 执行本周运行并留存报告（runs/<week>.json）
python3 -m supply list --week 2026-07-13         # 本周名单
python3 -m supply gaps --week 2026-07-13         # 无人能供的缺口
python3 -m supply queue --week 2026-07-13        # 待核对队列
python3 -m supply adjustments --week 2026-07-13  # 既往保留的调整判断
python3 -m supply evaluate                       # 风险规则在历史周的误报/漏报/未能评价
python3 -m supply history                        # 前几周曾发出的安排
python3 -m supply explain --authorization a03    # 单项授权台账解释
```

每次运行把报告写入 `runs/`（该目录不入库），每条记录携带支撑它的
授权、来源记录编号与当时所知事实（`known_at`）。
