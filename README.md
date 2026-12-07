# archiradar

Veřejné zakázky a architektonické soutěže pro architekty, urbanisty a krajináře na jednom místě.

**Web:** https://studiobistro.github.io/archiradar/

## Jak to funguje

- Každé ráno automat (GitHub Actions, `.github/workflows/archiradar.yml`) spustí `_podklady/archiradar.py`.
- Skript stáhne nové zakázky z těchto zdrojů:
  - **TED**, Úřední věstník EU
  - **Hlídač státu**, který agreguje Věstník veřejných zakázek a profily zadavatelů
  - **databáze soutěží ČKA**
- Široký filtr ponechá vše, co souvisí s architekturou, urbanismem, krajinou, projekcí a soutěžemi. Raději víc než míň.
- Výsledek se uloží do `_podklady/data.js` a web `index.html` ho zobrazí s filtry a vyhledáváním.
- Vyřazené zakázky, které znějí stavebně, jsou pro kontrolu v `_podklady/vyrazene.csv`.

## Ruční obnovení

Na záložce **Actions** zvol **Archiradar** a klikni na **Run workflow**. Data se obnoví do pár minut.

Na webu se tlačítko Obnovit zobrazí, když stránku jednou otevřeš s `?admin` na konci adresy. Pomocí `?admin=0` ho zase skryješ.

## Lokální běh

Na Macu dvojklik na `_podklady/otevrit.command` spustí místní server s tlačítkem Obnovit. Token Hlídače státu patří do `_podklady/hlidac_token.txt`. Ten se do repozitáře nenahrává.

## Zdroje a licence dat

- [TED](https://ted.europa.eu)
- [Hlídač státu](https://www.hlidacstatu.cz)
- [Česká komora architektů](https://www.cka.cz/souteze)
- [ARES](https://ares.gov.cz)
