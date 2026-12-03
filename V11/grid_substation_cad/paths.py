"""Папка программы: в ней лежат настройки, справочник, автосохранение и кэш карты."""

import os

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Логотипы организаций для графы штампа на чертеже.
LOGO_FILES = (
    os.path.join(APP_DIR, "grid_substation_cad", "assets", "logo_energia.png"),
    os.path.join(APP_DIR, "grid_substation_cad", "assets", "logo_alageum.png"),
)
