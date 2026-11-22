"""药房接下名单后的保留调整判断。

对既往保留逐条判断：

- ``collected``  已领用：只能作为实际供应重新计入（核对对应发放流水）；
- ``released``   已释放：名额已交回，无需再处理；
- ``held``       未领取：可以调整；但若家庭联络范围变化使原药房不再
                 被允许，必须取消旧安排；若新确证表明缺口已消失，
                 保留可释放。
"""
from .risk import contact_scope
from .util import parse


def adjust_prior_reservations(tables, known_at, as_of, pharmacies, risk_levels):
    """逐条处理 prior_reservations，返回调整决定及依据。"""
    authorizations = {a["authorization"]: a for a in tables["authorizations"]}
    movements = {m["movement"]: m for m in tables["movements"]}
    decisions = []
    for row in tables["prior_reservations"]:
        auth = authorizations[row["authorization"]]
        scope, change = contact_scope(auth, tables, known_at, as_of, pharmacies)
        evidence = {"known_at": known_at.isoformat(), "sources": []}
        if change is not None:
            evidence["sources"].append(change["change"])

        if row["state"] == "collected":
            movement = movements.get(row["movement"])
            if movement is None or parse(movement["received_on"]) > known_at:
                decision = "recount_pending"
                reason = "对应发放流水在知识截止前不可见，需人工核对"
            else:
                decision = "recount_as_supply"
                reason = "已领用，只能作为实际供应重新计入"
                evidence["sources"].append(row["movement"])
        elif row["state"] == "released":
            decision = "released"
            reason = "名额已释放，无需调整"
        elif row["pharmacy"] not in scope:
            decision = "cancel"
            reason = f"家庭联络范围已变为 {sorted(scope)}，原安排药房 {row['pharmacy']} 不再被允许，必须取消"
        elif risk_levels.get(row["authorization"]) != "interruption":
            decision = "releasable"
            reason = "新确证表明缺口已不存在，未领取保留可释放"
        else:
            decision = "adjustable"
            reason = "未领取保留仍可调整"
        decisions.append(
            {
                "reservation": row["reservation"],
                "week": row["week"],
                "authorization": row["authorization"],
                "household": auth["household"],
                "pharmacy": row["pharmacy"],
                "state": row["state"],
                "decision": decision,
                "reason": reason,
                "evidence": evidence,
            }
        )
    return decisions
