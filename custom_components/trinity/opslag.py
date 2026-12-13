"""Opnames van de tablets in de mediamap van HA: foto's en clips bij een foute code en bij uitschakelen.

Alles staat per tablet in ``<mediamap>/trinity/<tablet>/``, met de tijd voorop in de naam, zodat de
nieuwste vanzelf onderaan staat (HA › Media › My media › trinity). Oude bestanden ruimt de integratie
elke dag op, als dat in de opties staat.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from pathlib import Path
import re
import time

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util, slugify

from .const import MEDIA_MAP

_LOGGER = logging.getLogger(__name__)

# Alleen deze bestanden zijn van Trinity; iets anders in de map laat de integratie staan.
EXTENSIES = (".jpg", ".mp4", ".m4a")
_NAAM = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_[a-z-]+(?:_[^/]+?)?(?:-\d+)?\.(?:jpg|mp4|m4a)$")


@dataclass(frozen=True)
class Bewaard:
    """Een opgeslagen bestand: het pad op schijf en hoe HA het in Media kent."""

    pad: str
    media: str


@dataclass(frozen=True)
class Laatste:
    """De nieuwste foto van een soort, voor de image-entity na een herstart van HA."""

    inhoud: bytes
    tijd: datetime
    naam: str | None


def _basis(hass: HomeAssistant) -> tuple[str, Path]:
    """De mediamap van HA ("local", op HA OS /media) en zijn naam in media-source."""
    mappen = hass.config.media_dirs or {}
    if "local" in mappen:
        return "local", Path(mappen["local"])
    if mappen:
        naam, pad = next(iter(mappen.items()))
        return naam, Path(pad)
    return "local", Path(hass.config.path("media"))


def map_van(hass: HomeAssistant, tablet_naam: str) -> Path:
    """De map van één tablet."""
    return _basis(hass)[1] / MEDIA_MAP / (slugify(tablet_naam) or "tablet")


def veilige_naam(naam: str) -> str:
    """Een naam (zoals "Salina") die in een bestandsnaam past, met hoofdletters zoals hij is."""
    schoon = re.sub(r"[^\w-]+", "-", naam, flags=re.UNICODE).strip("-_")
    return schoon[:40] or "onbekend"


def bestandsnaam(tijd: datetime, aanleiding: str, extensie: str, naam: str | None = None) -> str:
    """2026-12-13_15-31-05_foute-code.jpg, of met een naam: ..._uitgeschakeld_Salina.jpg."""
    delen = [dt_util.as_local(tijd).strftime("%Y-%m-%d_%H-%M-%S"), aanleiding]
    if naam:
        delen.append(veilige_naam(naam))
    return "_".join(delen) + extensie


async def bewaar(
    hass: HomeAssistant,
    tablet_naam: str,
    tijd: datetime,
    aanleiding: str,
    extensie: str,
    inhoud: bytes,
    naam: str | None = None,
) -> Bewaard | None:
    """Schrijf een foto of clip weg. None als het niet lukt (dat staat dan in het logboek)."""
    bron, basis = _basis(hass)
    pad = map_van(hass, tablet_naam) / bestandsnaam(tijd, aanleiding, extensie, naam)

    def schrijf() -> Path:
        pad.parent.mkdir(parents=True, exist_ok=True)
        doel = pad
        # Twee in dezelfde seconde: de tweede krijgt een volgnummer.
        teller = 2
        while doel.exists():
            doel = pad.with_name(f"{pad.stem}-{teller}{pad.suffix}")
            teller += 1
        tijdelijk = doel.with_name(doel.name + ".deel")
        tijdelijk.write_bytes(inhoud)
        tijdelijk.replace(doel)
        return doel

    try:
        doel = await hass.async_add_executor_job(schrijf)
    except OSError as err:
        _LOGGER.warning("Opslaan van %s in %s lukt niet: %s", pad.name, pad.parent, err)
        return None
    relatief = doel.relative_to(basis).as_posix()
    return Bewaard(str(doel), f"media-source://media_source/{bron}/{relatief}")


async def laatste(hass: HomeAssistant, tablet_naam: str, aanleiding: str) -> Laatste | None:
    """De nieuwste foto van deze tablet en aanleiding, of None."""
    map_ = map_van(hass, tablet_naam)

    def lees() -> Laatste | None:
        if not map_.is_dir():
            return None
        fotos = sorted(p for p in map_.glob(f"*_{aanleiding}*.jpg") if _NAAM.match(p.name))
        if not fotos:
            return None
        nieuwste = fotos[-1]
        rest = nieuwste.stem.split("_", 3)
        naam = rest[3] if len(rest) > 3 else None
        tijd = datetime.fromtimestamp(nieuwste.stat().st_mtime, tz=dt_util.UTC)
        return Laatste(nieuwste.read_bytes(), tijd, naam)

    try:
        return await hass.async_add_executor_job(lees)
    except OSError as err:
        _LOGGER.debug("Laatste foto lezen uit %s lukt niet: %s", map_, err)
        return None


async def ruim_op(hass: HomeAssistant, dagen: int) -> int:
    """Haal opnames weg die ouder zijn dan zoveel dagen. Geeft het aantal weggehaalde bestanden."""
    if dagen <= 0:
        return 0
    wortel = _basis(hass)[1] / MEDIA_MAP
    grens = time.time() - timedelta(days=dagen).total_seconds()

    def ruim() -> int:
        if not wortel.is_dir():
            return 0
        weg = 0
        for map_ in wortel.iterdir():
            if not map_.is_dir():
                continue
            for bestand in map_.iterdir():
                if not (bestand.is_file() and _NAAM.match(bestand.name)):
                    continue
                try:
                    if bestand.stat().st_mtime < grens:
                        bestand.unlink()
                        weg += 1
                except OSError as err:
                    _LOGGER.debug("Opruimen van %s lukt niet: %s", bestand, err)
        return weg

    weg = await hass.async_add_executor_job(ruim)
    if weg:
        _LOGGER.info("%s oude opname(s) van Trinity opgeruimd (ouder dan %s dagen)", weg, dagen)
    return weg
