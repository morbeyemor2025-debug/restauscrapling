"""
scrapers/base.py — Classe de base pour tous les scrapers du projet.

Fournit :
  - Sélection automatique du bon Fetcher (static / dynamic / stealthy)
  - Retry avec backoff exponentiel (tenacity)
  - Délai poli entre les requêtes
  - Stockage adaptatif Scrapling (auto-relocalisation des sélecteurs)
  - Logging structuré (loguru)
"""
from __future__ import annotations

import time
import random
from abc import ABC, abstractmethod
from typing import Generator

from loguru import logger
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
)
import logging

from scrapling.fetchers import Fetcher
from scrapling.parser import Adaptor

from config import FETCHER, FETCHER_MODE, PROXY, ADAPTIVE_STORAGE_PATH
from models.prospect import Prospect


# ── Helpers ────────────────────────────────────────────────────────────────

def _build_fetcher() -> Fetcher:
    """Instancie le bon Fetcher selon FETCHER_MODE."""
    if FETCHER_MODE == "dynamic":
        from scrapling.fetchers import PlayWrightFetcher as DynamicFetcher
        return DynamicFetcher(
            storage=ADAPTIVE_STORAGE_PATH,
            proxy=PROXY,
        )
    elif FETCHER_MODE == "stealthy":
        from scrapling.fetchers import PatchRight as StealthyFetcher
        return StealthyFetcher(
            storage=ADAPTIVE_STORAGE_PATH,
            proxy=PROXY,
        )
    else:  # "static" — par défaut
        return Fetcher(
            storage=ADAPTIVE_STORAGE_PATH,
        )


# ── Classe de base ─────────────────────────────────────────────────────────

class BaseScraper(ABC):
    """
    Classe abstraite dont héritent tous les scrapers.

    Sous-classes obligatoires :
      - name       : identifiant lisible du scraper
      - start_urls : liste d'URLs de départ
      - parse()    : générateur de Prospect à partir d'une page Scrapling
    """

    name: str = "base"
    start_urls: list[str] = []

    def __init__(self) -> None:
        self.fetcher = _build_fetcher()
        self.results: list[Prospect] = []
        logger.info(f"[{self.name}] Initialisé en mode «{FETCHER_MODE}»")

    # ── Fetch avec retry ──────────────────────────────────────────────────

    @retry(
        stop=stop_after_attempt(FETCHER["max_retries"]),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
        before_sleep=before_sleep_log(logger, logging.WARNING),
        reraise=True,
    )
    def fetch(self, url: str) -> Adaptor:
        """Télécharge une page avec retry automatique."""
        logger.debug(f"[{self.name}] GET {url}")
        page = self.fetcher.get(
            url,
            timeout=FETCHER["timeout"],
            stealthy_headers=FETCHER["stealthy_headers"],
            follow_redirects=FETCHER["follow_redirects"],
        )
        logger.info(
            f"[{self.name}] {page.status} — {url}"
        )
        if page.status and page.status >= 400:
            raise ConnectionError(
                f"HTTP {page.status} sur {url}"
            )
        return page

    # ── Pipeline principal ────────────────────────────────────────────────

    def run(self) -> list[Prospect]:
        """Lance le scraping sur toutes les start_urls."""
        logger.info(f"[{self.name}] Démarrage ({len(self.start_urls)} URLs)")
        for url in self.start_urls:
            try:
                page = self.fetch(url)
                for prospect in self.parse(page):
                    self.results.append(prospect)
                    logger.success(f"[{self.name}] ✓ {prospect}")
            except Exception as exc:
                logger.error(f"[{self.name}] Erreur sur {url} : {exc}")
            finally:
                delay = FETCHER["delay_between_requests"] + random.uniform(0, 1)
                time.sleep(delay)

        logger.info(
            f"[{self.name}] Terminé — {len(self.results)} prospects collectés"
        )
        return self.results

    # ── Méthode abstraite ─────────────────────────────────────────────────

    @abstractmethod
    def parse(self, page: Adaptor) -> Generator[Prospect, None, None]:
        """
        Extraire des Prospect depuis une page Scrapling.
        Doit être un générateur (yield).
        """
        ...
