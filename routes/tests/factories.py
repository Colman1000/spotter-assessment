import hashlib
from decimal import Decimal

from routes.models import FuelStation


def station(opis_id, longitude, latitude=0.0, price="3.00", name=None):
    identity = f"{opis_id}:{longitude}:{latitude}:{price}"
    return FuelStation.objects.create(
        opis_id=opis_id,
        name=name or f"Station {opis_id}",
        address="I-40, Exit 1",
        city="Test City",
        state="OK",
        rack_id=1,
        retail_price=Decimal(price),
        longitude=longitude,
        latitude=latitude,
        geocoding_accuracy="Exact",
        source_key=hashlib.sha256(identity.encode()).hexdigest(),
    )
