"""The adapter for each retailer. A retailer without one cannot be scraped."""

from __future__ import annotations

from glasses_finder.enums import Retailer
from glasses_finder.retailers.asda import AsdaAdapter
from glasses_finder.retailers.base import Adapter
from glasses_finder.retailers.direct_sight import DirectSightAdapter
from glasses_finder.retailers.feel_good_contacts import FeelGoodContactsAdapter
from glasses_finder.retailers.glasses2you import Glasses2YouAdapter
from glasses_finder.retailers.perfect_glasses import PerfectGlassesAdapter
from glasses_finder.retailers.scrivens import ScrivensAdapter
from glasses_finder.retailers.vision_express import VisionExpressAdapter

ADAPTERS: dict[Retailer, type[Adapter]] = {
    adapter.retailer: adapter
    for adapter in (
        AsdaAdapter,
        VisionExpressAdapter,
        ScrivensAdapter,
        DirectSightAdapter,
        Glasses2YouAdapter,
        PerfectGlassesAdapter,
        FeelGoodContactsAdapter,
    )
}
