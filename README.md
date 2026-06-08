"""
scrapers/goafrica_restaurants.py
Scraper ciblé pour goafricaonline.com/sn/annuaire/restaurants

Stratégie :
  Phase 1 (rapide)  — 92 pages listing  → nom, téléphone, adresse, quartier, URL fiche
  Phase 2 (optionnel) — visite chaque fiche  → email, site web, description

Usage :
  from scrapers.goafrica_restaurants import GoAfricaRestaurantScraper
  scraper = GoAfricaRestaurantScraper(max_pages=5, fetch_detail=False)
  prospects = scraper.run()
"""
from __future__ import annotations

import re
import time
import random
from typing import Generator

from loguru import logger
from scrapling.parser import Adaptor
from scrapling.fetchers import Fetcher

from models.prospect import Prospect

BASE_URL   = "https://www.goafricaonline.com"
LIST_URL   = "https://www.goafricaonline.com/sn/annuaire/restaurants"
MAX_PAGES  = 92   # 2731 restaurants sur 92 pages


class GoAfricaRestaurantScraper:
    """
    Scrape l'annuaire restaurants de GoAfrica Sénégal.

    Paramètres
    ----------
    max_pages    : int   — nombre de pages à scraper (défaut : 92 = tout)
    fetch_detail : bool  — visiter chaque fiche pour récupérer l'email (lent)
    delay        : float — secondes entre requêtes
    """

    name = "goafrica_restaurants"

    def __init__(
        self,
        max_pages: int = MAX_PAGES,
        fetch_detail: bool = False,
        delay: float = 1.5,
    ) -> None:
        self.max_pages    = max_pages
        self.fetch_detail = fetch_detail
        self.delay        = delay
        self.results: list[Prospect] = []
        self.fetcher = Fetcher()

    # ── Fetch avec gestion erreurs ────────────────────────────────────────

    def _get(self, url: str) -> Adaptor | None:
        """GET robuste avec retry simple."""
        for attempt in range(3):
            try:
                page = self.fetcher.get(url, timeout=20, stealthy_headers=True)
                if page.status and page.status < 400:
                    return page
                logger.warning(f"HTTP {page.status} — {url} (tentative {attempt+1}/3)")
            except Exception as exc:
                logger.warning(f"Erreur {url} : {exc} (tentative {attempt+1}/3)")
            time.sleep(2 ** attempt)
        return None

    # ── Pipeline principal ────────────────────────────────────────────────

    def run(self) -> list[Prospect]:
        logger.info(f"[{self.name}] Démarrage — {self.max_pages} pages à scraper")
        total = 0

        for page_num in range(1, self.max_pages + 1):
            url = LIST_URL if page_num == 1 else f"{LIST_URL}?p={page_num}"
            page = self._get(url)
            if page is None:
                logger.error(f"Page {page_num} inaccessible, on continue")
                continue

            prospects = list(self._parse_listing(page))
            logger.info(f"[{self.name}] Page {page_num}/{self.max_pages} — {len(prospects)} fiches")

            for p in prospects:
                # Phase 2 optionnelle : visiter la fiche pour l'email
                if self.fetch_detail and p.source_url:
                    p = self._enrich_with_detail(p)
                self.results.append(p)
                total += 1

            delay = self.delay + random.uniform(0, 0.8)
            time.sleep(delay)

        logger.success(f"[{self.name}] Terminé — {total} restaurants collectés")
        return self.results

    # ── Parsing de la page listing ────────────────────────────────────────

    def _parse_listing(self, page: Adaptor) -> Generator[Prospect, None, None]:
        """
        Extrait tous les restaurants d'une page de liste.

        Structure HTML GoAfrica :
          <h2 class="..."><a href="/sn/XXXXX-nom-restau">NOM</a></h2>
          <a href="tel:+221...">Gsm/Tel: ...</a>
          <span>adresse, Quartier</span>
        """
        # Chaque restaurant = un bloc h2 + éléments frères
        restaurant_links = page.css("h2 a[href*='/sn/']")
        logger.debug(f"  {len(restaurant_links)} liens h2 trouvés")

        for link_el in restaurant_links:
            try:
                nom       = link_el.text.strip() if link_el.text else None
                fiche_url = link_el.attrib.get("href", "")
                if fiche_url and not fiche_url.startswith("http"):
                    fiche_url = BASE_URL + fiche_url

                # On cherche le téléphone dans le bloc parent de ce h2
                # GoAfrica : le h2 est dans un div.listing-item ou section
                # On remonte au parent pour chercher le tel dans les frères
                parent = link_el.parent  # <h2>
                if parent:
                    parent = parent.parent  # bloc restaurant

                telephone = None
                adresse   = None
                quartier  = None
                statut    = None

                if parent:
                    # Téléphone : lien href^="tel:"
                    tel_links = parent.css("a[href^='tel:']")
                    if tel_links:
                        tel_href = tel_links[0].attrib.get("href", "")
                        telephone = tel_href.replace("tel:", "").strip()

                    # Adresse : texte brut du bloc (on nettoie)
                    all_text = parent.get_all_text(separator="\n")
                    lines = [l.strip() for l in all_text.splitlines() if l.strip()]

                    # Filtrer les lignes parasites
                    skip_words = {"fiche", "itinéraire", "site web", "restaurants",
                                  "ouvert", "fermé", "traiteur", "snack"}
                    clean_lines = [
                        l for l in lines
                        if l.lower() not in skip_words
                        and not l.startswith("(+221)")
                        and not l.startswith("+221")
                        and not l.startswith("Gsm")
                        and not l.startswith("Tel:")
                        and l != nom
                        and len(l) > 3
                    ]
                    if clean_lines:
                        adresse = clean_lines[0]
                    if len(clean_lines) > 1:
                        quartier = clean_lines[1]

                    # Statut Ouvert / Fermé
                    if "Ouvert" in all_text:
                        statut = "Ouvert"
                    elif "Fermé" in all_text:
                        statut = "Fermé"

                if not nom:
                    continue

                yield Prospect(
                    entreprise   = nom,
                    telephone    = telephone,
                    localisation = f"{adresse}, {quartier}".strip(", ") if adresse else quartier,
                    source_url   = fiche_url or page.url,
                    secteur      = f"Restaurant — {statut}" if statut else "Restaurant",
                )

            except Exception as exc:
                logger.warning(f"  Fiche ignorée : {exc}")

    # ── Phase 2 : enrichissement via fiche individuelle ──────────────────

    def _enrich_with_detail(self, prospect: Prospect) -> Prospect:
        """
        Visite la fiche individuelle du restaurant pour récupérer :
          - email
          - site web
          - description
        """
        if not prospect.source_url:
            return prospect

        time.sleep(self.delay + random.uniform(0, 0.5))
        page = self._get(prospect.source_url)
        if page is None:
            return prospect

        try:
            # Email
            email_href = page.css("a[href^='mailto:']::attr(href)").get()
            if email_href:
                prospect.email = email_href.replace("mailto:", "").split("?")[0].strip()

            # Site web (lien externe hors goafricaonline)
            for a in page.css("a[href^='http']"):
                href = a.attrib.get("href", "")
                if "goafricaonline" not in href and "google" not in href:
                    prospect.site_web = href
                    break

        except Exception as exc:
            logger.debug(f"  Enrichissement échoué pour {prospect.entreprise}: {exc}")

        return prospect
