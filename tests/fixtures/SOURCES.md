# Test files

All openly licensed, downloaded 18–19 Dec 2026 (SHA-256 in `tests/helpers.py` for the remote one).

| File | Language | What | Source | Licence |
|---|---|---|---|---|
| real/fr.docx | FR | Arcom, *Tendances audio-vidéo – guide d'utilisation des données* (footnotes, hyperlinks) | https://static.data.gouv.fr/resources/tendances-audio-video-barometre/20250602-085613/tendances-audio-video-guide-dutilisation-des-donnees.docx | Licence Ouverte 2.0 |
| real/de.docx | DE | Stadt Salzburg, Gemeinderat statistics letter (header, footer, fields, tabs) | https://stadt-salzburg.at/documents/762904896978883989/5868607745813737995.docx | CC BY 4.0 |
| real/it.docx | IT | Regione Calabria, *scheda metadati – tagli boschivi* (tables, footnotes, content controls) | https://dati.regione.calabria.it/opendata/dataset/cb657230-8db9-4851-82d9-59fe105af84c/resource/e922425b-7faf-45a7-95ec-5ef801baae54/download/scheda-metadati-tagli-boschivi.docx | CC BY 4.0 |
| real/nl.docx | NL/EN | BISHOPS/SODHA, *Codebook – Discourse analysis* (table, footer, fields) | https://www.sodha.be/api/access/datafile/5477 | CC0 1.0 |
| real/de.xlsx | DE | Bezirksamt Lichtenberg (Berlin), *Energetischer Sanierungsfahrplan bezirklicher Gebäude, Stand 2024* (shared strings, rich text) | https://www.berlin.de/ba-lichtenberg/service/daten/balibg-sanierungsfahrplan-stand-2024.xlsx | CC BY (dcat-ap.de) |
| en.pptx (fetched by the tests, 3.4 MB) | EN | BISHOPS project presentation, State Archives of Belgium, 14 slides (tables, line breaks, hyperlinks) | https://www.sodha.be/api/access/datafile/6688 | CC BY 4.0 |
| synthetic.* | EN | Written by `tools/make_fixtures.py`: text box (modern + VML fallback), footnote, PAGE/NUMPAGES/PAGEREF fields, hyperlink, bookmark, page break, tabs, line breaks, split spell-check runs; slides with notes, table, slide-number field, line break, hyperlink; sheets with inline and rich-text strings, a formula with a cached text result, numbers | — | MIT (ours) |
| ../../demo/deck.en.pptx | EN | Demo deck for `--check-layout`: 5 slides of a fictional cycling co-op with tight, fixed-size text boxes that overflow in German/French; written by `tools/make_demo_deck.py`. The German texts in `demo/run_demo.py` and the PNGs in `demo/` are also ours | — | MIT (ours) |
