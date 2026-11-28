def api() -> None:
    import uvicorn

    uvicorn.run("aurora.api:api", host="0.0.0.0", port=8000)


def restaurar() -> None:
    """Volta reservas e visitantes a dados/*.json e apaga as sessões."""
    from . import db

    db.restaurar()
    for f in db.VAR.glob("sessoes.db*"):
        f.unlink()
    print("Dados restaurados e sessões apagadas.")
