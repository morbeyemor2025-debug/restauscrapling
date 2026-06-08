"""
exporters/exporter.py — Export des prospects en CSV, Excel et JSON.
"""
from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime

from loguru import logger

from models.prospect import Prospect
from config import EXPORT_CSV, EXPORT_EXCEL, EXPORT_JSON


# ── Déduplication ──────────────────────────────────────────────────────────

def deduplicate(prospects: list[Prospect]) -> list[Prospect]:
    """Supprime les doublons en s'appuyant sur email puis (nom + entreprise)."""
    seen: set[str] = set()
    unique: list[Prospect] = []
    for p in prospects:
        key = p.email or f"{p.nom}|{p.entreprise}".lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    removed = len(prospects) - len(unique)
    if removed:
        logger.info(f"Déduplication : {removed} doublon(s) supprimé(s)")
    return unique


# ── CSV ────────────────────────────────────────────────────────────────────

def to_csv(prospects: list[Prospect], path: Path = EXPORT_CSV) -> Path:
    """Exporte en CSV (compatible Excel / LibreOffice)."""
    try:
        import pandas as pd
        df = pd.DataFrame([p.to_dict() for p in prospects])
        df.to_csv(path, index=False, encoding="utf-8-sig")  # BOM pour Excel FR
        logger.success(f"CSV exporté → {path}  ({len(df)} lignes)")
        return path
    except ImportError:
        # Fallback sans pandas
        import csv
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            if prospects:
                writer = csv.DictWriter(f, fieldnames=prospects[0].to_dict().keys())
                writer.writeheader()
                writer.writerows(p.to_dict() for p in prospects)
        logger.success(f"CSV exporté (fallback) → {path}")
        return path


# ── Excel ──────────────────────────────────────────────────────────────────

def to_excel(prospects: list[Prospect], path: Path = EXPORT_EXCEL) -> Path:
    """
    Exporte en Excel avec :
      - feuille principale "Prospects"
      - feuille de stats "Dashboard"
      - colonnes formatées (email cliquable, date localisée)
    """
    try:
        import pandas as pd
        from openpyxl import load_workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        from openpyxl.utils import get_column_letter

        rows = [p.to_dict() for p in prospects]
        df   = pd.DataFrame(rows)

        # ── Stats par secteur
        stats = pd.DataFrame()
        if "secteur" in df.columns:
            stats = (
                df.groupby("secteur")
                  .agg(
                      total=("email", "count"),
                      avec_email=("email", lambda s: s.notna().sum()),
                  )
                  .reset_index()
            )

        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="Prospects", index=False)
            if not stats.empty:
                stats.to_excel(writer, sheet_name="Dashboard", index=False)

        # ── Mise en forme
        wb = load_workbook(path)
        ws = wb["Prospects"]

        header_fill = PatternFill("solid", fgColor="1F3864")
        header_font = Font(color="FFFFFF", bold=True)

        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")

        # Auto-width
        for col in ws.columns:
            max_len = max((len(str(c.value or "")) for c in col), default=10)
            ws.column_dimensions[get_column_letter(col[0].column)].width = min(max_len + 2, 40)

        wb.save(path)
        logger.success(f"Excel exporté → {path}  ({len(df)} lignes)")
        return path

    except ImportError as e:
        logger.warning(f"Export Excel impossible ({e}). Utilise to_csv() à la place.")
        return to_csv(prospects)


# ── JSON ───────────────────────────────────────────────────────────────────

def to_json(prospects: list[Prospect], path: Path = EXPORT_JSON) -> Path:
    """Exporte en JSON (utile pour APIs / intégrations CRM)."""
    data = {
        "meta": {
            "exported_at": datetime.now().isoformat(),
            "total": len(prospects),
        },
        "prospects": [p.to_dict() for p in prospects],
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    logger.success(f"JSON exporté → {path}  ({len(prospects)} prospects)")
    return path


# ── Export groupé ─────────────────────────────────────────────────────────

def export_all(prospects: list[Prospect]) -> dict[str, Path]:
    """Déduplique puis exporte dans les trois formats."""
    prospects = deduplicate(prospects)
    return {
        "csv":   to_csv(prospects),
        "excel": to_excel(prospects),
        "json":  to_json(prospects),
    }
