"""Lot 151 — les champs privés du mandat (lot 146) ne partent jamais vers Naomy (GET /produits)."""
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

from app.services import naomy_bridge as nb
from app.services.product_sheets import PRIVATE_FIELDS


def _bien(**sheet):
    now = datetime.now(timezone.utc)
    return SimpleNamespace(
        id=uuid.uuid4(), sku="M-12", name="T3 Croix-Rousse", description="Lumineux", bob_category="APPARTEMENT",
        active=True, sheet=sheet, vehicle=None, image_original_url=None, image_url=None, image_studio_url=None,
        image_status=None, worn_image_url=None, worn_status=None, updated_at=now, created_at=now,
        price=320000, currency="EUR", stock_quantity=1)


def test_private_mandate_fields_never_sent_to_naomy():
    assert PRIVATE_FIELDS == {"mandate_type", "mandate_end"}
    product = _bien(transaction="Vente", surface="68", dpe="C", fees="5 % TTC à la charge de l'acquéreur",
                    mandate_type="Exclusif", mandate_end="08/01/2027")
    view = nb.product_view(product, insurance=False)
    fiche = view["fiche"]
    assert "mandate_type" not in fiche and "mandate_end" not in fiche
    assert "Exclusif" not in str(view) and "08/01/2027" not in str(view)
    # Les champs publics de l'annonce restent (mentions obligatoires).
    assert fiche["dpe"] == "C" and fiche["surface"] == "68" and fiche["fees"].startswith("5 %")
    # La fiche du produit n'est pas modifiée.
    assert product.sheet["mandate_type"] == "Exclusif"
