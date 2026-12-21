"""
Lot 140 — premier import Immo100 à la main (ensuite : chaque mois, tâche « immo100-import ») :
    docker compose exec api python -m app.scripts.immo100_import
Affiche, par ville, les agences gardées, créées, fermées, et celles écartées (entrepreneurs individuels, diffusion
partielle). Aucun nom ni aucune adresse n'est affiché.
"""
import asyncio


async def main() -> None:
    from app.services.immo100_sirene import import_all
    from app.workers.inbound_leads import _with_db

    async def run(db):
        runs = await import_all(db)
        if not runs:
            print("Clé IMMO100_INSEE_API_KEY absente du .env : rien n'est importé.")
        for r in runs:
            print(f"{r.city} : {r.kept} agences ({r.created} nouvelles, {r.closed} fermées) ; écartées : "
                  f"{r.skipped_individual} entrepreneurs individuels, {r.skipped_partial} en diffusion partielle"
                  + (f" ; ERREUR : {r.error}" if r.error else ""))

    await _with_db(run)


if __name__ == "__main__":
    asyncio.run(main())
