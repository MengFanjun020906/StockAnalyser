"""Keep execution constraints separate from selection research and price evidence."""
from math import isfinite

_ACTIVE = {"open", "buy", "add", "increase", "immediate_open"}


def account_status(account):
    status = _cash_status(account)
    if (account or {}).get("paper_book") == "A":
        status["paper_book"] = "A"
        if status["status"] == "cash_unknown":
            status["note"] = "模拟账本无法核实，仅作研究，不生成模拟订单。"
        else:
            stamp = account.get("paper_as_of")
            basis = f"{stamp} 结算" if stamp else "初始资金"
            suffix = "只模拟获批的次日条件单。" if status["status"] == "cash_present" else "暂停新增模拟仓位。"
            status["note"] = f"严格模拟盘（{basis}）可用虚拟资金 {account['available_cash']:,.2f} 元。{suffix}"
    return status


def _cash_status(account):
    if not account:
        return {"status": "no_account", "note": "未录入账户，保留研究计划，不计算个人仓位。"}
    cash = account.get("available_cash")
    if not isinstance(cash, (int, float)) or isinstance(cash, bool) or not isfinite(cash):
        return {"status": "cash_unknown", "note": "可用资金未知，保留研究计划，暂不分配仓位。"}
    if cash <= 0:
        return {"status": "no_cash", "note": "暂无可用资金，保留研究计划，不新增仓位。"}
    return {"status": "cash_present", "note": ""}


def _active(value):
    return str(value or "").strip().lower() in _ACTIVE


def constrain_allocation(payload, account):
    """Clear executable sizes without inventing a new conditional signal."""
    status = account_status(account)
    if not status["note"]:
        return
    if not isinstance(payload.get("summary"), dict):
        payload["summary"] = {}
    if not isinstance(payload.get("full"), dict):
        payload["full"] = {}
    summary, full = payload["summary"], payload["full"]
    positions = full.get("positions_plan") or []
    if _active(summary.get("portfolio_action")):
        summary.update(portfolio_action="wait", core_reason=status["note"])
    summary.update(recommended_position_count=0, initial_total_position_pct=0, reserved_cash_pct=100)
    for plan in positions:
        if not isinstance(plan, dict):
            continue
        if _active(plan.get("action")) or _active(plan.get("execution_mode")):
            if _active(plan.get("action")):
                plan["action"] = "wait"
            if _active(plan.get("execution_mode")) or not plan.get("execution_mode"):
                plan["execution_mode"] = "plain_wait"
            plan.pop("paper_position_pct", None)
            plan["reason"] = status["note"]
        plan.update(initial_amount=None, initial_position_pct=0)
    summary["positions_plan_brief"] = [
        {"code": plan.get("code"), "action": plan.get("action"),
         "execution_mode": plan.get("execution_mode"), "initial_position_pct": 0}
        for plan in positions if isinstance(plan, dict)
    ]
    full["cash_plan"] = {"reserved_cash_pct": 100, "reason": status["note"]}
    constraints = full.get("account_constraints")
    if isinstance(constraints, dict):
        constraints["available_cash"] = account.get("available_cash") if status["status"] == "cash_present" else (
            0 if status["status"] == "no_cash" else None
        )


def constrain_judge(payload, account):
    status = account_status(account)
    summary = payload.get("summary") or {}
    if status["note"] and isinstance(summary, dict) and _active(summary.get("final_action")):
        if isinstance(payload.get("full"), dict):
            payload["full"].pop("approved_paper_codes", None)
        summary.update(final_action="wait", decision_summary=status["note"], next_step="wait_for_more_data")
