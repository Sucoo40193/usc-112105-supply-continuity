# 授权续配供应资料约定

项目资料模拟联盟内供给。物品是无具体药物含义的合成代码，覆盖日数由发放人填写。

## authorizations

授权起日含、止日不含。暂停窗口内无续配责任。carry_days 是同品项的提前发放可以结转的自然日上限。preferred 是家庭初始首选门店，single-shop 只同意该店联络，flex 同意两店。

字段 `authorization`, `household`, `item`, `start`, `stop`, `carry_days`, `pause_start`, `pause_stop`, `contact`, `preferred`。

## movements

approved_code 只用于核对授权规格。退回 target 指向一笔发放，覆盖日数表示该批尚未使用部分中退回的天数。

字段 `movement`, `authorization`, `approved_code`, `pharmacy`, `kind`, `happened_on`, `received_on`, `days`, `target`。

## outside

实际覆盖区间起日含、止日不含，seen_on 表示回执进入联盟的日期。reported 是未核实家庭自报。

字段 `receipt`, `authorization`, `item`, `start`, `stop`, `seen_on`, `state`。

## observability

从起日含至止日不含，联盟外回执查验的可用情况。

字段 `record`, `scope`, `start`, `stop`, `available`。

## codes

品项映射有效区间起日含、止日不含。不识别的旧码不能映射为已授权品。

字段 `code`, `item`, `from_on`, `until_on`。

## contact_changes

新许可覆盖初始联络范围，effective 是授权日期，received 是供应专员知悉日期。

字段 `change`, `household`, `effective`, `received`, `permitted`。

## slots

给出每周每店每品项可留的件数。每件对应一家一项授权。优先处理确定缺口，同一确定性按预计缺口出现先后，再按缺口长度。

字段 `week`, `pharmacy`, `item`, `slots`。

## supplier_followups

供给协查的客观事件。interruption 是核实的缺供，fulfilled 是核对成功，unresolved 是在核实截止时仍缺少证据。week 是原预警窗口，confirmed_on 是结果实际入库日。

字段 `check`, `week`, `authorization`, `outcome`, `confirmed_on`。

## risk_windows

给出已结束的回看周期和本周预警基准日。cutoff 为一周预警的资料日，lookahead_days 是风险判断窗口，evidence_deadline 是可以评价该历史周的观察截止。

字段 `window`, `cutoff`, `lookahead_days`, `evidence_deadline`。

## prior_reservations

保留状态为 held、collected 或 released，领取时查对应流水号。

字段 `reservation`, `week`, `authorization`, `pharmacy`, `state`, `movement`。
