"""
scrapers/contact_page.py — Scraper de pages "Contact" / "À propos" d'entreprises.

Stratégie :
  1. Reçoit une liste de sites d'entreprises (domaines)
  2. Tente de trouver la page /contact, /about, /equipe automatiquement
  3. Extrait tous les emails et contacts visibles
  4. Utilise les regex Scrapling pour détecter les emails masqués (ex: user[at]domain.com)
"""
from __future__ import annotations

import re
from typing import Generator
from urllib.parse import urljoin, urlparse
from loguru import logger
from scrapling.parser import Adaptor

from scrapers.base import BaseScraper
from models.prospect import Prospect


# Chemins candidats pour trouver la page de contact
CONTACT_PATHS = [
    "/contact", "/contact-us", "/contactez-nous",
    "/about", "/a-propos", "/equipe", "/team",
    "/nous-contacter", "/joindre",
]

# Regex pour emails masqués (anti-bot classique)
EMAIL_OBFUSCATION = [
    r"([\w.+-]+)\s*\[at\]\s*([\w.-]+)\s*\[dot\]\s*([\w.]+)",   # user[at]domain[dot]com
    r"([\w.+-]+)\s*@\s*([\w.-]+)\s*\.\s*([\w.]+)",             # standard
    r"([\w.+-]+)\s*\(at\)\s*([\w.-]+)\s*\.([\w.]+)",           # user(at)domain.com
]


class ContactPageScraper(BaseScraper):
    """
    Crawle les pages Contact/Équipe de sites d'entreprises et extrait les contacts.

    Usage :
        scraper = ContactPageScraper(domains=["acme.com", "startup.fr"])
        prospects = scraper.run()
    """

    name = "contact_page"

    def __init__(self, domains: list[str] | None = None) -> None:
        super().__init__()
        if domains:
            self.start_urls = self._resolve_contact_urls(domains)

    # ── Résolution des URLs de contact ────────────────────────────────────

    def _resolve_contact_urls(self, domains: list[str]) -> list[str]:
        """Génère des URLs candidates pour chaque domaine."""
        urls = []
        for domain in domains:
            base = domain if domain.startswith("http") else f"https://{domain}"
            for path in CONTACT_PATHS:
                urls.append(urljoin(base, path))
        return urls

    # ── Parsing ───────────────────────────────────────────────────────────

    def parse(self, page: Adaptor) -> Generator[Prospect, None, None]:
        """Extrait tous les contacts trouvés sur la page."""
        domain = urlparse(page.url).netloc.replace("www.", "")

        # 1. Emails en href="mailto:"
        mailto_links = page.css("a[href^='mailto:']")
        for link in mailto_links:
            href  = link.attrib.get("href", "")
            email = href.replace("mailto:", "").split("?")[0].strip()
            name  = link.text.strip() if link.text else ""
            if email:
                yield self._make_prospect(email=email, name_text=name,
                                          url=page.url, domain=domain)

        # 2. Emails dans le texte brut (obfuscation courante)
        raw_text = page.get_all_text(separator=" ")
        found_emails = self._extract_obfuscated_emails(raw_text)
        for email in found_emails:
            if not any(email in str(l.attrib) for l in mailto_links):
                yield self._make_prospect(email=email, url=page.url, domain=domain)

        # 3. Blocs "personne" structurés (vCard, Schema.org)
        persons = page.css("[itemtype*='Person'], .vcard, .team-member")
        for person in persons:
            yield self._parse_person_block(person, page.url, domain)

    # ── Helpers ───────────────────────────────────────────────────────────

    @staticmethod
    def _extract_obfuscated_emails(text: str) -> list[str]:
        """Détecte les emails masqués et les normalise."""
        found = []
        for pattern in EMAIL_OBFUSCATION:
            for match in re.finditer(pattern, text, re.IGNORECASE):
                groups = match.groups()
                email = f"{groups[0]}@{groups[1]}.{groups[2]}"
                email = email.replace(" ", "").lower()
                found.append(email)
        # Dédupliquer
        return list(dict.fromkeys(found))

    @staticmethod
    def _make_prospect(email: str, url: str, domain: str,
                       name_text: str = "") -> Prospect:
        """Crée un Prospect minimal depuis un email."""
        parts = name_text.strip().split(" ", 1) if name_text else []
        return Prospect(
            prenom     = parts[0] if parts else None,
            nom        = parts[1] if len(parts) > 1 else None,
            email      = email,
            entreprise = domain,
            site_web   = f"https://{domain}",
            source_url = url,
        )

    @staticmethod
    def _parse_person_block(block: Adaptor, url: str, domain: str) -> Prospect:
        """Extrait un contact depuis un bloc structuré (Schema.org Person, vCard)."""
        name = (
            block.css_first("[itemprop='name'], .fn")
            or block.css_first("h3, h4, strong")
        )
        job = block.css_first("[itemprop='jobTitle'], .title, .role")
        email_a = block.css_first("a[href^='mailto:']")

        name_text = name.text.strip() if name else ""
        parts = name_text.split(" ", 1)

        email = None
        if email_a:
            href = email_a.attrib.get("href", "")
            email = href.replace("mailto:", "").split("?")[0].strip()

        return Prospect(
            prenom     = parts[0] if parts else None,
            nom        = parts[1] if len(parts) > 1 else None,
            email      = email,
            poste      = job.text.strip() if job else None,
            entreprise = domain,
            site_web   = f"https://{domain}",
            source_url = url,
        )
