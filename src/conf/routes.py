from src.controllers.card import router as card_router


def register_routers(app):
    app.include_router(card_router)

