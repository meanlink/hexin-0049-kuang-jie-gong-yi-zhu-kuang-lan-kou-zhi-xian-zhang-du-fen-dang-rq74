from fastapi import APIRouter

from domain import catalog_routes, inspection_routes

router = APIRouter()
router.include_router(catalog_routes.router)
router.include_router(inspection_routes.router)
