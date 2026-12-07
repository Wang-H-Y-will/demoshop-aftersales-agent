"""Local operator CLI with explicit request/order identifiers and readable errors."""
import argparse
import os
import sys
from .business import Store,ROOT,BusinessError,canonical
from .local_config import database_url

LABELS={"accepted":"已受理","pending_approval":"待审批","approved":"已批准待处理","completed":"模拟完成","rejected":"已拒绝","expired":"已过期","failed":"需核查"}

def pending_requests(store,order_id=None):
    with store.transaction() as c:
        if order_id is None:
            rows=c.execute("SELECT * FROM refund_requests WHERE status='pending_approval' ORDER BY accepted_at").fetchall()
        else:
            rows=c.execute("SELECT * FROM refund_requests WHERE order_id=? AND status='pending_approval'",(order_id,)).fetchall()
        return [dict(r) for r in rows]

def resolve_order(store,order_id):
    rows=pending_requests(store,order_id)
    if not rows:
        raise BusinessError(f"订单 {order_id} 在当前数据库中没有待审批申请。请先在页面核对并确认提交，再查看“我的申请”。",404)
    if len(rows)!=1:
        raise BusinessError("存在多笔待审批申请，请使用完整申请编号。")
    return rows[0]["request_id"]

def main(argv=None):
    if hasattr(sys.stdout,"reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8",errors="replace")
    parser=argparse.ArgumentParser(description="DemoShop 本地审批。订单号和申请编号是不同标识。")
    parser.add_argument("items",nargs="*",help="<完整申请编号> approve|reject；或配合 --order-id 仅填写决定")
    parser.add_argument("--list",action="store_true",help="列出当前数据库中的待审批申请")
    parser.add_argument("--order-id",type=int,help="显式按订单号选择唯一待审批申请")
    parser.add_argument("--database-url",default=database_url())
    args=parser.parse_args(argv)
    store=Store(args.database_url)
    if not store.is_postgres and not store.path.exists():
        print("未找到数据库："+("PostgreSQL" if store.is_postgres else str(store.path))+"。请使用启动售后服务时相同的数据库。")
        return 2
    try:
        if args.list:
            if args.items or args.order_id is not None: parser.error("--list 不与审批决定同时使用")
            rows=pending_requests(store)
            print("当前数据库："+("PostgreSQL" if store.is_postgres else str(store.path)))
            if not rows: print("当前没有待审批申请。")
            for r in rows:
                print(f"订单 {r['order_id']} | 申请编号 {r['request_id']} | ¥{r['amount_cents']/100:.2f} | 待审批 | 截止 {r['approval_deadline']}")
            return 0
        if args.order_id is not None:
            if len(args.items)!=1: parser.error("示例：--order-id 102 approve")
            decision=args.items[0]
            request_id=resolve_order(store,args.order_id)
        else:
            if len(args.items)!=2: parser.error("示例：--list；或 <完整申请编号> approve；或 --order-id 102 approve")
            request_id,decision=args.items
            if request_id.isdigit():
                print(f"{request_id} 是订单号，不能作为申请编号。")
                print(f"请先运行 --list 查看待审批申请，或显式使用 --order-id {request_id} {decision}。")
                print("当前数据库："+("PostgreSQL" if store.is_postgres else str(store.path)))
                return 2
        if decision not in {"approve","reject"}: parser.error("决定只能是 approve 或 reject")
        result=store.decide(request_id,decision)
        print(f"申请 {result['request_id']}（订单 {result['order_id']}）：{LABELS.get(result['status'],result['status'])}。")
        print(canonical({"request_id":result["request_id"],"order_id":result["order_id"],"status":result["status"]}))
        return 0
    except BusinessError as exc:
        friendly={"request_missing":"未找到这笔申请。请使用完整申请编号，并核对数据库是否与售后服务一致。",
                  "approval_decision_conflict":"该申请已有不同审批决定，不能覆盖原结果。",
                  "approval_not_pending_or_expired":"申请当前不处于有效待审批状态，不能提交决定。"}
        print(friendly.get(exc.code,exc.code))
        print("当前数据库："+("PostgreSQL" if store.is_postgres else str(store.path)))
        return 2

if __name__=="__main__":
    raise SystemExit(main())
