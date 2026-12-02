"""业务路由汇总：专用接力台/跨模块路由先注册，通用资源路由最后兜底。

resource 里的 /api/{module}/{entry_id} 会按注册顺序匹配，若放在 cross_module、
gap_relay 之前，/api/cross/... 与 /api/gap-relay/... 会被它抢先匹配（int 校验 422）。
"""
from app.routers import gap_relay, resource, cross_module

ROUTERS = [gap_relay, cross_module, resource]
