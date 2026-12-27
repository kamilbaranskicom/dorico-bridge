# Layouts, headers, Project Info and lyrics

Part of the [dorico-bridge README](../README.md).

## Layouts, headers and Project Info

```sh
dorico-bridge layout Song.dorico list                       # page size, bar numbers, page template set
dorico-bridge layout Song.dorico get "Violin I" barNumberLayoutOptions
dorico-bridge layout Song.dorico set kPartLayout barNumberLayoutOptions/barNumberFrequency kEveryBar --out Song_v2.dorico
dorico-bridge layout Song.dorico page-size "Full score" A3 --landscape --out Song_v2.dorico
dorico-bridge layout Song.dorico headers "Full score"       # text frames, tokens resolved from Project Info
dorico-bridge project-info Song.dorico --set "composer=..." --out Song_v2.dorico
dorico-bridge export-pdfs Song_v2.dorico ~/check --base ~/dorico-bridge-hs   # PDFs of a copy into ~/check
```

Any Layout Options value can be read and changed by its path (names as stored, close to the dialog's).
Tokens (`{@flowComposer@}`, `{@projectTitle@}`, `{@layoutName@}`, ...) are resolved the way Dorico does it
for Project Info, layout and player tokens; others (date and time, page count) are listed as unresolved.

## Lyrics

```sh
dorico-bridge lyrics Song.dorico compare --players Soprano,Alto,Tenor   # where voices that sing together differ
dorico-bridge lyrics Song.dorico orphans                # syllables that print but belong to no note
dorico-bridge lyrics Song.dorico move --event 32488 --to-next-note --out Song_v2.dorico
dorico-bridge lyrics Song.dorico delete --event 28297 --out Song_v2.dorico
dorico-bridge lyrics Song.dorico hyphenation --language pl --ignore excelsis
```

`hyphenation` always reports words whose syllable types are broken. With `--language` it also lists
divisions that are wrong in that language under any convention: in Polish (`pl`) a split letter pair
(*c-z*, *s-z*, *r-z*, *c-h*, *d-z* except after a prefix such as *od-*) or a part with no vowel. Sung text
often follows a stricter convention than dictionary hyphenation; in Polish choral practice, dividing after a
vowel (*prę-dko*, *wię-kszy*, where dictionaries also allow *pręd-ko*, *więk-szy*). `--strict` lists those
differences too, as suggestions. Change both syllables with `lyrics set`; skip words in another language
with `--ignore`. Rules live in `lyrics.HYPHENATION_RULES`: add a language there, with a test in `tests/`.
