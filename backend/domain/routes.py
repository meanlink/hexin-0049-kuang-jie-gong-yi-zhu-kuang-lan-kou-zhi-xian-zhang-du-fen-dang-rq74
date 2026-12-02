from fastapi import APIRouter

from domain import catalog_routes, inspection_routes, thread_order_routes

router = APIRouter()
router.include_router(catalog_routes.router)
router.include_router(inspection_routes.router)
router.include_router(thread_order_routes.inspection_router)
# 换线单主资源。/thread-orders 为规范名，/thread-change-orders 与
# /thread-vouchers（沿用既有 thread_vouchers 表的叫法）作为兼容前缀。
for prefix in ("/thread-orders", "/thread-change-orders", "/thread-vouchers"):
    router.include_router(thread_order_routes.router, prefix=prefix)
