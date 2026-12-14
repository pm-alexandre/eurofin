# Annual report text

ESEF annual reports are XHTML documents: besides the figures, they tag each note to the
consolidated accounts as a block of text (mandatory since fiscal year 2022). eurofin reads
those blocks, so you can read or search the notes without opening a 400-page PDF.

This works for listed companies (found by name, ticker or LEI). National registries
(INPI, CVR, PRH, RÚZ, Latvian open data) give the figures only.

## Python

```python
from eurofin import Company

vinci = Company("Vinci")
notes = vinci.notes()        # latest annual report; vinci.notes(2024) for another year
notes                        # numbered list of titles
notes.to_df()                # title, concept, language, characters
notes.search("goodwill")     # notes whose title matches, best match first
notes.search("Cymer", in_text=True)  # notes whose text mentions a word
note = notes["income tax"]   # by title words, concept or position
print(note.text)             # plain text
note.html                    # the block as tagged in the report
note.concept                 # 'ifrs-full:DisclosureOfIncomeTaxExplanatory'
```

Titles come from the XBRL concept: `ifrs-full:DisclosureOfIncomeTaxExplanatory` becomes
"Income tax". A company's own concepts keep their prefix (`VINCI:DisclosureOfClimateRisk`,
"Climate risk") and `note.is_extension` is true. The text is in the report's language,
given by `note.language`.

About the company and its reports:

```python
vinci.info()                     # name, LEI, legal form, registered office, domicile,
                                 # activities, parent, country, link to the report
report = vinci.annual_report(2024)
report.open()                    # opens filings.xbrl.org's viewer in the browser
report.viewer_url, report.package_link   # links to cite or download
report.entity_info()             # the same details, for that report
```

## Command line

```bash
eurofin notes vinci
eurofin notes vinci "income tax"
eurofin notes vinci goodwill --year 2024 -o goodwill.txt
eurofin notes asml Cymer --in-text
eurofin info asml
eurofin filings vinci
eurofin open vinci --year 2024
```

## Limits

- Tables are flattened: one line per table row, cells separated by `|`. Reports converted
  from PDF place every line with CSS; each line becomes a line of text, so a table row may
  read `Current tax on profit for the year 30,239 32,082 25,918`.
- Reports before fiscal year 2022 tag few notes, often none.
- A note tagged under several concepts (a note that is also an accounting policy) appears
  under each.
