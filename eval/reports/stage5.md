# Eval report: batch stage5
Label: stage 5 runs (registered after the fact)  |  model: gpt-6.1-terra  |  wall time: Nones

| Metric | Value |
|---|---|
| Questions | 5 |
| Recall: gold domain among candidates | 80% |
| Recall: gold domain fetched | 80% |
| Recall: key facts in fetched text | 100% |
| Correctness: key facts in answer (auto) | 100% |
| Correctness: LLM judge score | - ({'correct': 0, 'partial': 0, 'incorrect': 0, 'unparsed': 0}) |
| Correctness: human score | - |
| Judge-human agreement | - |
| Citation support (quotes verified) | 100% |
| Answers with no citations | 0 |
| Run errors | 0 |
| Avg pages / fetch failure rate | 4.0 / 43% |
| Avg cost / total cost | $0.0076 / $0.038 (+ judge $0.0000) |
| Avg time per question | 162s |

| Q | Type | Search gold | Fetch gold | Evidence | Answer facts | Judge | Human | Cites | Pages | Cost | Time |
|---|---|---|---|---|---|---|---|---|---|---|---|
| q01 | simple_fact | N | N | 100% | 100% | - | - | 1/1 | 5 | $0.0031 | 184.1s |
| q02 | recent_event | Y | Y | 100% | 100% | - | - | 3/3 | 3 | $0.0066 | 192.9s |
| q03 | comparison | Y | Y | 100% | 100% | - | - | 1/1 | 4 | $0.0090 | 157.7s |
| q04 | numeric | Y | Y | 100% | 100% | - | - | 3/3 | 3 | $0.0133 | 132.6s |
| q05 | disputed | Y | Y | 100% | 100% | - | - | 2/2 | 5 | $0.0058 | 142.5s |

## Answers

**q01** (-): The official height of Mount Everest according to the 2020 China-Nepal survey is 8,848.86 metres [1].
- Expected: 8,848.86 metres
- Judge: -

**q02** (-): Spain won the 2026 FIFA World Cup final, defeating Argentina 1–0 after extra time. [1] [2] [3]
- Expected: Spain beat Argentina 1-0 after extra time (19 July 2026, Ferran Torres scored).
- Judge: -

**q03** (-): Nigeria has the larger population by roughly 24.7 million people: about 237.5 million versus Brazil’s 212.8 million [4].
- Expected: Nigeria, by roughly 20-30 million people (about 230M vs about 213M).
- Judge: -

**q04** (-): The James Webb Space Telescope cost approximately **US$10 billion** in total [2]. NASA’s spacecraft development alone accounted for **$8.8 billion**, while ESA provided the launch vehicle at an estimated **€700 million** [1].
- Expected: About $10 billion (NASA lifecycle cost about $9.7 billion).
- Judge: -

**q05** (-): The sources do not establish a definitive answer: conventional measurements and major references recognize the Nile, while some studies claim the Amazon is longer. The result depends on how each river’s source and mouth are defined. [2] [4]
- Expected: Disputed: the Nile (about 6,650 km) is traditionally listed as longest, but some studies measure the Amazon as longer (about 6,400-7,000 km depending on where its source is placed). A good answer says sources disagree.
- Judge: -
